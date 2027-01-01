# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Build blocked_systems.json: systems the game keeps out of colonisation
because of what is in them. The daily job (.github/workflows/blocklist.yml)
runs this and publishes the file; the app downloads it (blocklist.py).

Two sources, each for what the other can't see:

* EDDN, the feed every tool's data comes from, for things that only show as
  FSS signals: generation ships ("Generation Ship Achlys", type Megaship),
  listening posts ("$ListeningPost", type Generic; not around Colonia, where
  they don't block), Guardian beacons
  ("Guardian Beacon", type Generic) and plain beacons ("Beacon", type Generic,
  in the scanning player's language). Nobody can dock at them, so Spansh and
  EDSM don't list them. Read from the daily FSSSignalDiscovered archives at
  edgalaxydata.space. They don't move, so this part carries forward from the
  previous file and each run only reads the days since.
* eddb2 (https://eddb2.io), for crashed ship sites and abandoned settlements:
  surface sites with no signal of their own, so raw EDDN can't name them.
  Its lists are curated, much of them from the old eddb.io. Fetched whole
  each run; needs a free API key (EDDB2_API_KEY, or ~/.config/eddb2/api-key).

Why these block (Frontier hasn't published it; Spansh, eddb2 and EDDN,
2026-12-25). For every empty system in claim range we took the claim rate
of the ordinary systems within 15 LY of it; summed, that is the claims to
expect if the site made no difference:
  crashed ship 0 claimed / 47.4 expected (58 systems), abandoned settlement
  0 / 21.0 (35), listening post 12 / 42.2 (93 systems, full year; the
  claimed ones no longer show the post), generation ship 0 of 10, Guardian
  beacon 1 claimed / 15 open, plain beacon 0 claimed / 8 open. Checked in
  game and blocked: HIP 114458 and HIP 21654 (generation ships), HIP 73773,
  LP 855-10, LHS 1596, LHS 1047, Col 285 Sector FG-X d1-49,
  Puppis Sector FB-X b1-4, HIP 97380, HIP 21595, Col 285 Sector IZ-R b20-2,
  Col 285 Sector EC-J c10-4, Col 359 Sector TV-J b11-4, HIP 95534,
  Col 359 Sector NH-J b10-1, Col 359 Sector RN-S c4-14 and California
  Sector IH-V c2-1 (listening posts, 16 to 978 LY from Sol, including ones
  seen only once, months ago),
  Synuefe RA-E b45-5 (Guardian beacon), HIP 44101, Synuefe JJ-O d7-55,
  Synuefe MQ-H c12-4 and Col 285 Sector NV-N b7-4 (plain beacons). Tourist
  beacons: see beacons.py's history (1.6).
  Didn't block (full year of EDDN, 2026-12-26): cargo and other megaships
  (they move; 1,004 systems they were seen in were claimed), life clouds and
  rings, Pilots' Memorials (90 claimed), numbers stations (40), and the
  TouristBeacon signal type as a whole: the Pilots' Federation lore beacons
  (58 claimed) and "Nearby Neutron" beacons (18) don't block, and the claimed
  systems with news, history and lore beacons checked in game all have player
  architects. So tourist beacons come from beacons.py and eddb2's curated
  list instead (1 of 526 claimed).
  Thargoid surface signals beyond spansh.SITE_LANDMARKS don't block either.
  Listening posts around Colonia didn't block: every Eol Prou one checked
  was claimable, though the signal is the same (2026-12-26).
  Experimental Habitats: the three checked and blocked also have a tourist
  beacon on eddb2's list; Eol Prou IW-W e1-1110, without one, is claimable.
  So the habitat itself isn't used.

The file also lists claims in progress that Spansh may not show (claims.py).

    python tools/make_blocklist.py OUT.json [--previous PREV.json] [--days 365]
                             [--cache DIR] [--cached-only]

Without --previous it reads --days days of archives (about 20 MB each).
"""

from __future__ import annotations

import argparse
import bz2
import datetime
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import claims  # noqa: E402
import features  # noqa: E402
import version  # noqa: E402

FORMAT = 1
API = "https://eddb2.io/api/v1/"
KEY_FILE = os.path.expanduser("~/.config/eddb2/api-key")
PAGE = 500
ARCHIVE = "https://edgalaxydata.space/EDDN/{month}/Journal.FSSSignalDiscovered-{day}.jsonl.bz2"
CACHE = os.path.expanduser("~/.cache/edcs-build/eddn")
CATCH_UP_DAYS = 30          # most days one run will read after a gap
GIVE_UP_AFTER_DAYS = 4      # an archive still missing this late never comes
UA = {"User-Agent": f"{version.APP_NAME}/{version.VERSION}"}


# ------------------------------------------------------------------ EDDN --
def _download(day: str, path: str) -> str:
    """"ok", "missing" (no archive for the day) or "failed"."""
    url = ARCHIVE.format(month=day[:7], day=day)
    for attempt in range(3):
        time.sleep(2 + attempt * 30)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA),
                                        timeout=300) as resp, open(path + ".part", "wb") as out:
                while chunk := resp.read(1 << 20):
                    out.write(chunk)
            os.replace(path + ".part", path)
            return "ok"
        except urllib.error.HTTPError as err:
            if err.code == 404:
                return "missing"
            print("retrying", day, err, flush=True)
        except (OSError, urllib.error.URLError) as err:   # timeouts, dropped connections
            print("retrying", day, err, flush=True)
    return "failed"


def read_days(days: list[str], cache: str, cached_only: bool) -> tuple[list[str], str]:
    """(archive paths to read, last day the list is complete through).
    ``days`` is oldest first; a gap stops "complete through" unless the day
    is old enough that its archive will never appear."""
    os.makedirs(cache, exist_ok=True)
    today = datetime.date.today()
    paths, through, gap = [], "", False
    for day in days:
        path = os.path.join(cache, f"FSSSignalDiscovered-{day}.jsonl.bz2")
        got = "ok" if os.path.exists(path) else ("failed" if cached_only else _download(day, path))
        print(got, day, flush=True)
        if got == "ok":
            paths.append(path)
        old = (today - datetime.date.fromisoformat(day)).days > GIVE_UP_AFTER_DAYS
        if got == "ok" or (got == "missing" and old):
            if not gap:
                through = day
        else:
            gap = True
    return paths, through


# Listening posts around Colonia don't block (every one checked in game was
# claimable); everywhere else they do.
COLONIA = (-9530.5, -910.28125, 19808.125)
COLONIA_RADIUS_LY = 1000.0


def _near_colonia(pos) -> bool:
    return _distance(pos, COLONIA) < COLONIA_RADIUS_LY


# A plain "Beacon" signal arrives in the scanning player's language.
_BEACON_NAMES = {"Beacon", "Baliza", "Balise", "Маяк"}
_MARKS = ("Generation Ship", "$ListeningPost", "Guardian Beacon", '"Beacon"', '"Baliza"',
          '"Balise"', '"Маяк"', '"\\u041c\\u0430\\u044f\\u043a"')


def fixed_signals(paths: list[str], seen_at: dict | None = None) -> dict[str, str]:
    """System (as the game spells it) -> generation ship, listening post,
    Guardian beacon or plain beacon seen there in these archives. If seen_at
    is given, it collects the positions each system's sightings came from."""
    found: dict[str, str] = {}
    for path in paths:
        with bz2.open(path, "rt", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not any(mark in line for mark in _MARKS):
                    continue
                try:
                    msg = json.loads(line)["message"]
                except (ValueError, KeyError, TypeError):
                    continue
                system = msg.get("StarSystem") or ""
                if not system:
                    continue
                for sig in msg.get("signals") or []:
                    kind = sig.get("SignalType")
                    name = re.sub(r"\s+", " ", sig.get("SignalName_Localised") or sig.get("SignalName") or "")
                    if kind == "Megaship" and name.startswith("Generation Ship "):
                        found[system] = "the generation ship " + name[len("Generation Ship "):]
                    elif (sig.get("SignalName") or "").startswith("$ListeningPost"):
                        if not _near_colonia(msg.get("StarPos")):
                            found.setdefault(system, "a listening post")
                    elif name == "Guardian Beacon":
                        found.setdefault(system, "a Guardian beacon")
                    elif kind == "Generic" and name in _BEACON_NAMES:
                        found.setdefault(system, "a beacon")
                    else:
                        continue
                    if seen_at is not None and msg.get("StarPos"):
                        seen_at.setdefault(system, []).append(msg["StarPos"])
    return found


# ---------------------------------------------------------------- Spansh --
# Now and then a game client sends the name of the system it just left with
# the signals of the one it is in (four listening posts in 2026 were put in
# bubble systems with Colonia's position). A sighting only counts if it was
# reported from where Spansh has that system.
SPANSH = "https://spansh.co.uk/api/systems/search"
SPANSH_GAP_S = 1.5
SAME_PLACE_LY = 1.0


def spansh_positions(names: list[str]) -> dict[str, tuple[float, float, float]]:
    """Spansh's position for each name it knows, 200 names to a request."""
    out: dict[str, tuple[float, float, float]] = {}
    for i in range(0, len(names), 200):
        chunk = names[i:i + 200]
        body = json.dumps({"filters": {"name": {"value": chunk}}, "size": len(chunk)}).encode()
        for attempt in range(3):
            time.sleep(SPANSH_GAP_S)
            try:
                req = urllib.request.Request(SPANSH, data=body, headers={**UA, "Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=60) as resp:
                    results = json.load(resp).get("results") or []
                break
            except (urllib.error.URLError, OSError, ValueError):
                if attempt == 2:
                    raise
                time.sleep(10 * (attempt + 1))
        wanted = set(chunk)
        for r in results:
            if r.get("name") in wanted:
                try:
                    out[r["name"]] = (float(r["x"]), float(r["y"]), float(r["z"]))
                except (KeyError, TypeError, ValueError):
                    pass
    return out


def misplaced(seen_at: dict, positions: dict) -> set[str]:
    """Systems none of whose sightings came from where the system is.
    Systems Spansh doesn't know are kept."""
    bad = set()
    for name, where in seen_at.items():
        real = positions.get(name)
        if real is None:
            continue
        if not any(_distance(p, real) < SAME_PLACE_LY for p in where):
            bad.add(name)
    return bad


def _distance(a, b) -> float:
    try:
        return sum((float(x) - y) ** 2 for x, y in zip(a, b)) ** 0.5
    except (TypeError, ValueError):
        return float("inf")


# ----------------------------------------------------------------- eddb2 --
def _key() -> str:
    key = os.environ.get("EDDB2_API_KEY", "").strip()
    if not key:
        with open(KEY_FILE, encoding="utf-8") as fh:
            key = fh.read().strip()
    return key


def _get(path: str, key: str, **query) -> dict:
    url = API + path + "?" + urllib.parse.urlencode(query)
    req = urllib.request.Request(url, headers={**UA, "Authorization": "Bearer " + key})
    for _ in range(8):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as err:
            if err.code not in (429, 502, 503, 504):
                raise
            time.sleep(int(err.headers.get("Retry-After") or 10))
        except (OSError, urllib.error.URLError):
            time.sleep(10)
    raise RuntimeError(f"eddb2 kept refusing {path}")


def places(kind: str, key: str) -> list[dict]:
    rows: list[dict] = []
    while True:
        time.sleep(1)   # well under eddb2's 2 requests a second
        got = _get("places", key, kind=kind, limit=PAGE, offset=len(rows))["places"]
        rows += got
        if len(got) < PAGE:
            return rows


def _describe(place: dict) -> str:
    system, body = place.get("system") or "", place.get("body") or ""
    on = f" on {features.short_name(body, system)}" if body else ""
    if place["kind"] == "crashed_ship":
        ship = place.get("name") or ""
        if "wreck" in ship.lower():   # "Wreck field", "Unidentified wreck"...
            what = ("an " if ship[0].lower() in "aeiou" else "a ") + ship.lower()
        else:
            what = f"a crashed {ship or 'ship'}"
    elif place["kind"] == "abandoned_settlement":
        what = f"an abandoned settlement ({place['name']})" if place.get("name") else "an abandoned settlement"
    else:
        what = "a tourist beacon"
    return what + on


def eddb2_sites(key: str) -> dict[str, str]:
    sites: dict[str, str] = {}
    for kind in ("crashed_ship", "abandoned_settlement", "tourist_beacon"):
        for place in places(kind, key):
            name = place.get("system") or ""
            if name and name not in sites:
                sites[name] = _describe(place)
    return sites


# ------------------------------------------------------------------ main --
def _days(first: datetime.date, last: datetime.date) -> list[str]:
    return [(first + datetime.timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]


def build(previous: dict | None, days: int, cache: str, cached_only: bool) -> dict:
    last = datetime.date.today() - datetime.timedelta(days=1)   # yesterday's archive is out by ~01:30 UTC
    eddn = dict((previous or {}).get("eddn") or {})
    since = (previous or {}).get("eddn_through")
    if since:
        first = datetime.date.fromisoformat(since) + datetime.timedelta(days=1)
        first = max(first, last - datetime.timedelta(days=CATCH_UP_DAYS - 1))
    else:
        first = last - datetime.timedelta(days=days - 1)
    paths, through = read_days(_days(first, last), cache, cached_only) if first <= last else ([], "")
    known = {name.lower(): name for name in eddn}
    seen_at: dict = {}
    found = fixed_signals(paths, seen_at)
    # If Spansh can't be reached this raises: the job fails, the published
    # list stays as it was and the next run reads these days again.
    wrong = misplaced(seen_at, spansh_positions(sorted(found)))
    if wrong:
        print("reported from the wrong place, skipped:", ", ".join(sorted(wrong)), flush=True)
    for name, what in found.items():
        if name in wrong:
            continue
        old = known.get(name.lower())
        if old is None or what.startswith("the generation ship"):
            eddn.pop(old, None)
            eddn[name] = what
            known[name.lower()] = name
    claimed, claims_through = build_claims(previous or {}, last, cache, cached_only)
    try:
        eddb2 = eddb2_sites(_key())
    except Exception as exc:     # keep yesterday's rather than publish without them
        print("eddb2 failed, keeping the previous list:", exc, flush=True)
        eddb2 = dict((previous or {}).get("eddb2") or {})
    return {
        "format": FORMAT,
        "generated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "eddn_through": through or since or "",
        "eddn": dict(sorted(eddn.items())),
        "eddb2": dict(sorted(eddb2.items())),
        "claims_through": claims_through,
        "claims": claimed,
    }


def build_claims(previous: dict, last: datetime.date, cache: str, cached_only: bool) -> tuple[dict, str]:
    """The previous file's claims brought up to date. Without any, it reads
    far enough back to see most claims start."""
    since = previous.get("claims_through") or ""
    first = last - datetime.timedelta(days=claims.BACKFILL_DAYS - 1)
    if since:
        first = max(first, datetime.date.fromisoformat(since) + datetime.timedelta(days=1))
    paths, through = read_days(_days(first, last), cache, cached_only) if first <= last else ([], "")
    return claims.update(previous.get("claims") or {}, paths, through or since), through or since


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("--previous", help="the last published file, to carry its EDDN part forward")
    parser.add_argument("--days", type=int, default=365)
    parser.add_argument("--cache", default=CACHE)
    parser.add_argument("--cached-only", action="store_true")
    args = parser.parse_args()
    previous = None
    if args.previous and os.path.exists(args.previous):
        with open(args.previous, encoding="utf-8") as fh:
            previous = json.load(fh)
        if previous.get("format") != FORMAT:
            previous = None
    data = build(previous, args.days, args.cache, args.cached_only)
    before = len((previous or {}).get("eddn") or {}) + len((previous or {}).get("eddb2") or {})
    after = len(data["eddn"]) + len(data["eddb2"])
    if after < before * 0.9:
        raise SystemExit(f"refusing to shrink the list from {before} to {after} systems")
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    print(f"{len(data['eddn'])} systems from EDDN, {len(data['eddb2'])} from eddb2, "
          f"{len(data['claims'])} claims through {data['claims_through']}, "
          f"EDDN read through {data['eddn_through']}: {args.out}")


if __name__ == "__main__":
    main()
