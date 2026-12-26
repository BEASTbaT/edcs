# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""The watchlist: systems the player is keeping an eye on, with the bridges
of the route planned to them.

Bridge chains take days to build, and losing the target, or a bridge on the
way, halfway through is the worst outcome. EDCS re-checks watched systems
when it starts (at most once an hour) and when the player asks, using the
same live Spansh record as its other re-checks, plus Raven Colonial for the
watched systems themselves. Changes since the last check become alerts.

Spansh only learns of a claim once someone's game reports the system, so a
quiet area can take a while to show one.

The kept route only changes when the player asks: watching again, Plan
bridge, or Open from the Watchlist (which re-plans). A route EDCS re-plans
on its own around a taken bridge doesn't replace it, so the news isn't lost.

Stored on this computer only (state.load_watch / save_watch), keyed by id64
as a string. An entry:
    id64, name, added_at
    anchor      system the search treated as colonised (spansh.colonised_anchor)
    bridges     [{"id64", "name"}] of the route kept for it
    route_from  where that route starts
    checked_at  last check that reached the system, or None
    locked      why the game won't allow a claim, from the search when watched
                (a permit or a special site: live records can't show those)
    claimed     why it is no longer claimable, or ""
    taken       {bridge id64: why} for bridges no longer claimable
    raven       what Raven Colonial shows (raven.describe), or ""
    alerts      changes found by checks, newest last
    seen        False while there are alerts the player hasn't looked at
"""

from __future__ import annotations

import time

import spansh

MAX_WATCHED = 25
STARTUP_MIN_AGE_S = 3600   # a start-up check skips a watchlist checked this recently
MAX_ALERTS = 10            # kept per system


IN_PROGRESS = "a claim is in progress there (yours, or someone else's)"


def make_entry(id64: int, name: str, *, anchor: dict | None = None, plan=None,
               claimed: str = "", raven: str = "", taken: dict | None = None,
               locked: str = "", now: float | None = None) -> dict:
    """A new entry. ``claimed``, ``raven`` and ``taken`` are what the player
    can already see, so the first check doesn't report them as news."""
    entry = {"id64": int(id64), "name": name,
             "added_at": time.time() if now is None else now,
             "anchor": anchor, "bridges": [], "route_from": "",
             "checked_at": None, "locked": locked, "claimed": claimed,
             "taken": dict(taken or {}), "raven": raven, "alerts": [], "seen": True}
    set_route(entry, plan)
    return entry


def normalise(key, entry) -> dict | None:
    """An entry read from disk, with every field the right type, or None if
    it can't be used (watchlist.json may be old or hand-edited)."""
    if not isinstance(entry, dict):
        return None
    try:
        id64 = int(entry.get("id64", key))
    except (TypeError, ValueError):
        return None
    name = entry.get("name")
    if not isinstance(name, str) or not name:
        return None

    def text(k: str) -> str:
        v = entry.get(k)
        return v if isinstance(v, str) else ""

    def number(k: str):
        v = entry.get(k)
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    bridges = []
    for b in entry.get("bridges") if isinstance(entry.get("bridges"), list) else []:
        try:
            bridges.append({"id64": int(b["id64"]), "name": str(b.get("name") or "?")})
        except (TypeError, ValueError, KeyError, AttributeError):
            continue
    taken = entry.get("taken")
    taken = ({str(k): str(v) for k, v in taken.items() if v} if isinstance(taken, dict)
             else {})
    alerts = entry.get("alerts")
    alerts = [a for a in alerts if isinstance(a, str)] if isinstance(alerts, list) else []
    anchor = entry.get("anchor")
    if not (isinstance(anchor, dict) and isinstance(anchor.get("name"), str)
            and all(isinstance(anchor.get(k), (int, float)) for k in ("id64", "x", "y", "z"))):
        anchor = None
    return {"id64": id64, "name": name, "added_at": number("added_at") or 0.0,
            "anchor": anchor, "bridges": bridges, "route_from": text("route_from"),
            "checked_at": number("checked_at"), "locked": text("locked"),
            "claimed": text("claimed"), "taken": taken, "raven": text("raven"),
            "alerts": alerts[-MAX_ALERTS:], "seen": entry.get("seen") is not False}


def set_route(entry: dict, plan) -> bool:
    """Watch the bridges of ``plan`` (a bridging.BridgePlan) from now on; a
    "direct" plan (in claim range, no bridges) clears them. A plan without
    a route changes nothing. True if the kept route changed."""
    status = getattr(plan, "status", "") if plan is not None else ""
    if status == "direct":
        bridges, start = [], ""
    elif status == "ok":
        bridges = [{"id64": b.id64, "name": b.name} for b in plan.bridges]
        start = plan.anchor_name + (" ◇" if getattr(plan, "anchor_pretend", False) else "")
    else:
        return False
    if bridges == entry.get("bridges") and start == entry.get("route_from"):
        return False
    entry["bridges"], entry["route_from"] = bridges, start
    keep = {str(b["id64"]) for b in bridges}
    entry["taken"] = {k: v for k, v in (entry.get("taken") or {}).items() if k in keep}
    return True


def ids_to_check(systems: dict[str, dict]) -> tuple[list[int], list[int]]:
    """(watched systems, every system to fetch: them and their bridges)."""
    targets = [int(e["id64"]) for e in systems.values()]
    every = list(dict.fromkeys(targets + [int(b["id64"]) for e in systems.values()
                                          for b in e.get("bridges") or []]))
    return targets, every


def live_reason(record: dict) -> str:
    """Why a live record says the system can't be claimed, or "". A claim in
    progress may well be the player's own (they're building this route)."""
    if record.get("is_being_colonised") or spansh.beacon_claim(record):
        return IN_PROGRESS
    return spansh.claim_problem(record)


def apply_check(entry: dict, records: dict[int, dict], raven_text: dict[int, str],
                now: float | None = None) -> list[str]:
    """Update ``entry`` from a check: live Spansh claim records and Raven
    descriptions by id64. Systems the check couldn't reach keep what was
    known. Returns the changes, as alerts: claimed, and free again."""
    now = time.time() if now is None else now
    name, key = entry["name"], int(entry["id64"])
    found: list[str] = []
    record = records.get(key)
    if record is not None:
        entry["checked_at"] = now
        why = live_reason(record) or entry.get("locked", "")
        before = entry.get("claimed", "")
        if why and why != before:
            found.append(f"{name}: {why}")
        elif before and not why:
            found.append(f"{name} is claimable again (the claim seems to have "
                         "fallen through)")
        entry["claimed"] = why
    taken = dict(entry.get("taken") or {})
    for b in entry.get("bridges") or []:
        rec = records.get(int(b["id64"]))
        if rec is None:
            continue
        bid = str(b["id64"])
        why = live_reason(rec)
        if why and why != taken.get(bid):
            found.append(f"{b['name']}, a bridge on your route to {name}: {why}")
        elif taken.get(bid) and not why:
            found.append(f"{b['name']}, a bridge on your route to {name}, is free again")
        if why:
            taken[bid] = why
        else:
            taken.pop(bid, None)
    entry["taken"] = taken
    if key in raven_text:
        text = raven_text[key]
        if text and text != entry.get("raven"):
            found.append(f"{name} on Raven Colonial: {text}")
        entry["raven"] = text
    if found:
        entry["alerts"] = ((entry.get("alerts") or []) + found)[-MAX_ALERTS:]
        entry["seen"] = False
    return found


def status(entry: dict) -> tuple[str, str]:
    """(text, kind) for showing an entry. kind: bad, warn, good or faint."""
    if entry.get("claimed"):
        return f"✗ Not claimable: {entry['claimed']}", "bad"
    taken = entry.get("taken") or {}
    if taken:
        names = [b["name"] for b in entry.get("bridges") or [] if str(b["id64"]) in taken]
        what = names[0] if len(names) == 1 else f"{len(names)} bridges"
        return (f"⚠ {what} claimed (yours? If not, open it to re-plan the route)",
                "warn")
    if entry.get("raven"):
        return f"⚠ Raven Colonial: {entry['raven']} (a hint, not a claim)", "warn"
    if entry.get("checked_at") is None:
        return "Not checked yet", "faint"
    return "✓ Still unclaimed", "good"


def unseen(systems: dict[str, dict]) -> int:
    """Watched systems with alerts the player hasn't looked at."""
    return sum(1 for e in systems.values() if not e.get("seen", True))


def due(checked_at: float | None, now: float | None = None) -> bool:
    """Should a start-up check run? Not within an hour of the last one, so
    restarting EDCS a few times doesn't repeat it."""
    now = time.time() if now is None else now
    return checked_at is None or now - checked_at >= STARTUP_MIN_AGE_S
