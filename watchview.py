# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""The Watchlist window: every watched system with its claim status, the
route kept for it, and what changed since the player last looked."""

from __future__ import annotations

import time
import tkinter as tk
from tkinter import ttk
from typing import Callable

import state
import theme
import watchlist

NOTE = ("EDCS re-checks these when it starts (at most once an hour) and when you press "
        "Check now: each system and every bridge on the route kept for it, live from "
        "Spansh, plus Raven Colonial for the systems themselves. Spansh only learns of "
        "a claim once someone's game reports that system, so a quiet area can take a "
        "while to show one. Open a system to look it up again and re-plan its route.")


class WatchWindow(tk.Toplevel):
    def __init__(self, parent: tk.Misc, data: dict, fonts,
                 on_open: Callable[[str], None], on_remove: Callable[[list[str]], None],
                 on_check: Callable[[], None]) -> None:
        super().__init__(parent)
        self.title("Watchlist")
        self.configure(bg=theme.BG)
        self.geometry("1100x460")
        self.minsize(720, 320)
        self.transient(parent)
        self.data = data
        self._on_open, self._on_remove = on_open, on_remove
        # Systems with news when the window opened (or since): shown bold.
        self.fresh: set[str] = {k for k, e in (data.get("systems") or {}).items()
                                if not e.get("seen", True)}

        card = ttk.Frame(self, style="Card.TFrame", padding=(14, 10, 14, 12))
        card.pack(fill="both", expand=True, padx=12, pady=12)
        top = ttk.Frame(card, style="Card.TFrame")
        top.pack(fill="x")
        ttk.Label(top, text="WATCHLIST", style="Section.TLabel").pack(side="left")
        self.checked_var = tk.StringVar()
        ttk.Label(top, textvariable=self.checked_var,
                  style="CardMuted.TLabel").pack(side="left", padx=(12, 0))
        for text, cmd in (("Close", self.destroy), ("Remove", self._remove),
                          ("Open", self._open)):
            ttk.Button(top, text=text, style="Small.TButton", width=0,
                       command=cmd).pack(side="right", padx=2)
        self.check_btn = ttk.Button(top, text="Check now", style="Small.TButton", width=0,
                                    command=on_check)
        self.check_btn.pack(side="right", padx=(2, 12))

        table = ttk.Frame(card, style="Card.TFrame")
        table.pack(fill="both", expand=True, pady=(8, 6))
        cols = {"name": ("SYSTEM", 190), "status": ("STATUS", 420),
                "route": ("ROUTE KEPT", 230), "checked": ("CHECKED", 100),
                "added": ("ADDED", 100)}
        self.tree = ttk.Treeview(table, columns=list(cols), show="headings",
                                 selectmode="extended")
        for key, (label, width) in cols.items():
            self.tree.heading(key, text=label, anchor="w")
            self.tree.column(key, width=width, minwidth=60, anchor="w",
                             stretch=key in ("status", "route"))
        vsb = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        for kind, colour in (("bad", theme.BAD), ("warn", theme.WARN),
                             ("good", theme.GOOD), ("faint", theme.FAINT)):
            self.tree.tag_configure(kind, foreground=colour)
        self.tree.tag_configure("new", font=fonts.bold)
        self.tree.bind("<Double-1>", lambda _e: self._open())
        self.tree.bind("<Delete>", lambda _e: self._remove())
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._show_alerts())

        self.alerts_var = tk.StringVar()
        ttk.Label(card, textvariable=self.alerts_var, style="Card.TLabel",
                  justify="left", wraplength=1040).pack(fill="x")
        note = ttk.Label(card, text=NOTE, style="CardMuted.TLabel", justify="left")
        note.pack(fill="x", pady=(6, 0))
        card.bind("<Configure>", lambda e: note.configure(wraplength=max(e.width - 30, 300)))
        self.bind("<Escape>", lambda _e: self.destroy())
        self.refresh()

    def refresh(self, checking: bool = False) -> None:
        """Redraw from the data, keeping the selection."""
        selected = set(self.tree.selection())
        self.tree.delete(*self.tree.get_children())
        systems = self.data.get("systems") or {}
        order = sorted(systems.items(), key=lambda kv: (kv[0] not in self.fresh,
                                                       kv[1].get("name", "").lower()))
        for key, entry in order:
            text, kind = watchlist.status(entry)
            route = (f"{entry['route_from']} → {len(entry['bridges'])} bridge"
                     f"{'s' if len(entry['bridges']) != 1 else ''}"
                     if entry.get("bridges") else "direct claim, or no route kept")
            checked = (state.age_text(entry["checked_at"]) if entry.get("checked_at")
                       else "never")
            added = time.strftime("%Y-%m-%d", time.localtime(entry.get("added_at") or 0))
            tags = [kind] + (["new"] if key in self.fresh else [])
            self.tree.insert("", "end", iid=key, tags=tags,
                             values=(entry.get("name", "?"), text, route, checked, added))
        keep = [i for i in selected if self.tree.exists(i)]
        if keep:
            self.tree.selection_set(keep)
        last = self.data.get("checked_at")
        n = len(systems)
        self.checked_var.set(
            f"{n} of {watchlist.MAX_WATCHED} watched  ·  "
            + ("checking…" if checking else
               f"last checked {state.age_text(last)}" if last else "not checked yet"))
        self.check_btn.state(["disabled"] if checking or not n else ["!disabled"])
        if not n:
            self.alerts_var.set("Nothing watched yet. Select systems in your results and "
                                "press ★ Watch.")
        else:
            self._show_alerts()

    def _show_alerts(self) -> None:
        sel = self.tree.selection()
        systems = self.data.get("systems") or {}
        entry = systems.get(sel[0]) if sel else None
        if entry is None:
            self.alerts_var.set("Select a system to see what changed. Bold rows changed "
                                "since you last looked.")
            return
        alerts = entry.get("alerts") or []
        self.alerts_var.set("Changes found: " + "  ·  ".join(alerts[-3:]) if alerts
                            else f"No changes found for {entry.get('name', 'it')} yet.")

    def _open(self) -> None:
        sel = self.tree.selection()
        if sel:
            self._on_open(sel[0])

    def _remove(self) -> None:
        sel = list(self.tree.selection())
        if sel:
            self._on_remove(sel)
