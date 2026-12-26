# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""The list of systems the game keeps out of colonisation because of what is
in them: generation ships, listening posts, tourist beacons, crashed ships,
abandoned settlements.

None of these shows in Spansh's system records, so a daily job
(make_blocklist.py, run by .github/workflows/blocklist.yml) builds the list
from EDDN's signal archives and eddb2's place lists and publishes it as
blocked_systems.json on the "blocklist" release. The app downloads it at
start-up and every few hours, keeps the last good copy in its config folder,
and falls back to the copy bundled with the build.
"""

from __future__ import annotations

import datetime
import json
import os
import sys
import threading

import requests

import version

FILE = "blocked_systems.json"
URL = f"https://github.com/{version.RELEASES_REPO}/releases/download/blocklist/{FILE}"
FORMAT = 1
CHECK_EVERY_S = 6 * 3600
STALE_AFTER_DAYS = 3        # the job runs daily; a few missed days is a real gap
MAX_BYTES = 5_000_000
CLAIM_DAYS = 28             # four weeks to build the first port (claims.py)
SURE_DAYS = 3               # a beacon seen this recently: still claimed
TIMEOUT = 30

_lock = threading.Lock()
_systems: dict[str, str] = {}
_claims: dict[int, tuple[datetime.date, datetime.date]] = {}  # id64 -> beacon first, last seen
_generated = ""             # ISO time the list was built
_checked = ""               # ISO time of the last successful download check
_error = ""                 # why the last check failed, or ""


def _bundled_path() -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", FILE)


def _cached_path() -> str:
    import state    # not at the top: state imports spansh, which imports this
    return os.path.join(state.config_dir(), FILE)


def parse(data: dict) -> tuple[dict[str, str], str]:
    """(lower-case system -> what is there, generated time) from a list file.
    Raises ValueError if it isn't one."""
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError("not a blocked-systems list")
    systems: dict[str, str] = {}
    for part in ("eddb2", "eddn"):          # EDDN's signals win where both have one
        for name, what in (data.get(part) or {}).items():
            if isinstance(name, str) and isinstance(what, str):
                systems[name.lower()] = what
    generated = data.get("generated") or ""
    if not systems or not isinstance(generated, str):
        raise ValueError("empty blocked-systems list")
    return systems, generated


def parse_claims(data: dict) -> dict[int, tuple[datetime.date, datetime.date]]:
    """id64 -> days a colonisation beacon was first and last seen. Lists from
    before 1.7.3 have none."""
    claims = {}
    part = data.get("claims")
    for id64, claim in (part.items() if isinstance(part, dict) else ()):
        try:
            claims[int(id64)] = (datetime.date.fromisoformat(claim["first"]),
                                 datetime.date.fromisoformat(claim["last"]))
        except (TypeError, ValueError, KeyError):
            continue
    return claims


def _use(data: dict) -> bool:
    """Take this list if it is newer than the one in use."""
    global _systems, _generated, _claims
    systems, generated = parse(data)
    claims = parse_claims(data)
    with _lock:
        if generated <= _generated:
            return False
        _systems, _generated, _claims = systems, generated, claims
    return True


def load() -> None:
    """Load the bundled list and the last downloaded one, keeping the newer."""
    for path in (_bundled_path(), _cached_path()):
        try:
            with open(path, encoding="utf-8") as fh:
                _use(json.load(fh))
        except (OSError, ValueError):
            continue


def check() -> bool:
    """Download the published list; True if it was newer than the one in use.
    Raises on network errors (the caller reports them)."""
    global _checked, _error
    try:
        resp = requests.get(URL, timeout=TIMEOUT,
                            headers={"User-Agent": f"{version.APP_NAME}/{version.VERSION}"})
        resp.raise_for_status()
        if len(resp.content) > MAX_BYTES:
            raise ValueError("blocked-systems list is too large")
        data = resp.json()
        newer = _use(data)
        if newer:
            tmp = _cached_path() + ".part"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh)
            os.replace(tmp, _cached_path())
    except Exception as exc:
        with _lock:
            _error = str(exc) or type(exc).__name__
        raise
    with _lock:
        _checked = _now()
        _error = ""
    return newer


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def held_site(system_name: str) -> str:
    """What keeps this system out of colonisation, or ""."""
    with _lock:
        return _systems.get((system_name or "").lower(), "")


def _claim(id64) -> tuple[datetime.date, datetime.date, datetime.date] | None:
    """(beacon first seen, last seen, today), or None if no claim is known."""
    with _lock:
        found = _claims.get(id64)
    return (*found, datetime.datetime.now(datetime.timezone.utc).date()) if found else None


def _day(day: datetime.date) -> str:
    return f"{day.day} {day:%b}"


def claim_seen(id64) -> str:
    """The day this system's colonisation beacon was last seen ("24 Dec") if
    that is recent enough to call it claimed, or ""."""
    claim = _claim(id64)
    return _day(claim[1]) if claim and (claim[2] - claim[1]).days <= SURE_DAYS else ""


def maybe_claimed(id64) -> str:
    """The day the beacon was last seen if that was longer ago but its four
    weeks may still be running, or ""."""
    claim = _claim(id64)
    if not claim or (claim[2] - claim[1]).days <= SURE_DAYS or (claim[2] - claim[0]).days >= CLAIM_DAYS:
        return ""
    return _day(claim[1])


def age_days(now: datetime.datetime | None = None) -> float | None:
    """How old the list in use is, in days, or None if there is none."""
    with _lock:
        generated = _generated
    if not generated:
        return None
    try:
        built = datetime.datetime.strptime(generated, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=datetime.timezone.utc)
    except ValueError:
        return None
    now = now or datetime.datetime.now(datetime.timezone.utc)
    return max(0.0, (now - built).total_seconds() / 86400)


def is_stale() -> bool:
    age = age_days()
    return age is None or age > STALE_AFTER_DAYS


def status() -> dict:
    with _lock:
        return {"count": len(_systems), "claims": len(_claims), "generated": _generated,
                "checked": _checked, "error": _error}


def describe() -> str:
    """One line for the header: how fresh the list is."""
    age = age_days()
    if age is None:
        return "Blocked and claimed systems: list missing"
    if age < 1:
        when = "today"
    elif age < 2:
        when = "yesterday"
    else:
        when = f"{int(age)} days ago"
    text = f"Blocked and claimed systems updated {when}"
    return text + (", may be out of date" if is_stale() else "")
