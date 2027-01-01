# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""The Exobiology page. Its first tool is the Stratum Tectonicas Sniper:
worlds that suit Stratum Tectonicas and that nobody has reported since
Odyssey put life on them (see spansh.search_stratum).

It works like the Exploration page, with worlds in the list instead of
systems. Two worlds in the same system are two rows and one dot on the map.
"""
from __future__ import annotations

import math
import tkinter as tk
from tkinter import ttk

import explore
import mapview
import spansh

# Closer to Sol than this, most worlds have been landed on by someone whose
# game didn't report it (the guide advises 3000 LY or more, and calls
# anything under 2000 hopeless).
FAR_ENOUGH_LY = 3000.0

COLUMNS = {
    "name": ("SYSTEM", 230, "w"),
    "body": ("WORLD", 80, "w"),
    "distance": ("DIST LY", 80, "e"),
    "arrival": ("FROM STAR LS", 110, "e"),
    "atmosphere": ("ATMOSPHERE", 130, "w"),
    "gravity": ("GRAVITY", 80, "e"),
    "temperature": ("TEMP", 70, "e"),
    "scanned": ("LAST SCANNED", 110, "center"),
    "note": ("NOTE", 120, "center"),
}
_NUMBERS = ("distance", "arrival", "gravity", "temperature")

TITLE = "Stratum Tectonicas Sniper"
TAGLINE = ("Finds worlds likely to have Stratum Tectonicas, a life form worth about 95 million credits "
           "when you're the first to set foot there.")
SHOUT = ("THIS IS A 90% PREDICTION. IT IS NOT PERFECT.\n"
         "YOUR ODDS GO UP DRAMATICALLY MORE THAN 3,000 LY FROM THE BUBBLE.")
ABOUT = ("Nobody has reported these worlds since Odyssey put life on them in May 2021. Players "
         "without a tool like EDMC may still have been there first. Bring a surface scanner and an Artemis suit, and run EDMC or similar so "
         "the next player's list stays right.")


def near_bubble_warning(name: str, xyz) -> str:
    """What to say about a reference too close to the Bubble, or ""."""
    if xyz is None:
        return ""
    ly = math.dist((0.0, 0.0, 0.0), xyz)
    if ly >= FAR_ENOUGH_LY:
        return ""
    where = f"{name} is" if ly < 1 else f"{name} is {ly:,.0f} LY from Sol,"
    return f"{where} too close: expect many of these to have been visited."


def row_values(hit: dict, note: str = "") -> list[str]:
    def num(key: str, fmt: str) -> str:
        return format(hit[key], fmt) if hit.get(key) is not None else "—"
    atmosphere = (hit.get("atmosphere") or "—").removeprefix("Thin ")
    return [hit.get("name") or "", hit.get("body") or "—", num("distance", ",.1f"),
            num("arrival", ",.0f"), atmosphere[:1].upper() + atmosphere[1:],
            num("gravity", ".2f") + " g", num("temperature", ".0f") + " K",
            explore.heard_date(hit) or "—", note]


class StratumPage(explore.ExplorePage):
    COLUMNS = COLUMNS
    TITLE = TITLE
    TAGLINE = TAGLINE
    SHOUT = SHOUT
    HEADING = "LIKELY STRATUM TECTONICAS WORLDS"
    LISTED = ("likely Stratum world", "likely Stratum worlds")
    THING = ("world", "worlds")
    ABOUT = ABOUT
    NEXT_ORDER = ""   # the hint beside the buttons says it
    FOOTNOTE = ""
    RADIUS = "1000"
    VISITED_FILE = "visited_worlds"

    def _row(self, hit: dict, note: str = "") -> list[str]:
        return row_values(hit, note)

    def _sort_value(self, hit: dict, key: str):
        return (hit.get(key) or 0.0) if key in _NUMBERS else None

    def _label(self, hit: dict) -> str:
        return f"{hit['name']} {hit.get('body') or ''}".strip()

    def _count(self, hits) -> str:
        systems = len({h["name"] for h in hits})
        return f"{super()._count(hits)} in {systems} system{'s' if systems != 1 else ''}"

    def _find(self, query: dict, cancel, progress) -> list[dict]:
        return spansh.search_stratum(query["reference"], query["radius"], query["max"],
                                     query["arrival"], cancel, progress)

    def _look_up(self, ids: list[int], cancel) -> dict[int, dict]:
        return spansh.lookup_bodies(ids, cancel)

    def _unreported(self, record: dict) -> bool:
        return spansh.older_than_odyssey(record)

    def _url(self, hit: dict) -> str:
        return f"https://spansh.co.uk/body/{hit['id64']}"

    # -------------------------------------------------------------- fields --
    def _extra_fields(self, row) -> None:
        box = self._field(row, "MAX LS FROM STAR")
        self.arrival_var = tk.StringVar(value="20000")
        ttk.Spinbox(box, from_=1000, to=1000000, increment=1000,
                    textvariable=self.arrival_var, width=9).pack()

    def _extra_query(self, query: dict) -> str:
        try:
            query["arrival"] = float(self.arrival_var.get())
        except ValueError:
            return "The distance from the star must be a number."
        return "" if query["arrival"] > 0 else "The distance from the star must be above 0."

    def _restore_query(self, saved: dict, query: dict) -> None:
        query["arrival"] = float(saved["arrival"])
        self.arrival_var.set(f"{query['arrival']:.0f}")

    def _build_filter(self, top) -> None:
        """No filter: the search's own conditions are strict enough."""

    def _filtered(self) -> dict[str, dict]:
        return dict(self.hits)

    def _filter_settings(self) -> dict:
        return {}

    def _restore_filter(self, data: dict) -> None:
        pass

    def _export_settings(self) -> list[tuple[str, str]]:
        return [("Max Ls from star", f"{self._query.get('arrival', 0):g}")]

    def _searched(self) -> None:
        warning = near_bubble_warning(self._query.get("reference", ""), self._ref_xyz)
        self.shout_var.set(f"{SHOUT}  {warning}" if warning else SHOUT)

    # ----------------------------------------------------------------- map --
    def _map_data(self) -> mapview.MapData:
        """One dot per system, standing for the selected world in it, or else
        the first one still to visit."""
        data = super()._map_data()
        picked = set(data.selected)
        best: dict[str, mapview.MapPoint] = {}
        for p in data.points:
            old = best.get(p.name)
            if old is None or (p.key in picked, p.style == "normal") > (
                    old.key in picked, old.style == "normal"):
                best[p.name] = p
        data.points = list(best.values())
        keys = {p.key for p in data.points}
        data.selected = [k for k in data.selected if k in keys]
        return data
