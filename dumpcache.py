# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Disk cache for Spansh full system records (/api/dump/<id64>) and for
body-search pages (/api/bodies/search).

Why: a search fetches about 60 full records and a bridge search more, and
running the same area again (new filters, a new purpose) used to fetch them
all again. Spansh is a one-person service; this keeps EDCS's load on it down.

What is safe to cache: EDCS only reads the bodies from these records
(scoring, purposes, picks). Whether a system is claimed comes from search
results and live /api/system checks, which are never cached.

Size (measured 2026-12-12): a 34-body record is 56 KB raw, 12 KB compressed;
a direct and a bridge search around Synuefe stored 120 systems in 0.6 MB,
about 5 KB each. So a search adds well under 1 MB and the cap below holds
roughly 10,000 systems. Running the same search again went from 94 Spansh
requests to 34 (direct) and from 153 to 93 (bridge).
Records expire after 14 days so newly scanned bodies show up; Refresh live
always fetches fresh. When the cache passes MAX_BYTES, the least recently
used records are dropped until it is under TRIM_TO_BYTES, so trimming
happens now and then rather than after every search.

Body-search pages (must-haves and the surface-site lookup) are kept for a
day, slimmed to the count and the body and system names EDCS reads from
them: about 2-3 KB per 500-body page. Trying different purposes or settings
in the same area then repeats none of these searches. A day is short enough
that newly scanned bodies show up soon; body searches never carry claim
status. Expired pages are dropped as new ones are stored.

Storage: one SQLite file in the user's cache folder, compressed JSON per
system. One file rather than thousands avoids slow virus scans on Windows.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading
import time
import zlib

import version

MAX_AGE_S = 14 * 86400
SEARCH_MAX_AGE_S = 86400
MAX_BYTES = 50 * 1024 * 1024
TRIM_TO_BYTES = 40 * 1024 * 1024

_lock = threading.Lock()
_conn: sqlite3.Connection | None = None
_total = 0          # bytes of compressed data stored, kept in step with the table
_broken = False     # the cache couldn't be opened; don't keep trying


def cache_dir() -> str:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") \
            or os.path.expanduser("~")
        path = os.path.join(base, version.APP_NAME, "Cache")
    else:
        base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
        path = os.path.join(base, version.APP_NAME.lower())
    os.makedirs(path, exist_ok=True)
    return path


def db_path() -> str:
    return os.path.join(cache_dir(), "systems.sqlite")


def _open(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False, timeout=10)
    try:
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("CREATE TABLE IF NOT EXISTS records (id64 INTEGER PRIMARY KEY, "
                     "fetched_at REAL NOT NULL, used_at REAL NOT NULL, "
                     "data BLOB NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS searches (key TEXT PRIMARY KEY, "
                     "fetched_at REAL NOT NULL, data BLOB NOT NULL)")
        conn.commit()
        return conn
    except sqlite3.Error:
        conn.close()
        raise


def _db() -> sqlite3.Connection | None:
    """The shared connection, opened on first use. A damaged cache file is
    replaced with an empty one (it only holds copies). None if the cache
    still can't be opened; EDCS then works without it, and doesn't try again
    until restarted."""
    global _conn, _total, _broken
    if _conn is None and not _broken:
        path = db_path()
        try:
            try:
                conn = _open(path)
            except sqlite3.DatabaseError:
                os.remove(path)          # not a database (any more): start afresh
                conn = _open(path)
            _total = conn.execute("SELECT COALESCE(SUM(LENGTH(data)), 0) "
                                  "FROM records").fetchone()[0]
            _conn = conn
        except (sqlite3.Error, OSError):
            _broken = True
    return _conn


def get(id64: int, now: float | None = None, max_age: float | None = None) -> dict | None:
    """A cached record younger than ``max_age`` seconds (default MAX_AGE_S),
    or None."""
    now = time.time() if now is None else now
    max_age = MAX_AGE_S if max_age is None else max_age
    with _lock:
        db = _db()
        if db is None:
            return None
        try:
            row = db.execute("SELECT fetched_at, data FROM records WHERE id64 = ?",
                             (int(id64),)).fetchone()
            if row is None or now - row[0] >= max_age:
                return None
            db.execute("UPDATE records SET used_at = ? WHERE id64 = ?", (now, int(id64)))
            db.commit()
            return json.loads(zlib.decompress(row[1]))
        except (sqlite3.Error, zlib.error, ValueError):
            return None


def put(id64: int, record: dict, now: float | None = None) -> None:
    global _total
    now = time.time() if now is None else now
    try:
        blob = zlib.compress(json.dumps(record, separators=(",", ":")).encode(), 6)
    except (TypeError, ValueError):
        return
    with _lock:
        db = _db()
        if db is None:
            return
        try:
            old = db.execute("SELECT LENGTH(data) FROM records WHERE id64 = ?",
                             (int(id64),)).fetchone()
            db.execute("INSERT OR REPLACE INTO records VALUES (?, ?, ?, ?)",
                       (int(id64), now, now, blob))
            db.commit()
            _total += len(blob) - (old[0] if old else 0)
        except sqlite3.Error:
            return
        if _total > MAX_BYTES:
            _trim_locked(now)


def search_key(payload: dict) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def get_search(payload: dict, now: float | None = None) -> dict | None:
    """A stored body-search page for exactly this request, if younger than
    SEARCH_MAX_AGE_S."""
    now = time.time() if now is None else now
    with _lock:
        db = _db()
        if db is None:
            return None
        try:
            row = db.execute("SELECT fetched_at, data FROM searches WHERE key = ?",
                             (search_key(payload),)).fetchone()
            if row is None or now - row[0] >= SEARCH_MAX_AGE_S:
                return None
            return json.loads(zlib.decompress(row[1]))
        except (sqlite3.Error, zlib.error, ValueError):
            return None


def put_search(payload: dict, page: dict, now: float | None = None) -> None:
    now = time.time() if now is None else now
    try:
        blob = zlib.compress(json.dumps(page, separators=(",", ":")).encode(), 6)
    except (TypeError, ValueError):
        return
    with _lock:
        db = _db()
        if db is None:
            return
        try:
            db.execute("DELETE FROM searches WHERE fetched_at <= ?", (now - SEARCH_MAX_AGE_S,))
            db.execute("INSERT OR REPLACE INTO searches VALUES (?, ?, ?)",
                       (search_key(payload), now, blob))
            db.commit()
        except sqlite3.Error:
            pass


def _trim_locked(now: float) -> None:
    """Drop expired records, then the least recently used, until the cache
    is under TRIM_TO_BYTES. Caller holds _lock."""
    global _total
    db = _conn
    if db is None:
        return
    try:
        db.execute("DELETE FROM records WHERE fetched_at <= ?", (now - MAX_AGE_S,))
        total = db.execute("SELECT COALESCE(SUM(LENGTH(data)), 0) FROM records").fetchone()[0]
        if total > TRIM_TO_BYTES:
            drop, freed = [], 0
            for id64, size in db.execute(
                    "SELECT id64, LENGTH(data) FROM records ORDER BY used_at ASC"):
                if total - freed <= TRIM_TO_BYTES:
                    break
                drop.append((id64,))
                freed += size
            db.executemany("DELETE FROM records WHERE id64 = ?", drop)
            total -= freed
        db.commit()
        db.execute("VACUUM")    # give the freed space back to the disk
        _total = total
    except sqlite3.Error:
        pass


def tidy(now: float | None = None) -> None:
    """Start-up housekeeping: drop expired records and search pages, and
    enforce the size cap."""
    now = time.time() if now is None else now
    with _lock:
        db = _db()
        if db is None:
            return
        try:
            db.execute("DELETE FROM searches WHERE fetched_at <= ?",
                       (now - SEARCH_MAX_AGE_S,))
            db.commit()
            expired = db.execute("SELECT COUNT(*) FROM records WHERE fetched_at <= ?",
                                 (now - MAX_AGE_S,)).fetchone()[0]
        except sqlite3.Error:
            return
        if expired or _total > MAX_BYTES:
            _trim_locked(now)


def stats() -> tuple[int, int]:
    """(number of systems, bytes on disk, search pages included)."""
    with _lock:
        db = _db()
        if db is None:
            return 0, 0
        try:
            count = db.execute("SELECT COUNT(*) FROM records").fetchone()[0]
        except sqlite3.Error:
            count = 0
    try:
        size = os.path.getsize(db_path())
    except OSError:
        size = 0
    return count, size


def search_pages(now: float | None = None) -> int:
    """How many unexpired body-search pages are stored."""
    now = time.time() if now is None else now
    with _lock:
        db = _db()
        if db is None:
            return 0
        try:
            return db.execute("SELECT COUNT(*) FROM searches WHERE fetched_at > ?",
                              (now - SEARCH_MAX_AGE_S,)).fetchone()[0]
        except sqlite3.Error:
            return 0


def clear() -> None:
    global _total
    with _lock:
        db = _db()
        if db is None:
            return
        try:
            db.execute("DELETE FROM records")
            db.execute("DELETE FROM searches")
            db.commit()
            db.execute("VACUUM")
            _total = 0
        except sqlite3.Error:
            pass


def close() -> None:
    """For tests: forget the open connection."""
    global _conn, _total, _broken
    with _lock:
        if _conn is not None:
            _conn.close()
        _conn, _total, _broken = None, 0, False
