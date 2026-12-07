"""Scoring for colonization candidates, based on the current colonization meta.

What makes a system worth claiming (Trailblazers-era meta):
  * Building slots — every body adds orbital slots, so raw body count is
    king. Landable bodies add surface slots too, counted with Raven
    Colonial's estimate: bigger bodies and ones with an atmosphere,
    volcanism or terraforming potential get more.
  * Rings — each ringed body adds extra orbital slots and enables extraction
    economies; pristine metallic > metal-rich > icy > rocky reserves.
  * High-value worlds — ELWs, terraformables, water/ammonia worlds boost
    system appeal and tourism economies.
  * Bio/geo signals — exobiology money and research/tourism economy links.
  * Scoopable main star (KGBFOAM) — hauling QoL during the build-out.
  * Compact layout — bodies close to arrival mean far less supercruise time
    for the hundreds of hauling runs a colony needs.

Hard requirements (unpopulated, unclaimed, no permit, within 15 LY of an
inhabited system) are enforced by the search filters, not scored here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import quote

import economy
import features

# Main-sequence KGBFOAM stars are scoopable. Spansh subtypes look like
# "M (Red dwarf) Star" / "K (Yellow-Orange giant) Star"; matching the
# "<class> (" prefix keeps out white dwarfs, neutron stars, black holes,
# brown dwarfs and lookalikes such as "MS-type Star".
_SCOOPABLE_RE = re.compile(r"^[OBAFGKM] \(")


def is_scoopable(subtype: str) -> bool:
    return bool(_SCOOPABLE_RE.match(subtype or ""))

RING_TYPE_POINTS = {"Metallic": 10.0, "Metal Rich": 7.0, "Icy": 5.0, "Rocky": 2.0}
RESERVE_MULT = {
    "Pristine": 2.0,
    "Major": 1.5,
    "Common": 1.0,
    "Low": 0.7,
    "Depleted": 0.4,
}

HIGH_VALUE_POINTS = {
    "Earth-like world": 25.0,
    "Water world": 12.0,
    "Ammonia world": 12.0,
}

# Anomalous stars: tourism-beacon material and rare claim bragging rights.
ANOMALY_POINTS = {
    "Black Hole": 20.0,
    "Neutron": 15.0,
    "Wolf-Rayet": 10.0,
    "White Dwarf": 8.0,
}
TERRAFORMABLE_POINTS = 10.0

POINTS_PER_BODY = 2.0
POINTS_PER_SURFACE_SLOT = 1.0  # per estimated surface slot (economy.ground_slots)
POINTS_PER_BIO_SIGNAL = 1.5
POINTS_PER_GEO_SIGNAL = 0.5
SCOOPABLE_STAR_POINTS = 5.0
# Compactness: full marks if most bodies sit within ~5,000 ls of arrival.
COMPACT_POINTS = 10.0
COMPACT_REF_LS = 5000.0


@dataclass
class SystemScore:
    name: str
    id64: int
    distance: float                # LY from reference system
    nearest_populated: float       # LY to nearest inhabited system
    nearest_populated_name: str = ""  # where to pick up the claim/beacon
    score: float | None = 0.0      # None: bridge mode, no route found
    body_count: int = 0
    landable_count: int = 0
    surface_slots: int = 0         # Raven Colonial's estimate, full record only
    ringed_bodies: int = 0
    ring_summary: str = ""
    high_value_worlds: list[str] = field(default_factory=list)
    terraformables: int = 0
    bio_signals: int = 0
    geo_signals: int = 0
    main_star: str = ""
    scoopable: bool = False
    anomalies: list[str] = field(default_factory=list)
    median_arrival_ls: float = 0.0
    breakdown: list[tuple[str, float]] = field(default_factory=list)
    detailed: bool = False         # True once scored from a full dump
    # Bridge mode (see bridging.apply_route): the score stays the system's
    # own value; base_score keeps it while score may be None (no route).
    base_score: float = 0.0
    bridges: int | None = None     # planned count, or the minimum if estimated
    bridge_estimate: bool = False  # True until a route has been planned
    # System purpose (purposes.py): when one is chosen, score/base_score
    # hold the purpose fit (0-100) and meta_score keeps the general meta.
    meta_score: float = 0.0
    purpose: object = None         # purposes.PurposeFit, or None
    purpose_checked: bool = True   # False: no full record, fit unknown
    # Live re-check (spansh.claim_problem): why it's no longer claimable,
    # and when Spansh last saw it.
    claimed: str = ""
    live_checked_at: str = ""      # Spansh updated_at of the live record
    # Rare or striking sights (features.notable) and, when the search had
    # must-have picks, which bodies match each one: (label, [body names]).
    notable: list = field(default_factory=list)
    picks_found: list = field(default_factory=list)

    @property
    def spansh_url(self) -> str:
        return f"https://spansh.co.uk/system/{self.id64}"

    @property
    def inara_url(self) -> str:
        return f"https://inara.cz/elite/starsystem/?search={self.name.replace(' ', '%20')}"

    @property
    def edsm_url(self) -> str:
        return f"https://www.edsm.net/en/system/id/0/name/{self.name.replace(' ', '+')}"

    @property
    def raven_url(self) -> str:
        return f"https://ravencolonial.com/#sys={quote(self.name)}"


def _add(result: SystemScore, label: str, points: float) -> None:
    if points:
        result.breakdown.append((label, round(points, 1)))
        result.score += points


def score_system(search_hit: dict, dump: dict | None) -> SystemScore:
    """Score one candidate. ``dump`` is the full Spansh record; when it is
    unavailable we fall back to the coarser search-hit body list."""
    result = SystemScore(
        name=search_hit["name"],
        id64=search_hit["id64"],
        distance=search_hit.get("distance", 0.0),
        nearest_populated=search_hit.get("nearest_populated_distance", 0.0),
    )

    if dump is not None:
        bodies = dump.get("bodies", [])
        result.detailed = True
    else:
        bodies = search_hit.get("bodies", [])

    stars = [b for b in bodies if b.get("type") == "Star"]
    planets = [b for b in bodies if b.get("type") == "Planet"]
    result.body_count = search_hit.get("body_count") or len(bodies)

    _add(result, f"{result.body_count} bodies (building slots)",
         result.body_count * POINTS_PER_BODY)

    # Main star / fuel scooping
    main = next((s for s in stars if s.get("mainStar") or s.get("is_main_star")), None)
    if main is None and stars:
        main = min(stars, key=lambda s: s.get("distanceToArrival") or s.get("distance_to_arrival") or 0)
    if main:
        result.main_star = main.get("subType") or main.get("subtype") or "?"
        result.scoopable = is_scoopable(result.main_star)
        if result.scoopable:
            _add(result, f"Scoopable main star ({result.main_star})", SCOOPABLE_STAR_POINTS)

    for star in stars:
        subtype = star.get("subType") or star.get("subtype") or ""
        for marker, points in ANOMALY_POINTS.items():
            if marker in subtype:
                result.anomalies.append(subtype)
                _add(result, f"Anomalous star: {subtype}", points)
                break

    ring_bits: list[str] = []
    arrival_distances: list[float] = []

    for b in planets:
        sub = b.get("subType") or b.get("subtype") or ""
        terra = (b.get("terraformingState") or b.get("terraforming_state") or "").lower()
        dist = b.get("distanceToArrival") or b.get("distance_to_arrival") or 0.0
        arrival_distances.append(dist)

        if b.get("isLandable"):
            result.landable_count += 1

        if sub in HIGH_VALUE_POINTS:
            result.high_value_worlds.append(sub)
            _add(result, sub, HIGH_VALUE_POINTS[sub])
        if terra in ("candidate for terraforming", "terraformable"):
            result.terraformables += 1
            _add(result, f"Terraformable {sub}", TERRAFORMABLE_POINTS)

        rings = b.get("rings") or []
        if rings:
            result.ringed_bodies += 1
            reserve = b.get("reserveLevel") or "Common"
            mult = RESERVE_MULT.get(reserve, 1.0)
            for ring in rings:
                rtype = ring.get("type", "Rocky")
                pts = RING_TYPE_POINTS.get(rtype, 2.0) * mult
                _add(result, f"{reserve} {rtype} ring ({b.get('name', '?')})", pts)
                ring_bits.append(f"{reserve} {rtype}")

        for sig in (b.get("signals") or {}).get("signals", {}).items() if isinstance(b.get("signals"), dict) else []:
            key, count = sig
            if "Biological" in key:
                result.bio_signals += count
            elif "Geological" in key:
                result.geo_signals += count

    if dump is not None:
        model = economy.build_model(dump)
        result.surface_slots = sum(max(economy.ground_slots(b), 0)
                                   for b in model.real_bodies)
        result.notable = features.notable(result.name, bodies)
    if result.surface_slots:
        s = "s" if result.landable_count != 1 else ""
        _add(result, f"~{result.surface_slots} surface slots on "
                     f"{result.landable_count} landable bod{'ies' if s else 'y'}",
             result.surface_slots * POINTS_PER_SURFACE_SLOT)
    result.bio_signals and _add(
        result, f"{result.bio_signals} biological signals",
        result.bio_signals * POINTS_PER_BIO_SIGNAL)
    result.geo_signals and _add(
        result, f"{result.geo_signals} geological signals",
        result.geo_signals * POINTS_PER_GEO_SIGNAL)

    if arrival_distances:
        arrival_distances.sort()
        result.median_arrival_ls = arrival_distances[len(arrival_distances) // 2]
        compact = COMPACT_POINTS * COMPACT_REF_LS / (COMPACT_REF_LS + result.median_arrival_ls)
        _add(result, f"Compact layout (median {result.median_arrival_ls:,.0f} ls)", compact)

    result.ring_summary = ", ".join(sorted(set(ring_bits))) or "—"
    result.score = round(result.score, 1)
    result.base_score = result.meta_score = result.score
    result.breakdown.sort(key=lambda kv: -kv[1])
    return result
