# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Thin client for the Spansh API (https://spansh.co.uk).

Main endpoints:
  * POST /api/systems/search  -- coarse search for claimable candidate systems
  * POST /api/bodies/search   -- systems that have a must-have body (features.py)
  * GET  /api/dump/<id64>     -- full system record (rings, signals, landable,
                                 stations, ...): bodies for scoring, and the
                                 live claim re-checks
"""

from __future__ import annotations

import concurrent.futures
import math
import threading
import time

import requests

import beacons
import blocklist
import dumpcache
import features
import version

BASE_URL = "https://spansh.co.uk/api"
USER_AGENT = f"{version.APP_NAME}/{version.VERSION} (+https://github.com/{version.RELEASES_REPO})"

# Frontier's claim requirement: an unpopulated system within this many LY of
# an inhabited system can be claimed at a System Colonisation Contact.
CLAIM_RANGE_LY = 15.0

# Systems per neighbour search (see neighbours). A full page means the
# 15 LY sphere holds more, as it does toward the galactic core.
NEIGHBOUR_PAGE = 100

_session = requests.Session()
_session.headers["User-Agent"] = USER_AGENT

# Spansh asks for polite usage; keep a small gap between search pages.
_throttle_lock = threading.Lock()
_last_request = 0.0


def _throttled_wait(min_gap: float = 0.35) -> None:
    global _last_request
    with _throttle_lock:
        now = time.monotonic()
        wait = _last_request + min_gap - now
        if wait > 0:
            time.sleep(wait)
        _last_request = time.monotonic()


class SpanshError(Exception):
    pass


# Player fleet carriers roam freely and don't affect claimability.
FLEET_CARRIER_TYPES = ("Drake-Class Carrier",)

# Frontier keeps some empty systems out of colonisation: Guardian and Thargoid
# site systems, prison-megaship systems and a few landmarks such as Jackson's
# Lighthouse. Frontier hasn't published the rule, but these are the only
# empty systems with an allegiance and no faction behind it (233 on Spansh,
# 2026-12-09), and every one checked in game was blocked. An ordinary
# unclaimed system has no allegiance. Tourist beacon systems are blocked too
# (beacons.py), and so are systems with a special surface site such as
# Jameson's crash site in HIP 12099 (see load_surface_sites) or the abandoned
# Holloway Bioscience facility in Snake Sector GW-W c1-1 (SITE_LANDMARKS).
LOCKED_KINDS = {"Guardian": "a Guardian site system", "Thargoid": "a Thargoid site system"}

# Generation ships, listening posts, crashed ships, abandoned settlements and
# beacons come from the downloaded list (blocklist.py; see make_blocklist.py
# for the tests behind each).

# Codex landmarks (Spansh records them per body once a player has logged
# them) that mark a site the game keeps out of colonisation, matched on the
# landmark's subtype. Frontier hasn't published this either. Each type passed
# a matched test (Spansh, 2026-12-10): for every system with the landmark
# that could have been claimed (empty, no permit, within 15 LY of a populated
# system), we took the claim rate of the ordinary claimable systems within
# 15 LY of it. Summed, that gives the claims to expect if the landmark made
# no difference. Systems with the catch-all "Unknown" landmark came out as
# expected (23 claimed, 26.3 expected); these did not:
#   Abandoned Base 0 claimed / 16.5 expected, Crashed Ship 0 / 6.4,
#   Wrecked Ship 0 / 16.5, Thargoid Structure 0 / 24.4, Thargoid Device
#   0 / 13.7, Thargoid Barnacle Barbs 0 / 79.9, Thargoid Caustic Generator
#   1 / 7.4, and the spire sites (Thargoid Spire, Barnacle Matrix, Coral Root
#   and Toughened Spear Roots, the same 45 systems) 0 / 32.6.
# Left out until checked in game: Guardian ruins and Thargoid Scout
# Shipwreck (too few claims nearby to tell; those eddb2 lists as crash sites
# are in the downloaded list), and landmark types the test had no data for. Guardian-allegiance systems are blocked by LOCKED_KINDS anyway.
_THARGOID = "a Thargoid site"
# Tourist Beacon: every one of the 108 systems Spansh has this landmark in
# is in beacons.py (2026-12-14); matched here for beacons added since.
SITE_LANDMARKS = {
    "Tourist Beacon": "a tourist beacon",
    "Abandoned Base": "an abandoned base",
    "Crashed Ship": "a crashed ship site",
    "Wrecked Ship": "a wrecked ship site",
    **dict.fromkeys(("Thargoid Structure", "Thargoid Device", "Thargoid Barnacle Barbs",
                     "Thargoid Barnacle Matrix", "Thargoid Spire", "Thargoid Caustic Generator",
                     "Coral Root", "Toughened Spear Roots"), _THARGOID),
}


def _site_landmark(record: dict) -> tuple[str, str] | None:
    """(what, body name) of the first site landmark in a record, or None."""
    for body in record.get("bodies") or []:
        for mark in body.get("landmarks") or []:
            what = SITE_LANDMARKS.get(mark.get("subtype"))
            if what:
                return what, body.get("name", "")
    return None


def locked_by_game(record: dict) -> str:
    """Why the game won't let anyone colonise this empty system, or ""."""
    if ((record.get("population") or 0) > 0 or record.get("controlling_minor_faction")
            or record.get("minor_faction_presences")):
        return ""
    allegiance = record.get("allegiance")
    if allegiance and allegiance != "None":
        kind = LOCKED_KINDS.get(allegiance, f"a special {allegiance} system with no faction")
        return f"it's {kind}, which the game doesn't allow colonising"
    name = record.get("name", "")
    if beacons.has_beacon(name):
        return "it has a tourist beacon, which the game doesn't allow colonising"
    site = _site_landmark(record)
    if site:
        what, body = site
        where = features.short_name(body, record.get("name", "")) if body else ""
        on = f" on {where}" if where else ""
        return f"it has {what}{on}, which the game doesn't allow colonising"
    held = blocklist.held_site(name)
    if held:
        return f"it has {held}, which the game doesn't allow colonising"
    if has_surface_site(record.get("name", "")):
        return ("it has a special surface site (such as a crash site), which the "
                "game doesn't allow colonising")
    return ""


def beacon_claim(record: dict) -> str:
    """The day a colonisation beacon was last seen in a system Spansh doesn't
    show as claimed (see claims.py), or ""."""
    if (record.get("is_colonised") or (record.get("population") or 0) > 0
            or record.get("controlling_minor_faction") or record.get("minor_faction_presences")):
        return ""
    return blocklist.claim_seen(record.get("id64"))


def is_truly_unclaimed(hit: dict) -> bool:
    """Population 0 alone misses systems that host megaships, installations
    or a controlling faction (e.g. 21 Eridani). Reject those, plus anything
    flagged colonised / being colonised. These checks must run client-side:
    Spansh's is_colonised filter only matches systems where the flag is
    explicitly recorded, silently dropping the (unknown) rest."""
    if hit.get("is_colonised") or hit.get("is_being_colonised"):
        return False
    if hit.get("controlling_minor_faction") or hit.get("minor_faction_presences"):
        return False
    if locked_by_game(hit) or beacon_claim(hit):
        return False
    return all(s.get("type") in FLEET_CARRIER_TYPES for s in hit.get("stations") or [])


# Body search: Spansh serves up to 500 bodies per page. A pick matching more
# bodies than BODY_SCAN_CAP within the radius is cut to the nearest ones.
BODY_PAGE = 500
BODY_SCAN_CAP = 5000
NAME_CHUNK = 200   # system names per filtered request


class PickResult:
    """Systems that have every must-have pick, from Spansh's body search."""

    def __init__(self) -> None:
        # system name -> body search (features.body_searches) -> body names
        self.systems: dict[str, dict[str, list[str]]] = {}
        self.capped: list[str] = []   # picks cut to the nearest BODY_SCAN_CAP bodies
        # system name -> how many likely matches its candidate bodies add up
        # to (features: "likely matches"), for picks a full record confirms
        self.evidence: dict[str, float] = {}

    def found(self, system: str, picks: list[str]) -> list[tuple[str, list[str]]]:
        got = self.systems.get(system) or {}
        return [(features.PICKS[k].label,
                 [features.short_name(b, system) for b in got.get(k, [])])
                for k in picks if k in features.PICKS]

    def found_by(self) -> dict[str, list[str]]:
        """System name -> the picks whose searches found it."""
        return {name: list(dict.fromkeys(u.split("#")[0] for u in units))
                for name, units in self.systems.items()}


def _body_page(filters: dict, reference: str, radius: float, page: int) -> dict:
    """One page of a Spansh body search, slimmed to what EDCS reads (the
    count, and per body _slim's fields). Served from the disk cache
    (dumpcache.get_search) for a day."""
    payload = {
        "filters": {**filters, "distance": {"min": "0", "max": str(radius)}},
        "sort": [{"distance": {"direction": "asc"}}],
        "size": BODY_PAGE,
        "page": page,
        "reference_system": reference,
    }
    key = {**payload, "slim": SLIM_VERSION}
    cached = dumpcache.get_search(key)
    if cached is not None:
        return cached
    _throttled_wait()
    resp = _session.post(f"{BASE_URL}/bodies/search", json=payload, timeout=60)
    if resp.status_code != 200:
        raise SpanshError(f"Spansh body search failed (HTTP {resp.status_code}): "
                          f"{resp.text[:200]}")
    data = resp.json()
    if "error" in data:
        raise SpanshError(f"Spansh body search error: {data['error']}")
    slim = {"count": data.get("count", 0), "results": [_slim(b) for b in data.get("results") or []]}
    dumpcache.put_search(key, slim)
    return slim


# What EDCS keeps of each body-search result: names, and what features'
# ``likely`` ratings read. Bump SLIM_VERSION when this changes, so pages
# cached in the old shape aren't used.
SLIM_VERSION = 3
_SLIM_FIELDS = ("semi_major_axis", "radius", "is_rotational_period_tidally_locked",
                "orbital_inclination")


def _slim(b: dict) -> dict:
    out = {"name": b.get("name", "?"), "system_name": b.get("system_name", "")}
    out.update({k: b[k] for k in _SLIM_FIELDS if b.get(k) is not None})
    parents = [{k: p[k] for k in ("type", "subtype") if k in p}
               for p in b.get("parents") or [] if isinstance(p, dict)]
    if parents:
        out["parents"] = parents
    if b.get("atmosphere_composition"):
        out["co2"] = features.co2_share(b)
    return out


# Special surface sites: crashed and wrecked ships, abandoned bases, Thargoid
# sites and the like show up as an "Other" surface signal on a body. Within
# 500 LY of Sol 203 systems have one, and none has ever been colonised, while
# 50-98% of the claimable systems around them have been (Spansh, 2026-12-09).
# Spansh's system records don't carry body signals, so each search looks up
# the bodies with one in its area first and remembers their systems.
SITE_FILTER = {"signals": [{"name": "Other", "comparison": "<=>", "value": [1, 1000]}]}
_surface_sites: set[str] = set()     # lower-case system names
_sites_lock = threading.Lock()


def load_surface_sites(reference: str, radius_ly: float) -> int:
    """Remember the systems within ``radius_ly`` of ``reference`` that have
    a special surface site. Returns how many were found."""
    found: set[str] = set()
    page = 0
    while True:
        data = _body_page(SITE_FILTER, reference, radius_ly, page)
        found.update(b["system_name"].lower() for b in data.get("results", []))
        page += 1
        if (not data.get("results") or page * BODY_PAGE >= data.get("count", 0)
                or page * BODY_PAGE >= BODY_SCAN_CAP):
            break
    with _sites_lock:
        _surface_sites.update(found)
    return len(found)


def has_surface_site(system_name: str) -> bool:
    return (system_name or "").lower() in _surface_sites


def _pages(count: int) -> int:
    return -(-min(count, BODY_SCAN_CAP) // BODY_PAGE)


def systems_with(picks: list[str], reference: str, radius: float,
                 cancel_event: threading.Event | None = None,
                 progress=None, match_any: bool = False,
                 _searches: list | None = None) -> PickResult:
    """Systems within ``radius`` of ``reference`` that have a body matching
    every body search of every pick (features.body_searches: most picks have
    one, some need two different bodies in the same system, and some need
    several matching bodies). The rarest search is paged through first; each
    other one is then searched only among the systems found so far (Spansh's
    body search takes a list of system names), unless paging through it
    whole is cheaper. ``progress(done, total)`` counts requests.

    With ``match_any`` a system needs only one pick: each pick is searched
    on its own (its systems-search filters as body searches too) and the
    systems found are pooled."""
    if match_any:
        return _systems_with_any(picks, reference, radius, cancel_event, progress)
    result = PickResult()
    searches = _searches if _searches is not None else features.body_searches(picks)
    units = {unit: (filters, need) for unit, _key, filters, need in searches}
    rate = {unit: features.PICKS[key].likely for unit, key, _f, _n in searches
            if features.PICKS[key].confirm and features.PICKS[key].likely}
    if not units:
        return result

    def cancelled() -> bool:
        return cancel_event is not None and cancel_event.is_set()

    done = 0
    expected = len(units)

    def tick() -> None:
        nonlocal done
        done += 1
        if progress:
            progress(done, max(expected, done))

    seen: set[tuple[str, str]] = set()

    def collect(data: dict, into: dict[str, list[str]], unit: str) -> None:
        likely = rate.get(unit)
        for body in data.get("results", []):
            system, name = body["system_name"], body.get("name", "?")
            into.setdefault(system, []).append(name)
            if likely and (unit, name) not in seen:
                seen.add((unit, name))
                result.evidence[system] = result.evidence.get(system, 0.0) + likely(body)

    def enough(found: dict[str, list[str]], unit: str) -> dict[str, list[str]]:
        need = units[unit][1]
        return {name: bodies for name, bodies in found.items() if len(bodies) >= need}

    # One page of each search: the counts tell which is rarest.
    first: dict[str, dict] = {}
    for unit, (filters, _need) in units.items():
        if cancelled():
            return result
        first[unit] = _body_page(filters, reference, radius, 0)
        tick()
    order = sorted(units, key=lambda u: first[u].get("count", 0))

    lead = order[0]
    count = first[lead].get("count", 0)
    expected += _pages(count) - 1
    found: dict[str, list[str]] = {}
    collect(first[lead], found, lead)
    for page in range(1, _pages(count)):
        if cancelled():
            return result
        data = _body_page(units[lead][0], reference, radius, page)
        collect(data, found, lead)
        tick()
        if not data.get("results"):
            break
    if count > BODY_SCAN_CAP:
        result.capped.append(lead.split("#")[0])
    systems = {name: {lead: bodies} for name, bodies in enough(found, lead).items()}

    for unit in order[1:]:
        if cancelled() or not systems:
            break
        filters = units[unit][0]
        count = first[unit].get("count", 0)
        chunks = -(-len(systems) // NAME_CHUNK)
        matched: dict[str, list[str]] = {}
        if count <= BODY_SCAN_CAP and _pages(count) - 1 <= chunks:
            expected += _pages(count) - 1
            collect(first[unit], matched, unit)
            for page in range(1, _pages(count)):
                if cancelled():
                    return result
                collect(_body_page(filters, reference, radius, page), matched, unit)
                tick()
        else:
            expected += chunks
            names = sorted(systems)
            for i in range(0, len(names), NAME_CHUNK):
                if cancelled():
                    return result
                chunk = {**filters, "system_name": {"value": names[i:i + NAME_CHUNK]}}
                page = 0
                while True:
                    data = _body_page(chunk, reference, radius, page)
                    collect(data, matched, unit)
                    tick()
                    if (page + 1) * BODY_PAGE >= data.get("count", 0) or not data.get("results"):
                        break
                    page += 1
                    expected += 1
        matched = enough(matched, unit)
        systems = {name: {**got, unit: matched[name]}
                   for name, got in systems.items() if name in matched}
    result.systems = systems
    return result


def _systems_with_any(picks: list[str], reference: str, radius: float,
                      cancel_event, progress) -> PickResult:
    result = PickResult()
    keys = list(dict.fromkeys(picks))
    total = len(features.body_searches(keys, match_any=True))
    offset = 0
    for key in keys:
        if cancel_event is not None and cancel_event.is_set():
            break
        searches = features.body_searches([key], match_any=True)
        if not searches:
            continue
        seen = {"done": 0, "total": len(searches)}

        def step(done: int, n: int, _seen=seen) -> None:
            _seen["done"], _seen["total"] = done, n
            if progress:
                progress(offset + done, max(total, offset + n))

        one = systems_with([key], reference, radius, cancel_event, step,
                           _searches=searches)
        offset += seen["done"]
        total += max(0, seen["total"] - len(searches))
        for name, units in one.systems.items():
            result.systems.setdefault(name, {}).update(units)
        for name, ev in one.evidence.items():
            result.evidence[name] = result.evidence.get(name, 0.0) + ev
        result.capped += one.capped
    return result


def search_candidates(
    reference_system: str,
    max_distance_ly: float,
    min_bodies: int,
    max_bodies: int,
    max_results: int,
    cancel_event: threading.Event | None = None,
    progress=None,
    populated_ly: tuple[float, float] = (0.0, CLAIM_RANGE_LY),
    names: list[str] | None = None,
    body_filters: list[dict] | None = None,
    anchor: dict | None = None,
) -> list[dict]:
    """Return raw search hits for claimable systems near ``reference_system``.

    ``populated_ly`` bounds the distance to the nearest inhabited system. The
    default finds directly claimable systems; bridge mode passes
    (CLAIM_RANGE_LY, CLAIM_RANGE_LY * (max_bridges + 1)) to find systems that
    are only reachable by bridging. The lower bound is exclusive when above
    zero, so a system exactly 15 LY out counts as directly claimable.

    A candidate is: population 0, not colonised, not being colonised, no
    permit required, within CLAIM_RANGE_LY of an inhabited system, and free
    of stations (fleet carriers excepted) and faction presence. With
    ``names`` (systems that have the must-have picks, see systems_with) only
    those systems are considered. Each of ``body_filters`` (see
    features.system_filters) must match a body of the system.
    Sorted by body count descending so the richest systems come first.

    With ``anchor`` (see colonised_anchor: the reference system, treated as
    colonised) each hit's nearest-populated distance is the nearer of the
    real one and the distance to the anchor (as_if_colonised), and
    ``populated_ly`` bounds that. The anchor itself is never a hit.
    """
    if anchor is not None:
        return _search_as_colonised(reference_system, max_distance_ly, min_bodies,
                                    max_bodies, max_results, cancel_event, progress,
                                    populated_ly, names, body_filters, anchor)
    keep = lambda h: _keep(h, populated_ly)  # noqa: E731
    if names is not None:
        return _search_named(reference_system, max_distance_ly, min_bodies, max_bodies,
                             max_results, cancel_event, progress, populated_ly, names,
                             body_filters)
    payload = _claimable_payload(reference_system, max_distance_ly, min_bodies,
                                 max_bodies, populated_ly, body_filters)
    return _search_paged(payload, max_results, cancel_event, progress, keep)


def _search_paged(payload: dict, max_results: int, cancel_event, progress, keep,
                  transform=lambda h: h) -> list[dict]:
    """Page through a systems search (sorted by body count on the server),
    keeping up to ``max_results`` hits that pass ``keep`` once transformed."""
    results: list[dict] = []
    scanned = 0
    max_scan = max(max_results * 20, 2000)  # pagination safety cap
    while len(results) < max_results and scanned < max_scan:
        if cancel_event is not None and cancel_event.is_set():
            break
        page_hits, count = _search_page(payload)
        scanned += len(page_hits)
        results += [h for h in map(transform, page_hits) if keep(h)]
        if progress:
            progress(min(len(results), max_results), min(count, max_results))
        if not page_hits or scanned >= count:
            break
        payload["page"] += 1

    return results[:max_results]


def count_one_bridge_further(reference_system: str, max_distance_ly: float,
                             min_bodies: int, max_bodies: int, max_bridges: int,
                             names: list[str] | None = None,
                             body_filters: list[dict] | None = None
                             ) -> tuple[int, bool] | None:
    """How many systems a bridge search left out only because they need one
    bridge more than ``max_bridges``: same area and filters, the next 15 LY
    band out from inhabited space. One request: when Spansh has more than a
    page of them the count is scaled from the page, and the bool says it's an
    estimate. None when it can't be counted in one request."""
    if names is not None and len(names) > NAME_CHUNK:
        return None
    lo = CLAIM_RANGE_LY * (max_bridges + 1)
    band = (lo, lo + CLAIM_RANGE_LY)
    payload = _claimable_payload(reference_system, max_distance_ly, min_bodies,
                                 max_bodies, band, body_filters)
    if names is not None:
        if not names:
            return 0, False
        payload["filters"]["name"] = {"value": sorted(set(names))}
    page_hits, count = _search_page(payload)
    kept = sum(1 for h in page_hits if _keep(h, band))
    if not page_hits or count <= len(page_hits):
        return kept, False
    return round(kept / len(page_hits) * count), True


def past_limit_text(found: tuple[int, bool] | None, max_bridges: int,
                    limit: int, more: bool = True) -> str:
    """The summary note for count_one_bridge_further, or "" for none."""
    if not found or not found[0]:
        return ""
    n, estimate = found
    about = "about " if estimate else ""
    need = max_bridges + 1
    what = "more" if more else ("system" if n == 1 and not estimate else "systems")
    verb = "needs" if n == 1 and not estimate else "need"
    text = f"{about}{n} {what} {verb} at least {need} bridges"
    if max_bridges < limit:
        text += f" (raise Max bridges to {need} to see them)"
    return text


def too_remote_text(reference: dict, radius: float, max_bridges: int = 0) -> str:
    """Why a search around ``reference`` (a find_system hit) can't match
    anything: every system within ``radius`` is further from inhabited space
    than a claim, or ``max_bridges`` bridges, can reach. "" when some might
    be in reach."""
    near = reference.get("nearest_populated_distance")
    if (reference.get("population") or 0) > 0 or near is None:
        return ""
    if near - radius <= CLAIM_RANGE_LY * (max_bridges + 1):
        return ""
    reach = (f"reached with {max_bridges} bridge{'s' if max_bridges != 1 else ''}"
             if max_bridges else "claimed yet")
    name = reference["name"]
    return (f"Nothing within {radius:g} LY of {name} can be {reach}: inhabited space is "
            f"{near:,.0f} LY away. Tick Treat as colonised to scout from there.")


def _keep(hit: dict, populated_ly: tuple[float, float]) -> bool:
    if not is_truly_unclaimed(hit):
        return False
    return not (populated_ly[0] > 0
                and (hit.get("nearest_populated_distance") or 0) <= populated_ly[0])


def _search_page(payload: dict) -> tuple[list[dict], int]:
    _throttled_wait()
    resp = _session.post(f"{BASE_URL}/systems/search", json=payload, timeout=30)
    if resp.status_code != 200:
        raise SpanshError(f"Spansh search failed (HTTP {resp.status_code}): {resp.text[:200]}")
    data = resp.json()
    if "error" in data:
        raise SpanshError(f"Spansh search error: {data['error']}")
    return data.get("results", []), data.get("count", 0)


def _search_named(reference_system, max_distance_ly, min_bodies, max_bodies,
                  max_results, cancel_event, progress, populated_ly,
                  names: list[str], body_filters: list[dict] | None = None,
                  payload: dict | None = None, keep=None,
                  transform=lambda h: h) -> list[dict]:
    """search_candidates restricted to ``names``, a chunk at a time.
    ``payload`` replaces the usual search (its name filter is set here)."""
    names = sorted(set(names))
    if keep is None:
        keep = lambda h: _keep(h, populated_ly)  # noqa: E731
    base = payload or _claimable_payload(reference_system, max_distance_ly, min_bodies,
                                         max_bodies, populated_ly, body_filters)
    results: list[dict] = []
    for i in range(0, len(names), NAME_CHUNK):
        if cancel_event is not None and cancel_event.is_set():
            break
        payload = {**base, "filters": dict(base["filters"]), "page": 0}
        payload["filters"]["name"] = {"value": names[i:i + NAME_CHUNK]}
        while True:
            page_hits, count = _search_page(payload)
            results += [h for h in map(transform, page_hits) if keep(h)]
            if not page_hits or (payload["page"] + 1) * payload["size"] >= count:
                break
            payload["page"] += 1
        if progress:
            progress(min(i + NAME_CHUNK, len(names)), len(names))
    results.sort(key=lambda h: -(h.get("body_count") or 0))
    return results[:max_results]


def _claimable_payload(reference_system: str, max_distance_ly: float, min_bodies: int,
                       max_bodies: int, populated_ly: tuple[float, float] | None,
                       body_filters: list[dict] | None = None,
                       min_distance_ly: float = 0.0) -> dict:
    """The claimable-systems search. ``populated_ly`` None leaves out the
    nearest-populated bound; ``min_distance_ly`` makes the area a shell."""
    payload = {
        "filters": {
            # NB: no is_colonised/is_being_colonised here — see
            # is_truly_unclaimed for why they must be checked client-side.
            "population": {"comparison": "<=>", "value": [0, 0]},
            "needs_permit": {"value": False},
            "nearest_populated_distance": {
                "comparison": "<=>",
                "value": list(populated_ly or (0, 0)),
            },
            # Spansh only honours the "<=>" (range) comparison here.
            "body_count": {"comparison": "<=>",
                           "value": [max(min_bodies, 1), max(max_bodies, min_bodies, 1)]},
            "distance": {"min": str(min_distance_ly), "max": str(max_distance_ly)},
        },
        "sort": [{"body_count": {"direction": "desc"}}],
        "size": 100,
        "page": 0,
        "reference_system": reference_system,
    }
    if populated_ly is None:
        del payload["filters"]["nearest_populated_distance"]
    if body_filters:
        # Each entry must match one body; Spansh ANDs the entries (checked
        # 2026-12-13: Earth-like 22 systems, water world 368, both 11).
        payload["filters"]["bodies"] = [dict(f) for f in body_filters]
    return payload



# ------------------------------------------------------- unreported systems --
# A system nobody running an EDDN tool (EDMC, EDDiscovery...) has arrived in
# is known to Spansh only from plotted routes: a name and a position, no
# bodies. Arriving scans the main star by itself, so any reported visit adds
# at least that one body. With no bodies its estimated mapping value is 0,
# which Spansh can filter on; a star-only system that was visited has the
# star's value (checked 2026-12-19). body_count can't be used: it is missing
# on these systems, not 0.
def unreported_payload(reference_system: str, max_distance_ly: float) -> dict:
    return {
        "filters": {
            "estimated_mapping_value": {"comparison": "<=>", "value": [0, 0]},
            "needs_permit": {"value": False},
            "distance": {"min": "0", "max": str(max_distance_ly)},
        },
        "sort": [{"distance": {"direction": "asc"}}],
        "size": 100,
        "page": 0,
        "reference_system": reference_system,
    }


def is_unreported(hit: dict) -> bool:
    return not hit.get("bodies") and not hit.get("body_count")


# A tool's test message left a system called "Test" in Spansh, 1 LY from Sol
# where no star is. It has no bodies, so it would show as unreported.
def is_test_entry(hit: dict) -> bool:
    return (hit.get("name") or "").strip().lower() == "test"


def search_unreported(reference_system: str, max_distance_ly: float, max_results: int,
                      cancel_event: threading.Event | None = None,
                      progress=None) -> list[dict]:
    """Systems with no reported bodies near ``reference_system``, nearest first."""
    return _search_paged(unreported_payload(reference_system, max_distance_ly),
                         max_results, cancel_event, progress,
                         lambda h: is_unreported(h) and not is_test_entry(h))


# ------------------------------------------------------ stratum tectonicas --
# When Odyssey came out, life was put on every world that suits it, also on
# worlds players had already reported. One nobody has reported again since
# then most likely still has its life, and no first footprint. The conditions
# are those of the Stratum sniping guide on wanderer-toolbox.com. Of worlds
# that fit them and were mapped since, 74 of 82 had Stratum (near Sol,
# Colonia and Sagittarius A*, checked 2027-01-01).
# No is_landable filter: no world with an atmosphere could be landed on
# before Odyssey, so these records all say it can't.
ODYSSEY_RELEASE = "2021-05-19T11:30:00.000Z"
STRATUM_FILTERS = {
    "subtype": {"value": ["High metal content world"]},
    "atmosphere": {"value": ["Thin Ammonia", "Thin Carbon dioxide", "Thin Sulphur dioxide"]},
    "gravity": {"comparison": "<=>", "value": [0, 0.27]},
    "surface_pressure": {"comparison": "<=>", "value": [0, 0.05]},
    "surface_temperature": {"comparison": "<=>", "value": [165, 1000000000]},
    "updated_at": {"comparison": "<=>", "value": ["2014-01-01T00:00", ODYSSEY_RELEASE]},
}


def _bodies_search(payload: dict) -> tuple[list[dict], int]:
    """One page of a body search, whole and never from the cache."""
    _throttled_wait()
    resp = _session.post(f"{BASE_URL}/bodies/search", json=payload, timeout=60)
    if resp.status_code != 200:
        raise SpanshError(f"Spansh body search failed (HTTP {resp.status_code}): "
                          f"{resp.text[:200]}")
    data = resp.json()
    if "error" in data:
        raise SpanshError(f"Spansh body search error: {data['error']}")
    return data.get("results") or [], data.get("count") or 0


def older_than_odyssey(body: dict) -> bool:
    """Whether nobody has reported the world since Odyssey came out."""
    return (not body.get("genuses") and not body.get("landmarks")
            and (body.get("updated_at") or "9")[:16] <= ODYSSEY_RELEASE[:16])


def stratum_hit(body: dict) -> dict:
    """What the Exobiology page keeps of a body: its system's name and place,
    and the world itself under its own id."""
    system = body.get("system_name") or ""
    name = body.get("name") or ""
    hit = {"id64": body["id64"], "name": system,
           "body": name[len(system):].strip() if system and name.startswith(system) else name,
           "distance": body.get("distance"), "arrival": body.get("distance_to_arrival"),
           "atmosphere": body.get("atmosphere") or "", "gravity": body.get("gravity"),
           "temperature": body.get("surface_temperature"), "updated_at": body.get("updated_at")}
    if all(body.get(f"system_{a}") is not None for a in "xyz"):
        hit.update({a: body[f"system_{a}"] for a in "xyz"})
    return hit


def search_stratum(reference_system: str, max_distance_ly: float, max_results: int,
                   max_arrival_ls: float, cancel_event: threading.Event | None = None,
                   progress=None) -> list[dict]:
    """Worlds likely to have unsampled Stratum Tectonicas, nearest first."""
    payload = {
        "filters": {**STRATUM_FILTERS,
                    "distance_to_arrival": {"comparison": "<=>", "value": [0, max_arrival_ls]},
                    "distance": {"min": "0", "max": str(max_distance_ly)}},
        "sort": [{"distance": {"direction": "asc"}}],
        "size": min(max_results, BODY_PAGE),
        "page": 0,
        "reference_system": reference_system,
    }
    found: list[dict] = []
    scanned = 0
    while len(found) < max_results and scanned < BODY_SCAN_CAP:
        if cancel_event is not None and cancel_event.is_set():
            break
        bodies, count = _bodies_search(payload)
        scanned += len(bodies)
        found += [stratum_hit(b) for b in bodies if b.get("id64") and older_than_odyssey(b)]
        if progress:
            progress(min(len(found), max_results), min(count, max_results))
        if not bodies or scanned >= count:
            break
        payload["page"] += 1
    return found[:max_results]


def lookup_bodies(id64s: list[int], cancel_event=None) -> dict[int, dict]:
    """Current records of bodies by id64, 100 to a request."""
    found: dict[int, dict] = {}
    unique = list(dict.fromkeys(id64s))
    for i in range(0, len(unique), 100):
        if cancel_event is not None and cancel_event.is_set():
            break
        chunk = [str(n) for n in unique[i:i + 100]]   # past what JSON numbers hold exactly
        bodies, _count = _bodies_search({"filters": {"id64": {"value": chunk}},
                                         "size": len(chunk), "page": 0})
        found.update({b["id64"]: b for b in bodies if b.get("id64")})
    return found


# ------------------------------------------------------ treat as colonised --
# A player can treat the reference system as if it were colonised, to see
# what a colony there would open up (say a system 30 bridges out). For that
# search the reference counts as an inhabited system: every system's
# nearest-populated distance becomes the nearer of the real one and the
# distance to the reference.

def colonised_anchor(hit: dict) -> dict:
    """What a search treating ``hit`` (a find_system result) as colonised
    keeps of it: enough to measure distances and to name it."""
    return {k: hit.get(k) for k in ("name", "id64", "x", "y", "z",
                                    "nearest_populated_distance")}


def _ly(a: dict, b: dict) -> float:
    return math.dist((a["x"], a["y"], a["z"]), (b["x"], b["y"], b["z"]))


def min_bridges(nearest_populated_ly: float) -> int:
    """Fewest bridges a system this far from populated space could need
    (straight-line bound; real stars rarely sit exactly on the line)."""
    return max(0, math.ceil(nearest_populated_ly / CLAIM_RANGE_LY - 1e-6) - 1)


def as_if_colonised(hit: dict, anchor: dict | None) -> dict:
    """``hit`` with the anchor counted as an inhabited system. When that
    takes fewer bridges to reach than real inhabited space does, the copy
    names the anchor as its nearest inhabited system and carries
    ``as_colonised``. Only then: a system real inhabited space reaches just
    as well stays claimable (or bridgeable) from there, today. Never
    changes ``hit``: neighbour searches are cached and shared."""
    if anchor is None or "x" not in hit:
        return hit
    to_anchor = _ly(hit, anchor)
    real = hit.get("nearest_populated_distance")
    if real is not None and min_bridges(real) <= min_bridges(to_anchor):
        return hit
    return {**hit, "nearest_populated_distance": to_anchor,
            "nearest_populated_id64": anchor["id64"], "as_colonised": True}


def _search_as_colonised(reference_system, max_distance_ly, min_bodies, max_bodies,
                         max_results, cancel_event, progress, populated_ly, names,
                         body_filters, anchor) -> list[dict]:
    """search_candidates around a reference treated as colonised. Up to two
    searches: the shell around the anchor that populated_ly allows, and,
    when real inhabited space is close enough to matter, the usual search.
    Each hit is judged on its nearest-populated distance with the anchor
    counted (as_if_colonised). The systems the anchor opens up come first,
    so near the bubble the ones claimable today don't crowd them out."""
    lo, hi = populated_ly

    def keep(h: dict) -> bool:
        if h["id64"] == anchor["id64"] or not is_truly_unclaimed(h):
            return False
        near = h.get("nearest_populated_distance") or 0.0
        return near <= hi + 1e-6 and (lo <= 0 or near > lo)

    def transform(h: dict) -> dict:
        return as_if_colonised(h, anchor)

    payloads = []
    reach = min(max_distance_ly, hi)
    if reach > lo:
        payloads.append(_claimable_payload(reference_system, reach, min_bodies, max_bodies,
                                           None, body_filters, min_distance_ly=lo))
    real = anchor.get("nearest_populated_distance")
    # Every system in the area is at least this far from real inhabited space.
    if real is None or real - max_distance_ly <= hi:
        payloads.append(_claimable_payload(reference_system, max_distance_ly, min_bodies,
                                           max_bodies, populated_ly, body_filters))
    found: dict[int, dict] = {}
    for payload in payloads:
        if cancel_event is not None and cancel_event.is_set():
            break
        if names is not None:
            hits = _search_named(reference_system, max_distance_ly, min_bodies, max_bodies,
                                 max_results, cancel_event, progress, populated_ly, names,
                                 body_filters, payload=payload, keep=keep,
                                 transform=transform)
        else:
            hits = _search_paged(payload, max_results, cancel_event, progress, keep,
                                 transform)
        for h in hits:
            found.setdefault(h["id64"], h)
    hits = sorted(found.values(), key=lambda h: (not h.get("as_colonised"),
                                                 -(h.get("body_count") or 0)))
    return hits[:max_results]


def neighbours_toward(node: dict, anchor: dict, radius_ly: float = CLAIM_RANGE_LY,
                      size: int = NEIGHBOUR_PAGE, pages: int = 3) -> list[dict]:
    """Systems within ``radius_ly`` of ``node`` (a hit with x/y/z), closest
    to ``anchor`` first, with ``distance`` measured from ``node`` as in
    neighbours. For a reference treated as colonised where the 15 LY sphere
    holds more than one neighbours page: that page is sorted toward real
    inhabited space, which says nothing about the way to the anchor.
    Searches around the anchor within a box around ``node``, then keeps the
    sphere; the box's corners may fill a page, hence up to ``pages``."""
    box = {axis: {"comparison": "<=>",
                  "value": [node[axis] - radius_ly, node[axis] + radius_ly]}
           for axis in ("x", "y", "z")}
    reach = _ly(node, anchor)   # a bridge further from the anchor than this is no help
    payload = {
        "filters": {"distance": {"min": "0", "max": str(reach)}, **box},
        "sort": [{"distance": {"direction": "asc"}}],
        "size": size,
        "page": 0,
        "reference_system": anchor["name"],
    }
    out: list[dict] = []
    for page in range(pages):
        payload["page"] = page
        hits, count = _search_page(payload)
        for h in hits:
            d = _ly(node, h)
            if d <= radius_ly + 1e-6:
                out.append({**h, "distance": d})
        if len(out) >= size or not hits or (page + 1) * size >= count:
            break
    return out


def neighbours(system: str, radius_ly: float = CLAIM_RANGE_LY,
               size: int = NEIGHBOUR_PAGE) -> list[dict]:
    """Systems within ``radius_ly`` of ``system`` (the system itself
    included), closest-to-populated-space first. No population filter, so
    the caller also sees colonies and claims in progress nearby. Sorting by
    nearest_populated_distance means a capped page keeps the systems most
    useful as bridges."""
    _throttled_wait()
    resp = _session.post(
        f"{BASE_URL}/systems/search",
        json={
            "filters": {"distance": {"min": "0", "max": str(radius_ly)}},
            "sort": [{"nearest_populated_distance": {"direction": "asc"}}],
            "size": size,
            "page": 0,
            "reference_system": system,
        },
        timeout=30,
    )
    if resp.status_code != 200:
        raise SpanshError(f"Spansh neighbour search failed for {system} "
                          f"(HTTP {resp.status_code}): {resp.text[:200]}")
    data = resp.json()
    if "error" in data:
        raise SpanshError(f"Spansh neighbour search error for {system}: {data['error']}")
    return data.get("results", [])


def bridge_plotter_url(source: str, destination: str) -> str:
    """Spansh's own colonisation bridge plotter, pre-filled. Its routes are
    queued server-side and can take minutes, so the app only links to it."""
    from urllib.parse import urlencode
    return ("https://spansh.co.uk/colonisation/load?"
            + urlencode({"source": source, "destination": destination}))


_coords: dict[int, list[float]] = {}   # positions seen by resolve_system_names


def known_coords(id64: int | None) -> list[float] | None:
    """Position of a system resolve_system_names has looked up, if any."""
    return _coords.get(id64) if id64 is not None else None


def resolve_system_names(id64s: list[int]) -> dict[int, str]:
    """Resolve system id64s (e.g. nearest_populated_id64) to names in batches.
    Their positions are kept for known_coords (the map draws them)."""
    names: dict[int, str] = {}
    unique = list(dict.fromkeys(id64s))
    for i in range(0, len(unique), 100):
        chunk = unique[i:i + 100]
        _throttled_wait()
        resp = _session.post(
            f"{BASE_URL}/systems/search",
            json={"filters": {"id64": {"value": chunk}}, "size": len(chunk)},
            timeout=30,
        )
        if resp.status_code != 200:
            continue  # names are cosmetic; don't fail the whole search
        for r in resp.json().get("results", []):
            names[r["id64"]] = r["name"]
            try:
                _coords[r["id64"]] = [float(r["x"]), float(r["y"]), float(r["z"])]
            except (KeyError, TypeError, ValueError):
                pass
    return names


def lookup_systems(id64s: list[int], cancel_event=None) -> dict[int, dict]:
    """Current search hits (bodies included) for systems by id64, 100 to a
    request. The Exploration page uses it to see whether an unreported system
    has been reported since the search."""
    found: dict[int, dict] = {}
    unique = list(dict.fromkeys(id64s))
    for i in range(0, len(unique), 100):
        if cancel_event is not None and cancel_event.is_set():
            break
        chunk = unique[i:i + 100]
        _throttled_wait()
        resp = _session.post(
            f"{BASE_URL}/systems/search",
            json={"filters": {"id64": {"value": chunk}}, "size": len(chunk)},
            timeout=30,
        )
        if resp.status_code != 200:
            raise SpanshError(f"Spansh lookup failed (HTTP {resp.status_code}): "
                              f"{resp.text[:200]}")
        for r in resp.json().get("results", []):
            found[r["id64"]] = r
    return found


def fetch_system_dump(id64: int, fresh: bool = False,
                      max_age: float | None = None) -> dict:
    """Full system record with per-body rings, signals, landability, etc.
    Served from the disk cache (dumpcache.py) when it holds a copy younger
    than ``max_age`` seconds (default: the cache's 14 days), unless
    ``fresh``. Scoring only reads the bodies from it, so a cached copy never
    hides a claim: claim status comes from the live checks below."""
    if not fresh:
        cached = dumpcache.get(id64, max_age=max_age)
        if cached is not None:
            return cached
    _throttled_wait(0.15)
    resp = _session.get(f"{BASE_URL}/dump/{id64}", timeout=30)
    if resp.status_code != 200:
        raise SpanshError(f"Spansh dump failed for {id64} (HTTP {resp.status_code})")
    record = resp.json()["system"]
    dumpcache.put(id64, record)
    return record


def fetch_dumps_parallel(
    id64s: list[int],
    cancel_event: threading.Event | None = None,
    progress=None,
    workers: int = 4,
    fresh: bool = False,
    max_age: float | None = None,
) -> dict[int, dict]:
    """Fetch several system dumps concurrently, cached ones (younger than
    ``max_age``) first, unless ``fresh``. Failures are skipped."""
    dumps: dict[int, dict] = {}
    if not fresh:
        for id64 in dict.fromkeys(id64s):
            cached = dumpcache.get(id64, max_age=max_age)
            if cached is not None:
                dumps[id64] = cached
    missing = [i for i in dict.fromkeys(id64s) if i not in dumps]
    total = len(dumps) + len(missing)
    done = len(dumps)
    if progress and done:
        progress(done, total)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fetch_system_dump, i, True): i for i in missing}
        for fut in concurrent.futures.as_completed(futures):
            done += 1
            if cancel_event is not None and cancel_event.is_set():
                for f in futures:
                    f.cancel()
                break
            id64 = futures[fut]
            try:
                dumps[id64] = fut.result()
            except Exception:
                pass  # skip systems Spansh can't serve; scoring handles absence
            if progress:
                progress(done, total)
    return dumps


# --------------------------------------------------------------- live check --
# /systems/search answers from an index that can trail the live record by
# about an hour (measured 2026-12-06), so the final candidates are re-checked
# against /dump/<id64>, which is live. Spansh builds its /system/<id64> record
# from the same dump and calculates the extra fields, so /system costs Spansh
# more and tells us nothing more (confirmed by Spansh's maintainer,
# 2026-12-13). In a dump, stations on a known body sit under that body's
# "stations"; only the others are in the top-level list.
#
# Spansh sets is_colonised / is_being_colonised station by station from the
# market ID (rule from Spansh's maintainer, 2026-12-13): original game
# stations and megaships clear both; once a system is colonised later
# stations are skipped; 4.2e9 and up marks it colonised; 3.95e9-4.0e9 (the
# colonisation ship and construction sites) marks it being colonised. Order
# matters, and Spansh's order isn't published: stations on bodies first, then
# the top-level list, matched /system on 36 of 36 systems (2026-12-13; the
# other order matched 32). Stations, population, factions, allegiance and
# date matched on all 36.

LIVE_REUSE_S = 120.0   # a dump fetched this recently counts as live

# Fields a live record replaces on a search hit. needs_permit isn't in the
# dump, so the hit's value stands.
LIVE_CLAIM_FIELDS = ("is_colonised", "is_being_colonised", "population",
                     "controlling_minor_faction", "minor_faction_presences",
                     "stations", "allegiance", "updated_at")


def dump_stations(dump: dict) -> list[dict]:
    """Every station in a dump: those on bodies, then the top-level list."""
    found = []
    for body in dump.get("bodies") or []:
        found += body.get("stations") or []
    return found + list(dump.get("stations") or [])


def colonisation_flags(market_ids: list[int | None]) -> tuple[bool, bool]:
    """(is_colonised, is_being_colonised) from station market IDs, in order,
    as Spansh works them out."""
    colonised = being = False
    for m in market_ids:
        if m is None:
            continue
        if 128_000_000 <= m < 3_600_000_000 or 3_780_000_000 <= m < 3_930_000_000:
            colonised = being = False
        elif not colonised:
            if m >= 4_200_000_000:
                colonised = True
            elif 3_950_000_000 <= m < 4_000_000_000:
                being = True
    return colonised, being


def claim_record(dump: dict) -> dict:
    """The claim fields of a dump, named as in Spansh's search results.
    Flags are only present when set, as in Spansh's own records."""
    stations = [{"name": s.get("name"), "type": s.get("type"), "market_id": s.get("id")}
                for s in dump_stations(dump)]
    record = {
        "id64": dump.get("id64"),
        "name": dump.get("name", ""),
        "population": dump.get("population") or 0,
        "allegiance": dump.get("allegiance"),
        "stations": stations,
        "updated_at": dump.get("date", ""),
    }
    faction = (dump.get("controllingFaction") or {}).get("name")
    if faction:
        record["controlling_minor_faction"] = faction
    if dump.get("factions"):
        record["minor_faction_presences"] = dump["factions"]
    colonised, being = colonisation_flags([s["market_id"] for s in stations])
    if colonised:
        record["is_colonised"] = True
    if being:
        record["is_being_colonised"] = True
    return record


def fetch_live_record(id64: int, max_age: float = LIVE_REUSE_S) -> dict:
    """Live claim fields for one system, from a dump no older than
    ``max_age`` seconds (fetched fresh otherwise)."""
    return claim_record(fetch_system_dump(id64, max_age=max_age))


def fetch_live_records(
    id64s: list[int],
    cancel_event: threading.Event | None = None,
    progress=None,
    workers: int = 4,
    max_age: float = LIVE_REUSE_S,
) -> dict[int, dict]:
    """Live claim fields for several systems. Dumps fetched in the last
    ``max_age`` seconds (say, for scoring just now) are reused. Failures are
    skipped: unchecked is not the same as claimed."""
    dumps = fetch_dumps_parallel(id64s, cancel_event, progress, workers, max_age=max_age)
    return {i: claim_record(d) for i, d in dumps.items()}


def claim_problem(record: dict) -> str:
    """Why a live record is no longer claimable, or "" if it still is."""
    if record.get("is_being_colonised"):
        return "someone has claimed it (colonisation in progress)"
    if record.get("is_colonised"):
        return "it has been colonised"
    if (record.get("population") or 0) > 0:
        return "it is populated"
    if record.get("controlling_minor_faction") or record.get("minor_faction_presences"):
        return "a faction is present"
    locked = locked_by_game(record)
    if locked:
        return locked
    beacon = beacon_claim(record)
    if beacon:
        return f"someone has claimed it (colonisation beacon seen {beacon})"
    if any(s.get("type") not in FLEET_CARRIER_TYPES for s in record.get("stations") or []):
        return "it has a station"
    if record.get("needs_permit"):
        return "it needs a permit"
    return ""


def overlay_live(hit: dict, record: dict | None) -> dict:
    """A search hit with its claim fields replaced by the live record's.
    Fields the live record doesn't carry (permit, landmarks) keep the hit's
    values."""
    if not record:
        return hit
    merged = dict(hit)
    for key in LIVE_CLAIM_FIELDS:
        if key in record:
            merged[key] = record[key]
        else:
            merged.pop(key, None)  # flags are only present when set
    return merged


# --------------------------------------------------------------- targeted --
def find_system(name: str) -> dict:
    """Search hit (with bodies, x/y/z, nearest-populated distance) for one
    system by name. The exact-name filter is case-sensitive, so fall back to
    Spansh's fuzzy name search and accept a match that differs only in case.
    Raises SpanshError naming close matches when nothing fits."""
    def search(value) -> list[dict]:
        _throttled_wait()
        resp = _session.post(f"{BASE_URL}/systems/search", timeout=30, json={
            "filters": {"name": {"value": value}}, "size": 10})
        if resp.status_code != 200:
            raise SpanshError(f"Spansh lookup failed (HTTP {resp.status_code}): "
                              f"{resp.text[:200]}")
        return resp.json().get("results", [])

    hits = search([name])
    if hits:
        return hits[0]
    close = search(name)
    for hit in close:
        if hit["name"].lower() == name.lower():
            return hit
    if close:
        names = ", ".join(h["name"] for h in close[:5])
        raise SpanshError(f"No system called “{name}” on Spansh. Did you mean: {names}?")
    raise SpanshError(f"No system called “{name}” on Spansh.")
