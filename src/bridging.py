# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Bridge planning: reach systems beyond the 15 LY claim range.

A system can only be claimed from a System Colonisation Contact within
15 LY of it. Contacts exist in bubble systems and in player colonies whose
primary port is complete. To reach something further out you "bridge":
claim a system 15 LY out, build the cheapest primary port (an outpost:
21,835 t of cargo, one fleet-carrier load, 4-week limit), claim the next
one from its new contact, and repeat until the target is in range. Bridge
systems are usually abandoned afterwards. (CMDR Dubior's Advanced
Colonization Guide, "Optimizing Bridging".)

The planner works backwards from the target. For a chain of k bridges
B1..Bk, B1 must be within 15 LY of populated space and each Bj within
15 LY of the previous one, so Bj can be at most 15*j LY from populated
space. Each step is one 15 LY neighbour search on Spansh, filtered to
systems that meet that bound and are claimable, ranked by how cheap they
are to bridge through. A small beam with memoised dead ends handles
gaps where the best-looking system leads nowhere.

A reference system treated as colonised (spansh.as_if_colonised) counts as
an inhabited system: routes may start there, it is never a bridge, and a
claim in progress there (likely the player's own) is not competition.

Known limits:
  * Spansh's nearest-populated distance also counts inhabited systems
    outside the bubble (Colonia etc.) that have no colonisation contact.
    Near the bubble that does not matter.
  * The primary port's slot is fixed by the game and not in Spansh data;
    a far secondary star is a risk that the port sits out there.
"""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass, field
from typing import Callable, Collection

import buildplan
import scoring
import spansh

HOP_LY = spansh.CLAIM_RANGE_LY
OUTPOST_TONNES = buildplan.OUTPOST_TONNES
BEAM = 3                   # candidates tried per step before backtracking
MAX_QUERIES = 40           # Spansh neighbour searches per route, at most
_EPS = 1e-6

BRIDGE_SCORE_MAX = 10.0


class RouteCancelled(Exception):
    pass


class _BudgetExceeded(Exception):
    pass


min_bridges = spansh.min_bridges


def apply_route(s: "scoring.SystemScore", plan: "BridgePlan | None") -> None:
    """Record a route's bridge count on ``s``. Bridges don't lower the score:
    the score is the system's own value and the bridge count sits beside it.

    No plan yet: the straight-line minimum, flagged as an estimate. No route
    within the bridge limit: score is None, so it sinks to the bottom.
    """
    s.score = s.base_score
    if plan is None:
        s.bridges, s.bridge_estimate = min_bridges(s.nearest_populated), True
    elif plan.status == "ok":
        s.bridges, s.bridge_estimate = plan.count, False
    elif plan.status == "direct":
        s.bridges, s.bridge_estimate = 0, False
    else:
        s.bridges, s.bridge_estimate = None, False
        s.score = None


def carry_avoided(old: "BridgePlan | None", new: "BridgePlan") -> list[dict]:
    """The flagged systems ``new`` (a re-plan of ``old``) goes around: what
    ``old`` already avoided plus its own bridges, where the planner was told
    to skip them for ``new``. Judged by what the planner skipped, not by the
    flags now, so a flag removed while the re-plan ran still shows."""
    skipped = set(new.planned_around)
    keep: dict[int, dict] = {}
    if old is not None:
        for a in old.avoided:
            if a["id64"] in skipped:
                keep[a["id64"]] = {"name": a["name"], "id64": a["id64"]}
        if old.status == "ok":
            for b in old.bridges:
                if b.id64 in skipped:
                    keep[b.id64] = {"name": b.name, "id64": b.id64}
    in_route = {b.id64 for b in new.bridges}
    return [a for k, a in keep.items() if k not in in_route]


def _distance(a: dict, b: dict) -> float:
    return math.dist((a["x"], a["y"], a["z"]), (b["x"], b["y"], b["z"]))


@dataclass
class BridgeStep:
    name: str
    id64: int
    nearest_populated: float      # LY; must be <= 15 * position in chain
    hop_ly: float = 0.0           # LY from the previous system in the chain
    body_count: int = 0
    main_star: str = ""
    scoopable: bool = False
    far_star_ls: float = 0.0      # furthest non-main star from arrival
    score: float = 0.0            # bridge suitability, 0-10
    notes: list[str] = field(default_factory=list)
    x: float | None = None        # galactic position, LY (None in older saves)
    y: float | None = None
    z: float | None = None


@dataclass
class BridgePlan:
    status: str                   # "ok", "none", "direct"
    bridges: list[BridgeStep] = field(default_factory=list)
    final_hop_ly: float = 0.0     # last bridge (or anchor) -> target
    anchor_id64: int | None = None
    anchor_name: str = ""
    anchor_distance: float = 0.0  # anchor -> first bridge (or target)
    anchor_pretend: bool = False  # the anchor is only treated as colonised
    competing: list[str] = field(default_factory=list)
    # The same activity with positions, for the map: dicts of name, id64,
    # x, y, z, distance and kind ("populated" or "claim").
    competitors: list[dict] = field(default_factory=list)
    anchor_xyz: list[float] | None = None   # the start's position, if known
    # Systems the player flagged that this route was re-planned around, as
    # dicts of name and id64, so they can be unflagged again from the route.
    avoided: list[dict] = field(default_factory=list)
    planned_around: list[int] = field(default_factory=list)   # flags the planner skipped
    queries: int = 0
    message: str = ""

    @property
    def count(self) -> int:
        return len(self.bridges)

    @property
    def avg_bridge_score(self) -> float:
        if not self.bridges:
            return 0.0
        return sum(b.score for b in self.bridges) / len(self.bridges)

    @property
    def first_claim(self) -> str:
        """Name of the next system to claim: the first bridge."""
        return self.bridges[0].name if self.bridges else ""


def score_bridge(hit: dict) -> BridgeStep:
    """How cheap and painless a system is to bridge through (0-10).

    * Compact star layout (7): the primary port's slot is fixed and could
      be at a secondary star; a far companion means long supercruise or a
      carrier-only build. Single-star systems get full marks.
    * Bodies (up to 3): a bridge with something to it may be worth keeping
      and building on later.

    The main star is noted but not scored: an outpost is one fleet-carrier
    load, so a fuel scoop doesn't matter.
    """
    bodies = hit.get("bodies") or []
    stars = [b for b in bodies if b.get("type") == "Star"]
    main = next((s for s in stars if s.get("is_main_star")), None)
    if main is None and stars:
        main = min(stars, key=lambda s: s.get("distance_to_arrival") or 0)

    step = BridgeStep(
        name=hit["name"],
        id64=hit["id64"],
        nearest_populated=hit.get("nearest_populated_distance") or 0.0,
        body_count=hit.get("body_count") or len(bodies),
    )

    if main is not None:
        step.main_star = main.get("subtype") or "?"
        step.scoopable = scoring.is_scoopable(step.main_star)
    if step.main_star:
        step.notes.append(step.main_star)

    others = [s.get("distance_to_arrival") or 0.0 for s in stars if s is not main]
    step.far_star_ls = max(others, default=0.0)
    if not others:
        step.score += 7.0
        step.notes.append("single star: port near arrival")
    else:
        step.score += 7.0 * 2000.0 / (2000.0 + step.far_star_ls)
        step.notes.append(f"companion star at {step.far_star_ls:,.0f} ls "
                          "(port may be out there)")

    step.score += min(step.body_count, 20) * 0.15
    step.score = round(min(step.score, BRIDGE_SCORE_MAX), 1)
    return step


def _claimable_bridge(hit: dict) -> bool:
    return (not hit.get("population")
            and not hit.get("needs_permit")
            and spansh.is_truly_unclaimed(hit))


def _xyz(hit: dict) -> list[float] | None:
    try:
        return [float(hit["x"]), float(hit["y"]), float(hit["z"])]
    except (KeyError, TypeError, ValueError):
        return None


def _competitors(target: dict, around: list[dict]) -> list[dict]:
    """Other activity within claim range of the target. A claim in progress
    nearby means someone may be bridging here and the target becomes
    directly claimable once their port completes."""
    found = []
    for h in around:
        if h["id64"] == target["id64"]:
            continue
        if (h.get("population") or 0) > 0:
            kind = "populated"
        elif h.get("is_being_colonised") or spansh.beacon_claim(h):
            kind = "claim"
        else:
            continue
        xyz = _xyz(h) or [None, None, None]
        found.append({"name": h["name"], "id64": h["id64"], "kind": kind,
                      "distance": h.get("distance", 0.0),
                      "x": xyz[0], "y": xyz[1], "z": xyz[2]})
    return found


def _competition(target: dict, around: list[dict]) -> list[str]:
    notes = []
    for c in _competitors(target, around):
        if c["kind"] == "populated":
            notes.append(f"{c['name']} ({c['distance']:.1f} LY) is populated: the target "
                         "may already be directly claimable (Spansh data lag)")
        else:
            notes.append(f"{c['name']} ({c['distance']:.1f} LY) has a claim in progress: "
                         "someone may be bridging toward this target")
    return notes


def plan_route(
    target: dict,
    max_bridges: int,
    neighbours: Callable[[str], list[dict]],
    resolve_names: Callable[[list[int]], dict[int, str]] | None = None,
    cancel_event: threading.Event | None = None,
    avoid: Collection[int] = (),
    anchor: dict | None = None,
    toward: Callable[[dict, dict], list[dict]] | None = None,
) -> BridgePlan:
    """Find a chain of at most ``max_bridges`` claimable bridge systems from
    populated space to ``target`` (a Spansh search hit with x/y/z and
    nearest_populated_distance). ``neighbours(name)`` returns hits within
    15 LY of a system (see spansh.neighbours). Systems whose id64 is in
    ``avoid`` (flagged unavailable by the player) are never used as bridges.

    ``anchor`` (spansh.colonised_anchor) is a system treated as colonised:
    distances to populated space count it (spansh.as_if_colonised). When a
    neighbours page is full, ``toward(node, anchor)`` (spansh.neighbours_toward)
    adds the neighbours nearest the anchor, which a full page may have cut."""
    avoid = frozenset(avoid)
    cache: dict[str, list[dict]] = {}
    dead_ends: set[tuple[int, int]] = set()
    queries = 0

    def fetch(hit: dict) -> list[dict]:
        nonlocal queries
        if queries >= MAX_QUERIES:
            raise _BudgetExceeded
        queries += 1
        found = neighbours(hit["name"])
        if anchor is None:
            return found
        # Past this, no bridge next to ``hit`` is within max_bridges of the anchor.
        if (toward is not None and len(found) >= spansh.NEIGHBOUR_PAGE
                and spansh._ly(hit, anchor) <= HOP_LY * (max_bridges + 1) + _EPS):
            if queries >= MAX_QUERIES:
                raise _BudgetExceeded
            queries += 1
            seen = {h["id64"] for h in found}
            found = found + [h for h in toward(hit, anchor) if h["id64"] not in seen]
        return [spansh.as_if_colonised(h, anchor) for h in found
                if h["id64"] != anchor["id64"]]

    def around(hit: dict) -> list[dict]:
        if cancel_event is not None and cancel_event.is_set():
            raise RouteCancelled
        if hit["name"] not in cache:
            cache[hit["name"]] = fetch(hit)
        return cache[hit["name"]]

    def extend(node: dict, j: int, used: set[int]) -> list[dict] | None:
        """Chain B1..Bj ending within HOP_LY of ``node``, or None."""
        if (node["id64"], j) in dead_ends:
            return None
        limit = HOP_LY * j + _EPS
        options = [
            h for h in around(node)
            if h["id64"] not in used
            and h["id64"] not in avoid
            and h.get("distance", 99.0) <= HOP_LY + _EPS
            and (h.get("nearest_populated_distance") or 0.0) <= limit
            and _claimable_bridge(h)
        ]
        # Best bridge first; among equals, more slack toward populated space.
        options.sort(key=lambda h: (-score_bridge(h).score,
                                    h.get("nearest_populated_distance") or 0.0))
        for h in options[:BEAM]:
            if j == 1:
                return [h]
            rest = extend(h, j - 1, used | {h["id64"]})
            if rest is not None:
                return rest + [h]
        dead_ends.add((node["id64"], j))
        return None

    target = spansh.as_if_colonised(target, anchor)
    npd = target.get("nearest_populated_distance") or 0.0
    lower = min_bridges(npd)
    plan = BridgePlan(status="none", planned_around=sorted(int(i) for i in avoid))

    if lower == 0:
        plan.status = "direct"
        plan.anchor_pretend = bool(target.get("as_colonised"))
        plan.message = (f"Within claim range of {anchor['name']} once it is colonised; "
                        "no bridge needed." if plan.anchor_pretend
                        else "Within claim range already; no bridge needed.")
        return plan

    chain: list[dict] | None = None
    try:
        nearby = around(target)
        plan.competing = _competition(target, nearby)
        plan.competitors = _competitors(target, nearby)
        for k in range(lower, max_bridges + 1):
            chain = extend(target, k, {target["id64"]})
            if chain is not None:
                break
    except _BudgetExceeded:
        chain = None
        plan.message = (f"Gave up after {MAX_QUERIES} Spansh searches; the gap "
                        "may be too sparse. Try Spansh's bridge plotter.")
    plan.queries = queries

    if chain is None:
        if not plan.message:
            plan.message = (f"No chain of {max_bridges} or fewer claimable bridge "
                            "systems found (sparse region or systems already taken).")
        return plan

    plan.status = "ok"
    prev = None
    for hit in chain:
        step = score_bridge(hit)
        step.hop_ly = _distance(prev, hit) if prev else step.nearest_populated
        step.x, step.y, step.z = _xyz(hit) or (None, None, None)
        plan.bridges.append(step)
        prev = hit
    plan.final_hop_ly = _distance(chain[-1], target)
    first = chain[0]
    plan.anchor_id64 = first.get("nearest_populated_id64")
    plan.anchor_distance = first.get("nearest_populated_distance") or 0.0
    plan.anchor_pretend = bool(first.get("as_colonised"))
    if plan.anchor_pretend:
        plan.anchor_name = anchor["name"]
    elif resolve_names and plan.anchor_id64:
        plan.anchor_name = resolve_names([plan.anchor_id64]).get(plan.anchor_id64, "")
    if plan.anchor_pretend:
        plan.anchor_xyz = _xyz(anchor)
    elif plan.anchor_id64:
        # The start may be among the neighbours already fetched; otherwise
        # the name lookup above has just fetched its position.
        near = next((h for found in cache.values() for h in found
                     if h["id64"] == plan.anchor_id64), None)
        plan.anchor_xyz = (_xyz(near) if near else None) or spansh.known_coords(
            plan.anchor_id64)
    plan.message = (f"{plan.count} bridge outpost{'s' if plan.count != 1 else ''}: "
                    f"{plan.count * OUTPOST_TONNES:,} t of cargo and about "
                    f"{buildplan.credits(plan.count * buildplan.CLAIM_FEE_CR)} in "
                    "claim fees, built one after another.")
    return plan
