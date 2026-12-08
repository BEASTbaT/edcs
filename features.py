# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""What a system has: must-have picks for searching, and notable sights.

Spansh uses the same body values in its body search and in its full system
records, so each pick has both a body-search filter (to find systems that
have it) and a test on a full record's body (to show which bodies match).
The value lists come from Spansh's /api/bodies/field_values/<field>.
"""

from __future__ import annotations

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
BLACK_LAVA = [v for v in VOLCANISM if "Silicate Vapour" in v]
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


def _ring_types(b: dict) -> set[str]:
    return {r.get("type", "") for r in b.get("rings") or []}


def _arrival(b: dict) -> float:
    return b.get("distanceToArrival") or b.get("distance_to_arrival") or 0.0


def _is_star(b: dict) -> bool:
    return b.get("type") == "Star"


def _close_star(b: dict) -> bool:
    return _is_star(b) and 1.0 <= _arrival(b) <= CLOSE_STAR_LS


# ---------------------------------------------------------------- picks --
@dataclass(frozen=True)
class Pick:
    key: str
    label: str                        # menu text
    group: str
    filters: dict                     # Spansh body-search filters
    match: Callable[[dict], bool]     # test one body of a full system record


def _subtypes(*values: str) -> dict:
    return {"subtype": {"value": list(values)}}


_LANDABLE = {"is_landable": {"value": True}}

PICKS: "OrderedDict[str, Pick]" = OrderedDict((p.key, p) for p in (
    Pick("elw", "Earth-like world", "Worlds", _subtypes("Earth-like world"),
         lambda b: _sub(b) == "Earth-like world"),
    Pick("ww", "Water world", "Worlds", _subtypes("Water world"),
         lambda b: _sub(b) == "Water world"),
    Pick("aw", "Ammonia world", "Worlds", _subtypes("Ammonia world"),
         lambda b: _sub(b) == "Ammonia world"),
    Pick("atmo", "Landable world with an atmosphere", "Landable worlds",
         {**_LANDABLE, "atmosphere": {"value": ATMOSPHERES}},
         lambda b: _landable(b) and bool(_atmo(b))),
    Pick("o2h2o", "Landable world with oxygen or water air", "Landable worlds",
         {**_LANDABLE, "atmosphere": {"value": OXYGEN_OR_WATER}},
         lambda b: _landable(b) and _atmo(b) in OXYGEN_OR_WATER),
    Pick("ringed", "Landable world with its own rings", "Landable worlds",
         {**_LANDABLE, "rings": [{"type": RING_TYPES}]},
         lambda b: _landable(b) and bool(_ring_types(b))),
    Pick("volcanic", "Volcanic landable world", "Landable worlds",
         {**_LANDABLE, "volcanism_type": {"value": VOLCANISM}},
         lambda b: _landable(b) and bool(_volcanism(b))),
    Pick("lava", "Black lava world (silicate vapour geysers)", "Landable worlds",
         {**_LANDABLE, "volcanism_type": {"value": BLACK_LAVA}},
         lambda b: _landable(b) and _volcanism(b) in BLACK_LAVA),
    Pick("metallic", "Metallic rings", "Rings", {"rings": [{"type": ["Metallic"]}]},
         lambda b: "Metallic" in _ring_types(b)),
    Pick("icy", "Icy rings", "Rings", {"rings": [{"type": ["Icy"]}]},
         lambda b: "Icy" in _ring_types(b)),
    Pick("anomalous", "Neutron star, black hole, white dwarf or Wolf-Rayet", "Stars",
         _subtypes(*ANOMALOUS_STARS),
         lambda b: _is_star(b) and any(m in _sub(b) for m in ANOMALOUS_MARKERS)),
    Pick("binary", f"Second star within {CLOSE_STAR_LS:.0f} Ls of arrival", "Stars",
         {"type": {"value": ["Star"]},
          "distance_to_arrival": {"comparison": "<=>", "value": [1, CLOSE_STAR_LS]}},
         _close_star),
))

# Shorter names for the summary on the Must have button.
SHORT = {
    "elw": "Earth-like", "ww": "water world", "aw": "ammonia world",
    "atmo": "atmosphere", "o2h2o": "oxygen/water air", "ringed": "ringed landable",
    "volcanic": "volcanic", "lava": "black lava", "metallic": "metallic rings",
    "icy": "icy rings", "anomalous": "exotic star", "binary": "close second star",
}


def short_name(body: str, system: str) -> str:
    """Body name without the system prefix ("HIP 96256 A 4" -> "A 4")."""
    if body.startswith(system):
        return body[len(system):].strip() or body
    return body


def found_in(picks: list[str], system: str, bodies: list[dict]
             ) -> list[tuple[str, list[str]]]:
    """(pick label, matching body names) for each pick, in pick order, from a
    full system record's bodies."""
    out = []
    for key in picks:
        pick = PICKS.get(key)
        if pick is None:
            continue
        names = [short_name(b.get("name", "?"), system) for b in bodies if pick.match(b)]
        out.append((pick.label, names))
    return out


# --------------------------------------------------------- notable sights --
# Rare or striking things worth pointing out. Shown, not scored: the score
# already counts what they mean for building.
def _notable_rules() -> list[tuple[str, Callable[[dict], bool]]]:
    def atmo_has(word: str) -> Callable[[dict], bool]:
        return lambda b: _landable(b) and word in _atmo(b) and "Ammonia" not in _atmo(b)
    return [
        ("Oxygen-atmosphere landable", atmo_has("Oxygen")),
        ("Water-atmosphere landable", atmo_has("Water")),
        ("Helium-atmosphere landable", atmo_has("Helium")),
        ("Ringed landable", lambda b: _landable(b) and bool(_ring_types(b))),
        ("Black lava world", lambda b: _landable(b) and _volcanism(b) in BLACK_LAVA),
        ("Large landable world",
         lambda b: _landable(b) and (b.get("radius") or 0) >= LARGE_LANDABLE_KM),
        ("Gas giant with life", lambda b: "with" in _sub(b) and "life" in _sub(b)
         and "gas giant" in _sub(b).lower()),
        ("Close second star", _close_star),
    ]


NOTABLE_RULES = _notable_rules()


def notable(system: str, bodies: list[dict]) -> list[tuple[str, list[str]]]:
    """(sight, body names) for each notable sight present in the system."""
    out = []
    for label, test in NOTABLE_RULES:
        names = [short_name(b.get("name", "?"), system) for b in bodies if test(b)]
        if names:
            out.append((label, names))
    return out


def notable_text(found: list[tuple[str, list[str]]] | None) -> str:
    """Short text for the results table."""
    if not found:
        return "—"
    return ", ".join(f"{len(n)}× {label}" if len(n) > 1 else label for label, n in found)
