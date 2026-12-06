"""Thin client for the Spansh API (https://spansh.co.uk).

Two endpoints are used:
  * POST /api/systems/search  -- coarse search for claimable candidate systems
  * GET  /api/dump/<id64>     -- full system record (rings, signals, landable, ...)
"""

from __future__ import annotations

import concurrent.futures
import threading
import time

import requests

import version

BASE_URL = "https://spansh.co.uk/api"
USER_AGENT = f"{version.APP_NAME}/{version.VERSION} (+https://github.com/{version.RELEASES_REPO})"

# Frontier's claim requirement: an unpopulated system within this many LY of
# an inhabited system can be claimed at a System Colonisation Contact.
CLAIM_RANGE_LY = 15.0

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

# Star subtypes that count as "anomalous" for the interesting-systems toggle.
ANOMALOUS_STAR_MARKERS = ("Neutron", "Black Hole", "White Dwarf", "Wolf-Rayet")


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
    return all(s.get("type") in FLEET_CARRIER_TYPES for s in hit.get("stations") or [])


def has_elw(hit: dict) -> bool:
    """True if the search hit's body list contains an Earth-like world."""
    return any(
        (b.get("subtype") or "") == "Earth-like world"
        for b in hit.get("bodies") or []
    )


def anomalous_stars(hit: dict) -> list[str]:
    """Subtypes of any neutron star / black hole / white dwarf / Wolf-Rayet
    stars in a search hit (its bodies list carries subtypes)."""
    return [
        b.get("subtype") or ""
        for b in hit.get("bodies") or []
        if b.get("type") == "Star"
        and any(m in (b.get("subtype") or "") for m in ANOMALOUS_STAR_MARKERS)
    ]


def search_candidates(
    reference_system: str,
    max_distance_ly: float,
    min_bodies: int,
    max_bodies: int,
    max_results: int,
    require_anomalous: bool = False,
    require_elw: bool = False,
    cancel_event: threading.Event | None = None,
    progress=None,
    populated_ly: tuple[float, float] = (0.0, CLAIM_RANGE_LY),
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
    ``require_anomalous`` only systems containing a neutron star, black hole,
    white dwarf or Wolf-Rayet star are kept.
    Sorted by body count descending so the richest systems come first.
    """
    payload = {
        "filters": {
            # NB: no is_colonised/is_being_colonised here — see
            # is_truly_unclaimed for why they must be checked client-side.
            "population": {"comparison": "<=>", "value": [0, 0]},
            "needs_permit": {"value": False},
            "nearest_populated_distance": {
                "comparison": "<=>",
                "value": [populated_ly[0], populated_ly[1]],
            },
            # Spansh only honours the "<=>" (range) comparison here.
            "body_count": {"comparison": "<=>",
                           "value": [max(min_bodies, 1), max(max_bodies, min_bodies, 1)]},
            "distance": {"min": "0", "max": str(max_distance_ly)},
        },
        "sort": [{"body_count": {"direction": "desc"}}],
        "size": 100,
        "page": 0,
        "reference_system": reference_system,
    }

    results: list[dict] = []
    scanned = 0
    max_scan = max(max_results * 20, 2000)  # pagination safety cap
    while len(results) < max_results and scanned < max_scan:
        if cancel_event is not None and cancel_event.is_set():
            break
        _throttled_wait()
        resp = _session.post(f"{BASE_URL}/systems/search", json=payload, timeout=30)
        if resp.status_code != 200:
            raise SpanshError(f"Spansh search failed (HTTP {resp.status_code}): {resp.text[:200]}")
        data = resp.json()
        if "error" in data:
            raise SpanshError(f"Spansh search error: {data['error']}")
        page_hits = data.get("results", [])
        scanned += len(page_hits)
        for hit in page_hits:
            if not is_truly_unclaimed(hit):
                continue
            if populated_ly[0] > 0 and (hit.get("nearest_populated_distance") or 0) <= populated_ly[0]:
                continue
            if require_anomalous and not anomalous_stars(hit):
                continue
            if require_elw and not has_elw(hit):
                continue
            results.append(hit)
        if progress:
            progress(min(len(results), max_results),
                     min(data.get("count", 0), max_results))
        if not page_hits or scanned >= data.get("count", 0):
            break
        payload["page"] += 1

    return results[:max_results]


def neighbours(system: str, radius_ly: float = CLAIM_RANGE_LY, size: int = 100) -> list[dict]:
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


def resolve_system_names(id64s: list[int]) -> dict[int, str]:
    """Resolve system id64s (e.g. nearest_populated_id64) to names in batches."""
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
    return names


def fetch_system_dump(id64: int) -> dict:
    """Full system record with per-body rings, signals, landability, etc."""
    _throttled_wait(0.15)
    resp = _session.get(f"{BASE_URL}/dump/{id64}", timeout=30)
    if resp.status_code != 200:
        raise SpanshError(f"Spansh dump failed for {id64} (HTTP {resp.status_code})")
    return resp.json()["system"]


def fetch_dumps_parallel(
    id64s: list[int],
    cancel_event: threading.Event | None = None,
    progress=None,
    workers: int = 4,
) -> dict[int, dict]:
    """Fetch several system dumps concurrently. Failures are skipped."""
    dumps: dict[int, dict] = {}
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fetch_system_dump, i): i for i in id64s}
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
                progress(done, len(id64s))
    return dumps


# --------------------------------------------------------------- live check --
# /systems/search answers from an index that can trail the live record by
# about an hour (measured 2026-12-06: same systems, updated_at ~1 h older in
# search than in /system/<id64>). /system/<id64> is near-live and carries the
# claim flags, so the final candidates are re-checked against it. /dump/<id64>
# is live too but has no is_being_colonised flag and can miss the
# colonisation ship, so it can't stand in for this.

def fetch_live_record(id64: int) -> dict:
    _throttled_wait(0.15)
    resp = _session.get(f"{BASE_URL}/system/{id64}", timeout=30)
    if resp.status_code != 200:
        raise SpanshError(f"Spansh system lookup failed for {id64} "
                          f"(HTTP {resp.status_code})")
    return resp.json()["record"]


def fetch_live_records(
    id64s: list[int],
    cancel_event: threading.Event | None = None,
    progress=None,
    workers: int = 4,
) -> dict[int, dict]:
    """Live records for several systems. Failures are skipped."""
    records: dict[int, dict] = {}
    unique = list(dict.fromkeys(id64s))
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fetch_live_record, i): i for i in unique}
        for fut in concurrent.futures.as_completed(futures):
            done += 1
            if cancel_event is not None and cancel_event.is_set():
                for f in futures:
                    f.cancel()
                break
            try:
                records[futures[fut]] = fut.result()
            except Exception:
                pass  # unchecked is not the same as claimed
            if progress:
                progress(done, len(unique))
    return records


LIVE_CLAIM_FIELDS = ("is_colonised", "is_being_colonised", "population",
                     "controlling_minor_faction", "minor_faction_presences",
                     "stations", "needs_permit", "updated_at")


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
    if any(s.get("type") not in FLEET_CARRIER_TYPES for s in record.get("stations") or []):
        return "it has a station"
    if record.get("needs_permit"):
        return "it needs a permit"
    return ""


def overlay_live(hit: dict, record: dict | None) -> dict:
    """A search hit with its claim fields replaced by the live record's."""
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
