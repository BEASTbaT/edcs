"""Body model and colony-port economies, after Raven Colonial's rules.

Turns a full Spansh system record into Raven Colonial's body model (type
codes, feature flags, parent chains with barycentres) and computes:

  * port_economy(): the economies a colony-type port inherits from the body
    it is built on, with the body/reserve buffs and nerfs. This is the
    "base inheritable economy + modifiers" model described in the
    Colonization Mega Guide v2.3.0 and implemented by Raven Colonial
    (ported in ../raven-colonial/ravencalc.py, body_type() and buffs()).
  * ground_slots(): Raven Colonial's estimate of a body's surface slots
    (real counts are only visible in-game).

One deliberate difference from Raven: tidal lock. Raven counts a body in a
binary pair as star-locked when the pair's barycentre orbits a star. In
game, a water world locked to its gas-giant partner showed no agriculture
penalty (Synuefe OU-M d8-19, 2026-11-16), so here a binary partner only
counts when the partner itself is a star.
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

    @property
    def label(self) -> str:
        return TYPE_LABELS.get(self.type, self.type)


@dataclass
class SystemModel:
    name: str
    bodies: list[Body]
    reserve: str = ""        # pristine / major / common / low / depleted / "" unknown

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

    # Reserve level is a system property; take the one any ringed body reports.
    reserve = reserves[0] if reserves else ""
    return SystemModel(name=dump.get("name", ""), bodies=bodies, reserve=reserve)


def tidal(m: SystemModel, body: Body, chain: list[int] | None = None) -> bool:
    """Is the body tidally locked to a star (agriculture nerf)?"""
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
        kids = [b for b in m.bodies if b.parents and b.parents[0] == parent.num]
        if len(kids) > 1:
            i = next((k for k, b in enumerate(kids) if b.num == body.num), -1)
            if 0 <= i < 2:
                partner = kids[1] if i == 0 else kids[0]
                return partner.type in STARISH  # see module docstring
            return i > 1 and kids[0].type in STARISH and kids[1].type in STARISH
    return tidal(m, parent, chain)


@dataclass
class PortEconomy:
    values: dict[str, float]
    audit: list[tuple[str, float, str]]

    def ranked(self) -> list[tuple[str, float]]:
        return sorted(((k, v) for k, v in self.values.items() if v > 0),
                      key=lambda kv: -kv[1])

    def top_two(self) -> set[str]:
        """The two strongest economies: their supply is protected from being
        netted out by other economies at the port (Mega Guide). The game's
        order for equal strengths is unknown, so ties with second place are
        all included."""
        ranked = self.ranked()
        if len(ranked) <= 2:
            return {k for k, _ in ranked}
        cutoff = ranked[1][1]
        return {k for k, v in ranked if v >= cutoff}

    def summary(self, n: int = 3) -> str:
        return ", ".join(f"{k} {v:.1f}" for k, v in self.ranked()[:n]) or "none"


def port_economy(m: SystemModel, b: Body) -> PortEconomy:
    """Economies of a colony-type port on (or orbiting) body ``b``."""
    e = dict.fromkeys(ECONOMIES, 0.0)
    audit: list[tuple[str, float, str]] = []

    def add(econ: str, delta: float, why: str) -> None:
        v = e[econ] + delta
        e[econ] = round((v if v > 0 else 0.1) * 100) / 100
        audit.append((econ, delta, why))

    t, f = b.type, b.features
    given: list[str] = []

    def give(econ: str, why: str) -> None:
        add(econ, 1, why)
        if econ not in given:
            given.append(econ)

    if t in ("bh", "ns", "wd"):
        give("hightech", "body type"); give("tourism", "body type")
    elif t in ("st", "bc"):
        give("military", "body type: star")
    elif t == "elw":
        for x in ("agriculture", "hightech", "military", "tourism"):
            give(x, "body type: ELW")
    elif t == "ww":
        give("agriculture", "body type: WW"); give("tourism", "body type: WW")
    elif t == "aw":
        give("hightech", "body type: AW"); give("tourism", "body type: AW")
    elif t in ("gg", "wg"):
        give("hightech", "body type: GG"); give("industrial", "body type: GG")
    elif t in ("hmc", "mrb"):
        give("extraction", "body type: HMC")
    elif t == "ri":
        give("industrial", "body type: rocky ice"); give("refinery", "body type: rocky ice")
    elif t == "rb":
        give("refinery", "body type: rocky")
    elif t == "ib":
        give("industrial", "body type: icy")
    elif t == "ac":
        give("extraction", "body type: asteroid")
    if "rings" in f and t not in ("hmc", "mrb"):
        give("extraction", "rings")
    if "bio" in f:
        if t not in ("elw", "ww"):
            give("agriculture", "bio signals")
        give("terraforming", "bio signals")
    if "geo" in f:
        if t not in ("hmc", "mrb"):
            give("extraction", "geo signals")
        if t not in ("gg", "wg", "ri", "ib"):
            give("industrial", "geo signals")

    res = m.reserve
    for p in ("industrial", "extraction", "refinery"):
        if e[p] > 0:
            if res in ("major", "pristine"):
                add(p, .4, f"{res} reserves")
            elif res in ("low", "depleted"):
                add(p, -.4, f"{res} reserves")
    if e["agriculture"] > 0:
        if f & {"bio", "terraformable"}:
            add("agriculture", .4, "bio or terraformable")
        elif t in ("elw", "ww"):
            add("agriculture", .4, "ELW/WW")
        if t == "ib" or tidal(m, b):
            add("agriculture", -.4, "icy or tidally locked to a star")
    if e["hightech"] > 0:
        if f & {"bio", "geo"}:
            add("hightech", .4, "bio or geo")
        elif t in ("elw", "aw"):
            add("hightech", .4, "ELW/AW")
    if e["extraction"] > 0 and "volcanism" in f:
        add("extraction", .4, "volcanism")
    if e["tourism"] > 0:
        if f & {"bio", "geo"}:
            add("tourism", .4, "bio or geo")
        elif t in ("elw", "ww", "aw"):
            add("tourism", .4, "ELW/WW/AW")
    return PortEconomy(e, audit)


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
