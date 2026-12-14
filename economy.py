# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Body model and colony-port economies.

Turns a full Spansh system record into Raven Colonial's body model (type
codes, feature flags, parent chains with barycentres) and computes:

  * port_economy(): the economies a colony-type port inherits from the body
    it is built on, plus the strong-link modifiers. The rules follow CMDR
    Dubior's "ED Colonization Economic Effects" sheet, which goes with his
    Advanced Colonization Guide: modifiers stack additively and the result
    never drops below 0.1.
  * link_value(): what one strong link (a settlement, hub or installation)
    adds to an economy on a given body, with the same modifiers.
  * ground_slots(): Raven Colonial's estimate of a body's surface slots
    (real counts are only visible in-game). The guide uses the same formula.

Raven Colonial is what most players plan in, and it differs from the guide
in a few rules. raven_port_economy() mirrors Raven's current rules (its
site bundle as of 2026-12-07) so the app can say where and why the two
disagree:

  * Rocky ice: the guide applies the agriculture penalty for icy bodies to
    rocky ice too; Raven doesn't.
  * Icy and tidally locked: the guide stacks both -0.4 penalties; Raven
    applies one.
  * Tidal lock: the guide only penalises a body locked to a star, or a
    binary pair locked to each other while orbiting a star. Raven also
    penalises a locked body whose binary partner isn't locked, and a moon
    locked to a locked planet. In game, a water world locked to a gas giant
    that isn't locked back showed no penalty (Synuefe OU-M d8-19,
    2026-11-16), which agrees with the guide.
  * High tech and tourism on a colony port: the guide adds 0.4 for bio and
    0.4 for geo; Raven adds 0.4 for either.
"""

from __future__ import annotations

from dataclasses import dataclass, field

ECONOMIES = ("agriculture", "extraction", "hightech", "industrial", "military",
             "refinery", "terraforming", "tourism")
STARISH = {"bh", "ns", "wd", "st"}

TYPE_LABELS = {
    "bh": "black hole", "ns": "neutron star", "wd": "white dwarf", "st": "star",
    "aw": "ammonia world", "elw": "Earth-like world", "gg": "gas giant",
    "hmc": "high metal content", "ib": "icy body", "mrb": "metal-rich body",
    "rb": "rocky body", "ri": "rocky ice world", "wg": "water giant",
    "ww": "water world", "ac": "asteroid cluster", "bc": "barycentre", "un": "unknown",
}

_PLANET_TYPES = {
    "Earth-like world": "elw",
    "Water world": "ww",
    "Ammonia world": "aw",
    "High metal content world": "hmc",
    "Metal-rich body": "mrb",
    "Metal rich body": "mrb",
    "Rocky body": "rb",
    "Rocky Ice world": "ri",
    "Rocky ice world": "ri",
    "Icy body": "ib",
    "Water giant": "wg",
    "Water giant with life": "wg",
}


def classify(body_type: str, subtype: str) -> str:
    """Raven type code for a Spansh body ``type``/``subType`` pair."""
    sub = subtype or ""
    if body_type == "Barycentre":
        return "bc"
    if body_type == "Star":
        if "Black Hole" in sub:
            return "bh"
        if "Neutron" in sub:
            return "ns"
        if "White Dwarf" in sub:
            return "wd"
        return "st"
    if sub in _PLANET_TYPES:
        return _PLANET_TYPES[sub]
    if "gas giant" in sub.lower():
        return "gg"
    return "un"


@dataclass
class Body:
    num: int
    name: str
    type: str
    subtype: str = ""
    features: set[str] = field(default_factory=set)
    parents: list[int] = field(default_factory=list)  # nearest first
    dist_ls: float = 0.0
    radius_km: float = -1.0
    gravity: float = -1.0
    temp_k: float = -1.0
    bio: int = 0
    geo: int = 0
    ring_types: list[str] = field(default_factory=list)
    hotspots: dict[str, int] = field(default_factory=dict)  # mapped rings only

    @property
    def label(self) -> str:
        return TYPE_LABELS.get(self.type, self.type)


@dataclass
class SystemModel:
    name: str
    bodies: list[Body]
    reserve: str = ""        # pristine / major / common / low / depleted / "" unknown
    raw: list[dict] = field(default_factory=list)   # the record's bodies, as Spansh gives them
    coords: dict = field(default_factory=dict)       # the system's x, y, z

    def __post_init__(self) -> None:
        self.bynum = {b.num: b for b in self.bodies}

    def short(self, body: Body) -> str:
        """Body name without the system prefix ("HIP 96256 A 4" -> "A 4")."""
        if body.name.startswith(self.name):
            return body.name[len(self.name):].strip() or body.name
        return body.name

    @property
    def real_bodies(self) -> list[Body]:
        return [b for b in self.bodies if b.type != "bc"]


def _parent_nums(parents) -> list[int]:
    out = []
    for p in parents or []:
        for _kind, num in p.items():
            out.append(int(num))
    return out


def _hotspots(rings: list[dict]) -> dict[str, int]:
    """Hotspot counts over a body's rings, where they have been mapped."""
    out: dict[str, int] = {}
    for r in rings:
        sigs = (r.get("signals") or {}).get("signals") or {}
        for name, n in sigs.items():
            out[name] = out.get(name, 0) + int(n or 0)
    return out


def build_model(dump: dict) -> SystemModel:
    """Raven-style model from a Spansh /api/dump system record."""
    bodies: list[Body] = []
    barycentres: dict[int, list[int]] = {}
    reserves: list[str] = []

    for b in dump.get("bodies", []):
        kind = b.get("type") or ""
        code = classify(kind, b.get("subType") or "")
        feats: set[str] = set()
        if b.get("rotationalPeriodTidallyLocked"):
            feats.add("tidal")
        if b.get("isLandable"):
            feats.add("landable")
        volc = b.get("volcanismType") or ""
        if volc and volc.lower() != "no volcanism":
            feats.add("volcanism")
        atmo = b.get("atmosphereType") or ""
        if atmo and atmo.lower() not in ("no atmosphere", "none"):
            feats.add("atmosphere")
        terra = (b.get("terraformingState") or "").lower()
        if terra in ("candidate for terraforming", "terraformable", "terraforming"):
            feats.add("terraformable")
        if b.get("rings"):
            feats.add("rings")
        if b.get("belts"):
            feats.add("belts")  # a star's asteroid belt counts as a ring
        sigs = (b.get("signals") or {}).get("signals") or {}
        bio = sum(v for k, v in sigs.items() if "Biological" in k)
        geo = sum(v for k, v in sigs.items() if "Geological" in k)
        if bio:
            feats.add("bio")
        if geo:
            feats.add("geo")
        if b.get("reserveLevel"):
            reserves.append(b["reserveLevel"].lower())

        parents = _parent_nums(b.get("parents"))
        bodies.append(Body(
            num=int(b.get("bodyId", -1)), name=b.get("name", "?"), type=code,
            subtype=b.get("subType") or "", features=feats, parents=parents,
            dist_ls=b.get("distanceToArrival") or 0.0,
            radius_km=b.get("radius") if b.get("radius") is not None else -1.0,
            gravity=b.get("gravity") if b.get("gravity") is not None else -1.0,
            temp_k=(b.get("surfaceTemperature")
                    if b.get("surfaceTemperature") is not None else -1.0),
            bio=bio, geo=geo,
            ring_types=[r.get("type") or "?" for r in b.get("rings") or []],
            hotspots=_hotspots(b.get("rings") or []),
        ))
        # Spansh lists barycentres only as {"Null": id} parent entries;
        # rebuild them with their own parent chain (the rest of this chain).
        for i, p in enumerate(b.get("parents") or []):
            if "Null" in p and int(p["Null"]) not in barycentres:
                barycentres[int(p["Null"])] = parents[i + 1:]

    # Spansh usually lists barycentres as bodies too; fill in any it skipped.
    # The root barycentre (0) is left out, as Raven does: with it, a planet
    # orbiting a binary star pair would count as star-locked.
    known = {b.num for b in bodies}
    for num, chain in barycentres.items():
        if num not in known and num != 0:
            bodies.append(Body(num=num, name=f"barycentre {num}", type="bc",
                               parents=chain))
    bodies.sort(key=lambda b: b.num)

    # Reserve level is a system property; take the one any ringed body
    # reports. Unknown counts as pristine, as Raven does: almost every
    # uncolonised system is pristine.
    reserve = reserves[0] if reserves else "pristine"
    return SystemModel(name=dump.get("name", ""), bodies=bodies, reserve=reserve,
                       raw=list(dump.get("bodies", [])), coords=dump.get("coords") or {})


def _children(m: SystemModel, parent: Body) -> list[Body]:
    return [b for b in m.bodies if b.parents and b.parents[0] == parent.num]


def tidal(m: SystemModel, body: Body) -> bool:
    """Does the body take the agriculture tidal-lock penalty?

    Per the guide: locked to a star, or in a binary/trinary whose members
    are all locked to each other and which orbits a star. A body locked to
    a planet (even a locked one) takes no penalty."""
    if "tidal" not in body.features or not body.parents:
        return False
    parent = m.bynum.get(body.parents[0])
    if parent is None:
        return False
    if parent.type in STARISH:
        return True
    if parent.type != "bc":
        return False
    partners = [k for k in _children(m, parent) if k.num != body.num]
    if not partners:
        return False
    if any(p.type in STARISH for p in partners):
        return True
    if all("tidal" in p.features for p in partners):
        nxt = m.bynum.get(body.parents[1]) if len(body.parents) > 1 else None
        return nxt is not None and nxt.type in STARISH
    return False


@dataclass
class PortEconomy:
    values: dict[str, float]
    audit: list[tuple[str, float, str]]

    def ranked(self) -> list[tuple[str, float]]:
        return sorted(((k, v) for k, v in self.values.items() if v > 0),
                      key=lambda kv: -kv[1])

    def top_two(self) -> set[str]:
        """The two strongest economies: their supply is protected from being
        consumed by other economies at the port. The game's order for equal
        strengths is unknown, so ties with second place are all included."""
        ranked = self.ranked()
        if len(ranked) <= 2:
            return {k for k, _ in ranked}
        cutoff = ranked[1][1]
        return {k for k, v in ranked if v >= cutoff}

    def summary(self, n: int = 3) -> str:
        return ", ".join(f"{k} {v:.1f}" for k, v in self.ranked()[:n]) or "none"


def intrinsics(b: Body) -> list[tuple[str, str]]:
    """(economy, reason) a colony port inherits from the body. Each economy
    is 1.0 however many reasons give it."""
    t, f = b.type, b.features
    out: list[tuple[str, str]] = []
    base = {
        "bh": ("hightech", "tourism"), "ns": ("hightech", "tourism"),
        "wd": ("hightech", "tourism"), "st": ("military",), "bc": ("military",),
        "elw": ("agriculture", "hightech", "military", "tourism"),
        "ww": ("agriculture", "tourism"), "aw": ("hightech", "tourism"),
        "gg": ("hightech", "industrial"), "wg": ("hightech", "industrial"),
        "hmc": ("extraction",), "mrb": ("extraction",),
        "ri": ("industrial", "refinery"), "rb": ("refinery",),
        "ib": ("industrial",), "ac": ("extraction",),
    }.get(t, ())
    out += [(e, f"body type: {b.label}") for e in base]
    if f & {"rings", "belts"}:
        out.append(("extraction", "rings" if "rings" in f else "asteroid belt"))
    if "bio" in f:
        out += [("agriculture", "bio signals"), ("terraforming", "bio signals")]
    if "geo" in f:
        out += [("extraction", "geo signals"), ("industrial", "geo signals")]
    return out


def modifiers(m: SystemModel, b: Body, econ: str) -> list[tuple[float, str]]:
    """Strong-link modifiers for ``econ`` at a station on or around ``b``
    (the guide's sheet). They apply to a colony port's own economies and to
    every strong link built on the body."""
    t, f = b.type, b.features
    out: list[tuple[float, str]] = []
    if econ in ("extraction", "refinery", "industrial"):
        if m.reserve in ("major", "pristine"):
            out.append((.4, f"{m.reserve} reserves"))
        elif m.reserve in ("low", "depleted"):
            out.append((-.4, f"{m.reserve} reserves"))
    if econ == "extraction" and "volcanism" in f:
        out.append((.4, "volcanism"))
    if econ in ("agriculture", "hightech", "tourism") and "bio" in f:
        out.append((.4, "bio signals"))
    if econ in ("hightech", "tourism") and "geo" in f:
        out.append((.4, "geo signals"))
    if econ in ("hightech", "tourism") and t in ("elw", "ww", "aw"):
        out.append((.4, f"orbits {'an' if t in ('elw', 'aw') else 'a'} {b.label}"))
    if econ == "agriculture":
        if "terraformable" in f:
            out.append((.4, "terraformable"))
        if t in ("elw", "ww"):
            out.append((.4, f"orbits {'an' if t == 'elw' else 'a'} {b.label}"))
        if t == "elw" and "terraformable" not in f:
            out.append((.4, "Earth-like world"))
        if t in ("ib", "ri"):
            out.append((-.4, b.label))
        if tidal(m, b):
            out.append((-.4, "tidally locked"))
    if econ == "tourism":
        present = {x.type for x in m.real_bodies}
        for code, name in (("bh", "black hole"), ("ns", "neutron star"),
                           ("wd", "white dwarf")):
            if code in present:
                out.append((.4, f"{name} in system"))
    return out


def _floor(v: float) -> float:
    return round(v if v > 0 else 0.1, 2)


def port_economy(m: SystemModel, b: Body) -> PortEconomy:
    """Economies of a colony-type port on (or orbiting) body ``b``."""
    e = dict.fromkeys(ECONOMIES, 0.0)
    audit: list[tuple[str, float, str]] = []
    for econ, why in intrinsics(b):
        if not e[econ]:
            e[econ] = 1.0
            audit.append((econ, 1.0, why))
    for econ in ECONOMIES:
        if e[econ]:
            for delta, why in modifiers(m, b, econ):
                e[econ] += delta
                audit.append((econ, delta, why))
            e[econ] = _floor(e[econ])
    return PortEconomy(e, audit)


def link_value(m: SystemModel, b: Body, econ: str, base: float) -> float:
    """One strong link of ``base`` strength (0.4 T1, 0.8 T2/settlement/hub)
    for ``econ`` on or around ``b``, after modifiers."""
    return _floor(base + sum(d for d, _ in modifiers(m, b, econ)))


# ------------------------------------------------ Raven Colonial mirror --
def raven_tidal(m: SystemModel, body: Body, chain: list[int] | None = None) -> bool:
    """Raven Colonial's tidal-lock test, as in its site bundle."""
    if chain is None:
        chain = list(body.parents)
    if "tidal" not in body.features and body.type != "bc":
        return False
    if not chain:
        return False
    parent = m.bynum.get(chain.pop(0))
    if parent is None:
        return False
    if parent.type in STARISH:
        return True
    if parent.type == "bc":
        kids = _children(m, parent)
        if len(kids) > 1:
            i = next((k for k, x in enumerate(kids) if x.name == body.name), -1)
            if i < 2:
                partner = kids[1] if i == 0 else kids[0]
                if partner.type in STARISH:
                    return True
                nxt = m.bynum.get(chain[0]) if chain else None
                if nxt is not None and nxt.type == "st":
                    return True
            if i > 1 and kids[0].type in STARISH and kids[1].type in STARISH:
                return True
    return raven_tidal(m, parent, chain)


def raven_port_economy(m: SystemModel, b: Body) -> dict[str, float]:
    """A colony port's economy as Raven Colonial computes it today."""
    e = dict.fromkeys(ECONOMIES, 0.0)
    for econ, _why in intrinsics(b):
        e[econ] = 1.0
    if b.type == "elw":
        e["agriculture"] = 1.8
    elif b.type == "ww":
        e["agriculture"] = 1.4
    t, f = b.type, b.features

    def add(econ: str, d: float) -> None:
        e[econ] = _floor(e[econ] + d)

    for p in ("industrial", "extraction", "refinery"):
        if e[p] > 0:
            if m.reserve in ("major", "pristine"):
                add(p, .4)
            elif m.reserve in ("low", "depleted"):
                add(p, -.4)
    if e["agriculture"] > 0:
        if "bio" in f:
            add("agriculture", .4)
        if "terraformable" in f:
            add("agriculture", .4)
        if t == "ib" or raven_tidal(m, b):
            add("agriculture", -.4)
    if e["hightech"] > 0:
        if f & {"bio", "geo"} or t in ("elw", "aw"):
            add("hightech", .4)
    if e["extraction"] > 0 and "volcanism" in f:
        add("extraction", .4)
    if e["tourism"] > 0:
        present = {x.type for x in m.real_bodies}
        for code in ("bh", "ns", "wd"):
            if code in present:
                add("tourism", .4)
        if f & {"bio", "geo"} or t in ("elw", "ww", "aw"):
            add("tourism", .4)
    return e


def raven_note(m: SystemModel, b: Body) -> str:
    """Where Raven Colonial shows different numbers for a colony port on
    ``b``, and why; '' when they agree."""
    ours = port_economy(m, b).values
    theirs = raven_port_economy(m, b)
    diffs = [(k, theirs[k], ours[k]) for k in ECONOMIES
             if abs(theirs[k] - ours[k]) >= 0.05]
    if not diffs:
        return ""
    why = []
    if ours["agriculture"] or theirs["agriculture"]:
        if b.type == "ri":
            why.append("rocky ice takes the icy-body agriculture penalty")
        locked, raven_locked = tidal(m, b), raven_tidal(m, b)
        if b.type in ("ib", "ri") and locked:
            why.append("the icy and tidal-lock penalties add up")
        if raven_locked and not locked:
            why.append("Raven counts it as tidally locked, but a body locked to a "
                       "planet that isn't locked back, or to a locked parent, "
                       "takes no penalty in game")
        elif locked and not raven_locked:
            why.append("it is in a binary pair locked to each other around a star")
    if {"bio", "geo"} <= b.features:
        why.append("bio and geo signals each add 0.4")
    nums = "; ".join(f"{k} {r:.1f} there, {o:.1f} here" for k, r, o in diffs)
    return (f"Raven Colonial shows {nums}. EDCS follows newer in-game research from "
            f"CMDR Dubior's Advanced Colonization Guide and Economic Effects sheet: "
            f"{', '.join(why) or 'modifiers stack'}.")


def ground_slots(b: Body) -> int:
    """Raven Colonial's surface-slot estimate: -1 unknown, 0 none, else 1-7."""
    if b.type == "un":
        return -1
    if (b.temp_k > 700 or b.gravity > 2.7 or "landable" not in b.features):
        return 0
    r = b.radius_km
    n = 1 if r < 1500 else 2 if r < 3750 else 3 if r < 6000 else 4
    if b.subtype == "High metal content world":
        n += 1
    if "terraformable" in b.features:
        n += 1
    if b.features & {"volcanism", "geo"}:
        n += 1
    if "atmosphere" in b.features:
        n += 2
    return min(n, 7)
