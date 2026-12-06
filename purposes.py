"""System-purpose fit: how well a system's bodies support a build goal.

Each purpose scores a system 0-100 from what its bodies can support, and
says whether it meets the purpose's core needs ("fits"). It judges body
potential only: real slot counts and the primary port's position are
unknown until the system is claimed (ground slots use Raven Colonial's
estimate).

Sources: Colonization Mega Guide v2.3.0 (case studies #1 refinery and #2
agriculture are encoded as rating tables; population figures from "What
Does Population Affect"), and Raven Colonial's economy rules (economy.py)
for the rest.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from typing import Callable

import economy
from economy import Body, SystemModel

STARISH = economy.STARISH


@dataclass
class PurposeFit:
    key: str
    score: float = 0.0
    fits: bool = False
    checks: list[tuple[bool, str]] = field(default_factory=list)
    parts: list[tuple[str, float, float]] = field(default_factory=list)  # label, pts, max
    roles: list[tuple[str, str]] = field(default_factory=list)          # body, role
    notes: list[str] = field(default_factory=list)
    summary: str = ""

    def part(self, label: str, pts: float, max_pts: float) -> None:
        pts = max(0.0, min(pts, max_pts))
        self.parts.append((label, round(pts, 1), max_pts))
        self.score += pts

    def check(self, ok: bool, text: str) -> bool:
        self.checks.append((ok, text))
        return ok


@dataclass
class Purpose:
    key: str
    name: str
    blurb: str
    evaluate: Callable[[SystemModel], PurposeFit]
    prelim: Callable[[list[str]], float]  # rough rank from search-hit body types


# --------------------------------------------------------------- helpers --
def reach(b: Body) -> float:
    """Hauling distance factor: full value within 5,000 ls of arrival, half
    by ~50,000 ls."""
    return 1.0 / (1.0 + max(0.0, b.dist_ls - 5000.0) / 45000.0)


def sat(x: float, k: float) -> float:
    """0..1, rising steeply then levelling off (half at k * 0.69). Used
    instead of hard caps so bigger systems keep ranking above smaller ones."""
    return 1.0 - math.exp(-max(x, 0.0) / k)


def slot_factor(slots: int) -> float:
    """Guide: 'at least 3 planetary slots, 5 being good, 7 being great'."""
    if slots <= 0:
        return 0.0
    return min(1.0, 0.35 + 0.65 * (min(slots, 7) - 1) / 6)


def _where(m: SystemModel, b: Body) -> str:
    slots = economy.ground_slots(b)
    bits = [b.label, f"{b.dist_ls:,.0f} ls"]
    if slots > 0:
        bits.append(f"~{slots} ground slots")
    return f"{m.short(b)} ({', '.join(bits)})"


def _rated(m: SystemModel, rate: Callable[[SystemModel, Body], tuple[float, str]]):
    """[(value 0-10, reason, body)] best first, value including slots/reach."""
    out = []
    for b in m.real_bodies:
        base, why = rate(m, b)
        if base <= 0:
            continue
        out.append((base * reach(b), why, b))
    out.sort(key=lambda r: -r[0])
    return out


def _depth(fit: PurposeFit, rated, label: str, max_pts: float, good: float) -> None:
    """Points for additional good sites beyond the best one."""
    extra = [r for r in rated[1:] if r[0] >= good]
    fit.part(f"{len(extra)} more good {label} site{'s' if len(extra) != 1 else ''}",
             len(extra) * max_pts / 4, max_pts)


# ------------------------------------------------------------- refinery --
def refinery_rating(m: SystemModel, b: Body) -> tuple[float, str]:
    """Case study #1, 'Building an Ideal Refinery System' (0-10 scale)."""
    f, t = b.features, b.type
    geo, bio, ring = "geo" in f, "bio" in f, "rings" in f
    if t == "ri":
        if bio and (geo or ring):
            r, why = 2, "rocky ice with bio + geo/ring (bad)"
        elif geo or ring or bio:
            r, why = 6, "rocky ice with geo/ring/bio (manageable)"
        else:
            r, why = 10, "vanilla rocky ice (best: refinery + industry)"
    elif t == "rb":
        if geo and bio:
            r, why = 2, "rocky with geo + bio (bad)"
        elif geo or bio:
            r, why = 6, "rocky with geo or bio (manageable)"
        elif ring:
            r, why = 7.5, "rocky with ring (good)"
        else:
            r, why = 9, "vanilla rocky (great: pure refinery)"
    elif t in ("hmc", "mrb"):
        r, why = (2, f"{b.label} with bio (bad)") if bio else (6, f"{b.label} (manageable, specialised ports)")
    elif t == "ib":
        r, why = (2, "icy with bio (bad)") if bio else (6, "icy (manageable, specialised ports)")
    else:
        return 0, ""
    slots = economy.ground_slots(b)
    if slots <= 0:
        # No ground port: no CMM composites, no refinery hub to specialise.
        return r * 0.5, why + "; not landable (space port only)"
    r *= 0.6 + 0.4 * slot_factor(slots)
    if m.reserve in ("major", "pristine"):
        r *= 1.08
    elif m.reserve in ("low", "depleted"):
        r *= 0.9
    return min(r, 10.0), why


def eval_refinery(m: SystemModel) -> PurposeFit:
    fit = PurposeFit("refinery")
    rated = _rated(m, refinery_rating)
    best = rated[0] if rated else None
    fit.part("best refinery body", best[0] * 6 if best else 0, 60)
    if best:
        fit.roles.append((_where(m, best[2]), f"Refinery ground port + Refinery Hub, "
                                              f"space port above: {best[1]}"))
    if len(rated) > 1:
        fit.part("second refinery body", rated[1][0] * 2, 20)
        fit.roles.append((_where(m, rated[1][2]), f"Second refinery: {rated[1][1]}"))
    _depth(fit, rated[1:], "refinery", 20, 5)
    fit.fits = fit.check(bool(best) and best[0] >= 5 and economy.ground_slots(best[2]) > 0,
                         "landable rocky / rocky-ice (or manageable) body for a "
                         "Refinery Hub and ground port")
    if m.reserve:
        fit.notes.append(f"Reserves: {m.reserve}")
    fit.summary = f"{m.short(best[2])}: {best[1].split(' (')[0]}" if best else "no refinery body"
    return fit


# ---------------------------------------------------------- agriculture --
def agriculture_rating(m: SystemModel, b: Body) -> tuple[float, str]:
    """Case study #2, 'Building an Ideal Agriculture System' (0-10)."""
    f, t = b.features, b.type
    geo, bio, ring = "geo" in f, "bio" in f, "rings" in f
    space_only = False
    if t == "ww":
        r, why, space_only = 9.5, "water world (excellent; best space farms)", True
    elif t == "elw":
        r, why, space_only = 7, "Earth-like world (good, middling farm, huge population)", True
    elif t == "rb":
        if geo and bio:
            r, why = 2, "rocky with geo + bio (bad)"
        elif bio:
            r, why = 10, "rocky with bio (absolute best)"
        elif geo:
            r, why = 3.5, "rocky with geo (not great)"
        elif ring:
            r, why = 5, "rocky with ring (manageable)"
        else:
            r, why = 8, "vanilla rocky (great: refinery + agriculture)"
    elif t in ("hmc", "mrb"):
        if bio and not geo:
            r, why = 7, f"{b.label} with bio (good)"
        elif geo:
            r, why = 5, f"{b.label} with geo (manageable)"
        else:
            r, why = 6.5, f"vanilla {b.label} (pretty good)"
    elif t in ("ib", "ri"):
        if bio and (geo or ring):
            r, why = 0.5, f"{b.label} with bio + geo/ring (terrible)"
        elif geo or ring:
            r, why = 1.5, f"{b.label} with geo/ring (bad)"
        else:
            r, why = 2.5, f"{b.label} (poor)"
    else:
        return 0, ""
    if economy.tidal(m, b):
        r *= 0.3
        why += "; tidally locked to a star (cripples farms)"
    if not space_only:
        slots = economy.ground_slots(b)
        if slots <= 0:
            r *= 0.6
            why += "; not landable (space farms only)"
        else:
            r *= 0.6 + 0.4 * slot_factor(slots)
    return r, why


def eval_agriculture(m: SystemModel) -> PurposeFit:
    fit = PurposeFit("agriculture")
    rated = _rated(m, agriculture_rating)
    best = rated[0] if rated else None
    fit.part("best farm body", best[0] * 6 if best else 0, 60)
    if best:
        fit.roles.append((_where(m, best[2]), f"Main farm: {best[1]}"))
    if len(rated) > 1:
        fit.part("second farm body", rated[1][0] * 2, 20)
        fit.roles.append((_where(m, rated[1][2]), f"Second farm: {rated[1][1]}"))
    _depth(fit, rated[1:], "farm", 20, 5)
    fit.fits = fit.check(bool(best) and best[0] >= 5,
                         "a good farm body that is not tidally locked to a star")
    fit.summary = f"{m.short(best[2])}: {best[1].split(' (')[0]}" if best else "no farm body"
    return fit


# ----------------------------------------------------------- extraction --
RESERVE_POINTS = {"pristine": 10, "major": 7, "common": 4, "low": 1, "depleted": 0}


def eval_extraction(m: SystemModel) -> PurposeFit:
    fit = PurposeFit("extraction")
    scored = []
    for b in m.real_bodies:
        ext = economy.port_economy(m, b).values["extraction"]
        if ext > 0:
            scored.append((ext * reach(b), b))
    scored.sort(key=lambda r: -r[0])
    best = scored[0] if scored else None
    # A colony port tops out around 2.2 extraction (HMC, pristine, volcanic).
    fit.part("strongest extraction port", (best[0] / 2.2) * 35 if best else 0, 35)
    if best:
        fit.roles.append((_where(m, best[1]),
                          f"Extraction port: {economy.port_economy(m, best[1]).summary()}"))
    more = sum(v / 2.2 for v, _ in scored[1:3])
    fit.part("second and third extraction ports", more * 7.5, 15)
    ringed = [b for b in m.real_bodies if "rings" in b.features]
    res_mult = {"pristine": 1.0, "major": 0.8, "common": 0.55, "low": 0.3,
                "depleted": 0.15}.get(m.reserve, 0.5)
    fit.part(f"{len(ringed)} ringed bodies (asteroid-base sites)",
             sat(len(ringed), 3) * 25 * res_mult, 25)
    for b in ringed[:2]:
        fit.roles.append((_where(m, b), "Asteroid base in the ring"))
    room = sum(economy.ground_slots(b) for b in m.real_bodies
               if b.type in ("hmc", "mrb") or "volcanism" in b.features)
    fit.part(f"~{room} ground slots on HMC / volcanic bodies (extraction settlements)",
             sat(room, 10) * 15, 15)
    fit.part(f"reserves: {m.reserve or 'unknown'}", RESERVE_POINTS.get(m.reserve, 3), 10)
    ok = fit.check(bool(best) and best[0] >= 1.4, "an extraction port of 1.4+")
    ok_res = fit.check(m.reserve not in ("low", "depleted"),
                       f"reserves not low/depleted ({m.reserve or 'unknown'})")
    fit.fits = ok and ok_res
    fit.summary = (f"{m.short(best[1])} extraction {best[0]:.1f}, {len(ringed)} ringed, "
                   f"{m.reserve or '?'}") if best else "no extraction body"
    return fit


# -------------------------------------------------------------- tourism --
def eval_tourism(m: SystemModel) -> PurposeFit:
    fit = PurposeFit("tourism")
    scored = []
    for b in m.real_bodies:
        tour = economy.port_economy(m, b).values["tourism"]
        if tour > 0:
            scored.append((tour * reach(b), b))
    scored.sort(key=lambda r: -r[0])
    fit.part("strongest tourism port", (scored[0][0] / 1.4) * 25 if scored else 0, 25)
    for v, b in scored[:3]:
        fit.roles.append((_where(m, b), f"Tourism port: {economy.port_economy(m, b).summary()}"))
    fit.part(f"{len(scored)} tourism-capable bodies", sat(len(scored), 3) * 15, 15)
    anomalies = [b for b in m.real_bodies if b.type in ("bh", "ns", "wd")]
    fit.part("landmarks: black holes / neutron stars / white dwarfs",
             len({b.type for b in anomalies}) * 8 + len(anomalies) * 2, 20)
    show = {"elw": 10, "ww": 6, "aw": 6}
    showpieces = [b for b in m.real_bodies if b.type in show]
    fit.part("ELW / water / ammonia worlds", sum(show[b.type] for b in showpieces), 20)
    signals = sum(b.bio + b.geo for b in m.real_bodies)
    fit.part(f"{signals} bio/geo signals (sights; tourism buff)", sat(signals, 12) * 20, 20)
    fit.fits = fit.check(bool(scored), "a body that gives a port tourism")
    fit.summary = ", ".join(sorted({b.label for _, b in scored[:3]})) or "no tourism body"
    return fit


# ------------------------------------------------- high pop / high tech --
# T3 orbital port asymptotic population by body (Mega Guide v2.3.0;
# other bodies are still "TBD" there).
T3_POPULATION_M = {"elw": 3100, "ww": 1825}


def eval_highpop_hightech(m: SystemModel) -> PurposeFit:
    fit = PurposeFit("highpop")
    pop_bodies = sorted((b for b in m.real_bodies if b.type in T3_POPULATION_M),
                        key=lambda b: -T3_POPULATION_M[b.type] * reach(b))
    if pop_bodies:
        top = pop_bodies[0]
        fit.part(f"Tier 3 at {top.label}: ~{T3_POPULATION_M[top.type]:,}m population",
                 T3_POPULATION_M[top.type] / 3100 * 35 * reach(top), 35)
        fit.roles.append((_where(m, top), f"Tier 3 starport (pop ceiling "
                                          f"~{T3_POPULATION_M[top.type]:,}m)"))
        if len(pop_bodies) > 1:
            second = pop_bodies[1]
            fit.part("second ELW/WW for another T3",
                     T3_POPULATION_M[second.type] / 3100 * 10 * reach(second), 10)
            fit.roles.append((_where(m, second), "Second Tier 3 starport"))
    else:
        fit.part("no ELW / water world for a big Tier 3 population", 0, 35)
        fit.notes.append("Population ceilings for other bodies are still TBD in the guide.")

    tech = []
    for b in m.real_bodies:
        ht = economy.port_economy(m, b).values["hightech"]
        if ht > 0:
            tech.append((ht * reach(b), b))
    tech.sort(key=lambda r: -r[0])
    fit.part("strongest high-tech port", (tech[0][0] / 1.4) * 25 if tech else 0, 25)
    if tech:
        fit.roles.append((_where(m, tech[0][1]),
                          f"High-tech port: {economy.port_economy(m, tech[0][1]).summary()}"))
    # High-tech / scientific settlements are buffed by bio and geo.
    sci = [b for b in m.real_bodies
           if economy.ground_slots(b) > 0 and b.features & {"bio", "geo"}]
    room = sum(min(economy.ground_slots(b), 7) for b in sci)
    fit.part(f"{len(sci)} landable bio/geo bodies for high-tech settlements & "
             f"scientific hubs (~{room} slots)", min(room, 20) * 1.5, 30)
    for b in sci[:2]:
        fit.roles.append((_where(m, b), "High-tech settlements / Scientific Hub"))
    ok_pop = fit.check(bool(pop_bodies), "an ELW or water world for a high-population Tier 3")
    ok_tech = fit.check(bool(tech), "a body that gives a port high tech")
    fit.fits = ok_pop and ok_tech
    fit.summary = (f"{pop_bodies[0].label} T3" if pop_bodies else "no ELW/WW") + \
        (f", high tech {tech[0][0]:.1f}" if tech else "")
    return fit


# ------------------------------------------------- construction supply --
# Economies whose markets cover colonisation materials: refinery metals,
# industrial composites/membranes/semiconductors, high-tech components,
# agricultural food cartridges.
SUPPLY_NEEDS = (("refinery", 20), ("industrial", 20), ("hightech", 12), ("agriculture", 12))


def eval_supply(m: SystemModel) -> PurposeFit:
    fit = PurposeFit("supply")
    # Per economy: bodies where it is in the port's top two (protected supply).
    options: dict[str, list[tuple[float, Body]]] = {}
    econs = {b.num: economy.port_economy(m, b) for b in m.real_bodies}
    for econ, _pts in SUPPLY_NEEDS:
        opts = []
        for b in m.real_bodies:
            pe = econs[b.num]
            v = pe.values[econ]
            if v > 0 and econ in pe.top_two():
                opts.append((min(v / 1.8, 1.0) * reach(b), b))
        opts.sort(key=lambda r: -r[0])
        options[econ] = opts[:5] + [(0.0, None)]
    # Best assignment of distinct bodies to the four markets.
    best_total, best_pick = -1.0, None
    for combo in itertools.product(*(options[e] for e, _ in SUPPLY_NEEDS)):
        nums = [b.num for _, b in combo if b is not None]
        if len(nums) != len(set(nums)):
            continue
        total = sum(v * pts for (v, _), (_, pts) in zip(combo, SUPPLY_NEEDS))
        if total > best_total:
            best_total, best_pick = total, combo
    covered, picked = [], {}
    for (v, b), (econ, pts) in zip(best_pick, SUPPLY_NEEDS):
        fit.part(f"{econ} market" + (f" ({m.short(b)})" if b else " (none)"), v * pts, pts)
        if b is None:
            continue
        covered.append(econ)
        picked[econ] = b
        extra = ""
        if econ == "refinery" and economy.ground_slots(b) <= 0:
            extra = "; not landable, so no Refinery Hub"
        if econ == "industrial" and economy.ground_slots(b) <= 0:
            extra = "; not landable, so no CMM composites (ground-only)"
        fit.roles.append((_where(m, b), f"{econ.title()} port: "
                                        f"{econs[b.num].summary()}{extra}"))

    # Ground ports matter: Refinery Hubs specialise refineries, and CMM
    # composites are only made at planetary industrial sites.
    hub = picked.get("refinery")
    fit.part("Refinery Hub room on the refinery body",
             slot_factor(economy.ground_slots(hub)) * 8 if hub else 0, 8)
    cmm = picked.get("industrial")
    fit.part("ground industrial site (CMM composites)",
             slot_factor(economy.ground_slots(cmm)) * 8 if cmm else 0, 8)
    if picked:
        mean_ls = sum(b.dist_ls for b in picked.values()) / len(picked)
        fit.part(f"markets close together (mean {mean_ls:,.0f} ls from arrival)",
                 10 / (1 + mean_ls / 3000), 10)
    spare = sum(1 for b in m.real_bodies if b not in picked.values()
                and econs[b.num].top_two() & {"refinery", "industrial"})
    fit.part(f"{spare} more refinery/industrial bodies (room to expand)",
             sat(spare, 3) * 10, 10)

    ok = fit.check("refinery" in covered and "industrial" in covered,
                   "separate refinery and industrial markets (the bulk of construction "
                   "materials)")
    fit.check("hightech" in covered, "a high-tech market (computer components etc.)")
    fit.check("agriculture" in covered, "an agriculture market (food cartridges)")
    fit.fits = ok
    fit.summary = " + ".join(covered) or "nothing covered"
    return fit


# ------------------------------------------------------ exobio / science --
def eval_exobiology(m: SystemModel) -> PurposeFit:
    fit = PurposeFit("exobio")
    land = [b for b in m.real_bodies if economy.ground_slots(b) > 0]
    bio_bodies = [b for b in land if b.bio]
    bio = sum(b.bio for b in land)
    geo = sum(b.geo for b in land)
    all_bio = sum(b.bio for b in m.real_bodies)
    fit.part(f"{bio} bio signals on landable bodies", bio * 4, 45)
    fit.part(f"{len(bio_bodies)} landable bio bodies (settlements / Scientific Hub)",
             len(bio_bodies) * 5, 25)
    fit.part(f"{geo} geo signals on landable bodies", geo, 15)
    room = sum(economy.ground_slots(b) for b in bio_bodies)
    fit.part(f"~{room} ground slots on bio bodies", room, 15)
    for b in sorted(bio_bodies, key=lambda b: -b.bio)[:3]:
        fit.roles.append((_where(m, b), f"{b.bio} bio / {b.geo} geo signals: research "
                                        "settlement, Scientific Hub"))
    fit.fits = fit.check(bio >= 3, "3+ biological signals on landable bodies")
    if all_bio and not bio:
        fit.notes.append(f"{all_bio} bio signals, but not on bodies with estimated ground slots.")
    fit.summary = f"{bio} bio on {len(bio_bodies)} landable bodies"
    return fit


# ------------------------------------------------------------- registry --
def _count(types: list[str], *codes: str) -> int:
    return sum(1 for t in types if t in codes)


PURPOSES: dict[str, Purpose] = {p.key: p for p in (
    Purpose("supply", "Construction supply",
            "A system that can sell what colonisation eats: refinery, industrial, high "
            "tech and agriculture markets, each on its own body.",
            eval_supply,
            lambda t: (min(_count(t, "rb", "ri"), 2) + min(_count(t, "ib", "ri", "gg"), 2)
                       + min(_count(t, "gg", "elw", "aw", "bh", "ns", "wd"), 2)
                       + min(_count(t, "ww", "elw", "rb", "hmc"), 2))),
    Purpose("highpop", "High population / high tech",
            "A big population hub. Needs an Earth-like or water world for a Tier 3 "
            "port, plus bio or geo surfaces for high-tech settlements.",
            eval_highpop_hightech,
            lambda t: _count(t, "elw") * 6 + _count(t, "ww") * 4
            + _count(t, "aw", "gg", "bh", "ns", "wd")),
    Purpose("refinery", "Refinery",
            "Plain rocky and rocky-ice worlds you can land on, for refinery ports and a "
            "Refinery Hub on the ground.",
            eval_refinery,
            lambda t: _count(t, "ri") * 3 + _count(t, "rb") * 2 + _count(t, "hmc", "ib")),
    Purpose("agriculture", "Agriculture",
            "Water worlds and rocky worlds with life on them. Worlds tidally locked to "
            "their star make poor farms.",
            eval_agriculture,
            lambda t: _count(t, "ww") * 4 + _count(t, "rb") * 2 + _count(t, "elw", "hmc")),
    Purpose("extraction", "Extraction / mining",
            "Metal-rich worlds, rings for asteroid bases, volcanic surfaces and healthy "
            "reserves.",
            eval_extraction,
            lambda t: _count(t, "hmc", "mrb") * 2 + _count(t, "gg", "rb")),
    Purpose("tourism", "Tourism",
            "Sights worth flying out for: black holes, neutron stars, white dwarfs and "
            "Earth-like, water or ammonia worlds.",
            eval_tourism,
            lambda t: _count(t, "bh", "ns") * 5 + _count(t, "wd", "elw") * 4
            + _count(t, "ww", "aw") * 3),
    Purpose("exobio", "Exobiology / science",
            "Landable worlds with plenty of life on them, for research settlements and "
            "Scientific Hubs.",
            eval_exobiology,
            lambda t: _count(t, "hmc", "rb", "ib", "ri", "mrb")),
)}

NONE_KEY = "none"
CHOICES = [(NONE_KEY, "None (general meta)")] + [(p.key, p.name) for p in PURPOSES.values()]


def evaluate(key: str, dump: dict) -> PurposeFit | None:
    if key == NONE_KEY or key not in PURPOSES:
        return None
    fit = PURPOSES[key].evaluate(economy.build_model(dump))
    fit.score = round(min(fit.score, 100.0), 1)
    return fit


def prelim_rank(key: str, hit: dict) -> float:
    """Rough rank from a search hit's body list, to pick which candidates
    get a full record fetched. Body count breaks ties."""
    if key not in PURPOSES:
        return float(hit.get("body_count") or 0)
    types = [economy.classify(b.get("type") or "", b.get("subtype") or "")
             for b in hit.get("bodies") or []]
    return PURPOSES[key].prelim(types) * 100 + (hit.get("body_count") or 0)
