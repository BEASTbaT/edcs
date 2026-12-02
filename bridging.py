"""Bridge planning: reach systems beyond the 15 LY claim range.

A system can only be claimed from a System Colonisation Contact within
15 LY of it. Contacts exist in bubble systems and in player colonies whose
primary port is complete. To reach something further out you "bridge":
claim a system 15 LY out, build the cheapest primary port (an outpost:
29+ Cutter loads, 4-week limit), claim the next one from its new contact,
and repeat until the target is in range. Bridge systems are usually
abandoned afterwards. (Colonization Mega Guide v2.3.0, "Bridging Towards
Far-Away Claims" and "What To Consider When Selecting A Primary Port".)

The planner works backwards from the target. For a chain of k bridges
B1..Bk, B1 must be within 15 LY of populated space and each Bj within
15 LY of the previous one, so Bj can be at most 15*j LY from populated
space. Each step is one 15 LY neighbour search on Spansh, filtered to
systems that meet that bound and are claimable, ranked by how cheap they
are to bridge through. A small beam with memoised dead ends handles
gaps where the best-looking system leads nowhere.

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
from typing import Callable

import scoring
import spansh

HOP_LY = spansh.CLAIM_RANGE_LY
OUTPOST_CUTTER_LOADS = 29  # Mega Guide minimum for an outpost primary port
BEAM = 3                   # candidates tried per step before backtracking
MAX_QUERIES = 40           # Spansh neighbour searches per route, at most
_EPS = 1e-6

BRIDGE_SCORE_MAX = 10.0


class RouteCancelled(Exception):
    pass


class _BudgetExceeded(Exception):
    pass


def min_bridges(nearest_populated_ly: float) -> int:
    """Fewest bridges a system this far from populated space could need
    (straight-line bound; real stars rarely sit exactly on the line)."""
    return max(0, math.ceil(nearest_populated_ly / HOP_LY - _EPS) - 1)


# Each bridge discounts the target's score: a bridge is a fixed chunk of
# hauling (an outpost primary port, 29+ Cutter loads) plus another 4-week
# build before the real claim, and the target can be raced meanwhile. A
# poor bridge (no scoop, far companion star) costs more effort than a good
# one, so the discount per bridge runs from MIN (bridge score 10) to MAX
# (bridge score 0). Multiplicative, so the order among targets needing the
# same number of bridges is kept and only the gap to fewer bridges shrinks.
BRIDGE_COST_MIN = 0.12
BRIDGE_COST_MAX = 0.20


def bridge_factor(bridges: int, avg_bridge_score: float = BRIDGE_SCORE_MAX) -> float:
    quality = min(max(avg_bridge_score / BRIDGE_SCORE_MAX, 0.0), 1.0)
    per_bridge = BRIDGE_COST_MIN + (BRIDGE_COST_MAX - BRIDGE_COST_MIN) * (1.0 - quality)
    return (1.0 - per_bridge) ** max(bridges, 0)


def apply_bridge_cost(s: "scoring.SystemScore", plan: "BridgePlan | None") -> None:
    """Set ``s.score`` from ``s.base_score`` for bridge mode.

    No plan yet: optimistic upper bound (fewest possible bridges, perfect
    quality), flagged as an estimate. No route found: score is None.
    """
    if plan is None:
        s.bridges = min_bridges(s.nearest_populated)
        s.bridge_factor = bridge_factor(s.bridges)
        s.bridge_estimate = True
    elif plan.status == "ok":
        s.bridges = plan.count
        s.bridge_factor = bridge_factor(plan.count, plan.avg_bridge_score)
        s.bridge_estimate = False
    elif plan.status == "direct":
        s.bridges, s.bridge_factor, s.bridge_estimate = 0, 1.0, False
    else:
        s.bridges, s.bridge_factor, s.bridge_estimate = None, 0.0, False
        s.score = None
        return
    s.score = round(s.base_score * s.bridge_factor, 1)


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


@dataclass
class BridgePlan:
    status: str                   # "ok", "none", "direct"
    bridges: list[BridgeStep] = field(default_factory=list)
    final_hop_ly: float = 0.0     # last bridge (or anchor) -> target
    anchor_id64: int | None = None
    anchor_name: str = ""
    anchor_distance: float = 0.0  # anchor -> first bridge (or target)
    competing: list[str] = field(default_factory=list)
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

    * Scoopable main star (4): fuel for the hauling runs to the outpost.
    * Compact star layout (4): the primary port's slot is fixed and could
      be at a secondary star; a far companion means long supercruise or a
      carrier-only build. Single-star systems get full marks.
    * Bodies (up to 2): a bridge with something to it may be worth keeping
      and building on later.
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
    if step.scoopable:
        step.score += 4.0
        step.notes.append(f"scoopable {step.main_star}")
    else:
        step.notes.append(f"no fuel scoop ({step.main_star or 'star unknown'})")

    others = [s.get("distance_to_arrival") or 0.0 for s in stars if s is not main]
    step.far_star_ls = max(others, default=0.0)
    if not others:
        step.score += 4.0
        step.notes.append("single star: port near arrival")
    else:
        step.score += 4.0 * 2000.0 / (2000.0 + step.far_star_ls)
        step.notes.append(f"companion star at {step.far_star_ls:,.0f} ls "
                          "(port may be out there)")

    step.score += min(step.body_count, 20) / 10.0
    step.score = round(min(step.score, BRIDGE_SCORE_MAX), 1)
    return step


def _claimable_bridge(hit: dict) -> bool:
    return (not hit.get("population")
            and not hit.get("needs_permit")
            and spansh.is_truly_unclaimed(hit))


def _competition(target: dict, around: list[dict]) -> list[str]:
    """Other activity within claim range of the target. A claim in progress
    nearby means someone may be bridging here and the target becomes
    directly claimable once their port completes."""
    notes = []
    for h in around:
        if h["id64"] == target["id64"]:
            continue
        d = h.get("distance", 0.0)
        if (h.get("population") or 0) > 0:
            notes.append(f"{h['name']} ({d:.1f} LY) is populated: the target "
                         "may already be directly claimable (Spansh data lag)")
        elif h.get("is_being_colonised"):
            notes.append(f"{h['name']} ({d:.1f} LY) has a claim in progress: "
                         "someone may be bridging toward this target")
    return notes


def plan_route(
    target: dict,
    max_bridges: int,
    neighbours: Callable[[str], list[dict]],
    resolve_names: Callable[[list[int]], dict[int, str]] | None = None,
    cancel_event: threading.Event | None = None,
) -> BridgePlan:
    """Find a chain of at most ``max_bridges`` claimable bridge systems from
    populated space to ``target`` (a Spansh search hit with x/y/z and
    nearest_populated_distance). ``neighbours(name)`` returns hits within
    15 LY of a system (see spansh.neighbours)."""
    cache: dict[str, list[dict]] = {}
    dead_ends: set[tuple[int, int]] = set()
    queries = 0

    def around(hit: dict) -> list[dict]:
        nonlocal queries
        if cancel_event is not None and cancel_event.is_set():
            raise RouteCancelled
        if hit["name"] not in cache:
            if queries >= MAX_QUERIES:
                raise _BudgetExceeded
            queries += 1
            cache[hit["name"]] = neighbours(hit["name"])
        return cache[hit["name"]]

    def extend(node: dict, j: int, used: set[int]) -> list[dict] | None:
        """Chain B1..Bj ending within HOP_LY of ``node``, or None."""
        if (node["id64"], j) in dead_ends:
            return None
        limit = HOP_LY * j + _EPS
        options = [
            h for h in around(node)
            if h["id64"] not in used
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

    npd = target.get("nearest_populated_distance") or 0.0
    lower = min_bridges(npd)
    plan = BridgePlan(status="none")

    if lower == 0:
        plan.status = "direct"
        plan.message = "Within claim range already; no bridge needed."
        return plan

    chain: list[dict] | None = None
    try:
        plan.competing = _competition(target, around(target))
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
        plan.bridges.append(step)
        prev = hit
    plan.final_hop_ly = _distance(chain[-1], target)
    first = chain[0]
    plan.anchor_id64 = first.get("nearest_populated_id64")
    plan.anchor_distance = first.get("nearest_populated_distance") or 0.0
    if resolve_names and plan.anchor_id64:
        plan.anchor_name = resolve_names([plan.anchor_id64]).get(plan.anchor_id64, "")
    plan.message = (f"{plan.count} bridge outpost{'s' if plan.count != 1 else ''}: "
                    f"at least {plan.count * OUTPOST_CUTTER_LOADS} Cutter loads, "
                    "built one after another (4-week limit each).")
    return plan
