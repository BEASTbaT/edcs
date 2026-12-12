# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Raven Colonial nicknames: a hint that someone has been planning a system.

Architects can give a system a nickname on Raven Colonial
(https://ravencolonial.com) and choose to publish it; Raven describes
published nicknames as "made available to other apps and services". A
nickname is only a hint: it doesn't mean the system is claimed or blocked.

Traffic: Raven publishes the whole list at one endpoint (about 30 KB, 244
systems on 2026-12-12). EDCS downloads it at most once every two days, the
same interval Raven's own SrvSurvey uses, and keeps it on disk. After a
failed download it waits six hours before trying again, so an outage doesn't
turn into a request on every launch. Unpublished nicknames are never read.

Architect and structures need Raven's per-system record, so that is only
fetched for a system the player selects or refreshes, never for a whole
result list. Answers (including "Raven doesn't know this system", a 404) are
kept on disk for 12 hours, requests go one at a time at least a second
apart, and a rate-limit or server error pauses these checks for 10 minutes.
A plain read never creates a record on Raven: its own web app gets a 404 and
then calls a separate import endpoint, which EDCS never uses.
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import asdict, dataclass

import requests

import spansh
import state

URL = "https://ravencolonial.net/api/misc/nicknames"
REFRESH_S = 2 * 86400      # download a fresh list at most this often
RETRY_S = 6 * 3600         # wait this long after a failed download
MAX_LEN = 80               # nicknames are other players' text; keep them short

SYSTEM_URL = "https://ravencolonial.net/api/v2/system/{id64}"
SYSTEM_TTL_S = 12 * 3600   # reuse a per-system answer this long
REFRESH_MIN_S = 10 * 60    # Refresh live may re-fetch after this long
MIN_GAP_S = 1.0            # between per-system requests
PAUSE_S = 10 * 60          # after a 429 or server error
MAX_SYSTEMS = 2000         # cache size cap

_lock = threading.Lock()
_nicknames: dict[int, str] = {}


@dataclass
class RavenSystem:
    """What Raven's per-system record says, as far as EDCS cares."""
    checked_at: float
    found: bool = False          # False: Raven has no record of the system
    architect: str = ""
    built: int = 0               # structures complete
    building: int = 0            # under construction
    planned: int = 0

    @property
    def active(self) -> bool:
        return bool(self.architect or self.built or self.building)


_systems: dict[int, RavenSystem] = {}
_in_flight: set[int] = set()
_failed: set[int] = set()        # last attempt failed (shown as "couldn't check")
_fetch_lock = threading.Lock()   # one per-system request at a time
_last_request = 0.0
_paused_until = 0.0


def cache_path() -> str:
    return os.path.join(state.config_dir(), "raven_nicknames.json")


def _read() -> dict:
    data = state._read_json(cache_path()) or {}
    systems = data.get("systems")
    data["systems"] = systems if isinstance(systems, dict) else {}
    return data


def _install(systems: dict) -> None:
    clean = {}
    for key, nick in systems.items():
        try:
            clean[int(key)] = str(nick)[:MAX_LEN]
        except (TypeError, ValueError):
            continue
    with _lock:
        _nicknames.clear()
        _nicknames.update(clean)


def load_cached() -> None:
    """Use the list saved on disk, if any. No network."""
    _install(_read()["systems"])


def parse(entries) -> dict[str, str]:
    """{id64: nickname} from the endpoint's JSON, skipping nicknames that
    just repeat the system's own name."""
    out = {}
    for e in entries if isinstance(entries, list) else []:
        if not isinstance(e, dict):
            continue
        id64, name, nick = e.get("id64"), e.get("name"), e.get("nickname")
        if not isinstance(id64, int) or not isinstance(nick, str):
            continue
        nick = nick.strip()
        if nick and nick != name:
            out[str(id64)] = nick[:MAX_LEN]
    return out


def refresh_if_stale(now: float | None = None) -> bool:
    """Download the list if the saved one is old enough. Returns True when
    a new list was installed. Never raises."""
    now = time.time() if now is None else now
    data = _read()
    fetched, tried = data.get("fetched_at") or 0, data.get("tried_at") or 0
    if now - fetched < REFRESH_S or now - tried < RETRY_S:
        return False
    data["tried_at"] = now
    ok = False
    try:
        resp = requests.get(URL, timeout=20, headers={"User-Agent": spansh.USER_AGENT})
        if resp.status_code == 200:
            systems = parse(resp.json())
            if systems or resp.json() == []:
                data.update(systems=systems, fetched_at=now)
                ok = True
    except (requests.RequestException, ValueError):
        pass
    try:
        state._write_json(cache_path(), state.stamp({k: v for k, v in data.items()
                                                     if k not in ("format", "app_version")}))
    except OSError:
        pass
    if ok:
        _install(data["systems"])
    return ok


# ------------------------------------------------------ per-system records --
def systems_path() -> str:
    return os.path.join(state.config_dir(), "raven_systems.json")


def load_cached_systems(now: float | None = None) -> None:
    """Use per-system answers saved on disk that are still fresh. No network."""
    now = time.time() if now is None else now
    data = state._read_json(systems_path()) or {}
    found = {}
    for key, rec in (data.get("systems") or {}).items():
        try:
            item = RavenSystem(**rec)
            if now - item.checked_at < SYSTEM_TTL_S:
                found[int(key)] = item
        except (TypeError, ValueError):
            continue
    with _lock:
        _systems.clear()
        _systems.update(found)


def _save_systems(now: float) -> None:
    with _lock:
        fresh = sorted(((k, v) for k, v in _systems.items()
                        if now - v.checked_at < SYSTEM_TTL_S),
                       key=lambda kv: kv[1].checked_at)[-MAX_SYSTEMS:]
    try:
        state._write_json(systems_path(), state.stamp(
            {"systems": {str(k): asdict(v) for k, v in fresh}, "saved_at": now}))
    except OSError:
        pass


def parse_system(record: dict, now: float) -> RavenSystem:
    sites = [s for s in record.get("sites") or [] if isinstance(s, dict)]
    count = lambda status: sum(1 for s in sites if s.get("status") == status)  # noqa: E731
    architect = record.get("architect")
    return RavenSystem(checked_at=now, found=True,
                       architect=str(architect)[:MAX_LEN] if architect else "",
                       built=count("complete"), building=count("build"),
                       planned=count("plan"))


def system_info(id64) -> RavenSystem | None:
    try:
        key = int(id64)
    except (TypeError, ValueError):
        return None
    with _lock:
        return _systems.get(key)


def needs_fetch(id64, max_age: float = SYSTEM_TTL_S, now: float | None = None) -> bool:
    now = time.time() if now is None else now
    info = system_info(id64)
    with _lock:
        if int(id64) in _in_flight or now < _paused_until:
            return False
    return info is None or now - info.checked_at >= max_age


def check_failed(id64) -> bool:
    with _lock:
        return int(id64) in _failed


def fetch_system(id64, max_age: float = SYSTEM_TTL_S) -> RavenSystem | None:
    """Fetch one system's Raven record, within the traffic rules above.
    Returns the stored answer, or None if it was skipped or failed. Blocks
    (call it from a worker thread). Never raises."""
    global _last_request, _paused_until
    key = int(id64)
    if not needs_fetch(key, max_age):
        return system_info(key)
    with _lock:
        _in_flight.add(key)
    try:
        with _fetch_lock:
            wait = _last_request + MIN_GAP_S - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                resp = requests.get(SYSTEM_URL.format(id64=key), timeout=30,
                                    headers={"User-Agent": spansh.USER_AGENT})
            except requests.RequestException:
                _failed.add(key)
                return None
            finally:
                _last_request = time.monotonic()
        now = time.time()
        if resp.status_code == 404:
            info = RavenSystem(checked_at=now, found=False)
        elif resp.status_code == 200:
            try:
                info = parse_system(resp.json(), now)
            except (ValueError, AttributeError):
                _failed.add(key)
                return None
        else:
            if resp.status_code == 429 or resp.status_code >= 500:
                with _lock:
                    _paused_until = time.time() + PAUSE_S
            _failed.add(key)
            return None
        with _lock:
            _systems[key] = info
            _failed.discard(key)
        _save_systems(now)
        return info
    finally:
        with _lock:
            _in_flight.discard(key)


def has_activity(id64) -> bool:
    """A published nickname, an architect, or a structure built or being
    built. A hint that someone is at work there, not proof of a claim."""
    info = system_info(id64)
    return bool(nickname(id64) or (info is not None and info.active))


def describe(id64) -> str:
    """Plain-text list of what Raven shows, e.g. 'nicknamed “Home”;
    architect CMDR X; 3 structures built'. Empty if nothing."""
    parts = []
    nick = nickname(id64)
    if nick:
        parts.append(f"nicknamed “{nick}”")
    info = system_info(id64)
    if info is not None and info.found:
        if info.architect:
            parts.append(f"architect CMDR {info.architect}")
        for n, what in ((info.built, "built"), (info.building, "under construction"),
                        (info.planned, "planned")):
            if n:
                parts.append(f"{n} structure{'s' if n != 1 else ''} {what}")
    return "; ".join(parts)


def nickname(id64) -> str | None:
    try:
        key = int(id64)
    except (TypeError, ValueError):
        return None
    with _lock:
        return _nicknames.get(key)
