# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""The sky behind a system: nearby nebulae and where it sits in the galaxy.

The same for every body in a system, so it is scored per system.

Nebulae: Frontier placed the named nebulae by hand and they don't move, so
they are a built-in table. Each one has a sector of systems named after it
("Eagle Sector FG-Y e5"); centre and radius here are the middle and spread
of 500 of those systems on Spansh (measured 2026-12-14). Almost every sector
is about 100 LY in radius, so the radius is the region named after the
nebula, not the size of the visible cloud. Apparent size can't be worked out
from that, so views are judged by distance only: from inside the region, or
from just outside it (out to NEBULA_REACH radii). From further away even the
big ones are a patch in the sky; the Pleiades from Sol, about 380 LY, is
small. Planetary nebulae are tiny and count only from close in. Checked in
game 2026-12-14: Pleiades Sector RO-Q b5-0, about 20 LY from the Pleiades
centre, has a backdrop full of nebula patches. The
procedurally generated nebulae have no sector name and aren't included.

Galaxy: Sagittarius A* marks the core (Spansh coordinates), and the galactic
plane runs through it. Far above or below the plane the galaxy's disc spreads
across the sky; near the core the sky is crowded with stars. Nearly all
claimable space is close to the plane, so these rarely apply.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

CORE = (25.21875, -20.90625, 25899.96875)   # Sagittarius A*
CORE_NEAR_LY = 5000.0       # the core fills the sky from here in
CORE_FAR_LY = 10000.0       # and is just a bright band from here out
PLANE_HIGH_LY = 1000.0      # the disc starts to spread out below you
PLANE_TOP_LY = 3000.0
NEBULA_REACH = 2.0          # a cloud counts out to this many sector radii
PLANETARY_REACH = 0.5       # a planetary nebula only from well inside its sector


@dataclass(frozen=True)
class Nebula:
    name: str
    kind: str       # "cloud" (emission, reflection, dark or remnant) or "planetary"
    x: float
    y: float
    z: float
    radius: float   # LY, of the sector named after it


NEBULAE = (
    Nebula("Barnard's Loop", "cloud", 746.5, -366.1, -1372.3, 113.2),
    Nebula("Blinking", "planetary", -1939.7, 447.8, 215.8, 104.2),
    Nebula("Bubble", "cloud", -6573.2, 24.6, -2690.5, 104.7),
    Nebula("Butterfly", "cloud", 1745.4, 183.9, -2432.5, 103.1),
    Nebula("California", "cloud", -337.9, -211.9, -920.2, 104.2),
    Nebula("Cave", "cloud", -2252.1, 105.1, -826.7, 103.2),
    Nebula("Coalsack", "cloud", 418.5, 19.5, 273.7, 109.8),
    Nebula("Cocoon", "cloud", -3177.3, -309.5, -243.3, 102.8),
    Nebula("Cone", "cloud", 859.4, 61.2, -2021.9, 102.8),
    Nebula("Crab", "cloud", 555.0, -702.9, -6942.9, 104.9),
    Nebula("Crescent", "cloud", -4835.2, 212.8, 1248.8, 102.3),
    Nebula("Dumbbell", "planetary", -960.7, -73.2, 535.1, 102.5),
    Nebula("Eagle", "cloud", -2047.1, 98.0, 6694.2, 100.6),
    Nebula("Elephant's Trunk", "cloud", -2663.2, 172.3, -435.0, 104.5),
    Nebula("Flame", "cloud", 428.9, -276.2, -857.2, 104.2),
    Nebula("Flaming Star", "cloud", -232.7, -71.4, -1685.0, 102.4),
    Nebula("Ghost of Jupiter", "planetary", 1170.2, 741.1, -183.2, 102.0),
    Nebula("Heart", "cloud", -5324.8, 117.3, -5282.9, 102.1),
    Nebula("Helix", "planetary", -224.0, -583.3, 301.8, 102.2),
    Nebula("Horsehead", "cloud", 408.8, -271.7, -789.0, 109.1),
    Nebula("IC 1396", "cloud", -2694.1, 163.3, -451.6, 120.0),
    Nebula("Iris", "cloud", -1413.1, 368.2, -354.3, 101.7),
    Nebula("Jellyfish", "cloud", 791.4, 250.9, -4929.9, 102.1),
    Nebula("Lagoon", "cloud", -472.3, -90.4, 4474.5, 103.7),
    Nebula("Little Dumbbell", "planetary", -1557.4, -379.5, -1352.1, 103.1),
    Nebula("Little Ghost", "planetary", -206.8, 503.4, 4868.0, 103.0),
    Nebula("Monkey Head", "cloud", 1133.2, 44.1, -6302.1, 102.3),
    Nebula("NGC 7822", "cloud", -2445.0, 300.6, -1332.4, 100.4),
    Nebula("North America", "cloud", -1893.7, -29.4, 151.1, 103.6),
    Nebula("Omega", "cloud", -1433.1, -78.8, 5305.5, 101.5),
    Nebula("Orion", "cloud", 627.6, -447.0, -1112.8, 106.5),
    Nebula("Pelican", "cloud", -1891.0, 20.0, 215.6, 115.4),
    Nebula("Pencil", "cloud", 814.3, 3.7, -45.9, 101.4),
    Nebula("Pipe (bowl)", "cloud", -33.6, 14.3, 486.8, 111.5),
    Nebula("Pipe (stem)", "cloud", 6.4, 49.0, 501.8, 103.6),
    Nebula("Pleiades", "cloud", -80.9, -146.6, -343.6, 101.2),
    Nebula("Red Spider", "planetary", -527.2, 38.9, 2952.9, 102.0),
    Nebula("Retina", "planetary", 1869.3, 807.2, 2205.2, 104.4),
    Nebula("Rho Ophiuchi", "cloud", 62.9, 163.3, 456.5, 114.6),
    Nebula("Ring", "planetary", -1974.8, 552.9, 998.4, 101.1),
    Nebula("Rosette", "cloud", 2346.9, -175.6, -4746.6, 101.6),
    Nebula("Running Man", "cloud", 586.4, -427.0, -1078.9, 101.2),
    Nebula("Seagull", "cloud", 2655.7, -161.0, -2713.1, 101.2),
    Nebula("Snake", "cloud", -15.2, 70.1, 612.9, 109.8),
    Nebula("Soul", "cloud", -5095.6, 116.4, -5504.2, 101.7),
    Nebula("Spirograph", "planetary", 577.4, -449.8, -817.8, 101.4),
    Nebula("Statue of Liberty", "cloud", 5588.2, -74.8, 2179.6, 101.9),
    Nebula("Thor's Helmet", "cloud", 2703.4, -18.7, -2469.1, 100.8),
    Nebula("Trifid", "cloud", -634.4, -17.7, 5164.2, 107.2),
    Nebula("Veil East", "cloud", -1915.9, -302.8, 490.2, 103.3),
    Nebula("Veil West", "cloud", -1395.7, -192.4, 417.8, 100.6),
    Nebula("Witch Head", "cloud", 372.7, -401.6, -715.9, 102.1),
)


@dataclass(frozen=True)
class Backdrop:
    """Something in a system's sky. ``kind`` is inside, nebula, planetary,
    core or above_plane; ``size`` is 0..1, how much it dominates (inside a
    nebula's region 0.5-1, just outside it up to 0.5)."""
    kind: str
    text: str
    size: float

    def __post_init__(self) -> None:
        if self.kind not in CHECKED:
            object.__setattr__(self, "text", f"{self.text} (WIP)")


# Checked in game: being inside a nebula's region (see the module notes).
# The rest is labelled WIP until someone has looked.
CHECKED = {"inside"}


def _coords(record: dict) -> tuple[float, float, float] | None:
    c = record.get("coords") or record
    try:
        return float(c["x"]), float(c["y"]), float(c["z"])
    except (KeyError, TypeError, ValueError):
        return None


def backdrop(record: dict) -> list[Backdrop]:
    """What fills the sky of a system (a full record or a search hit with
    coordinates), strongest first. Empty when the position is unknown."""
    here = _coords(record)
    if here is None:
        return []
    out = []
    for n in NEBULAE:
        d = math.dist(here, (n.x, n.y, n.z))
        reach = n.radius * (PLANETARY_REACH if n.kind == "planetary" else NEBULA_REACH)
        if d >= reach:
            continue
        what = (f"the {n.name} planetary nebula" if n.kind == "planetary"
                else f"the {n.name} Nebula")
        if n.kind == "planetary":
            out.append(Backdrop("planetary", f"{what} ~{d:,.0f} LY away",
                                0.5 * (1.0 - d / reach)))
        elif d < n.radius:
            out.append(Backdrop("inside", f"inside the region of {what} (~{d:,.0f} LY "
                                "from its centre)", 1.0 - 0.5 * d / n.radius))
        else:
            out.append(Backdrop("nebula", f"{what} ~{d:,.0f} LY away",
                                0.5 * (1.0 - (d - n.radius) / (reach - n.radius))))
    core = math.dist(here, CORE)
    if core < CORE_FAR_LY:
        size = min(1.0, (CORE_FAR_LY - core) / (CORE_FAR_LY - CORE_NEAR_LY))
        out.append(Backdrop("core", f"galactic core ~{core:,.0f} LY away", size))
    height = abs(here[1] - CORE[1])
    if height >= PLANE_HIGH_LY:
        side = "above" if here[1] > CORE[1] else "below"
        out.append(Backdrop("above_plane", f"{height:,.0f} LY {side} the galactic plane",
                            min(1.0, height / PLANE_TOP_LY)))
    out.sort(key=lambda b: -b.size)
    return out
