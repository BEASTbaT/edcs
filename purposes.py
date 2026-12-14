# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""System-purpose fit: how well a system's bodies support a build goal.

Each purpose scores a system 0-100 from what its bodies can support, and
says whether it meets the purpose's core needs ("fits"). It judges body
potential only: real slot counts and the primary port's position are
unknown until the system is claimed. Ground slots use Raven Colonial's
estimate; orbital slots aren't known at all, so ORBITAL_GUESS extra
orbital links per body are assumed where a purpose uses them.

Most purposes rate a body by the economy it could reach, worked out the
way CMDR Dubior's Advanced Colonization Guide does: the colony port's own
economy plus one strong link per ground slot (and per assumed orbital
slot), each after the body's modifiers (economy.py), capped at 9.99. The
setups each purpose looks for come from that guide and his Supply System
Guide.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Callable

import economy
import features
import sky
from economy import Body, SystemModel

STARISH = economy.STARISH
CAP = 9.99            # an economy's maximum proportion
SETTLEMENT = 0.8      # strong link from a large settlement, hub or T2 installation
ORBITAL_T1 = 0.4      # strong link from a T1 orbital installation
ORBITAL_GUESS = 2     # extra orbital slots assumed per body (unknown until claimed)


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
    role_bodies: list[int] = field(default_factory=list)  # body nums in roles

    def part(self, label: str, pts: float, max_pts: float) -> None:
        pts = max(0.0, min(pts, max_pts))
        self.parts.append((label, round(pts, 1), max_pts))
        self.score += pts

    def check(self, ok: bool, text: str) -> bool:
        self.checks.append((ok, text))
        return ok

    def role(self, m: SystemModel, b: Body, text: str) -> None:
        self.roles.append((_where(m, b), text))
        if b.num not in self.role_bodies:
            self.role_bodies.append(b.num)

    def note(self, text: str) -> None:
        if text and text not in self.notes:
            self.notes.append(text)


@dataclass
class Purpose:
    key: str
    name: str
    blurb: str
    evaluate: Callable[[SystemModel], PurposeFit]
    prelim: Callable[[list[str]], float]  # rough rank from search-hit body types
    prelim_hit: Callable[[dict], float] | None = None   # extra from the hit itself


# --------------------------------------------------------------- helpers --
def reach(b: Body) -> float:
    """Hauling distance factor: full value within 5,000 ls of arrival, half
    by ~50,000 ls."""
    return 1.0 / (1.0 + max(0.0, b.dist_ls - 5000.0) / 45000.0)


def sat(x: float, k: float) -> float:
    """0..1, rising steeply then levelling off (half at k * 0.69). Used
    instead of hard caps so bigger systems keep ranking above smaller ones."""
    return 1.0 - math.exp(-max(x, 0.0) / k)


def slots(b: Body) -> int:
    return max(economy.ground_slots(b), 0)


def _orbit_mates(a: Body, b: Body) -> bool:
    """The same body, a moon and its parent, or a binary pair."""
    if a.num == b.num:
        return True
    if (a.parents and a.parents[0] == b.num) or (b.parents and b.parents[0] == a.num):
        return True
    return bool(a.parents and b.parents and a.parents[0] == b.parents[0]
                and a.parents[0] != 0)


def close(a: Body, b: Body) -> float:
    """1.0 for the same body, a moon and its parent, or a binary pair;
    otherwise falling with the distance between them."""
    if _orbit_mates(a, b):
        return 1.0
    # CMDR Gronkulous's Guide to Hub Building: under 1,000 ls apart is ideal, up to about
    # 5,000 ls is workable. Only distances from arrival are known, so this
    # is a lower bound on the real gap.
    gap = abs(a.dist_ls - b.dist_ls)
    return 1.0 if gap <= 1000 else 2000.0 / (1000.0 + gap)


def potential(m: SystemModel, b: Body, econ: str, orbital: float = 0.0) -> float:
    """The economy a station on ``b`` could reach: the colony port's own
    value, a settlement or hub on every ground slot, and ``orbital``-strength
    links in ORBITAL_GUESS orbital slots."""
    total = economy.port_economy(m, b).values[econ]
    total += slots(b) * economy.link_value(m, b, econ, SETTLEMENT)
    if orbital:
        total += ORBITAL_GUESS * economy.link_value(m, b, econ, orbital)
    return min(total, CAP)


def amount(v: float) -> str:
    """An economy figure for display: '~6.2', or 'at the 9.99 cap'."""
    return "at the 9.99 cap" if v >= CAP - 0.005 else f"~{v:.1f}"


def _where(m: SystemModel, b: Body) -> str:
    n = economy.ground_slots(b)
    bits = [b.label, f"{b.dist_ls:,.0f} ls"]
    if n > 0:
        bits.append(f"~{n} ground slot{'s' if n != 1 else ''}")
    return f"{m.short(b)} ({', '.join(bits)})"


def _traits(m: SystemModel, b: Body) -> str:
    bits = [b.label]
    for flag, word in (("bio", "bio"), ("geo", "geo"), ("terraformable", "terraformable"),
                       ("atmosphere", "atmosphere")):
        if flag in b.features:
            bits.append(word)
    if economy.tidal(m, b):
        bits.append("tidally locked")
    return ", ".join(bits)


def _rank_sites(fit: PurposeFit, m: SystemModel, rated, what: str, role: str,
                good: float) -> None:
    """Standard scoring for 'one strong body' purposes. ``rated`` is
    [(rank value 0..CAP, why, body, economy)], the rank value including
    reach and penalties."""
    rated.sort(key=lambda r: -r[0])
    best = rated[0] if rated else None
    fit.part(f"best {what} body", best[0] / CAP * 60 if best else 0, 60)
    if best:
        fit.role(m, best[2], f"{role}: {best[1]}")
    if len(rated) > 1:
        fit.part(f"second {what} body", rated[1][0] / CAP * 20, 20)
        fit.role(m, rated[1][2], f"Second {what} site: {rated[1][1]}")
    extra = [r for r in rated[2:] if r[0] >= good]
    fit.part(f"{len(extra)} more good {what} site{'s' if len(extra) != 1 else ''}",
             len(extra) * 5, 20)


# ------------------------------------------------------------- refinery --
def refinery_site(m: SystemModel, b: Body) -> tuple[float, str, float]:
    """Refinery from a colony port plus a Refinery Hub on every ground slot.
    Rocky bodies start with refinery (worth about two extra slots on an
    HMC), rocky ice with refinery and industrial. Geo signals add industrial
    and extraction, which take over the port; bio costs little."""
    if b.type not in ("rb", "ri", "hmc", "mrb", "ib") or slots(b) <= 0:
        return 0.0, "", 0.0
    val = raw = potential(m, b, "refinery")
    why = f"{_traits(m, b)}: refinery {amount(val)} with {slots(b)} Refinery Hub" \
          f"{'s' if slots(b) != 1 else ''}"
    if "geo" in b.features:
        val *= 0.5
        why += "; geo signals let industrial and extraction take over"
    elif b.type in ("ri", "ib"):
        val *= 0.85
        why += "; industrial at the port eats some refinery goods"
    return val, why, raw


def eval_refinery(m: SystemModel) -> PurposeFit:
    fit = PurposeFit("refinery")
    rated = []
    for b in m.real_bodies:
        val, why, raw = refinery_site(m, b)
        if val > 0:
            rated.append((val * reach(b), why, b, raw))
    _rank_sites(fit, m, rated, "refinery",
                "Refinery ground port + Refinery Hubs, Coriolis or T3 above", 6.0)
    best = rated[0] if rated else None
    clean = [r for r in rated if "geo" not in r[2].features and r[3] >= 6.0]
    fit.fits = fit.check(bool(clean), "a landable body without geo signals that can reach "
                                      "refinery ~6+ (four Refinery Hubs on a rocky body, "
                                      "five on an HMC)")
    fit.summary = f"{m.short(best[2])}: refinery {amount(best[3])}" if best \
        else "no refinery body"
    return fit


# ---------------------------------------------------------- agriculture --
def farm_site(m: SystemModel, b: Body) -> tuple[float, str, float]:
    """Agriculture from an orbital port, agriculture settlements on the
    ground and space farms in orbit. Needs a body that makes agriculture
    (bio, Earth-like or water world) or is terraformable."""
    pe = economy.port_economy(m, b).values
    if not pe["agriculture"] and "terraformable" not in b.features:
        return 0.0, "", 0.0
    val = raw = potential(m, b, "agriculture", ORBITAL_T1)
    why = f"{_traits(m, b)}: agriculture {amount(val)}"
    if "geo" in b.features:
        val *= 0.85
        why += "; geo adds extraction and industrial, which eat food"
    return val, why, raw


def eval_agriculture(m: SystemModel) -> PurposeFit:
    fit = PurposeFit("agriculture")
    rated = []
    for b in m.real_bodies:
        val, why, raw = farm_site(m, b)
        if val > 0:
            rated.append((val * reach(b), why, b, raw))
    _rank_sites(fit, m, rated, "farm",
                "Farm: orbital port, agriculture settlements and space farms", 4.0)
    # ELWs and water worlds multiply supply through population, so a lower
    # figure still makes a real farm there.
    good = [r for r in rated if not economy.tidal(m, r[2]) and r[2].type not in ("ib", "ri")
            and (r[3] >= 4.0 or (r[2].type in ("elw", "ww") and r[3] >= 3.0))]
    fit.fits = fit.check(bool(good), "a farm body of agriculture ~4+ (~3+ at an ELW or "
                                     "water world) that isn't icy or tidally locked")
    fit.note("Ground agriculture ports currently sell only Odyssey settlement goods, "
             "so build the farm's main port in orbit.")
    fit.summary = f"{m.short(rated[0][2])}: agriculture {amount(rated[0][3])}" if rated \
        else "no farm body"
    return fit


# ----------------------------------------------------------- extraction --
def extraction_site(m: SystemModel, b: Body) -> tuple[float, str, float]:
    """Extraction from a colony port, extraction settlements on the ground
    and mining outposts in orbit. Clean HMCs give the purest economy;
    volcanism adds output but geo adds industrial, which buys gold and
    silver."""
    if not economy.port_economy(m, b).values["extraction"]:
        return 0.0, "", 0.0
    val = raw = potential(m, b, "extraction", ORBITAL_T1)
    why = f"{_traits(m, b)}: extraction {amount(val)}"
    if "geo" in b.features:
        val *= 0.9
        why += "; geo adds industrial, so gold and silver sell for less"
    if b.features & {"rings", "belts"} and b.type in ("hmc", "mrb"):
        why += "; an asteroid base can replace the Coriolis"
    return val, why, raw


def eval_extraction(m: SystemModel) -> PurposeFit:
    fit = PurposeFit("extraction")
    rated = []
    for b in m.real_bodies:
        val, why, raw = extraction_site(m, b)
        if val > 0:
            rated.append((val * reach(b), why, b, raw))
    _rank_sites(fit, m, rated, "extraction",
                "Extraction port, extraction settlements and mining outposts", 8.0)
    fit.fits = fit.check(any(r[3] >= 8.0 for r in rated),
                         "a body that can reach extraction ~8+ (a big clean HMC, or a "
                         "smaller one with volcanism)")
    fit.summary = f"{m.short(rated[0][2])}: extraction {amount(rated[0][3])}" if rated \
        else "no extraction body"
    return fit


# --------------------------------------------------------------- mining --
RING_QUALITY = {"Metallic": 1.0, "Icy": 0.9, "Metal Rich": 0.5, "Rocky": 0.3}
TOP_HOTSPOTS = ("Platinum", "Low Temperature Diamonds", "LowTemperatureDiamond")


def _mineral(name: str) -> str:
    """'LowTemperatureDiamond' -> 'Low Temperature Diamonds'."""
    if name in ("LowTemperatureDiamond", "Low Temperature Diamonds"):
        return "Low Temperature Diamonds"
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)


def _sell_value(m: SystemModel, b: Body, ring_body: Body) -> tuple[float, str]:
    """How good a station on ``b`` is for selling mined goods. Extraction and
    refinery make gold and silver, so their prices are poor there; tourism
    buys platinum and has by far the biggest demand (ELW and water worlds
    most of all), high tech buys the icy-ring minerals."""
    pe = economy.port_economy(m, b).values
    icy = "Icy" in ring_body.ring_types
    if b.num == ring_body.num:
        if icy and pe["hightech"]:
            return 0.7, "Coriolis by the ring itself (icy-ring minerals aren't made by extraction)"
        return 0.0, ""
    if pe["extraction"] or pe["refinery"]:
        return 0.0, ""
    if b.type in ("elw", "ww"):
        return 1.0, f"tourism port over the {b.label} (biggest demand)"
    if pe["tourism"]:
        return 0.8, f"tourism / high-tech port over the {b.label}"
    if pe["hightech"]:
        return 0.6 if icy else 0.5, f"high-tech port over the {b.label}"
    if pe["industrial"]:
        return 0.4, f"industrial port over the {b.label}"
    return 0.0, ""


def eval_mining(m: SystemModel) -> PurposeFit:
    fit = PurposeFit("mining")
    ringed = []
    for b in m.real_bodies:
        q = max((RING_QUALITY.get(t, 0.3) for t in b.ring_types), default=0.0)
        if q:
            hot = sum(n for k, n in b.hotspots.items() if k in TOP_HOTSPOTS)
            ringed.append((q * reach(b) + (0.2 if hot else 0.0), hot, b))
    ringed.sort(key=lambda r: -r[0])
    best = ringed[0] if ringed else None
    fit.part("best ring for mining", min(best[0], 1.0) * 35 if best else 0, 35)
    if best:
        rb = best[2]
        hs = ", ".join(f"{n} {_mineral(k)}"
                       for k, n in sorted(rb.hotspots.items(), key=lambda kv: -kv[1]))
        fit.role(m, rb, f"{' + '.join(rb.ring_types)} rings"
                        + (f"; hotspots: {hs}" if hs else "; hotspots not mapped yet"))
    good = [r for r in ringed[1:] if r[2].ring_types and
            any(t in ("Metallic", "Icy") for t in r[2].ring_types)]
    fit.part(f"{len(good)} more metallic or icy ringed bod{'ies' if len(good) != 1 else 'y'}",
             sat(len(good), 2) * 10, 10)
    fit.part("mapped platinum or LTD hotspots", 15 if best and best[1] else 0, 15)

    sell = None
    if best:
        opts = []
        for b in m.real_bodies:
            v, why = _sell_value(m, b, best[2])
            if v:
                opts.append((v * close(b, best[2]), why, b))
        opts.sort(key=lambda r: -r[0])
        sell = opts[0] if opts else None
    fit.part("somewhere close to sell what you mine", sell[0] * 30 if sell else 0, 30)
    if sell:
        fit.role(m, sell[2], f"Sell station: {sell[1]}")
    fit.part("ring close to arrival",
             10 * 5000 / (5000 + best[2].dist_ls) if best else 0, 10)
    has_ring = bool(best) and any(t in ("Metallic", "Icy") for t in best[2].ring_types)
    ok_ring = fit.check(has_ring, "metallic or icy rings (platinum or LTDs)")
    ok_sell = fit.check(bool(sell) and sell[0] >= 0.4,
                        "a body for a non-extraction station to sell to")
    fit.fits = ok_ring and ok_sell
    fit.note("Hotspots only show up once someone has mapped the rings; check them "
             "in-game before you commit.")
    fit.summary = (f"{m.short(best[2])} {'/'.join(best[2].ring_types)}"
                   + (f", sell at {m.short(sell[2])}" if sell else "")) if best else "no rings"
    return fit


# ------------------------------------------------------------ high tech --
def hightech_site(m: SystemModel, b: Body) -> tuple[float, str, float]:
    """High tech from high-tech settlements on the ground (0.8 each, +0.4
    for bio and +0.4 for geo) and T2 high-tech installations in orbit. Bodies
    with both bio and geo and many slots reach the cap; ELWs start with high
    tech but are known for weak output, as agriculture, military and tourism
    share the port."""
    pe = economy.port_economy(m, b).values
    if not pe["hightech"] and slots(b) <= 0:
        return 0.0, "", 0.0
    val = raw = potential(m, b, "hightech", SETTLEMENT)
    why = f"{_traits(m, b)}: high tech {amount(val)}"
    if b.type == "elw":
        val *= 0.6
        why += "; ELWs make few structural regulators (other economies share the port)"
    return val, why, raw


def eval_hightech(m: SystemModel) -> PurposeFit:
    fit = PurposeFit("hightech")
    rated = []
    for b in m.real_bodies:
        val, why, raw = hightech_site(m, b)
        if val > 0:
            rated.append((val * reach(b), why, b, raw))
    _rank_sites(fit, m, rated, "high-tech",
                "High-tech settlements and a Scientific Hub, T2 high-tech installation "
                "above", 8.0)
    fit.fits = fit.check(any(r[3] >= 8.0 and r[2].type != "elw" for r in rated),
                         "a body that can reach high tech ~8+ (best: many slots with "
                         "bio and geo signals)")
    fit.summary = f"{m.short(rated[0][2])}: high tech {amount(rated[0][3])}" if rated \
        else "no high-tech body"
    return fit


# ------------------------------------------------------ high population --
# T3 orbital population ceiling by body, in millions (Mechan's research,
# quoted in Dubior's guide). Other bodies reach a little over 100 million.
T3_POPULATION_M = {"elw": 3100, "ww": 1825}


def eval_highpop(m: SystemModel) -> PurposeFit:
    fit = PurposeFit("highpop")
    pop_bodies = sorted((b for b in m.real_bodies if b.type in T3_POPULATION_M),
                        key=lambda b: -T3_POPULATION_M[b.type] * reach(b))
    if pop_bodies:
        top = pop_bodies[0]
        fit.part(f"Tier 3 at the {top.label}: ~{T3_POPULATION_M[top.type]:,}m population",
                 T3_POPULATION_M[top.type] / 3100 * 60 * reach(top), 60)
        fit.role(m, top, f"Tier 3 starport (population ceiling "
                         f"~{T3_POPULATION_M[top.type]:,}m)")
        if len(pop_bodies) > 1:
            second = pop_bodies[1]
            fit.part("second ELW / water world for another big T3",
                     T3_POPULATION_M[second.type] / 3100 * 25 * reach(second), 25)
            fit.role(m, second, "Second Tier 3 starport")
        fit.part(f"{max(len(pop_bodies) - 2, 0)} more ELW / water worlds",
                 max(len(pop_bodies) - 2, 0) * 7.5, 15)
    else:
        fit.part("no ELW or water world for a big Tier 3 population", 0, 60)
    fit.fits = fit.check(bool(pop_bodies), "an ELW or water world for a high-population Tier 3")
    fit.note("The population bonus only goes to the first big station at each ELW or "
             "water world, and a Dodec built after an Orbis or Ocellus there misses it.")
    fit.summary = (f"{pop_bodies[0].label} T3" + (f" + {len(pop_bodies) - 1} more"
                                                  if len(pop_bodies) > 1 else "")) \
        if pop_bodies else "no ELW/WW"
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
    fit.part("strongest tourism port", (scored[0][0] / 2.6) * 25 if scored else 0, 25)
    for v, b in scored[:3]:
        fit.role(m, b, f"Tourism port: {economy.port_economy(m, b).summary()}")
    fit.part(f"{len(scored)} tourism-capable bodies", sat(len(scored), 3) * 15, 15)
    anomalies = [b for b in m.real_bodies if b.type in ("bh", "ns", "wd")]
    fit.part("black holes / neutron stars / white dwarfs (+0.4 tourism each kind)",
             len({b.type for b in anomalies}) * 8 + len(anomalies) * 2, 20)
    show = {"elw": 10, "ww": 6, "aw": 6}
    showpieces = [b for b in m.real_bodies if b.type in show]
    fit.part("ELW / water / ammonia worlds", sum(show[b.type] for b in showpieces), 20)
    sights = [b for b in m.real_bodies if slots(b) > 0 and b.features & {"bio", "geo"}]
    both = sum(1 for b in sights if {"bio", "geo"} <= b.features)
    fit.part(f"{len(sights)} landable bio/geo bodies for tourist settlements "
             f"({both} with both)", sat(len(sights) + both, 4) * 20, 20)
    fit.fits = fit.check(bool(scored), "a body that gives a port tourism")
    fit.summary = ", ".join(sorted({b.label for _, b in scored[:3]})) or "no tourism body"
    return fit


# ------------------------------------------------- construction supply --
# The dedicated supply-system setups from CMDR Dubior's Supply System Guide
# (section 2.B). Every setup needs a clean refinery body (refinery and
# industrial on a rocky, HMC, icy or rocky-ice body without geo signals);
# they differ in where high tech and agriculture come from and in how many
# stations it takes. Each suits different plans, so the best match is ranked
# and the other matches are listed with when the guide prefers them.
# Slot needs are the guide's solo-hauling minimums. Orbital slots aren't
# known before claiming, so one per body is assumed.
SUPPLY_ANCHORS = ("rb", "ri", "hmc", "mrb", "ib")
SUPPLY_FULL = 8.0   # refinery at which a supply body gets full marks (group hauling)
# Ground slots a clean body needs to carry refinery + industrial: an HMC or
# icy body is worth a rocky one with one fewer slot, rocky ice one more.
REFINERY_SLOTS = {"rb": 2, "hmc": 3, "mrb": 3, "ib": 3, "ri": 1}
SUPPLY_TIERS = {"ideal": 40.0, "typical": 30.0, "situational": 22.0, "last resort": 8.0}
ALL_FOUR = frozenset({"refinery", "industrial", "hightech", "agriculture"})


@dataclass
class Setup:
    name: str
    tier: str
    anchor: Body                     # the refinery body
    bodies: list[Body]               # every body you'd load from
    roles: list[tuple[Body, str]]
    when: str                        # when the guide prefers it
    covers: frozenset = ALL_FOUR
    caveat: str = ""
    score: float = 0.0
    parts: list[tuple[str, float, float]] = field(default_factory=list)


def _clean(b: Body) -> bool:
    return b.type in SUPPLY_ANCHORS and "geo" not in b.features


def _nearest(a: Body, cands: list[Body]) -> Body | None:
    return max(cands, key=lambda p: (close(a, p), -p.dist_ls)) if cands else None


def _port(b: Body) -> str:
    return "colony ground port" if b.type in ("ib", "ri") else "industrial ground port"


def _second_hmc_or_icy(m: SystemModel, p: Body) -> bool:
    """The guide's industrial + agriculture partner for an HMC refinery."""
    locked = economy.tidal(m, p)
    if p.type in ("hmc", "mrb"):
        need = 2 if "bio" in p.features and not locked else 6 if locked else 4
        return slots(p) >= need
    if p.type == "ib":
        return (not locked and "geo" not in p.features
                and slots(p) >= (2 if "bio" in p.features else 3))
    return False


def _bio_partner(m: SystemModel, p: Body) -> bool:
    """A body with bio that can carry high tech + agriculture: two ground
    slots, plus one for each of geo, icy and tidally locked."""
    if "bio" not in p.features or slots(p) <= 0:
        return False
    extra = (("geo" in p.features) + (p.type in ("ib", "ri"))
             + bool(economy.tidal(m, p)))
    return slots(p) >= 2 + extra


def supply_setups(m: SystemModel) -> list[Setup]:
    """Every guide setup the system's bodies allow, best first."""
    bodies = m.real_bodies
    land = [b for b in bodies if slots(b) > 0]
    elws = [b for b in bodies if b.type == "elw"]
    wws = [b for b in bodies if b.type == "ww"]
    ggs = [b for b in bodies if b.type in ("gg", "wg") and "rings" not in b.features]
    out: list[Setup] = []
    for a in bodies:
        if not _clean(a) or slots(a) <= 0:
            continue
        others = [p for p in bodies if p.num != a.num]
        ref_ind = (a, f"Refinery + industrial: {_port(a)} and Refinery Hubs, "
                      "Coriolis or T3 above")
        ref_agri = (a, "Refinery + agriculture (bio): colony ground port and Refinery "
                       "Hubs, Coriolis or T3 above")
        if slots(a) >= REFINERY_SLOTS[a.type]:
            e = _nearest(a, elws)
            if e:
                out.append(Setup(
                    "Earth-like world + refinery body", "ideal", a, [a, e],
                    [ref_ind, (e, "High tech + agriculture: T2 or T3 over the Earth-like world")],
                    "best if you want a big station over the ELW anyway"))
            if a.type == "rb" and "bio" in a.features and slots(a) >= 4:
                out.append(Setup(
                    "Single large rocky with bio", "ideal", a, [a],
                    [(a, "Refinery + agriculture (bio): Coriolis or T3 above"),
                     (a, "Industrial and scientific ground ports, Refinery Hubs on "
                         "the other slots")],
                    "best for loading carriers; less handy without one"))
            b2 = _nearest(a, [p for p in others if _bio_partner(m, p)])
            if b2:
                out.append(Setup(
                    "Refinery body + body with bio", "typical", a, [a, b2],
                    [ref_ind, (b2, "High tech + agriculture (bio): high-tech builds, "
                                   "T2 or T3 above")],
                    "a common layout; an ELW in place of the bio body would be better"))
        if (("bio" in a.features and (a.type == "rb" and slots(a) >= 2
                                      or a.type in ("hmc", "mrb") and slots(a) >= 4))
                or (a.type == "rb" and slots(a) >= 3)):
            g = _nearest(a, [p for p in land if p.num != a.num])
            if g:
                out.append(Setup(
                    "Refinery body + second ground port", "ideal", a, [a, g],
                    [ref_agri if "bio" in a.features else
                     (a, "Refinery + agriculture: colony ground port, Refinery Hubs and a "
                         "space farm, Coriolis or T3 above"),
                     (g, "Industrial + high tech: industrial ground port, relay above")],
                    "least hauling to build and the best refinery prices; industrial "
                    "and high-tech goods are a short flight away"))
        if a.type in ("hmc", "mrb") and slots(a) >= 3:
            s = _nearest(a, [p for p in others if _second_hmc_or_icy(m, p)])
            if s:
                out.append(Setup(
                    "HMC + HMC or icy body", "typical", a, [a, s],
                    [(a, "Refinery + high tech: scientific ground port and Refinery "
                         "Hubs, Coriolis or T3 above"),
                     (s, f"Industrial + agriculture: {_port(s)} and agriculture "
                         "settlements, Coriolis or T3 above")],
                    "works without a good rocky body; needs a second Coriolis"))
        if a.type == "rb" and slots(a) >= 2:
            gg = _nearest(a, ggs)
            if gg:
                out.append(Setup(
                    "Rocky body + ringless gas giant", "typical", a, [a, gg],
                    [ref_agri if "bio" in a.features else
                     (a, "Refinery + agriculture: colony ground port, Refinery Hub and "
                         "space farms, Coriolis above"),
                     (gg, "Industrial + high tech: Coriolis over the gas giant, T2 "
                          "high-tech installations")],
                    "the fewest constructions",
                    caveat="no muon imagers or emergency power cells, and short on "
                           "structural regulators"))
        if a.type in ("hmc", "mrb", "ib", "ri") and slots(a) >= 5:
            w = _nearest(a, wws)
            g = _nearest(w, [p for p in land if p.num != a.num]) if w else None
            if w and g:
                out.append(Setup(
                    "Water world + refinery body", "situational", a, [a, w, g],
                    [ref_ind,
                     (w, "Refinery + agriculture + tourism: Coriolis or T3 over the "
                         "water world"),
                     (g, "High tech: scientific ground port")],
                    "worth it if you're building a big station at the water world anyway"))
        if a.type == "rb" or slots(a) >= 2:
            out.append(Setup(
                "Lone refinery body", "last resort", a, [a],
                [(a, f"Refinery + industrial: {_port(a)}, Coriolis above, industrial "
                     "outpost in orbit")],
                "the bare minimum", covers=frozenset({"refinery", "industrial", "hightech"}),
                caveat="no agriculture, little high tech or industrial"))
    for s in out:
        _score_setup(m, s)
    out.sort(key=lambda s: -s.score)
    return out


def _score_setup(m: SystemModel, s: Setup) -> None:
    a = s.anchor
    val = potential(m, a, "refinery")
    if a.type == "ri":   # refinery and industrial from the start: one slot's worth
        val = min(val + SETTLEMENT + 0.4, CAP)
    places = list({b.num: b for b in s.bodies}.values())
    paired = [(x, y) for x in places for y in places if x.num < y.num]
    near = min((close(x, y) for x, y in paired), default=1.0)
    # Moons, parents and binary partners count as next to each other.
    gap = max((abs(x.dist_ls - y.dist_ls) for x, y in paired
               if not _orbit_mates(x, y)), default=0.0)
    parts = [
        (f"{s.name} ({s.tier} setup)", SUPPLY_TIERS[s.tier], 40),
        (f"refinery body output (refinery {amount(val)})",
         25 * min(val / SUPPLY_FULL, 1.0) * reach(a), 25),
        ("one place to load" if len(places) == 1 else
         "stations next to each other" if gap < 1 else
         f"stations ~{gap:,.0f} ls apart", 15 * near, 15),
        (f"{len(places)} bod{'y' if len(places) == 1 else 'ies'} to load from",
         10 * {1: 1.0, 2: 0.6}.get(len(places), 0.4), 10),
        (f"near arrival ({a.dist_ls:,.0f} ls)", 10 * 2000 / (2000 + a.dist_ls), 10),
    ]
    s.parts = parts
    s.score = sum(p for _l, p, _m in parts)


def eval_supply(m: SystemModel) -> PurposeFit:
    fit = PurposeFit("supply")
    setups = supply_setups(m)
    if not setups:
        fit.part("refinery + industrial body", 0, 40)
        fit.check(False, "a landable body without geo signals for refinery and industrial "
                         "(rocky, rocky ice, HMC or icy)")
        fit.summary = "no refinery body"
        return fit
    best = setups[0]
    for label, pts, max_pts in best.parts:
        fit.part(label, pts, max_pts)
    for b, text in best.roles:
        fit.role(m, b, text)
    fit.check(True, f"matches the “{best.name}” supply setup ({best.tier}): "
                    f"{best.when}")
    ok_h = fit.check("hightech" in best.covers, "high tech covered (computer components, "
                                                "structural regulators)")
    ok_g = fit.check("agriculture" in best.covers, "agriculture covered (food cartridges, "
                                                   "in orbit)")
    fit.fits = ok_h and ok_g and best.tier != "last resort"
    if best.caveat:
        fit.note(f"Missing with this setup: {best.caveat}.")
    shown = {best.name}
    for s in setups[1:]:
        if s.name in shown or len(shown) > 3 or s.tier == "last resort":
            continue
        shown.add(s.name)
        where = " + ".join(dict.fromkeys(m.short(b) for b in s.bodies))
        fit.note(f"Also possible: {s.name} on {where} ({s.tier}), {s.when}.")
    if len(shown) > 1:
        fit.note("Which setup is best depends on your plans (solo or group hauling, or a "
                 "big station you already want at an ELW or water world), so weigh the "
                 "alternatives before you commit.")
    spare = [b for b in m.real_bodies if b.num != best.anchor.num and _clean(b)
             and potential(m, b, "refinery") >= 6.0]
    if spare:
        fit.note(f"Room for a second refinery body ({m.short(spare[0])}) if a large group "
                 "needs more carrier parking.")
    places = list(dict.fromkeys(m.short(b) for b in best.bodies))
    fit.summary = f"all on {places[0]}" if len(places) == 1 else " + ".join(places)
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
        fit.role(m, b, f"{b.bio} bio / {b.geo} geo signals: research settlement, "
                       "Scientific Hub")
    fit.fits = fit.check(bio >= 3, "3+ biological signals on landable bodies")
    if all_bio and not bio:
        fit.note(f"{all_bio} bio signals, but not on bodies with estimated ground slots.")
    fit.summary = f"{bio} bio on {len(bio_bodies)} landable bodies"
    return fit


# ------------------------------------------------------ scenic home base --
# A landable body for your main port with the best view from its surface,
# using the same geometry as the sights (features.surface_views). Points per
# thing seen; a planet, binary partner or star scores by how much sky it
# fills. Galaxy-wide rarity sets the order: rings seen from inside or above
# and stellar remnants are rarer than a big gas giant overhead. The sky behind
# the system (a nearby nebula, the galactic core, height above the galactic
# plane: sky.py) is the same from every body, so it scores once.
SCENIC_POINTS = {"inside_rings": 20, "rings_above": 15, "own_rings": 10, "pink": 10,
                 "skims": 5, "life": 4}
SCENIC_WORLDS = {"Earth-like world": 15, "Water world": 10, "Ammonia world": 10}
SCENIC_EXOTIC = {"black hole": 15, "neutron star": 10, "white dwarf": 8}
SCENIC_FIXED = 5         # a planet that never moves in the sky
SCENIC_GOOD = 20.0       # a view score this high is worth building at (a 30° locked planet)
SCENIC_BEST = 45.0       # view score that earns full marks for the best site
SCENIC_SKY = 20.0        # points for the sky behind the system (sky.backdrop)
SCENIC_BIG_SKY = 0.75    # backdrop this strong passes on its own: well inside a nebula's region


def _view_points(v: features.View) -> float:
    if v.kind in ("planet", "partner"):
        pts = min(v.deg, 60.0) / 60.0 * 30 + SCENIC_WORLDS.get(v.what, 0)
        return pts + (SCENIC_FIXED if v.fixed and v.deg >= features.FIXED_VIEW_DEG else 0)
    if v.kind == "star":
        return min(v.deg, 40.0) / 40.0 * 20
    if v.kind == "exotic":
        return SCENIC_EXOTIC.get(v.what, 0)
    if v.kind == "air":
        return 8 if v.what in features.OXYGEN_OR_WATER else 4
    return SCENIC_POINTS.get(v.kind, 0)


def scenic_site(m: SystemModel, b: Body, views: list[features.View]) -> tuple[float, str]:
    """(view score including reach, what can be seen) for a port on ``b``."""
    pts = sum(_view_points(v) for v in views)
    return pts * reach(b), "; ".join(v.text for v in views)


def eval_scenic(m: SystemModel) -> PurposeFit:
    fit = PurposeFit("scenic")
    ctx = features._System(m.raw)
    rated = []
    for raw in m.raw:
        b = m.bynum.get(raw.get("bodyId"))
        if b is None or slots(b) <= 0:
            continue
        views = features.surface_views(raw, ctx)
        if views:
            score, text = scenic_site(m, b, views)
            rated.append((score, text, b, views))
    rated.sort(key=lambda r: (-r[0], -slots(r[2])))
    best = rated[0] if rated else None
    fit.part("best view from a port site", best[0] / SCENIC_BEST * 50 if best else 0, 50)
    if best:
        fit.role(m, best[2], f"Home base: {best[1]}")
        if any(v.kind == "planet" and not v.fixed and v.deg >= features.FIXED_VIEW_DEG
               for v in best[3]):
            fit.note(f"{m.short(best[2])} isn't tidally locked, so its planet rises and "
                     "sets rather than hanging in one place.")
    if len(rated) > 1:
        fit.part("second view site", rated[1][0] / SCENIC_BEST * 10, 10)
        fit.role(m, rated[1][2], f"Second view: {rated[1][1]}")
    backdrop = sky.backdrop(m.coords)
    fit.part("sky: " + ("; ".join(b.text for b in backdrop[:2]) if backdrop
                        else "no nebula or galaxy view"),
             sum(b.size for b in backdrop) * SCENIC_SKY, SCENIC_SKY)
    sights = features.notable(m.name, m.raw)
    fit.part(f"{len(sights)} notable sight{'s' if len(sights) != 1 else ''} in the system",
             sat(len(sights), 3) * 12, 12)
    if best:
        fit.part(f"~{slots(best[2])} ground slots at the home base", slots(best[2]) / 7 * 8, 8)
    big_sky = bool(backdrop) and backdrop[0].size >= SCENIC_BIG_SKY
    fit.fits = fit.check(bool(best) and (best[0] >= SCENIC_GOOD or big_sky),
                         "a landable port site with a striking view or sky")
    if best:
        fit.summary = f"{m.short(best[2])}: {best[3][0].text}"
        if big_sky:
            fit.summary += f"; {backdrop[0].text}"
    else:
        fit.summary = "no view site"
    return fit


# ------------------------------------------------------------- registry --
def _count(types: list[str], *codes: str) -> int:
    return sum(1 for t in types if t in codes)


PURPOSES: dict[str, Purpose] = {p.key: p for p in (
    Purpose("supply", "Construction supply",
            "Everything colonisation needs from as few stations as possible, matched "
            "against proven supply setups (a large rocky world with life, an "
            "ELW with a refinery body, and more). Lists the other setups that would work.",
            eval_supply,
            lambda t: (min(_count(t, "rb", "hmc", "ri", "ib"), 2) * 2
                       + min(_count(t, "elw"), 1) * 3 + min(_count(t, "ww", "gg"), 1))),
    Purpose("refinery", "Refinery",
            "Big landable bodies without geological signals, with room for many "
            "Refinery Hubs. Large HMCs often beat small rocky ones; life is fine.",
            eval_refinery,
            lambda t: _count(t, "rb", "hmc", "ri") * 2 + _count(t, "ib")),
    Purpose("hightech", "High tech",
            "Landable bodies with both biological and geological signals and many "
            "slots, or ammonia worlds and stellar remnants. ELWs make little high tech.",
            eval_hightech,
            lambda t: _count(t, "hmc", "rb", "ib", "ri") + _count(t, "aw", "ns", "wd", "bh") * 2),
    Purpose("agriculture", "Agriculture",
            "Terraformable worlds and worlds with life, water worlds and ELWs, none "
            "of them icy or tidally locked.",
            eval_agriculture,
            lambda t: _count(t, "ww") * 4 + _count(t, "elw") * 3 + _count(t, "rb", "hmc") * 2),
    Purpose("extraction", "Extraction",
            "High metal content worlds with plenty of room, or ones with volcanism, "
            "for an extraction economy.",
            eval_extraction,
            lambda t: _count(t, "hmc", "mrb") * 3 + _count(t, "gg", "rb")),
    Purpose("mining", "Mining",
            "Metallic or icy rings to mine, with a tourism or high-tech station nearby "
            "to sell to (extraction stations pay poorly for minerals).",
            eval_mining,
            lambda t: _count(t, "gg") * 2 + _count(t, "elw", "ww") * 2
            + _count(t, "hmc", "mrb", "rb", "ib")),
    Purpose("highpop", "High population",
            "A big population hub: a Tier 3 port at an Earth-like or water world.",
            eval_highpop,
            lambda t: _count(t, "elw") * 6 + _count(t, "ww") * 4),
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
    Purpose("scenic", f"Scenic home base {features.WIP}",
            "A landable port site with a view: a planet filling the sky, rings seen "
            "from inside or above, a huge or exotic star, an Earth-like world overhead. "
            "Other sights in the system count too.",
            eval_scenic,
            lambda t: (min(_count(t, "gg"), 3) * 2 + _count(t, "elw") * 4
                       + _count(t, "ww", "aw", "bh", "ns") * 3 + _count(t, "wd")
                       + min(_count(t, "hmc", "rb", "ib", "ri", "mrb"), 6)),
            lambda hit: sum(b.size for b in sky.backdrop(hit)) * 8),
)}

NONE_KEY = "none"
CHOICES = [(NONE_KEY, "None (general meta)")] + [(p.key, p.name) for p in PURPOSES.values()]


def evaluate(key: str, dump: dict) -> PurposeFit | None:
    if key == NONE_KEY or key not in PURPOSES:
        return None
    m = economy.build_model(dump)
    fit = PURPOSES[key].evaluate(m)
    fit.score = round(min(fit.score, 100.0), 1)
    for num in fit.role_bodies:
        b = m.bynum.get(num)
        if b is not None:
            note = economy.raven_note(m, b)
            if note:
                fit.note(f"{m.short(b)}: {note}")
    return fit


def prelim_rank(key: str, hit: dict) -> float:
    """Rough rank from a search hit's body list, to pick which candidates
    get a full record fetched. Body count breaks ties."""
    if key not in PURPOSES:
        return float(hit.get("body_count") or 0)
    types = [economy.classify(b.get("type") or "", b.get("subtype") or "")
             for b in hit.get("bodies") or []]
    p = PURPOSES[key]
    extra = p.prelim_hit(hit) if p.prelim_hit else 0.0
    return (p.prelim(types) + extra) * 100 + (hit.get("body_count") or 0)
