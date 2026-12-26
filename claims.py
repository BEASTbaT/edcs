# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Claims in progress, from the colonisation beacon in EDDN's archives.
make_blocklist.py puts them in the file the app downloads.

The game gives a claim 24 hours to place the beacon ("ColonisationBeacon_
DeploymentSite" until then) and four weeks from there to build the first port.
A placed beacon shows the FSS signal "$EXT_PANEL_ColonisationBeacon_Site" until
the colonisation ship arrives. Of 1,704 systems that had one in the 15 days to
2026-12-24, Spansh showed 198 as unclaimed, on its live record too.

Nobody reports when a beacon was placed, only when it was seen, so the app
(blocklist.py) takes a claim as certain for a few days after a sighting, and
as possible until CLAIM_DAYS after the first one. In game on 2026-12-26: last
seen 2 days before, 5 of 5 claimed; longer ago but inside the four weeks, some
were and some weren't; past them, 5 of 7 were free (the others may have been
claimed again).

An entry also goes once the system was seen without its beacon on GONE_DAYS
days. The beacon came back after that in under 1% of cases (60 days of EDDN,
5,403 systems). It mostly means the colony moved on: Spansh showed 488 of 500
such systems as colonised or being colonised.
"""

from __future__ import annotations

import bz2
import concurrent.futures
import datetime
import json
import os
import re

SIGNAL = "ColonisationBeacon_Site"
CLAIM_DAYS = 28       # same as blocklist.CLAIM_DAYS
BACKFILL_DAYS = 45    # without a previous list: enough to see most claims start
GONE_DAYS = 2
WORKERS = 4

_ADDRESS = re.compile(r'"SystemAddress":\s*(\d+)')
_DAY = re.compile(r"\d{4}-\d\d-\d\d")


def in_boxel(id64: int, pos) -> bool:
    """Whether a position is inside the cube of space the system's address
    stands for. Clients sometimes mix the system they left with the one they
    are in; those messages fail this."""
    mc = id64 & 7
    size = 10 << mc
    z = (id64 >> 3) & ((1 << (14 - mc)) - 1)
    y = (id64 >> (17 - mc)) & ((1 << (13 - mc)) - 1)
    x = (id64 >> (30 - 2 * mc)) & ((1 << (14 - mc)) - 1)
    corner = (x * size - 49985, y * size - 40985, z * size - 24105)
    try:
        return len(pos) == 3 and all(lo - 1 <= float(p) <= lo + size + 1 for lo, p in zip(corner, pos))
    except (TypeError, ValueError):
        return False


def read_day(path: str) -> tuple[str, dict[str, str], set[str]]:
    """(day, id64 -> name of systems seen with a beacon, every system seen)."""
    beacons: dict[str, str] = {}
    seen: set[str] = set()
    with bz2.open(path, "rt", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            found = _ADDRESS.search(line)
            if not found:
                continue
            seen.add(found.group(1))
            if SIGNAL not in line:
                continue
            try:
                msg = json.loads(line)["message"]
                address, name = int(msg["SystemAddress"]), msg["StarSystem"]
                signals = [str(s.get("SignalName")) for s in msg["signals"]]
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            if any(SIGNAL in s for s in signals) and in_boxel(address, msg.get("StarPos")):
                beacons[str(address)] = str(name)
    return _DAY.search(os.path.basename(path)).group(), beacons, seen


def _expired(first: str, day: str) -> bool:
    return (datetime.date.fromisoformat(day) - datetime.date.fromisoformat(first)).days >= CLAIM_DAYS


def merge(claims: dict, day: str, beacons: dict[str, str], seen: set[str]) -> dict:
    """The claims after one more day: id64 -> {name, first, last, gone}."""
    out = {}
    for id64, claim in claims.items():
        if id64 not in beacons and id64 in seen:
            claim = {**claim, "gone": claim.get("gone", 0) + 1}
        if claim.get("gone", 0) < GONE_DAYS:
            out[id64] = claim
    for id64, name in beacons.items():
        first = out[id64]["first"] if id64 in out else day
        if _expired(first, day):        # its four weeks were up: claimed again
            first = day
        out[id64] = {"name": name, "first": first, "last": day}
    return out


def update(claims: dict, paths: list[str], through: str) -> dict:
    """Bring claims up to date with these archives, oldest day first."""
    if len(paths) > 1:
        with concurrent.futures.ProcessPoolExecutor(min(WORKERS, os.cpu_count() or 1)) as pool:
            days = list(pool.map(read_day, paths))
    else:
        days = [read_day(p) for p in paths]
    for day in sorted(days, key=lambda d: d[0]):
        claims = merge(claims, *day)
    if through:
        claims = {i: c for i, c in claims.items() if not _expired(c["first"], through)}
    return dict(sorted(claims.items(), key=lambda kv: kv[1]["name"]))
