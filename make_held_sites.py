# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Rebuild held_sites.py: generation ships and eddb2's lists of special places.

eddb2 (https://eddb2.io) keeps lists of crashed ship sites, abandoned
settlements and tourist beacons, many carried over from the old eddb.io.
Spansh only knows such a site once a player has logged it in the codex or
scanned its body, so many systems with one look claimable there.

The game keeps systems with a crashed ship or an abandoned settlement out
of colonisation. Frontier hasn't published that, but none has ever been
claimed (Spansh and eddb2, 2026-12-25): of the empty systems in claim range,
0 of 58 with a crash site were claimed against 47.4 expected from the claim
rate of the ordinary systems within 15 LY of each, and 0 of 35 with an
abandoned settlement against 21.0 expected.

Systems with a generation ship are kept out too. Generation ships are
megaships nobody can dock with, so neither Spansh nor EDSM lists them; they
only show as an FSS signal ("Generation Ship Achlys", type Megaship). The
list below comes from EDDN's FSSSignalDiscovered messages (edgalaxydata.space
archives, one day a month through 2026, read 2026-12-25). Of the 10 in empty
systems within claim range, none has ever been claimed, HIP 114458 (Achlys)
was blocked in game, and they don't move. Cargo and other megaships do move
and don't block: 1,004 systems they were seen in have since been claimed.

The eddb2 API needs a free account. Put the key in
~/.config/eddb2/api-key and run this before a release:

    python make_held_sites.py held_sites.py

The app itself never calls eddb2: users need no key.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import beacons
import features
import version

API = "https://eddb2.io/api/v1/"
KEY_FILE = os.path.expanduser("~/.config/eddb2/api-key")
PAGE = 500

# System -> generation ship, from EDDN (see above). All are static.
GENERATION_SHIPS = {
    "HIP 114458": "Achlys",
    "MU Cassiopeia": "Artemis",
    "Charick Drift": "Atlas",
    "Mizuchi": "Demeter",
    "HR 2351": "Epimetheus",
    "Lalande 2966": "Hyperion",
    "Alaunus": "Lycaon",
    "Ross 859": "Odysseus",
    "Cephei Sector NX-U b2-0": "Phanes",
    "Coelachi": "Phobos",
    "Nefertem": "Thetis",
    "Kitae": "Venusian",
}


def _get(path: str, key: str, **query) -> dict:
    url = API + path + "?" + urllib.parse.urlencode(query)
    req = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + key,
        "User-Agent": f"EDCS/{version.VERSION}",
    })
    for _ in range(8):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as err:
            if err.code not in (429, 502, 503, 504):
                raise
            time.sleep(int(err.headers.get("Retry-After") or 10))
    raise SystemExit(f"eddb2 kept refusing {url}")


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


def build(key: str) -> dict[str, str]:
    sites = {name.lower(): f"the generation ship {ship}" for name, ship in GENERATION_SHIPS.items()}
    for kind in ("crashed_ship", "abandoned_settlement", "tourist_beacon"):
        for place in places(kind, key):
            name = (place.get("system") or "").lower()
            if not name or name in sites:
                continue
            if kind == "tourist_beacon" and beacons.has_beacon(name):
                continue   # beacons.py has it already
            sites[name] = _describe(place)
    return sites


HEADER = '''# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Systems with a generation ship, a crashed ship, an abandoned settlement or
a tourist beacon (one beacons.py doesn't list), which the game doesn't let
anyone colonise.

Generated by make_held_sites.py from EDDN and eddb2's place lists ({date}); see that
file for how the rule was tested. Don't edit by hand.
"""

from __future__ import annotations

# lower-case system name -> what is there
HELD_SITES: dict[str, str] = {{
'''


def main() -> None:
    out = sys.argv[1] if len(sys.argv) > 1 else "held_sites.py"
    with open(KEY_FILE, encoding="utf-8") as fh:
        key = fh.read().strip()
    sites = build(key)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(HEADER.format(date=time.strftime("%Y-%m-%d")))
        for name in sorted(sites):
            fh.write(f"    {name!r}: {sites[name]!r},\n")
        fh.write("}\n\n\ndef held_site(system_name: str) -> str:\n"
                 '    """What special site keeps this system out of colonisation, or ""."""\n'
                 '    return HELD_SITES.get((system_name or "").lower(), "")\n')
    print(f"{len(sites)} systems written to {out}")


if __name__ == "__main__":
    main()
