# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""What a system has: must-have picks for searching, and notable sights.

Spansh uses the same body values in its body search and in its full system
records, so each pick has both a body-search filter (to find systems that
have it) and a test on a full record's body (to show which bodies match).
The value lists come from Spansh's /api/bodies/field_values/<field>.
"""

from __future__ import annotations

import math
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable

# Every atmosphere Spansh knows apart from "No atmosphere".
ATMOSPHERES = [
    "Ammonia", "Ammonia and Oxygen", "Ammonia-rich", "Argon", "Argon-rich",
    "Carbon dioxide", "Carbon dioxide-rich", "Helium", "Hot Argon", "Hot Argon-rich",
    "Hot Carbon dioxide", "Hot Carbon dioxide-rich", "Hot Metallic vapour",
    "Hot Silicate vapour", "Hot Sulphur dioxide", "Hot Water", "Hot Water-rich",
    "Hot thick Ammonia", "Hot thick Ammonia-rich", "Hot thick Argon",
    "Hot thick Argon-rich", "Hot thick Carbon dioxide", "Hot thick Carbon dioxide-rich",
    "Hot thick Metallic vapour", "Hot thick Methane", "Hot thick Methane-rich",
    "Hot thick Nitrogen", "Hot thick Silicate vapour", "Hot thick Sulphur dioxide",
    "Hot thick Water", "Hot thick Water-rich", "Hot thin Carbon dioxide",
    "Hot thin Metallic vapour", "Hot thin Silicate vapour", "Hot thin Sulphur dioxide",
    "Methane", "Methane-rich", "Neon-rich", "Nitrogen", "Oxygen",
    "Suitable for water-based life", "Sulphur dioxide", "Thick Ammonia",
    "Thick Ammonia and Oxygen", "Thick Ammonia-rich", "Thick Argon", "Thick Argon-rich",
    "Thick Carbon dioxide", "Thick Carbon dioxide-rich", "Thick Helium", "Thick Methane",
    "Thick Methane-rich", "Thick Nitrogen", "Thick Suitable for water-based life",
    "Thick Sulphur dioxide", "Thick Water", "Thick Water-rich", "Thin Ammonia",
    "Thin Ammonia and Oxygen", "Thin Ammonia-rich", "Thin Argon", "Thin Argon-rich",
    "Thin Carbon dioxide", "Thin Carbon dioxide-rich", "Thin Helium", "Thin Methane",
    "Thin Methane-rich", "Thin Neon", "Thin Neon-rich", "Thin Nitrogen", "Thin Oxygen",
    "Thin Sulphur dioxide", "Thin Water", "Thin Water-rich", "Water", "Water-rich",
]
OXYGEN_OR_WATER = [a for a in ATMOSPHERES
                   if a.split()[-1] in ("Oxygen", "Water", "Water-rich")
                   and "Ammonia" not in a]
VOLCANISM = [
    "Carbon Dioxide Geysers", "Major Carbon Dioxide Geysers", "Major Metallic Magma",
    "Major Rocky Magma", "Major Silicate Vapour Geysers", "Major Water Geysers",
    "Major Water Magma", "Metallic Magma", "Minor Ammonia Magma",
    "Minor Carbon Dioxide Geysers", "Minor Metallic Magma", "Minor Methane Magma",
    "Minor Nitrogen Magma", "Minor Rocky Magma", "Minor Silicate Vapour Geysers",
    "Minor Water Geysers", "Minor Water Magma", "Rocky Magma", "Silicate Vapour Geysers",
    "Water Geysers", "Water Magma",
]
SILICATE_GEYSERS = [v for v in VOLCANISM if "Silicate Vapour" in v]

# Black lava worlds: jet-black high metal content worlds with glowing magma,
# seen on the lit side. Not landable. Found from 13 in-game looks at hot
# HMCs with thick rock-vapour air (2026-12-16); the look needs all three:
#   temperature: black at 3,906-4,579 K; 2,849 K too light, 3,439 K only close.
#   pressure: black at 12,656-38,870 atm; 5,244 atm hazy brown, 120,972 atm
#     pale, 1.4-2.0 million atm an opaque yellow or brown shell.
#   carbon dioxide: black at 0-2.0%; 2.9% too light, 11.3% pale.
# Neither the star nor the game's atmosphere label decides it. Called right
# in advance for Synuefe KO-O d7-22 1 and HIP 34155 1. Spansh's body search
# ignores atmosphere-composition filters, so the CO2 share is checked here.
BLACK_LAVA_K = (3800.0, 4800.0)
BLACK_LAVA_ATM = (10000.0, 50000.0)
BLACK_LAVA_MAX_CO2 = 2.5
RING_TYPES = ["Icy", "Metal Rich", "Metallic", "Rocky"]
STAR_SUBTYPES = [
    "A (Blue-White super giant) Star", "A (Blue-White) Star",
    "B (Blue-White super giant) Star", "B (Blue-White) Star", "Black Hole", "C Star",
    "CJ Star", "CN Star", "F (White super giant) Star", "F (White) Star",
    "G (White-Yellow super giant) Star", "G (White-Yellow) Star", "Herbig Ae/Be Star",
    "K (Yellow-Orange giant) Star", "K (Yellow-Orange) Star", "L (Brown dwarf) Star",
    "M (Red dwarf) Star", "M (Red giant) Star", "M (Red super giant) Star",
    "MS-type Star", "Neutron Star", "O (Blue-White) Star", "S-type Star",
    "Supermassive Black Hole", "T (Brown dwarf) Star", "T Tauri Star",
    "White Dwarf (D) Star", "White Dwarf (DA) Star", "White Dwarf (DAB) Star",
    "White Dwarf (DAV) Star", "White Dwarf (DAZ) Star", "White Dwarf (DB) Star",
    "White Dwarf (DBV) Star", "White Dwarf (DBZ) Star", "White Dwarf (DC) Star",
    "White Dwarf (DCV) Star", "White Dwarf (DQ) Star", "Wolf-Rayet C Star",
    "Wolf-Rayet N Star", "Wolf-Rayet NC Star", "Wolf-Rayet O Star", "Wolf-Rayet Star",
    "Y (Brown dwarf) Star",
]
ANOMALOUS_MARKERS = ("Neutron", "Black Hole", "White Dwarf", "Wolf-Rayet")
ANOMALOUS_STARS = [s for s in STAR_SUBTYPES if any(m in s for m in ANOMALOUS_MARKERS)]
CLOSE_STAR_LS = 500.0     # a second star this close to arrival counts as close
LARGE_LANDABLE_KM = 6000.0  # Raven Colonial's top size tier for surface slots


BROWN_DWARFS = [s for s in STAR_SUBTYPES if "Brown dwarf" in s]
GIANT_STARS = [s for s in STAR_SUBTYPES if "giant" in s]
CARBON_STARS = ["C Star", "CJ Star", "CN Star", "MS-type Star", "S-type Star"]
BLACK_HOLES = [s for s in STAR_SUBTYPES if "Black Hole" in s]
WHITE_DWARFS = [s for s in STAR_SUBTYPES if "White Dwarf" in s]
WOLF_RAYETS = [s for s in STAR_SUBTYPES if "Wolf-Rayet" in s]
RINGABLE_STARS = [s for s in STAR_SUBTYPES if "Brown dwarf" not in s and "T Tauri" not in s]
THICK_ATMOSPHERES = [a for a in ATMOSPHERES if "thick" in a.lower()]


def gas_of(atmosphere: str) -> str:
    """The main gas of an atmosphere ("Hot thin Sulphur dioxide" -> "Sulphur
    dioxide", "Thin Argon-rich" -> "Argon"); mixes keep their name."""
    words = atmosphere.split()
    while words and words[0].lower() in ("hot", "thick", "thin"):
        words.pop(0)
    gas = " ".join(words)
    return gas[:-len("-rich")] if gas.endswith("-rich") else gas


# The gases a landable world's air can have, from Spansh's landable bodies
# (2026-12-21): only thin airs occur, and no landable has metallic vapour or
# an ammonia-and-oxygen mix.
LANDABLE_GASES = ["Ammonia", "Argon", "Carbon dioxide", "Helium", "Methane", "Neon",
                  "Nitrogen", "Oxygen", "Silicate vapour", "Sulphur dioxide", "Water"]
GAS_ATMOSPHERES = {g: [a for a in ATMOSPHERES if gas_of(a) == g] for g in LANDABLE_GASES}
HELIUM_ATMOSPHERES = GAS_ATMOSPHERES["Helium"]
LIFE_GIANTS = ["Gas giant with ammonia-based life", "Gas giant with water-based life"]
HELIUM_GIANTS = ["Helium gas giant", "Helium-rich gas giant"]
TERRAFORMING = ("Terraformable", "Terraforming", "Terraformed", "Candidate for terraforming")


# ------------------------------------------------------ body record tests --
def _sub(b: dict) -> str:
    return b.get("subType") or b.get("subtype") or ""


def _atmo(b: dict) -> str:
    a = b.get("atmosphereType") or b.get("atmosphere") or ""
    return "" if "No atmosphere" in a else a


def _landable(b: dict) -> bool:
    return bool(b.get("isLandable") or b.get("is_landable"))


def _volcanism(b: dict) -> str:
    v = b.get("volcanismType") or b.get("volcanism_type") or ""
    return "" if v.lower() in ("", "no volcanism") else v


def co2_share(b: dict) -> float:
    """Percent carbon dioxide in a body's air, from a full record (a dict),
    a body-search result (a list of name/share) or a slimmed one ("co2")."""
    if "co2" in b:
        return float(b["co2"] or 0)
    comp = b.get("atmosphereComposition") or b.get("atmosphere_composition") or {}
    if isinstance(comp, list):
        return next((float(c.get("share") or 0) for c in comp
                     if isinstance(c, dict) and c.get("name") == "Carbon dioxide"), 0.0)
    return float(comp.get("Carbon dioxide") or 0)


def _black_lava(b: dict, ctx: "_System") -> bool:
    temp = b.get("surfaceTemperature") or b.get("surface_temperature") or 0
    atm = b.get("surfacePressure") or b.get("surface_pressure") or 0
    return (_sub(b) == "High metal content world"
            and BLACK_LAVA_K[0] <= temp <= BLACK_LAVA_K[1]
            and BLACK_LAVA_ATM[0] <= atm <= BLACK_LAVA_ATM[1]
            and co2_share(b) <= BLACK_LAVA_MAX_CO2)


def _ring_types(b: dict) -> set[str]:
    return {r.get("type", "") for r in b.get("rings") or []}


def _arrival(b: dict) -> float:
    return b.get("distanceToArrival") or b.get("distance_to_arrival") or 0.0


def _is_star(b: dict) -> bool:
    return b.get("type") == "Star"


def _close_star(b: dict) -> bool:
    return _is_star(b) and 1.0 <= _arrival(b) <= CLOSE_STAR_LS


# ---------------------------------------------------------- orbit views --
# Several sights are views from a landable body, worked out from the orbit:
# Spansh gives semiMajorAxis in AU, radius in km, ring radii in metres
# (Saturn's rings end at 140,180,000), and solarRadius in solar radii. Planets that share a barycentre each give their
# distance from it, so the pair's separation is the sum (checked against
# Kepler's law on 8 pairs, 2026-12-14). Rules for ring views, sun-grazers,
# nested moons and ringed stars follow EDAstro's published list scripts.
AU_KM = 149_597_870.7
SUN_RADIUS_KM = 695_700.0
SKY_PLANET_DEG = 30.0      # a planet this wide in the sky dominates the view
SKY_WORLD_DEG = 1.0        # twice the Moon seen from Earth
SKY_STAR_DEG = 20.0
RING_VIEW_TILT_DEG = 10.0  # orbit tilted this far from the rings shows their face
SUN_GRAZE_RADII = 10.0     # closest approach within this many star radii
TOUCHING_STARS = 1.0       # gap between two stars at most this many times their radii
TINY_LANDABLE_KM = 190.0
FIXED_VIEW_DEG = 5.0       # below this a locked planet is a dot, not a fixed view
FAST_SPIN_DAYS = 0.11      # about 2.6 hours


class _System:
    """Lookups a sight needs beyond the body itself."""

    def __init__(self, bodies: list[dict]):
        self.by_id = {b.get("bodyId"): b for b in bodies if b.get("bodyId") is not None}
        self.pairs: dict[int, list[dict]] = {}
        for b in bodies:
            null = _parent_id(b, "Null")
            if null is not None and b.get("type") in ("Planet", "Star"):
                self.pairs.setdefault(null, []).append(b)

    def parent(self, b: dict, kind: str) -> dict | None:
        pid = _parent_id(b, kind)
        return self.by_id.get(pid) if pid is not None else None

    def partner(self, b: dict) -> dict | None:
        """The other body of a two-body barycentre of the same type."""
        pair = self.pairs.get(_parent_id(b, "Null"), [])
        if len(pair) != 2 or pair[0].get("type") != pair[1].get("type"):
            return None
        return next((p for p in pair if p is not b), None)


def _parent_id(b: dict, kind: str) -> int | None:
    parents = b.get("parents") or []
    return parents[0].get(kind) if parents and isinstance(parents[0], dict) else None


def _angle(radius_km: float, centre_km: float, own_radius_km: float = 0.0) -> float:
    """Degrees of sky a sphere fills, seen from the nearest point of a body
    whose centre is ``centre_km`` from the sphere's."""
    gap = centre_km - own_radius_km
    if radius_km <= 0:
        return 0.0
    if gap <= radius_km:
        return 180.0
    return math.degrees(2 * math.asin(radius_km / gap))


def _deg(a: float) -> str:
    return f"{a:.1f}°" if a < 10 else f"{a:.0f}°"


def _parent_sky(b: dict, ctx: _System) -> tuple[dict, float] | None:
    """(parent planet, degrees it fills) for a moon of a planet."""
    p = ctx.parent(b, "Planet")
    sma = b.get("semiMajorAxis")
    if not (p and sma and p.get("radius")):
        return None
    return p, _angle(p["radius"], sma * AU_KM, b.get("radius") or 0)


def _world_in_sky(world: str) -> Callable[[dict, _System], str | None]:
    def test(b, ctx):
        sky = _landable(b) and _parent_sky(b, ctx)
        if sky and _sub(sky[0]) == world and sky[1] >= SKY_WORLD_DEG:
            return _deg(sky[1])
        return None
    return test


def _planet_fixed(b: dict, ctx: _System) -> str | None:
    sky = _landable(b) and b.get("rotationalPeriodTidallyLocked") and _parent_sky(b, ctx)
    return _deg(sky[1]) if sky and sky[1] >= SKY_PLANET_DEG else None


def _partner_fills_sky(b: dict, ctx: _System) -> str | None:
    other = _landable(b) and b.get("type") == "Planet" and ctx.partner(b)
    if not (other and other.get("radius") and b.get("semiMajorAxis") and other.get("semiMajorAxis")):
        return None
    a = _angle(other["radius"], (b["semiMajorAxis"] + other["semiMajorAxis"]) * AU_KM,
               b.get("radius") or 0)
    return _deg(a) if a >= SKY_PLANET_DEG else None


def _huge_star(b: dict, ctx: _System) -> str | None:
    star, sma = ctx.parent(b, "Star"), b.get("semiMajorAxis")
    if not (_landable(b) and sma and star and star.get("solarRadius")):
        return None
    a = _angle(star["solarRadius"] * SUN_RADIUS_KM, sma * AU_KM, b.get("radius") or 0)
    return _deg(a) if a >= SKY_STAR_DEG else None


def _skims_star(b: dict, ctx: _System) -> bool:
    e, sma, star = b.get("orbitalEccentricity") or 0, b.get("semiMajorAxis"), ctx.parent(b, "Star")
    if not (_landable(b) and 0.8 < e < 1 and sma and star and star.get("solarRadius")):
        return False
    return sma * (1 - e) * AU_KM < SUN_GRAZE_RADII * star["solarRadius"] * SUN_RADIUS_KM


def _ringed_parent(b: dict, ctx: _System) -> list[tuple[float, float]]:
    """(inner, outer) radius in km of each ring of a landable moon's planet."""
    p = _landable(b) and b.get("semiMajorAxis") and ctx.parent(b, "Planet")
    return [((r.get("innerRadius") or 0) / 1000, r["outerRadius"] / 1000)
            for r in (p or {}).get("rings") or [] if r.get("outerRadius")]


def _inside_rings(b: dict, ctx: _System) -> bool:
    orbit = (b.get("semiMajorAxis") or 0) * AU_KM
    return any(inner <= orbit <= outer for inner, outer in _ringed_parent(b, ctx))


def _rings_from_above(b: dict, ctx: _System) -> bool:
    rings = _ringed_parent(b, ctx)
    if not rings:
        return False
    inc = abs(b.get("orbitalInclination") or 0) % 180
    tilt = abs(90 - abs(90 - inc))
    orbit = b["semiMajorAxis"] * AU_KM
    return tilt >= RING_VIEW_TILT_DEG and orbit <= 2 * max(outer for _inner, outer in rings)


def _lit_by(b: dict, ctx: _System) -> dict | None:
    """The star a body orbits: the first star in its parents chain. None
    when it orbits a barycentre of stars, where which one lights it is
    unclear."""
    for p in b.get("parents") or []:
        if not isinstance(p, dict):
            return None
        if "Star" in p:
            return ctx.by_id.get(p["Star"])
        if "Null" in p and any(_is_star(m) for m in ctx.by_id.values()
                               if _parent_id(m, "Null") == p["Null"]):
            return None
    return None


def _pink_water_world(b: dict, ctx: _System) -> str | None:
    # A water world takes much of its colour from the light of its star.
    # Confirmed in game 2026-12-14: Synuefe NU-M d8-21 3, lit only by an L9
    # brown dwarf with a 378 atm argon-rich atmosphere, is properly pink,
    # while water worlds under M1-M2 red dwarfs are not. Limited to thick
    # atmospheres: Synuefe TC-R b38-1 C 1 (thin CO2, L4 dwarf) is only
    # faintly pink, not worth the trip. Earth-like worlds under a brown
    # dwarf (Synuefe WG-L a76-1 B 1, T6) are only slightly pink.
    star = _lit_by(b, ctx) if _sub(b) == "Water world" else None
    if star and "Brown dwarf" in _sub(star) and "thick" in _atmo(b).lower():
        return f"{star.get('spectralClass') or _sub(star).split(' ')[0]} brown dwarf"
    return None


def _exotic_host(b: dict, ctx: _System) -> str | None:
    star = _lit_by(b, ctx) if _landable(b) else None
    sub = _sub(star) if star else ""
    for marker, name in (("Black Hole", "black hole"), ("Neutron", "neutron star"),
                         ("White Dwarf", "white dwarf")):
        if marker in sub:
            return name
    return None


def _touching_stars(b: dict, ctx: _System) -> bool:
    other = _is_star(b) and ctx.partner(b)
    if not (other and b.get("solarRadius") and other.get("solarRadius")
            and b.get("semiMajorAxis") and other.get("semiMajorAxis")):
        return False
    radii = (b["solarRadius"] + other["solarRadius"]) * SUN_RADIUS_KM
    gap = (b["semiMajorAxis"] + other["semiMajorAxis"]) * AU_KM - radii
    return gap <= TOUCHING_STARS * radii


def _nested_moon(b: dict, ctx: _System) -> bool:
    parents = (b.get("parents") or [])[:3]
    return len(parents) == 3 and all(isinstance(p, dict) and "Planet" in p for p in parents)


def _genus(name: str) -> Callable[[dict, _System], bool]:
    return lambda b, ctx: name in ((b.get("signals") or {}).get("genuses") or [])


def _subtype_is(*values: str) -> Callable[[dict, _System], bool]:
    return lambda b, ctx: _sub(b) in values


def _ringed(*subtypes: str) -> Callable[[dict, _System], bool]:
    return lambda b, ctx: _sub(b) in subtypes and bool(b.get("rings"))


def _any_sight(b: dict, ctx: _System) -> bool:
    return any(p.match(b, ctx) for p in PICKS.values()
               if p.sight and p.min_count == 1)


# --------------------------------------------------- views from a surface --
@dataclass(frozen=True)
class View:
    """Something seen from a landable body's surface. ``kind`` is one of
    planet, partner, star, exotic, inside_rings, rings_above, own_rings,
    air, life, skims; ``what`` is the subtype (or kind of star) seen."""
    kind: str
    text: str
    what: str = ""
    deg: float = 0.0
    fixed: bool = False

    def __post_init__(self) -> None:
        if self.kind in UNCHECKED_VIEWS:
            object.__setattr__(self, "text", f"{self.text} {WIP}")


# Views not yet checked in game (labelled WIP). Checked 2026-12-14/15: a
# planet fixed in the sky (Synuefe OU-M d8-102 4 a a, 58°) and pink water
# worlds (Synuefe NU-M d8-21 3, Synuefe UY-N b40-7 B 4).
UNCHECKED_VIEWS = {"partner", "star", "exotic", "inside_rings", "rings_above", "skims"}


def _star_name(star: dict) -> str:
    return star.get("spectralClass") or _sub(star).split(" (")[0]


def surface_views(b: dict, ctx: _System) -> list[View]:
    """What a landable body's surface looks out on, from the same tests as
    the sights: the planet it orbits or its binary partner and how much sky
    it fills, a nearby star, rings, its own air, life. Empty for bodies
    that aren't landable."""
    if not _landable(b):
        return []
    out = []
    locked = bool(b.get("rotationalPeriodTidallyLocked"))
    sky = _parent_sky(b, ctx)
    if sky and sky[1] >= SKY_WORLD_DEG:
        p, deg = sky
        out.append(View("planet", f"{_sub(p) or 'planet'} fills {_deg(deg)}"
                        + (", fixed in the sky" if locked and deg >= FIXED_VIEW_DEG else ""),
                        _sub(p), deg, locked))
        if _pink_water_world(p, ctx):
            out.append(View("pink", "the water world is pink", _sub(p), deg))
    other = b.get("type") == "Planet" and ctx.partner(b)
    if other and other.get("radius") and b.get("semiMajorAxis") and other.get("semiMajorAxis"):
        deg = _angle(other["radius"], (b["semiMajorAxis"] + other["semiMajorAxis"]) * AU_KM,
                     b.get("radius") or 0)
        if deg >= SKY_WORLD_DEG:
            out.append(View("partner", f"binary partner ({_sub(other) or 'planet'}) "
                            f"fills {_deg(deg)}"
                            + (", fixed in the sky" if locked and deg >= FIXED_VIEW_DEG else ""),
                            _sub(other), deg, locked))
    star, sma = ctx.parent(b, "Star"), b.get("semiMajorAxis")
    if star and sma and star.get("solarRadius"):
        deg = _angle(star["solarRadius"] * SUN_RADIUS_KM, sma * AU_KM, b.get("radius") or 0)
        if deg >= 2:
            out.append(View("star", f"{_star_name(star)} star fills {_deg(deg)}",
                            _sub(star), deg))
    exotic = _exotic_host(b, ctx)
    if exotic:
        out.append(View("exotic", f"orbits a {exotic}", exotic))
    if _inside_rings(b, ctx):
        out.append(View("inside_rings", "orbits inside its planet's rings"))
    elif _rings_from_above(b, ctx):
        out.append(View("rings_above", "sees its planet's rings from above"))
    if _ring_types(b):
        out.append(View("own_rings", "its own rings arc across the sky"))
    if _atmo(b):
        out.append(View("air", f"{_atmo(b).lower()} atmosphere", _atmo(b)))
    if _skims_star(b, ctx):
        out.append(View("skims", "its orbit dives close to its star"))
    bio = ((b.get("signals") or {}).get("signals") or {})
    if any("Biological" in k for k in bio):
        out.append(View("life", "life on the surface"))
    return out


# ---------------------------------------------------------------- picks --
# A pick is something a system must have. Each one says how Spansh can find
# it and how a full system record shows it:
#   bodies   Spansh body-search filters, one per body the system must have
#            (all of them in the same system).
#   systems  entries for the systems search's "bodies" filter. Spansh ANDs
#            the entries and honours only subtype, type and
#            distance_to_arrival there (checked 2026-12-13).
#   confirm  the searches only narrow it down, because Spansh can't search
#            on what decides it (which body a moon orbits, tidal locking,
#            how much sky something fills); the full system record decides.
#   sight    label when it is also shown as a notable sight.
# Body-search fields checked to work 2026-12-14: is_landable, genuses,
# semi_major_axis, rotational_period (never negative), radius,
# orbital_eccentricity, terraforming_state, distance_to_arrival, type,
# subtype, atmosphere, rings. Ignored: rotational_period_tidally_locked and
# anything about parents. Search-side bounds are generous enough to keep
# every body the full-record test would accept.
@dataclass(frozen=True)
class Pick:
    key: str
    label: str                        # menu text
    group: str
    short: str                        # summary on the Must have button
    match: Callable[[dict, "_System"], object]   # test one body of a full record
    bodies: tuple[dict, ...] = ()
    systems: tuple[dict, ...] = ()
    confirm: bool = False
    sight: str | None = None
    min_count: int = 1                # matching bodies needed (first body filter)
    likely: Callable[[dict], float] | None = None   # see "likely matches" below
    wip: bool = False                 # not yet checked in game: labels say so

    def __post_init__(self) -> None:
        if self.wip:
            object.__setattr__(self, "label", f"{self.label} {WIP}")
            if self.sight:
                object.__setattr__(self, "sight", f"{self.sight} {WIP}")

    @property
    def in_systems_search(self) -> bool:
        """The systems search alone filters on it; no body search needed."""
        return not self.bodies


# ------------------------------------------------------- likely matches --
# The searches for confirm picks are coarse, so many candidates fail the
# full-record test. Spansh's body-search results carry more than the filters
# can use: each body's parent chain (type and subtype, no radius), its orbit
# and whether it is tidally locked. A pick's ``likely`` rates one search
# result 0..1 from those, and the systems with the most likely bodies get
# their full records first. It only orders the checking; the full record
# still decides. Parent sizes are typical values for the subtype.
WIP = "(WIP)"
_TYPICAL_KM = (("gas giant", 65000.0), ("Water giant", 30000.0), ("Earth-like", 6400.0),
               ("Water world", 7000.0), ("Ammonia", 6500.0), ("High metal", 4000.0),
               ("Icy", 3000.0), ("Rocky Ice", 3000.0), ("Metal-rich", 2000.0),
               ("Rocky", 1500.0))
_TYPICAL_SUN_RADII = (("giant", 20.0), ("Wolf-Rayet", 5.0), ("O (", 10.0), ("B (", 4.0),
                      ("A (", 2.0), ("F (", 1.3), ("G (", 1.0), ("K (", 0.8), ("M (", 0.5),
                      ("Brown dwarf", 0.1), ("T Tauri", 2.0))


def _typical(subtype: str, table, default: float) -> float:
    return next((r for marker, r in table if marker in subtype), default)


def _first_parent(b: dict) -> dict:
    parents = b.get("parents") or []
    return parents[0] if parents and isinstance(parents[0], dict) else {}


def _est_deg(radius_km: float, b: dict, scale: float = 1.0) -> float:
    sma = b.get("semi_major_axis") or 0
    return _angle(radius_km, sma * scale * AU_KM, b.get("radius") or 0) if sma else 0.0


def _likely_fixed(b: dict) -> float:
    p = _first_parent(b)
    if p.get("type") != "Planet" or not b.get("is_rotational_period_tidally_locked"):
        return 0.0
    deg = _est_deg(_typical(p.get("subtype") or "", _TYPICAL_KM, 3000.0), b)
    return 1.0 if deg >= 25 else 0.3 if deg >= 12 else 0.05


def _likely_partner(b: dict) -> float:
    if _first_parent(b).get("type") != "Null":
        return 0.0
    # a pair of similar bodies: separation about twice the body's own orbit
    deg = _est_deg(b.get("radius") or 0, b, 2.0)
    return 1.0 if deg >= 25 else 0.3 if deg >= 12 else 0.05


def _likely_world(world: str) -> Callable[[dict], float]:
    return lambda b: 1.0 if _first_parent(b).get("subtype") == world else 0.0


def _likely_star(b: dict) -> float:
    p = _first_parent(b)
    if p.get("type") != "Star":
        return 0.0
    radius = _typical(p.get("subtype") or "", _TYPICAL_SUN_RADII, 1.0) * SUN_RADIUS_KM
    deg = _est_deg(radius, b)
    return 1.0 if deg >= 15 else 0.3 if deg >= 6 else 0.05


def _likely_ring_moon(tilted: bool) -> Callable[[dict], float]:
    def rate(b: dict) -> float:
        if _first_parent(b).get("type") != "Planet":
            return 0.0
        if not tilted:
            return 1.0
        inc = abs(b.get("orbital_inclination") or 0) % 180
        return 1.0 if abs(90 - abs(90 - inc)) >= RING_VIEW_TILT_DEG else 0.1
    return rate


def _likely_nested(b: dict) -> float:
    chain = [p.get("type") for p in (b.get("parents") or [])[:3] if isinstance(p, dict)]
    return 1.0 if chain == ["Planet"] * 3 else 0.0


def _likely_black_lava(b: dict) -> float:
    # The search already holds temperature and pressure to the window; only
    # the CO2 share is left, and the search result carries it.
    return 1.0 if co2_share(b) <= BLACK_LAVA_MAX_CO2 else 0.0


def _range(lo: float, hi: float) -> dict:
    return {"comparison": "<=>", "value": [lo, hi]}


def _subtypes(*values: str) -> dict:
    return {"subtype": {"value": list(values)}}


_LANDABLE = {"is_landable": {"value": True}}
# Search-side bounds for the orbit views, from the largest bodies involved:
# a planet of 120,000 km fills 30° from up to 3.9 radii; a terrestrial world
# of 15,000 km fills 1° from up to 115 radii; a star of 7 solar radii fills
# 20° from up to 5.8 radii; planetary rings reach a few million km, and a
# moon up to twice that far still sees them from above.
_CLOSE_MOON = {**_LANDABLE, "semi_major_axis": _range(0, 0.0033)}
_NEAR_WORLD = {**_LANDABLE, "semi_major_axis": _range(0, 0.0116)}
_NEAR_STAR = {**_LANDABLE, "semi_major_axis": _range(0, 0.2)}
_NEAR_RINGS = {**_LANDABLE, "semi_major_axis": _range(0, 0.1)}
_RINGED = {"rings": [{"type": RING_TYPES}]}


def _sky(key: str, world: str, short: str) -> "Pick":
    return Pick(key, f"{world} in the sky from a landable moon",
                "Views from the surface", f"{short} in the sky", _world_in_sky(world),
                bodies=(_NEAR_WORLD, _subtypes(world)), confirm=True,
                sight=f"{world} in the sky", likely=_likely_world(world), wip=True)


def _life(key: str, label: str, spansh_name: str, genus: str) -> "Pick":
    return Pick(key, label, "Surface life", label.lower(), _genus(genus),
                bodies=({"genuses": {"value": [spansh_name]}},), sight=label)


def _star(key: str, label: str, subtypes: list[str], short: str | None = None) -> "Pick":
    return Pick(key, label, "Stars", short or label.lower(), _subtype_is(*subtypes),
                systems=(_subtypes(*subtypes),), sight=label)


def _air(gas: str) -> "Pick":
    """Landable world whose air is mostly one gas. Helium keeps its old key
    and sight so saved searches and results read the same."""
    key = "helium_air" if gas == "Helium" else "air_" + gas.lower().replace(" ", "_")
    atmos = GAS_ATMOSPHERES[gas]
    return Pick(key, f"Landable with {gas.lower()} air", "Atmospheres", f"{gas.lower()} air",
                lambda b, ctx: _landable(b) and _atmo(b) in atmos,
                bodies=({**_LANDABLE, "atmosphere": {"value": atmos}},),
                sight="Helium-atmosphere landable" if gas == "Helium" else None)


PICKS: "OrderedDict[str, Pick]" = OrderedDict((p.key, p) for p in (
    Pick("any_sight", "Any notable sight", "Sights", "a notable sight", _any_sight,
         confirm=True),

    Pick("elw", "Earth-like world", "Worlds", "Earth-like", _subtype_is("Earth-like world"),
         systems=(_subtypes("Earth-like world"),)),
    Pick("ww", "Water world", "Worlds", "water world", _subtype_is("Water world"),
         systems=(_subtypes("Water world"),)),
    Pick("aw", "Ammonia world", "Worlds", "ammonia world", _subtype_is("Ammonia world"),
         systems=(_subtypes("Ammonia world"),)),
    Pick("pink_ww", "Pink water world (thick air, brown dwarf light)", "Worlds",
         "pink water world", _pink_water_world,
         bodies=({**_subtypes("Water world"), "atmosphere": {"value": THICK_ATMOSPHERES}},),
         systems=(_subtypes(*BROWN_DWARFS),), confirm=True, sight="Pink water world"),
    Pick("many_elw", "Three or more Earth-like worlds", "Worlds", "3+ Earth-likes",
         _subtype_is("Earth-like world"), bodies=(_subtypes("Earth-like world"),),
         min_count=3, sight="Three or more Earth-like worlds"),
    Pick("many_ww", "Six or more water worlds", "Worlds", "6+ water worlds",
         _subtype_is("Water world"), bodies=(_subtypes("Water world"),),
         min_count=6, sight="Six or more water worlds"),
    Pick("elw_moon", "Earth-like world orbiting a planet", "Worlds", "Earth-like moon",
         lambda b, ctx: _sub(b) == "Earth-like world" and ctx.parent(b, "Planet") is not None,
         bodies=({**_subtypes("Earth-like world"), "semi_major_axis": _range(0, 0.2)},),
         confirm=True, sight="Earth-like moon"),
    Pick("ringed_elw", "Ringed Earth-like world", "Worlds", "ringed Earth-like",
         _ringed("Earth-like world"), bodies=({**_subtypes("Earth-like world"), **_RINGED},),
         sight="Ringed Earth-like world"),
    Pick("ringed_ww", "Ringed water world", "Worlds", "ringed water world",
         _ringed("Water world"), bodies=({**_subtypes("Water world"), **_RINGED},),
         sight="Ringed water world"),
    Pick("ringed_aw", "Ringed ammonia world", "Worlds", "ringed ammonia world",
         _ringed("Ammonia world"), bodies=({**_subtypes("Ammonia world"), **_RINGED},),
         sight="Ringed ammonia world"),
    Pick("metal_tf", "Terraformable metal-rich body", "Worlds", "terraformable metal-rich",
         lambda b, ctx: _sub(b) == "Metal-rich body"
         and (b.get("terraformingState") or b.get("terraforming_state")) in TERRAFORMING,
         bodies=({**_subtypes("Metal-rich body"),
                  "terraforming_state": {"value": list(TERRAFORMING[:3])}},),
         sight="Terraformable metal-rich body"),
    Pick("black_lava", "Black lava world (jet black with glowing magma)", "Worlds",
         "black lava", _black_lava,
         bodies=({**_subtypes("High metal content world"),
                  "surface_temperature": _range(*BLACK_LAVA_K),
                  "surface_pressure": _range(*BLACK_LAVA_ATM)},),
         confirm=True, likely=_likely_black_lava, sight="Black lava world"),

    Pick("gg_life", "Gas giant with life", "Gas giants", "gas giant with life",
         _subtype_is(*LIFE_GIANTS), systems=(_subtypes(*LIFE_GIANTS),),
         sight="Gas giant with life"),
    Pick("water_giant", "Water giant", "Gas giants", "water giant",
         _subtype_is("Water giant"), systems=(_subtypes("Water giant"),), sight="Water giant"),
    Pick("helium_giant", "Helium or helium-rich gas giant", "Gas giants", "helium gas giant",
         _subtype_is(*HELIUM_GIANTS), systems=(_subtypes(*HELIUM_GIANTS),),
         sight="Helium gas giant"),

    Pick("atmo", "Landable with any atmosphere", "Atmospheres", "atmosphere",
         lambda b, ctx: _landable(b) and bool(_atmo(b)),
         bodies=({**_LANDABLE, "atmosphere": {"value": ATMOSPHERES}},)),
    Pick("o2h2o", "Landable with oxygen or water air", "Atmospheres",
         "oxygen/water air", lambda b, ctx: _landable(b) and _atmo(b) in OXYGEN_OR_WATER,
         bodies=({**_LANDABLE, "atmosphere": {"value": OXYGEN_OR_WATER}},),
         sight="Oxygen or water air landable"),
    *(_air(gas) for gas in LANDABLE_GASES),
    Pick("ringed", "Landable world with its own rings", "Landable worlds", "ringed landable",
         lambda b, ctx: _landable(b) and bool(_ring_types(b)),
         bodies=({**_LANDABLE, **_RINGED},), sight="Ringed landable"),
    Pick("volcanic", "Volcanic landable world", "Landable worlds", "volcanic",
         lambda b, ctx: _landable(b) and bool(_volcanism(b)),
         bodies=({**_LANDABLE, "volcanism_type": {"value": VOLCANISM}},)),
    # Key kept as "lava" so saved searches keep meaning the same thing.
    Pick("lava", "Silicate geyser world (silicate vapour geysers)", "Landable worlds",
         "silicate geysers", lambda b, ctx: _landable(b) and _volcanism(b) in SILICATE_GEYSERS,
         bodies=({**_LANDABLE, "volcanism_type": {"value": SILICATE_GEYSERS}},),
         sight="Silicate geyser world"),
    Pick("large", f"Large landable world ({LARGE_LANDABLE_KM:,.0f} km radius or more)",
         "Landable worlds", "large landable",
         lambda b, ctx: _landable(b) and (b.get("radius") or 0) >= LARGE_LANDABLE_KM,
         bodies=({**_LANDABLE, "radius": _range(LARGE_LANDABLE_KM, 1e7)},),
         sight="Large landable world"),
    Pick("tiny", f"Tiny landable (under {TINY_LANDABLE_KM:.0f} km radius)", "Landable worlds",
         "tiny landable",
         lambda b, ctx: _landable(b) and 0 < (b.get("radius") or 0) < TINY_LANDABLE_KM,
         bodies=({**_LANDABLE, "radius": _range(0, TINY_LANDABLE_KM)},),
         sight="Tiny landable"),
    Pick("fast_spin", "Landable with a day under 2.6 hours", "Landable worlds", "fast spin",
         lambda b, ctx: _landable(b)
         and 0 < abs(b.get("rotationalPeriod") or b.get("rotational_period") or 0) <= FAST_SPIN_DAYS,
         bodies=({**_LANDABLE, "rotational_period": _range(0, FAST_SPIN_DAYS)},),
         sight="Fast-spinning landable"),

    Pick("fixed_planet", "Huge planet fixed in the sky (tidally locked moon, 30°+)",
         "Views from the surface", "planet fixed in the sky", _planet_fixed,
         bodies=(_CLOSE_MOON,), confirm=True, sight="Huge planet fixed in the sky",
         likely=_likely_fixed),
    Pick("partner_sky", "Binary partner planet filling the sky (30°+)",
         "Views from the surface", "binary partner in the sky", _partner_fills_sky,
         bodies=(_CLOSE_MOON,), confirm=True, sight="Binary partner fills the sky",
         likely=_likely_partner, wip=True),
    _sky("elw_sky", "Earth-like world", "Earth-like"),
    _sky("ww_sky", "Water world", "water world"),
    _sky("aw_sky", "Ammonia world", "ammonia world"),
    Pick("huge_star", "Huge star in the sky (20°+)", "Views from the surface", "huge star",
         _huge_star, bodies=(_NEAR_STAR,), confirm=True, sight="Huge star in the sky",
         likely=_likely_star, wip=True),
    Pick("skims_star", "Landable whose orbit dives close to its star",
         "Views from the surface", "skims its star", _skims_star,
         bodies=({**_LANDABLE, "orbital_eccentricity": _range(0.8, 1)},), confirm=True,
         sight="Landable that skims its star", likely=_likely_star, wip=True),
    Pick("inside_rings", "Moon orbiting inside its planet's rings", "Views from the surface",
         "moon inside rings", _inside_rings, bodies=(_NEAR_RINGS, _RINGED), confirm=True,
         sight="Moon inside its planet's rings", likely=_likely_ring_moon(False), wip=True),
    Pick("rings_above", "Rings seen from above (tilted moon near the rings)",
         "Views from the surface", "rings from above", _rings_from_above,
         bodies=(_NEAR_RINGS, _RINGED), confirm=True, sight="Rings seen from above",
         likely=_likely_ring_moon(True), wip=True),
    Pick("exotic_host", "Landable orbiting a neutron star, black hole or white dwarf",
         "Views from the surface", "exotic star overhead", _exotic_host,
         systems=(_subtypes(*BLACK_HOLES, "Neutron Star", *WHITE_DWARFS),), confirm=True,
         sight="Landable orbiting an exotic star", wip=True),

    # Spansh's genus names; the record test uses the game's codex names, from
    # EDMC-BioScan's rulesets (brain trees and anemones also seen in Spansh).
    _life("brain_trees", "Brain trees", "Brain Trees", "$Codex_Ent_Brancae_Name;"),
    _life("shards", "Crystalline shards", "Crystalline Shards",
          "$Codex_Ent_Ground_Struct_Ice_Name;"),
    _life("tubers", "Sinuous tubers", "Tubers", "$Codex_Ent_Tube_Name;"),
    _life("anemones", "Anemones", "Anemones", "$Codex_Ent_Sphere_Name;"),
    _life("electricae", "Electricae (glowing)", "Electricae",
          "$Codex_Ent_Electricae_Genus_Name;"),

    Pick("metallic", "Metallic rings", "Rings", "metallic rings",
         lambda b, ctx: "Metallic" in _ring_types(b), bodies=({"rings": [{"type": ["Metallic"]}]},)),
    Pick("icy", "Icy rings", "Rings", "icy rings",
         lambda b, ctx: "Icy" in _ring_types(b), bodies=({"rings": [{"type": ["Icy"]}]},)),

    Pick("anomalous", "Any of: neutron star, black hole, white dwarf, Wolf-Rayet", "Stars",
         "exotic star", lambda b, ctx: _is_star(b) and any(m in _sub(b) for m in ANOMALOUS_MARKERS),
         systems=(_subtypes(*ANOMALOUS_STARS),)),
    _star("black_hole", "Black hole", BLACK_HOLES),
    _star("neutron", "Neutron star", ["Neutron Star"]),
    _star("white_dwarf", "White dwarf", WHITE_DWARFS),
    _star("wolf_rayet", "Wolf-Rayet star", WOLF_RAYETS, "Wolf-Rayet"),
    _star("carbon", "Carbon star", CARBON_STARS),
    _star("giant", "Giant or supergiant star", GIANT_STARS, "giant star"),
    Pick("ringed_star", "Ringed star", "Stars", "ringed star",
         lambda b, ctx: _is_star(b) and _sub(b) in RINGABLE_STARS and bool(b.get("rings")),
         bodies=({**_subtypes(*RINGABLE_STARS), **_RINGED},), sight="Ringed star"),
    Pick("touching_stars", "Two stars nearly touching", "Stars", "touching stars",
         _touching_stars,
         bodies=({"type": {"value": ["Star"]}, "semi_major_axis": _range(0, 0.2)},),
         confirm=True, sight="Two stars nearly touching"),
    Pick("binary", f"Second star within {CLOSE_STAR_LS:.0f} Ls of arrival", "Stars",
         "close second star", lambda b, ctx: _close_star(b),
         systems=({"type": {"value": ["Star"]},
                   "distance_to_arrival": _range(1, CLOSE_STAR_LS)},),
         sight="Close second star"),

    Pick("nested_moon", "Moon of a moon of a moon", "Oddities", "moon of a moon of a moon",
         _nested_moon, bodies=({"semi_major_axis": _range(0, 0.002)},), confirm=True,
         sight="Moon of a moon of a moon", likely=_likely_nested),
    Pick("arrive_planet", "Arrival point is a planet, not a star", "Oddities",
         "arrive at a planet",
         lambda b, ctx: b.get("type") == "Planet"
         and b.get("distanceToArrival", b.get("distance_to_arrival")) == 0,
         bodies=({"type": {"value": ["Planet"]}, "distance_to_arrival": _range(0, 0)},),
         sight="You arrive at a planet"),
))

# Shorter names for the summary on the Must have button.
SHORT = {k: p.short for k, p in PICKS.items()}


def short_name(body: str, system: str) -> str:
    """Body name without the system prefix ("HIP 96256 A 4" -> "A 4")."""
    if body.startswith(system):
        return body[len(system):].strip() or body
    return body


def _keys(picks: list[str]) -> list[str]:
    return [k for k in dict.fromkeys(picks) if k in PICKS]


def split_picks(picks: list[str], match_any: bool = False) -> tuple[list[str], list[str]]:
    """(picks the systems search alone can filter on, picks that need a body
    search), in the order given. With ``match_any`` every pick needs a body
    search: the systems search can only ask for all of its filters at once."""
    keys = _keys(picks)
    if match_any:
        return [], keys
    return ([k for k in keys if PICKS[k].in_systems_search],
            [k for k in keys if not PICKS[k].in_systems_search])


def system_filters(picks: list[str], match_any: bool = False) -> list[dict]:
    """Entries for the systems search's "bodies" filter, for all picks (none
    with ``match_any``, see split_picks)."""
    if match_any:
        return []
    return [dict(f) for k in _keys(picks) for f in PICKS[k].systems]


def body_searches(picks: list[str], match_any: bool = False
                  ) -> list[tuple[str, str, dict, int]]:
    """(unit, pick key, body-search filters, bodies needed) for every body a
    system must have, one per body filter of each pick. With ``match_any``
    a pick's systems-search filters become body searches too (Spansh's body
    search takes the same subtype, type and distance filters)."""
    out = []
    for key in _keys(picks):
        pick = PICKS[key]
        filters = pick.bodies + (pick.systems if match_any else ())
        for i, f in enumerate(filters):
            out.append((key if i == 0 else f"{key}#{i}", key, f,
                        pick.min_count if i == 0 else 1))
    return out


def joined(picks: list[str], match_any: bool = False) -> str:
    """Short names of the picks for messages: "a + b", or "a or b"."""
    return (" or " if match_any else " + ").join(SHORT[k] for k in _keys(picks))


def confirmed_picks(picks: list[str]) -> list[str]:
    """Picks only a full system record can decide."""
    return [k for k in _keys(picks) if PICKS[k].confirm]


def _matches(pick: Pick, system: str, bodies: list[dict], ctx: _System) -> list[str]:
    names = []
    for b in bodies:
        hit = pick.match(b, ctx)
        if hit:
            name = short_name(b.get("name", "?"), system)
            names.append(f"{name} ({hit})" if isinstance(hit, str) else name)
    return names if len(names) >= pick.min_count else []


def found_in(picks: list[str], system: str, bodies: list[dict]
             ) -> list[tuple[str, list[str]]]:
    """(pick label, matching body names) for each pick, in pick order, from a
    full system record's bodies (or a search hit's, for systems-search picks)."""
    ctx = _System(bodies)
    return [(PICKS[k].label, _matches(PICKS[k], system, bodies, ctx)) for k in _keys(picks)]


def has_all(picks: list[str], system: str, bodies: list[dict]) -> bool:
    """Whether a full system record shows every pick in ``picks``."""
    return all(names for _label, names in found_in(picks, system, bodies))


def has_any(picks: list[str], system: str, bodies: list[dict]) -> bool:
    """Whether a full system record shows at least one pick in ``picks``."""
    return any(names for _label, names in found_in(picks, system, bodies))


def keep_confirmed(picks: list[str], hits: list[dict], dumps: dict[int, dict],
                   found_by: dict[str, list[str]] | None = None
                   ) -> tuple[list[dict], int, int]:
    """The search hits whose full record shows every pick that needs
    confirming, in order, with how many had no full record to check and how
    many lacked a pick. Hits pass through untouched when no pick needs it.

    With ``found_by`` (system name -> the picks whose searches found it, for
    "any one ticked") a hit needs only one of them: a pick that needs no
    confirming settles it, otherwise its full record must show one."""
    confirm = confirmed_picks(picks)
    if not confirm:
        return list(hits), 0, 0
    kept, unchecked, lacking = [], 0, 0
    for hit in hits:
        name = hit.get("name", "")
        if found_by is not None:
            keys = found_by.get(name) or _keys(picks)
            need = [k for k in keys if k in confirm]
            if len(need) < len(keys):
                kept.append(hit)
                continue
        dump = dumps.get(hit.get("id64"))
        if dump is None:
            unchecked += 1
        elif (has_any(need, name, dump.get("bodies", [])) if found_by is not None
              else has_all(confirm, name, dump.get("bodies", []))):
            kept.append(hit)
        else:
            lacking += 1
    return kept, unchecked, lacking


# --------------------------------------------------------- notable sights --
# Rare or striking things worth pointing out: the picks with a sight label.
# Shown, not scored: the score already counts what they mean for building.
# Judged by how rare and striking they are across the galaxy, not in any one
# region.
def notable(system: str, bodies: list[dict]) -> list[tuple[str, list[str]]]:
    """(sight, body names) for each notable sight present in the system,
    from a full system record's bodies."""
    ctx = _System(bodies)
    out = []
    for pick in PICKS.values():
        if pick.sight:
            names = _matches(pick, system, bodies, ctx)
            if names:
                out.append((pick.sight, names))
    return out


def notable_text(found: list[tuple[str, list[str]]] | None) -> str:
    """Short text for the results table: how many kinds of sight, then
    which (the table sorts on the number; hovering shows the bodies)."""
    if not found:
        return "—"
    return f"{len(found)} · " + ", ".join(f"{len(n)}× {label}" if len(n) > 1 else label
                                         for label, n in found)


def notable_lines(found: list[tuple[str, list[str]]] | None) -> list[str]:
    """One line per sight with its bodies, for the table's hover text."""
    return [f"{label}: {', '.join(bodies)}" for label, bodies in found or []]
