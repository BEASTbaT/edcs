# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Saving and restoring what the app was showing.

A snapshot holds the search settings, the results (with any planned bridge
routes), the selected row and the window layout. The last session is kept in
session.json and reopened on start; named saves live in saves/*.json and use
the same format.

Files go in %APPDATA%\\EDCS on Windows and ~/.config/edcs elsewhere. Loading
is forgiving: a snapshot from an older or newer version restores whatever
still fits and skips the rest rather than failing to start.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import sys
import time
from typing import Any

import bridging
import purposes
import scoring
import version
import watchlist

FORMAT = 1


def config_dir() -> str:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        path = os.path.join(base, version.APP_NAME)
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
        path = os.path.join(base, version.APP_NAME.lower())
    os.makedirs(path, exist_ok=True)
    return path


def session_path() -> str:
    return os.path.join(config_dir(), "session.json")


def saves_dir() -> str:
    path = os.path.join(config_dir(), "saves")
    os.makedirs(path, exist_ok=True)
    return path


# ------------------------------------------------------------ (de)serialise --
def _build(cls, data: dict | None):
    """Rebuild a dataclass from a dict, ignoring fields it doesn't have."""
    if data is None:
        return None
    names = {f.name for f in dataclasses.fields(cls)}
    return cls(**{k: v for k, v in data.items() if k in names})


def score_to_dict(s: scoring.SystemScore) -> dict:
    return dataclasses.asdict(s)


def score_from_dict(d: dict) -> scoring.SystemScore:
    d = dict(d)
    fit = d.pop("purpose", None)
    s = _build(scoring.SystemScore, d)
    s.purpose = _build(purposes.PurposeFit, fit)
    return s


def plan_to_dict(p: bridging.BridgePlan) -> dict:
    return dataclasses.asdict(p)


def plan_from_dict(d: dict) -> bridging.BridgePlan:
    d = dict(d)
    steps = [_build(bridging.BridgeStep, b) for b in d.pop("bridges", [])]
    p = _build(bridging.BridgePlan, d)
    p.bridges = steps
    return p


# ------------------------------------------------------------------ files --
def _write_json(path: str, data: dict) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, separators=(",", ":"))
    os.replace(tmp, path)


def _read_json(path: str) -> dict | None:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("format") == FORMAT else None


# ------------------------------------------------------------- preferences --
PREF_DEFAULTS = {"check_updates": True,
                 "seen_version": "",   # last version whose "What's new" was handled
                 "hidden_columns": [],  # table columns hidden with Columns
                 "page": "colonisation"}  # the page open last: colonisation or exploration


def prefs_path() -> str:
    return os.path.join(config_dir(), "prefs.json")


def load_prefs() -> dict:
    data = _read_json(prefs_path()) or {}
    return {k: type(v)(data.get(k, v)) for k, v in PREF_DEFAULTS.items()}


def save_prefs(prefs: dict) -> None:
    _write_json(prefs_path(), stamp({k: prefs[k] for k in PREF_DEFAULTS if k in prefs}))


# ------------------------------------------------------------------- flags --
# Systems the player has marked as unavailable when Spansh doesn't show why
# (e.g. the game refused the claim). Stored only on this computer, keyed by
# id64 as a string, so they apply to every search and save.
def flags_path() -> str:
    return os.path.join(config_dir(), "flags.json")


def load_flags() -> dict[str, dict]:
    data = _read_json(flags_path()) or {}
    systems = data.get("systems")
    if not isinstance(systems, dict):
        return {}
    return {k: v for k, v in systems.items() if isinstance(v, dict)}


def save_flags(flags: dict[str, dict]) -> None:
    _write_json(flags_path(), stamp({"systems": flags, "saved_at": time.time()}))


# ----------------------------------------------------------------- visited --
# Unreported systems the player has marked as visited on the Exploration
# page. Stored only on this computer, keyed by id64 as a string, so they stay
# marked in every later search. The Exobiology page keeps its worlds the same
# way in a file of its own.
def visited_path(name: str = "visited") -> str:
    return os.path.join(config_dir(), f"{name}.json")


def load_visited(name: str = "visited") -> dict[str, dict]:
    data = _read_json(visited_path(name)) or {}
    systems = data.get("systems")
    if not isinstance(systems, dict):
        return {}
    return {k: v for k, v in systems.items() if isinstance(v, dict)}


def save_visited(visited: dict[str, dict], name: str = "visited") -> None:
    _write_json(visited_path(name), stamp({"systems": visited, "saved_at": time.time()}))


def watch_path() -> str:
    return os.path.join(config_dir(), "watchlist.json")


def load_watch() -> dict:
    """The watchlist (see watchlist.py): {"systems": {id64: entry},
    "checked_at": time of the last check}."""
    data = _read_json(watch_path()) or {}
    systems = data.get("systems")
    if not isinstance(systems, dict):
        systems = {}
    clean = {}
    for key, entry in systems.items():
        entry = watchlist.normalise(key, entry)
        if entry is not None:
            clean[str(entry["id64"])] = entry
    checked = data.get("checked_at")
    return {"systems": clean,
            "checked_at": checked if isinstance(checked, (int, float)) else None}


def save_watch(data: dict) -> None:
    _write_json(watch_path(), stamp({"systems": data.get("systems") or {},
                                     "checked_at": data.get("checked_at"),
                                     "saved_at": time.time()}))


def stamp(snapshot: dict) -> dict:
    snapshot["format"] = FORMAT
    snapshot["app_version"] = version.VERSION
    snapshot.setdefault("saved_at", time.time())
    return snapshot


def save_session(snapshot: dict) -> None:
    _write_json(session_path(), stamp(snapshot))


def load_session() -> dict | None:
    return _read_json(session_path())


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "save"


def add_save(name: str, snapshot: dict) -> str:
    snapshot = stamp(dict(snapshot, name=name, saved_at=time.time()))
    path = os.path.join(saves_dir(), f"{int(snapshot['saved_at'])}-{_slug(name)}.json")
    _write_json(path, snapshot)
    return path


def list_saves() -> list[tuple[str, str, float]]:
    """(path, name, saved_at) for every named save, newest first."""
    out = []
    for entry in os.scandir(saves_dir()):
        if entry.name.endswith(".json"):
            data = _read_json(entry.path)
            if data:
                out.append((entry.path, str(data.get("name", entry.name)),
                            float(data.get("saved_at", 0))))
    return sorted(out, key=lambda t: -t[2])


def load_save(path: str) -> dict | None:
    return _read_json(path)


def delete_save(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def age_text(saved_at: float, now: float | None = None) -> str:
    secs = max(0, (now or time.time()) - saved_at)
    if secs < 90:
        return "just now"
    if secs < 3600:
        return f"{secs / 60:.0f} minutes ago"
    if secs < 36 * 3600:
        hours = round(secs / 3600)
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    days = round(secs / 86400)
    return f"{days} day{'s' if days != 1 else ''} ago"


def restore_results(results: dict[str, Any]) -> tuple[list, dict, dict]:
    """(scores, hits by iid, plans by iid) from a snapshot's results block."""
    scores = [score_from_dict(d) for d in results.get("scores", [])]
    hits = {str(k): v for k, v in results.get("hits", {}).items()}
    plans = {str(k): plan_from_dict(v) for k, v in results.get("plans", {}).items()}
    return scores, hits, plans
