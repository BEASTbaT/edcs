#!/usr/bin/env python3
# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""EDCS (Elite Dangerous Colonization Scout) — GUI.

Finds claimable systems near a reference system via the Spansh API and ranks
them by colonization-meta value (building slots, rings, high-value worlds,
signals, layout). Bridge mode instead finds systems beyond the 15 LY claim
range and plans the chain of bridge outposts needed to reach them. Must-have
picks (features.py) limit a search to systems with particular bodies.
Run with:  python3 app.py
"""

from __future__ import annotations

import calendar
import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
import webbrowser
from collections import OrderedDict
from tkinter import filedialog, messagebox, simpledialog, ttk

import requests

import about
import blocklist
import bridging
import buildplan
import dumpcache
import eta
import exobio
import explore
import export
import features
import mapview
import neterrors
import notesview
import pickpanel
import purposes
import raven
import scoring
import spansh
import state
import theme
import updater
import version
import watchlist
import watchview
from loading import LoadingCard, NoticeCard
from routeview import RouteNode, RouteView

DETAIL_FETCH_LIMIT = 60  # top-N candidates that get a full Spansh dump
LIKELY_EVIDENCE = 0.3    # features "likely" total that counts a candidate as likely
PURPOSE_DETAIL_LIMIT = 100  # ...when a purpose is chosen (fit needs full data)
ROUTE_PLAN_TARGET = 15   # bridge mode: plan until the top N have real routes
ROUTE_PLAN_CAP = 40      # ...but never more than this many routes up front
EDGE_HOP_LY = 14.9       # hops at least this long are flagged to check in-game
MAX_BRIDGES_LIMIT = 10
# Must have: a system needs everything ticked, or any one of it.
MATCH_ALL, MATCH_ANY = "all", "any"   # the most bridges a search may plan
RECHECK_LIMIT = 30       # top-N results re-checked against Spansh's live records


def on_edge(hop_ly: float) -> bool:
    """Judged on the one-decimal value shown, so a hop labelled 14.9 is flagged."""
    return round(hop_ly, 1) >= EDGE_HOP_LY


MAYBE_MARK = "? "  # shown before the name of a system that may be claimed
FLAG_MARK = "⚑ "   # shown before the name of a system the player flagged
RAVEN_MARK = "⚠ "  # ...and of one with a published Raven Colonial nickname
WATCH_MARK = "★ "  # ...and of one on the player's watchlist
TOP_MARK = "♛ "    # before the score of the top 3, so it isn't told by colour alone
COLONISED_MARK = " ◇"  # after a system only treated as colonised (Treat as colonised)

COLUMNS = {
    "score": ("SCORE", 80, "e"),
    "bridges": ("BRIDGES", 75, "center"),
    "name": ("SYSTEM", 200, "w"),
    "distance": ("DIST LY", 75, "e"),
    "meta": ("META", 65, "e"),
    "fit": ("PURPOSE FIT", 260, "w"),
    "bodies": ("BODIES", 65, "e"),
    "landable": ("LAND", 55, "e"),
    "rings": ("RINGS", 190, "w"),
    "hv": ("HIGH-VALUE WORLDS", 160, "w"),
    "anomaly": ("ANOMALIES", 120, "w"),
    "notable": ("NOTABLE", 230, "w"),
    "bio": ("BIO", 45, "e"),
    "star": ("MAIN STAR", 140, "w"),
    "median_ls": ("MEDIAN LS", 85, "e"),
    "claim": ("BEACON PICKUP (LY)", 200, "w"),
    "route": ("BRIDGE ROUTE", 260, "w"),
}
BRIDGE_ONLY_COLUMNS = ("bridges", "route")
ALWAYS_SHOWN_COLUMNS = ("score", "name")
FLAG_LABEL = "⚑ Unavailable"
TIP_COLUMNS = ("name", "fit", "rings", "hv", "anomaly", "star", "claim", "route")
PURPOSE_ONLY_COLUMNS = ("meta", "fit")
TARGET_HIDDEN_COLUMNS = ("distance",)   # distance from itself is always 0
NUMERIC_COLUMNS = ("score", "distance", "meta", "bodies", "landable", "bio", "notable",
                   "median_ls", "claim", "bridges")
ASCENDING_FIRST = ("bridges", "distance")  # fewest / nearest first reads better

PAGE_COLONISE = "colonisation"
PAGE_EXPLORE = "exploration"
PAGE_EXOBIO = "exobiology"
PAGES = {PAGE_COLONISE: ("Colonisation", version.APP_FULL_NAME),
         PAGE_EXPLORE: ("Exploration", "Unreported Systems Finder"),
         PAGE_EXOBIO: ("Exobiology", "Stratum Tectonicas Sniper")}
MODE_DIRECT = "direct"
MODE_BRIDGE = "bridge"
MODE_TARGET = "target"


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"{version.APP_NAME} — {version.APP_FULL_NAME}")
        self.geometry("1400x900")
        self.minsize(1100, 680)
        self.fonts = theme.apply(self)
        self._set_icon()

        self.results: dict[str, scoring.SystemScore] = {}

        self._top_iids: set[str] = set()   # rows marked TOP_MARK
        self.hits: dict[str, dict] = {}                     # raw search hits by iid
        self.plans: dict[str, bridging.BridgePlan] = {}     # bridge mode routes
        self.planning: set[str] = set()                     # iids being planned now
        self._plan_open = False   # BUILD PLAN in the details: closed until opened
        self.result_mode = MODE_DIRECT                      # mode of the shown results
        self.result_max_bridges = 0
        self.result_purpose = purposes.NONE_KEY
        self.hidden = (0, 0)                                # (didn't fit, not checked)
        self.past_limit = ""    # bridge searches: systems one bridge further out
        # Candidates a must-have still needs checked in full data, for Check
        # more: {"hits", "pop_names", "picks", "purpose", "hide_unfit"}.
        self._more: dict | None = None
        self._back_more: dict | None = None    # the same, for Back to results
        self._nb_cache: dict[str, list[dict]] = {}
        self._nb_lock = threading.Lock()

        self.worker: threading.Thread | None = None
        self.cancel_event = threading.Event()
        self.msg_queue: queue.Queue = queue.Queue()
        self._sort_state = ("score", True)
        self.query: dict | None = None        # settings of the search shown
        self.searched_at: float | None = None
        self.release: updater.Release | None = None
        self._copy_buttons: list[ttk.Button] = []
        self._save_pending = False
        self._live: dict[int, dict] = {}      # live Spansh records by id64
        self._rates_path = os.path.join(state.config_dir(), "timings.json")
        self.estimator = eta.Estimator(eta.load_rates(self._rates_path))
        self._eta_shown: float | None = None
        self._loading_text = ""
        self._back: dict | None = None        # results to return to after a targeted search
        self.flags = state.load_flags()       # systems the player marked unavailable
        self.watch = state.load_watch()       # systems the player keeps an eye on
        self._map_win: mapview.MapWindow | None = None
        # Routes Plan bridge took away to re-plan, so the new one can carry
        # over the flagged systems the old one went around.
        self._replaced: dict[str, bridging.BridgePlan] = {}
        self._map_pending = False
        self._positions_for: object = None    # results whose missing positions were fetched
        self._watch_win: watchview.WatchWindow | None = None
        self._watch_thread: threading.Thread | None = None
        self._watch_keep: set[str] = set()      # rows whose next route the watchlist keeps
        self._watch_opened: str | None = None   # watched system opened from the Watchlist
        raven.load_cached()                   # Raven nicknames saved on disk; no network
        raven.load_cached_systems()           # Raven per-system answers from the last 12 h
        self._raven_after: str | None = None  # pending select-and-wait Raven check
        self._raven_pending: set[int] = set() # systems queued for a Raven check

        self.prefs = state.load_prefs()
        blocklist.load()   # bundled or last downloaded copy, before any search
        self._build_header()
        # The pages share the window and swap with the switcher by the title:
        # colonisation (everything below the header), exploration and exobiology.
        self.colonise_page = ttk.Frame(self)
        self._build_controls()
        self._build_body()
        self._build_statusbar()
        self.explore_page = explore.ExplorePage(self, self.fonts,
                                                on_change=self._schedule_save)
        self.exobio_page = exobio.StratumPage(self, self.fonts,
                                              on_change=self._schedule_save)
        self._page_frames = {PAGE_COLONISE: self.colonise_page,
                             PAGE_EXPLORE: self.explore_page,
                             PAGE_EXOBIO: self.exobio_page}
        self._page = ""
        self.show_page(self.prefs.get("page") or PAGE_COLONISE)
        self._on_mode_change()
        self._on_purpose_change()
        self._apply_columns(MODE_DIRECT, purposes.NONE_KEY)
        self._show_detail(None)
        self._update_watch_btn()   # news from a check before EDCS was last closed
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        # Tk maps Ctrl+A to "start of line" (<<LineStart>>) on Linux; make it
        # Tk's own <<SelectAll>> instead, plus direct bindings as a fallback.
        for seq in ("<Control-a>", "<Control-A>", "<Control-Lock-Key-A>",
                    "<Control-Lock-Key-a>"):
            self.event_delete("<<LineStart>>", seq)
            self.event_add("<<SelectAll>>", seq)
        for cls in ("TEntry", "TSpinbox", "Entry", "Spinbox"):
            for seq in ("<Control-a>", "<Control-A>"):
                self.bind_class(cls, seq, self._select_all)
        self.after(100, self._poll_queue)
        self.after(150, self._restore_last_session)
        self.after(2500, self._startup_watch_check)
        updater.cleanup_previous()
        if self.prefs["check_updates"]:
            threading.Thread(target=self._check_for_update, daemon=True).start()
        self._whats_new_check()
        threading.Thread(target=self._refresh_raven, daemon=True).start()
        threading.Thread(target=dumpcache.tidy, daemon=True).start()
        self._blocklist_checking = False
        self._start_blocklist_check()
        self.after(60_000, self._blocklist_tick)

    # ------------------------------------------------- blocked and claimed --
    def _start_blocklist_check(self, manual: bool = False) -> None:
        """Download the blocked-systems list in a thread: at start-up, every
        few hours (_blocklist_tick) and from the Check now button."""
        if self._blocklist_checking:
            return
        self._blocklist_checking = True
        self._last_blocklist_check = time.monotonic()
        self.blocklist_btn.state(["disabled"])
        self.blocklist_var.set("Checking for newer blocked and claimed systems…")

        def run() -> None:
            try:
                newer = blocklist.check()
                self.msg_queue.put(("blocklist", manual, newer, ""))
            except Exception as exc:
                self.msg_queue.put(("blocklist", manual, False, neterrors.message(exc, "GitHub")))

        threading.Thread(target=run, daemon=True).start()

    def _blocklist_tick(self) -> None:
        """Once a minute: check again when the last check is CHECK_EVERY_S old,
        and keep the "updated N days ago" text current."""
        if time.monotonic() - self._last_blocklist_check >= blocklist.CHECK_EVERY_S:
            self._start_blocklist_check()
        elif not self._blocklist_checking:
            self._show_blocklist_state()
        self.after(60_000, self._blocklist_tick)

    def _show_blocklist_state(self, error: str = "") -> None:
        text = blocklist.describe()
        if error:
            text += " (couldn't check just now)"
        self.blocklist_var.set(text)
        self.blocklist_label.configure(
            style="Warn.TLabel" if blocklist.is_stale() else "Muted.TLabel")

    def _blocklist_done(self, manual: bool, newer: bool, error: str) -> None:
        self._blocklist_checking = False
        self.blocklist_btn.state(["!disabled"])
        self._show_blocklist_state(error)
        if manual:
            if error:
                messagebox.showinfo("Blocked and claimed systems", f"Couldn't check: {error}", parent=self)
            else:
                state_now = blocklist.status()
                messagebox.showinfo("Blocked and claimed systems",
                                    ("Downloaded a newer list" if newer else "The list is up to date")
                                    + f": {state_now['count']:,} systems the game won't let anyone "
                                    f"colonise and {state_now['claims']:,} recent claims.",
                                    parent=self)
        if newer:
            self._apply_blocklist()
            self._redraw_rows()

    def _apply_blocklist(self) -> None:
        """Mark results the downloaded list has as blocked or claimed, the way a
        live re-check would, without a new search: when a newer list arrives
        while they are showing, and when saved results are reopened."""
        marked = 0
        for iid, s in list(self.results.items()):
            if s.claimed:
                continue
            what, beacon = blocklist.held_site(s.name), blocklist.claim_seen(s.id64)
            why = (f"it has {what}, which the game doesn't allow colonising" if what else
                   f"someone has claimed it (colonisation beacon seen {beacon})" if beacon else "")
            if why:
                self._set_live(iid, why, s.live_checked_at or "")
                marked += 1
        if marked:
            self._status(f"Newer list: {marked} of these systems are blocked or already "
                         "claimed, and are now greyed out.")

    def _refresh_raven(self) -> None:
        """Download Raven's nickname list if the saved one is two days old
        (see raven.py for the traffic rules), then redraw the rows."""
        if raven.refresh_if_stale():
            self.msg_queue.put(("raven",))

    @staticmethod
    def _select_all(event) -> str:
        event.widget.select_range(0, "end")
        event.widget.icursor("end")
        return "break"

    def _set_icon(self) -> None:
        self._icon = theme.picture(self, "edcs.png")
        if self._icon:
            self.iconphoto(True, self._icon)

    # ------------------------------------------------------------- layout --
    def _build_header(self) -> None:
        hdr = ttk.Frame(self, padding=(16, 12, 16, 4))
        hdr.pack(fill="x")
        left = ttk.Frame(hdr)
        left.pack(side="left")
        title = ttk.Frame(left)
        title.pack(anchor="w")
        self._logo = theme.picture(self, "logo_small.png")
        if self._logo:
            ttk.Label(title, image=self._logo).pack(side="left", padx=(0, 10))
        ttk.Label(title, text=version.APP_NAME, style="Title.TLabel").pack(side="left")
        # Switches the page below the header.
        self.page_btn = ttk.Menubutton(title, style="Small.TMenubutton", width=0)
        menu = tk.Menu(self.page_btn, tearoff=False, background=theme.SURFACE_2,
                       foreground=theme.TEXT, activebackground=theme.ACCENT_DIM,
                       activeforeground="#ffd9b3", borderwidth=0)
        for key, (name, _sub) in PAGES.items():
            menu.add_command(label=name, command=lambda k=key: self.show_page(k))
        self.page_btn["menu"] = menu
        self.page_btn.pack(side="left", padx=(12, 0), pady=(4, 0))
        self.subtitle_var = tk.StringVar()
        ttk.Label(left, textvariable=self.subtitle_var, style="Muted.TLabel").pack(anchor="w")
        # How fresh the blocked and claimed list is (blocklist.py), with a check.
        fresh = ttk.Frame(left)
        fresh.pack(anchor="w", pady=(2, 0))
        self.blocklist_var = tk.StringVar(value=blocklist.describe())
        self.blocklist_label = ttk.Label(fresh, textvariable=self.blocklist_var,
                                         style="Warn.TLabel" if blocklist.is_stale() else "Muted.TLabel")
        self.blocklist_label.pack(side="left")
        self.blocklist_btn = ttk.Button(fresh, text="Check now", style="Small.TButton",
                                        command=lambda: self._start_blocklist_check(manual=True))
        self.blocklist_btn.pack(side="left", padx=(8, 0))

        self.mode_var = tk.StringVar(value=MODE_DIRECT)
        seg = self._mode_tabs = ttk.Frame(hdr)
        seg.pack(side="right", anchor="s", pady=(0, 2))
        for text, value in (("DIRECT CLAIMS", MODE_DIRECT), ("BRIDGE TARGETS", MODE_BRIDGE),
                            ("TARGETED", MODE_TARGET)):
            ttk.Radiobutton(seg, text=text, value=value, variable=self.mode_var,
                            style="Segment.TRadiobutton",
                            command=self._on_mode_change).pack(side="left")
        self._about_btn = ttk.Button(hdr, text="About", style="Small.TButton",
                                     command=self._show_about)
        self._about_btn.pack(side="right", anchor="s", padx=(0, 14), pady=(0, 2))
        # Turns orange with a count when a check found something new.
        self.watch_btn = ttk.Button(hdr, text="★ Watchlist", style="Small.TButton",
                                    command=self.show_watchlist)
        self.watch_btn.pack(side="right", anchor="s", padx=(0, 6), pady=(0, 2))
        # Shown only when a newer release exists.
        self.update_btn = ttk.Button(hdr, style="Accent.TButton", command=self._offer_update)

    def show_page(self, key: str) -> None:
        """Show one of PAGES below the header."""
        if key not in PAGES:
            key = PAGE_COLONISE
        if key == self._page:
            return
        self._page = key
        name, sub = PAGES[key]
        self.page_btn.configure(text=name)
        self.subtitle_var.set(f"{sub}  ·  v{version.VERSION}  ·  live data from Spansh")
        colonise = key == PAGE_COLONISE
        for frame in self._page_frames.values():
            frame.pack_forget()
        page = self._page_frames[key]
        page.pack(fill="both", expand=True)
        # The mode tabs and the Watchlist belong to colonisation.
        if colonise:
            self._mode_tabs.pack(side="right", anchor="s", pady=(0, 2), before=self._about_btn)
            self.watch_btn.pack(side="right", anchor="s", padx=(0, 6), pady=(0, 2),
                                after=self._about_btn)
        else:
            self._mode_tabs.pack_forget()
            self.watch_btn.pack_forget()
            if not page.ref_var.get().strip() or not page.hits:
                page.ref_var.set(self.ref_var.get().strip() or page.ref_var.get())
        if self.prefs.get("page") != key:
            self.prefs["page"] = key
            try:
                state.save_prefs(self.prefs)
            except OSError:
                pass

    def _on_escape(self) -> None:
        if self._page != PAGE_COLONISE:
            page = self._page_frames[self._page]
            if page.busy():
                page.cancel()
        elif self._busy():
            self.cancel_search()

    def _field(self, parent, label: str) -> ttk.Frame:
        box = ttk.Frame(parent, style="Card.TFrame")
        box.pack(side="left", padx=(0, 18), anchor="s")
        lbl = ttk.Label(box, text=label, style="Section.TLabel")
        lbl.pack(anchor="w", pady=(0, 3))
        box.label = lbl  # type: ignore[attr-defined]
        return box

    def _build_controls(self) -> None:
        card = ttk.Frame(self.colonise_page, style="Card.TFrame", padding=(14, 10, 14, 10))
        card.pack(fill="x", padx=16, pady=(8, 0))
        row = ttk.Frame(card, style="Card.TFrame")
        row.pack(fill="x")

        box = self.ref_box = self._field(row, "REFERENCE SYSTEM")
        # Treat as colonised sits on the label's line, so the entries below
        # still line up: the reference counts as inhabited for the search,
        # to see what a colony there would open up.
        box.label.pack_forget()
        head = ttk.Frame(box, style="Card.TFrame")
        head.pack(fill="x", pady=(0, 3))
        box.label = ttk.Label(head, text="REFERENCE SYSTEM",  # type: ignore[attr-defined]
                              style="Section.TLabel")
        box.label.pack(side="left")
        self.as_colonised_var = tk.BooleanVar(value=False)
        self.as_colonised_check = ttk.Checkbutton(
            head, text="Treat as colonised", variable=self.as_colonised_var,
            style="Small.TCheckbutton", command=self._on_mode_change)
        self.as_colonised_check.pack(side="right", padx=(12, 0))
        self.ref_var = tk.StringVar(value="Sol")
        self.target_var = tk.StringVar(value="")   # the system in targeted mode
        ref_entry = self.ref_entry = ttk.Entry(box, textvariable=self.ref_var, width=26)
        ref_entry.pack()
        ref_entry.bind("<Return>", lambda _e: self.start_search())

        # Fields that only apply to list searches (not targeted), with labels.
        self._list_fields: list[tuple[ttk.Frame, list]] = []
        box = self._field(row, "RADIUS LY")
        self.radius_var = tk.StringVar(value="150")
        spin = ttk.Spinbox(box, from_=10, to=2000, increment=10,
                           textvariable=self.radius_var, width=6)
        spin.pack()
        self._list_fields.append((box, [spin]))

        box = self._field(row, "BODIES")
        inner = ttk.Frame(box, style="Card.TFrame")
        inner.pack()
        self.min_bodies_var = tk.StringVar(value="10")
        lo = ttk.Spinbox(inner, from_=1, to=999, textvariable=self.min_bodies_var, width=4)
        lo.pack(side="left")
        ttk.Label(inner, text=" – ", style="CardMuted.TLabel").pack(side="left")
        self.max_bodies_var = tk.StringVar(value="999")
        hi = ttk.Spinbox(inner, from_=1, to=999, textvariable=self.max_bodies_var, width=4)
        hi.pack(side="left")
        self._list_fields.append((box, [lo, hi]))

        box = self._field(row, "CANDIDATES")
        self.max_results_var = tk.StringVar(value="200")
        spin = ttk.Spinbox(box, from_=50, to=1000, increment=50,
                           textvariable=self.max_results_var, width=5)
        spin.pack()
        self._list_fields.append((box, [spin]))

        self.bridges_box = self._field(row, "MAX BRIDGES")
        self.max_bridges_var = tk.StringVar(value="3")
        self.max_bridges_spin = ttk.Spinbox(self.bridges_box, from_=1, to=MAX_BRIDGES_LIMIT,
                                            textvariable=self.max_bridges_var, width=4)
        self.max_bridges_spin.pack()

        self.cancel_btn = ttk.Button(row, text="Cancel", command=self.cancel_search,
                                     state="disabled")
        self.cancel_btn.pack(side="right", anchor="s")
        self.search_btn = ttk.Button(row, text="SEARCH", style="Accent.TButton",
                                     command=self.start_search)
        self.search_btn.pack(side="right", anchor="s", padx=(0, 6))

        row2 = ttk.Frame(card, style="Card.TFrame")
        row2.pack(fill="x", pady=(10, 0))
        box = self._field(row2, "SYSTEM PURPOSE")
        self._purpose_keys = {name: key for key, name in purposes.CHOICES}
        self.purpose_var = tk.StringVar(value=purposes.CHOICES[0][1])
        combo = ttk.Combobox(box, textvariable=self.purpose_var, state="readonly",
                             values=[name for _k, name in purposes.CHOICES], width=27)
        combo.pack()
        combo.bind("<<ComboboxSelected>>", lambda _e: self._on_purpose_change())

        box = self._field(row2, "FILTER")
        inner = ttk.Frame(box, style="Card.TFrame")
        inner.pack(pady=(4, 4))  # line up with the taller entry fields
        self.hide_unfit_var = tk.BooleanVar(value=True)
        self.hide_unfit_check = ttk.Checkbutton(inner, text="Hide systems that don't fit",
                                                variable=self.hide_unfit_var)
        self.hide_unfit_check.pack(side="left")

        # Must-have picks: only systems with every ticked body are searched.
        box = self._field(row2, "MUST HAVE")
        self.pick_vars = {key: tk.BooleanVar(value=False) for key in features.PICKS}
        self.picks_match_var = tk.StringVar(value=MATCH_ALL)
        self.picks_btn = ttk.Menubutton(box, text="Anything", width=30,
                                        style="Small.TMenubutton")
        # A panel, not a menu: it stays open while several things are ticked.
        self.picks_panel = pickpanel.PickPanel(
            self.picks_btn, self.pick_vars, self.picks_match_var,
            [(MATCH_ALL, "Has everything ticked"), (MATCH_ANY, "Has any one ticked")],
            self._on_picks_change)
        self.picks_btn.pack(pady=(1, 0))
        self._list_fields.append((box, [self.picks_btn]))

        self.purpose_blurb_var = tk.StringVar()
        blurb = ttk.Label(row2, textvariable=self.purpose_blurb_var, style="CardMuted.TLabel",
                          justify="left")
        blurb.pack(side="left", fill="x", expand=True, anchor="s", pady=(0, 4))
        # Wrap to the space the label actually gets, not the whole row.
        blurb.bind("<Configure>", lambda e: blurb.configure(wraplength=max(e.width - 4, 150)))

        # The mode explanation sits behind one line: useful the first time,
        # clutter after that.
        self.hint_var = tk.StringVar()
        hint = ttk.Label(card, textvariable=self.hint_var, style="CardMuted.TLabel",
                         justify="left")
        card.bind("<Configure>", lambda e: hint.configure(wraplength=max(e.width - 30, 300)))
        self._hint_toggle = self._toggle_link(card, "About this mode", hint,
                                              dict(fill="x", pady=(2, 0)))
        self._hint_toggle.pack(anchor="w", pady=(8, 0))

        self.bind("<Escape>", lambda _e: self._on_escape())

    def _build_body(self) -> None:
        panes = self.panes = ttk.PanedWindow(self.colonise_page, orient="vertical")
        panes.pack(fill="both", expand=True, padx=16, pady=(10, 0))

        # --- results
        results = ttk.Frame(panes, style="Card.TFrame", padding=(10, 8, 10, 10))
        top = ttk.Frame(results, style="Card.TFrame")
        top.pack(fill="x", pady=(0, 6))
        ttk.Label(top, text="RESULTS", style="Section.TLabel").pack(side="left")
        ttk.Button(top, text="Save", style="Small.TButton",
                   command=self._save_snapshot).pack(side="left", padx=(14, 2))
        self.saves_btn = ttk.Menubutton(top, text="Saved", style="Small.TMenubutton")
        self.saves_menu = tk.Menu(self.saves_btn, tearoff=False, background=theme.SURFACE_2,
                                  foreground=theme.TEXT, activebackground=theme.ACCENT_DIM,
                                  activeforeground="#ffd9b3", borderwidth=0,
                                  postcommand=self._fill_saves_menu)
        self.saves_btn["menu"] = self.saves_menu
        self.saves_btn.pack(side="left", padx=2)
        ttk.Button(top, text="Export CSV", style="Small.TButton",
                   command=self._export_csv).pack(side="left", padx=2)
        cols = ttk.Menubutton(top, text="Columns", style="Small.TMenubutton")
        self._columns_menu = self._new_menu(cols)
        self._column_vars: dict[str, tk.BooleanVar] = {}
        hidden = set(self.prefs.get("hidden_columns") or [])
        for key, (title, _w, _a) in COLUMNS.items():
            if key in ALWAYS_SHOWN_COLUMNS:
                continue
            var = self._column_vars[key] = tk.BooleanVar(value=key not in hidden)
            self._columns_menu.add_checkbutton(label=title.title(), variable=var,
                                               command=self._on_columns_change)
        cols["menu"] = self._columns_menu
        cols.pack(side="left", padx=2)

        # Actions on the selected row(s).
        acts = ttk.Frame(top, style="Card.TFrame")
        acts.pack(side="left", padx=(16, 0))
        ttk.Label(acts, text="SELECTED", style="Section.TLabel").pack(side="left", padx=(0, 6))
        for text, cmd in (("Plan bridge", self.plan_selected),
                          ("★ Watch", self.watch_selected)):
            ttk.Button(acts, text=text, style="Small.TButton",
                       command=cmd).pack(side="left", padx=2)
        # One button for both: it reads Unflag when every selected row is flagged.
        self.flag_btn = ttk.Button(acts, text=FLAG_LABEL, style="Small.TButton",
                                   command=self._toggle_flag)
        self.flag_btn.pack(side="left", padx=2)
        more = ttk.Menubutton(acts, text="More", style="Small.TMenubutton")
        self._more_menu = self._new_menu(more)
        for text, cmd in (("Copy rows", self._copy_rows),
                          ("Targeted search", self.target_selected),
                          ("Refresh live", self.refresh_selected)):
            self._more_menu.add_command(label=text, command=cmd)
        more["menu"] = self._more_menu
        more.pack(side="left", padx=2)
        # Right-click on a row: every row action in one place.
        self._row_menu = self._new_menu(self)
        self._acts = acts
        # The summary gets a line of its own under the buttons: next to them
        # it was cut off once the row actions filled the bar. It wraps rather
        # than cuts, and is only shown when there's something to say. The
        # buttons that come and go with the results sit on that line too, so
        # the bar above keeps a fixed width: Back to results on the left,
        # Check more on the right.
        self._results_top = top
        row = self._summary_row = ttk.Frame(results, style="Card.TFrame")
        self.summary_var = tk.StringVar(value="")
        self._summary_label = ttk.Label(row, textvariable=self.summary_var,
                                        style="CardMuted.TLabel", anchor="e", justify="right")
        self._summary_label.pack(side="left", fill="x", expand=True)
        self._summary_label.bind(
            "<Configure>", lambda e: self._summary_label.configure(wraplength=max(e.width, 200)))
        self.summary_var.trace_add("write", lambda *_a: self._place_summary())
        self.back_btn = ttk.Button(row, text="◀ Back to results", style="Small.TButton",
                                   command=self._go_back, width=0)
        # Shown when a must-have needs checking in full data and some
        # candidates didn't get it: fetches the next batch on request only.
        self.more_btn = ttk.Button(row, style="Small.TButton", command=self.check_more,
                                   width=0)
        # This bar is the busiest in the window: let its buttons take the
        # width of their labels rather than the theme's minimum, so it still
        # fits at the smallest window size.
        for row in (top, acts):
            for child in row.winfo_children():
                if isinstance(child, (ttk.Button, ttk.Menubutton)):
                    child.configure(width=0)

        # Colour key, below the table: row colours on the first line, the
        # name symbols and other notes on the second.
        legend = ttk.Frame(results, style="Card.TFrame")
        legend.pack(side="bottom", fill="x", pady=(6, 0))
        colours = ttk.Frame(legend, style="Card.TFrame")
        colours.pack(fill="x")
        for colour, text in (
                (theme.ACCENT, "♛ Top 3 scores"),
                (theme.WARN, "Someone else is claiming within 15 LY"),
                (theme.FAINT, "Claimed, no route, or doesn't fit the purpose"),
                (theme.BAD, "⚑ You flagged it unavailable")):
            tk.Label(colours, text="■", foreground=colour, background=theme.SURFACE,
                     font=self.fonts.small).pack(side="left", padx=(0, 4))
            tk.Label(colours, text=text, foreground=theme.MUTED, background=theme.SURFACE,
                     font=self.fonts.small).pack(side="left", padx=(0, 16))
        # Only while the results treat a system as colonised (the summary names it).
        self._colonised_legend = tk.Label(colours, text="◇ Only treated as colonised",
                                          foreground=theme.INFO, background=theme.SURFACE,
                                          font=self.fonts.small)
        notes = ttk.Frame(legend, style="Card.TFrame")
        self._toggle_link(colours, "Symbols", notes,
                          dict(fill="x", pady=(2, 0))).pack(side="right")
        for text, font in (
                ("? May be claimed: check in game", self.fonts.small),
                ("⚠ Raven Colonial shows a nickname, architect or structures: "
                 "a hint, not a claim", self.fonts.small),
                ("Italic: search data only, no full record yet", self.fonts.italic)):
            tk.Label(notes, text=text, foreground=theme.MUTED, background=theme.SURFACE,
                     font=font).pack(side="left", padx=(0, 16))
        tk.Label(notes, text="≥ bridges: the least it could take, until the route is planned",
                 foreground=theme.FAINT, background=theme.SURFACE,
                 font=self.fonts.small).pack(side="right")

        table = ttk.Frame(results, style="Card.TFrame")
        table.pack(fill="both", expand=True)
        # Extended: select several rows (Ctrl/Shift-click) to refresh together.
        self.tree = ttk.Treeview(table, columns=list(COLUMNS), show="headings",
                                 selectmode="extended")
        for key, (label, width, anchor) in COLUMNS.items():
            self.tree.heading(key, text=label, anchor=anchor if anchor != "e" else "e",
                              command=lambda k=key: self._on_heading(k))
            self.tree.column(key, width=width, minwidth=40, anchor=anchor,
                             stretch=(key in ("rings", "hv", "route", "fit")))
        vsb = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(table, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        table.rowconfigure(0, weight=1)
        table.columnconfigure(0, weight=1)
        self.loading = LoadingCard(table, self.fonts)
        self.notice = NoticeCard(self.colonise_page, table, self.fonts)

        self.tree.tag_configure("stripe_a", background=theme.STRIPE_A)
        self.tree.tag_configure("stripe_b", background=theme.STRIPE_B)
        self.tree.tag_configure("top", foreground=theme.ACCENT)
        self.tree.tag_configure("race", foreground=theme.WARN)
        self.tree.tag_configure("dim", foreground=theme.FAINT)
        self.tree.tag_configure("estimate", font=self.fonts.italic)
        self.tree.tag_configure("flagged", foreground=theme.BAD)

        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Button-3>", self._on_row_menu)
        self.tree.bind("<Double-1>", lambda _e: self._open_link("spansh"))
        self.tree.bind("<Control-c>", lambda _e: self._copy_selection())
        self.tree.bind("<Control-a>", self._select_all_rows)
        self.tree.bind("<F5>", lambda _e: self.refresh_selected())
        # Hovering a Notable cell lists every sight with its bodies; hovering
        # a cut-off cell in a long-text column shows all of it.
        self._tip: tk.Toplevel | None = None
        self._tip_row: tuple[str, str] | None = None
        self.tree.bind("<Motion>", self._on_tree_motion)
        self.tree.bind("<Leave>", lambda _e: self._hide_tip())
        panes.add(results, weight=3)

        # --- details
        details = ttk.Frame(panes, style="Card.TFrame", padding=(10, 8, 10, 10))
        head = ttk.Frame(details, style="Card.TFrame")
        head.pack(fill="x")
        ttk.Label(head, text="CLAIM ROUTE", style="Section.TLabel").pack(side="left")

        # One toolbar row instead of a button column: fits at any scaling and
        # leaves the detail text the full width.
        actions = ttk.Frame(head, style="Card.TFrame")
        actions.pack(side="right")
        # Orange so it stands out.
        ttk.Button(actions, text="Map", style="SmallAccent.TButton",
                   command=self.show_map).pack(side="left", padx=(0, 4))
        for group, buttons in (
            ("COPY", (("Name", self._copy_name),
                      ("Whole route", self._copy_route))),
            ("OPEN", (("Spansh", lambda: self._open_link("spansh")),)),
        ):
            ttk.Label(actions, text=group, style="Section.TLabel").pack(side="left",
                                                                         padx=(14, 6))
            for text, cmd in buttons:
                ttk.Button(actions, text=text, style="Small.TButton",
                           command=cmd).pack(side="left", padx=2)
        sites = ttk.Menubutton(actions, text="More sites", style="Small.TMenubutton")
        menu = self._new_menu(sites)
        for text, cmd in (("Bridge plotter", self._open_bridge_plotter),
                          ("Raven Colonial", lambda: self._open_link("raven")),
                          ("Inara", lambda: self._open_link("inara")),
                          ("EDSM", lambda: self._open_link("edsm"))):
            menu.add_command(label=text, command=cmd)
        sites["menu"] = menu
        sites.pack(side="left", padx=2)

        self.route_view = RouteView(details, self.fonts,
                                    on_click=lambda name: self._copy(name, "system"))
        self.route_view.pack(fill="x", pady=(4, 6))
        tk.Frame(details, height=1, background=theme.BORDER).pack(fill="x", pady=(0, 8))

        lower = ttk.Frame(details, style="Card.TFrame")
        lower.pack(fill="both", expand=True)

        self.detail_text = tk.Text(
            lower, height=9, wrap="word", state="disabled", relief="flat", borderwidth=0,
            background=theme.SURFACE, foreground=theme.TEXT, font=self.fonts.base,
            insertbackground=theme.TEXT, selectbackground=theme.ACCENT_DIM,
            highlightthickness=0, padx=4, pady=2, spacing1=1, spacing3=1)
        dsb = ttk.Scrollbar(lower, orient="vertical", command=self.detail_text.yview)
        self.detail_text.configure(yscrollcommand=dsb.set)
        dsb.pack(side="right", fill="y")
        self.detail_text.pack(side="left", fill="both", expand=True)
        t = self.detail_text
        t.tag_configure("title", font=self.fonts.big, foreground=theme.TEXT)
        t.tag_configure("muted", foreground=theme.MUTED)
        t.tag_configure("faint", foreground=theme.FAINT)
        t.tag_configure("section", font=self.fonts.heading, foreground=theme.FAINT,
                        spacing1=10, spacing3=3)
        t.tag_configure("score", font=self.fonts.big, foreground=theme.ACCENT)
        # BUILD PLAN opens and closes on a click on its heading.
        t.tag_configure("plan_head", foreground=theme.INFO)
        t.tag_configure("plan_body", elide=True)
        t.tag_bind("plan_head", "<Button-1>", lambda _e: self._toggle_build_plan())
        t.tag_bind("plan_head", "<Enter>", lambda _e: t.configure(cursor="hand2"))
        t.tag_bind("plan_head", "<Leave>", lambda _e: t.configure(cursor=""))
        t.tag_configure("flag", font=self.fonts.big, foreground=theme.BAD)
        t.tag_configure("bold", font=self.fonts.bold)
        t.tag_configure("mono", font=self.fonts.mono)
        t.tag_configure("bar", font=self.fonts.mono, foreground=theme.ACCENT)
        t.tag_configure("neg", font=self.fonts.mono, foreground=theme.BAD)
        t.tag_configure("warn", foreground=theme.WARN)
        t.tag_configure("good", foreground=theme.GOOD)
        t.tag_configure("bad", foreground=theme.BAD)
        t.tag_configure("info", foreground=theme.INFO)
        t.tag_configure("indent", lmargin1=22, lmargin2=22)
        panes.add(details, weight=2)

        # Initial split favours the table; the sash stays draggable.
        def place_sash(_e=None) -> None:
            height = panes.winfo_height()
            if height > 200:
                panes.sashpos(0, int(height * 0.55))
                panes.unbind("<Map>")
        panes.bind("<Map>", lambda _e: self.after(50, place_sash))

    def _build_statusbar(self) -> None:
        bar = ttk.Frame(self.colonise_page, style="Status.TFrame", padding=(16, 5))
        # Placed before the panes, so in a small window they shrink and the
        # bar stays in sight.
        bar.pack(side="bottom", fill="x", pady=(10, 0), before=self.panes)
        self.status_var = tk.StringVar(value="Ready. Enter a reference system and hit Search.")
        ttk.Label(bar, textvariable=self.status_var, style="Status.TLabel").pack(side="left")
        self.progress = ttk.Progressbar(bar, length=260, mode="determinate",
                                        style="Accent.Horizontal.TProgressbar")
        self.progress.pack(side="right")

    def _on_mode_change(self) -> None:
        mode = self.mode_var.get()
        target = mode == MODE_TARGET
        bridges = mode in (MODE_BRIDGE, MODE_TARGET)
        self.max_bridges_spin.config(state="normal" if bridges else "disabled")
        self.bridges_box.label.configure(  # type: ignore[attr-defined]
            foreground=theme.ACCENT if bridges else theme.FAINT)
        self.ref_entry.configure(textvariable=self.target_var if target else self.ref_var)
        self.ref_box.label.configure(  # type: ignore[attr-defined]
            text="SYSTEM" if target else "REFERENCE SYSTEM",
            foreground=theme.ACCENT if target else theme.FAINT)
        for box, widgets in self._list_fields:
            box.label.configure(foreground=theme.BORDER if target else theme.FAINT)
            for w in widgets:
                w.state(["disabled"] if target else ["!disabled"])
        # A targeted search started from a row keeps that search's setting.
        self.as_colonised_check.state(["disabled"] if target else ["!disabled"])
        self._on_purpose_change()
        reach = f"{spansh.CLAIM_RANGE_LY:.0f} LY"
        colonised = self.as_colonised_var.get()
        if target:
            self.hint_var.set(
                "Looks up one system by name, whatever state it's in. You get its score, "
                "the full breakdown and a live check of its claim status. If it's more "
                f"than {reach} from inhabited space, a bridge route is planned to it "
                "using Max bridges.")
            self.ref_entry.focus_set()
        elif mode == MODE_BRIDGE and colonised:
            self.hint_var.set(
                "Treats the reference system as if you had colonised it. Looks for empty "
                f"systems too far out to claim from it (more than {reach}) that a chain of "
                "cheap outposts from it can reach. Routes start at the reference, or at "
                "inhabited space where that is closer. Systems it opens up are marked ◇: "
                "nothing is claimable from it until it's yours and its port is built.")
        elif colonised:
            self.hint_var.set(
                "Treats the reference system as if you had colonised it. Looks for empty "
                f"systems within {reach} of it, or of inhabited space, that you could claim "
                "once it's yours and its port is built. Systems it opens up are marked ◇. "
                "The radius only matters up to the claim range of the reference and of "
                "inhabited space.")
        elif mode == MODE_BRIDGE:
            self.hint_var.set(
                f"Looks for empty systems that are too far out to claim directly (more "
                f"than {reach} from anyone), but that you can reach by building a chain of "
                "cheap outposts. The most promising routes are worked out for you. A "
                "bridge count marked ≥ is the least it could take; click the row and its "
                "route gets planned.")
        else:
            self.hint_var.set(
                f"Looks for empty systems within {reach} of inhabited space, so you can "
                "claim them today. Anything with stations, a controlling faction or a "
                "permit lock is left out; fleet carriers don't count. Press Enter to "
                "search, Esc to stop, and double-click a row to open it on Spansh.")

    def _on_purpose_change(self) -> None:
        key = self._purpose_keys[self.purpose_var.get()]
        if key == purposes.NONE_KEY:
            self.purpose_blurb_var.set("Ranks systems on general colonisation value: room "
                                       "to build, rings, valuable worlds, signals and a "
                                       "tidy layout.")
            self.hide_unfit_check.state(["disabled"])
        else:
            p = purposes.PURPOSES[key]
            self.purpose_blurb_var.set(p.blurb)
            self.hide_unfit_check.state(["!disabled"])
        if self.mode_var.get() == MODE_TARGET:
            self.hide_unfit_check.state(["disabled"])  # one system is always shown

    def _picks(self) -> list[str]:
        return [k for k, var in self.pick_vars.items() if var.get()]

    def _match_any(self) -> bool:
        return self.picks_match_var.get() == MATCH_ANY

    def _on_picks_change(self) -> None:
        picks = self._picks()
        if not picks:
            text = "Anything"
        elif len(picks) <= 2:
            text = features.joined(picks, self._match_any())
            text = text[0].upper() + text[1:]
        elif self._match_any():
            text = f"Any of {len(picks)} ({features.SHORT[picks[0]]}, …)"
        else:
            text = f"{len(picks)} things ({features.SHORT[picks[0]]}, …)"
        self.picks_btn.configure(text=text)

    def _on_columns_change(self) -> None:
        self.prefs["hidden_columns"] = [k for k, v in self._column_vars.items() if not v.get()]
        try:
            state.save_prefs(self.prefs)
        except OSError:
            pass
        self._apply_columns(*self._columns_for)

    def _new_menu(self, parent) -> tk.Menu:
        return tk.Menu(parent, tearoff=False, background=theme.SURFACE_2,
                       foreground=theme.TEXT, activebackground=theme.ACCENT_DIM,
                       activeforeground="#ffd9b3", selectcolor=theme.ACCENT, borderwidth=0)

    def _toggle_link(self, parent, text: str, target, pack: dict) -> tk.Label:
        """A small 'ⓘ text' link that shows or hides ``target``."""
        link = tk.Label(parent, text=f"ⓘ {text}", foreground=theme.INFO,
                        background=theme.SURFACE, font=self.fonts.small, cursor="hand2")

        def toggle(_e=None) -> None:
            if target.winfo_manager():
                target.pack_forget()
                link.configure(text=f"ⓘ {text}")
            else:
                target.pack(**pack)
                link.configure(text=f"ⓘ Hide {text[0].lower() + text[1:]}")
        link.bind("<Button-1>", toggle)
        return link

    def _all_flagged(self) -> bool:
        iids = [i for i in self.tree.selection() if i in self.results]
        return bool(iids) and all(self._is_flagged(self.results[i].id64) for i in iids)

    def _update_flag_btn(self) -> None:
        self.flag_btn.configure(text="Unflag" if self._all_flagged() else FLAG_LABEL)

    def _toggle_flag(self) -> None:
        self._set_flags(flag=not self._all_flagged())

    def _on_row_menu(self, event) -> None:
        row = self.tree.identify_row(event.y)
        if not row:
            return
        if row not in self.tree.selection():
            self.tree.selection_set(row)
            self.tree.focus(row)
        m = self._row_menu
        m.delete(0, "end")
        for text, cmd in (("Plan bridge", self.plan_selected),
                          ("★ Watch", self.watch_selected),
                          ("Unflag" if self._all_flagged() else FLAG_LABEL, self._toggle_flag),
                          None,
                          ("Copy rows", self._copy_rows),
                          ("Targeted search", self.target_selected),
                          ("Refresh live", self.refresh_selected)):
            if text is None:
                m.add_separator()
            else:
                m.add_command(label=text[0], command=text[1])
        m.tk_popup(event.x_root, event.y_root)
        m.grab_release()

    def _apply_columns(self, mode: str, purpose: str) -> None:
        hidden = set()
        if mode == MODE_DIRECT:
            hidden |= set(BRIDGE_ONLY_COLUMNS)
        if mode == MODE_TARGET:
            hidden |= set(TARGET_HIDDEN_COLUMNS)
        if purpose == purposes.NONE_KEY:
            hidden |= set(PURPOSE_ONLY_COLUMNS)
        hidden |= set(self.prefs.get("hidden_columns") or [])
        self._columns_for = (mode, purpose)
        self.tree["displaycolumns"] = [c for c in COLUMNS if c not in hidden]
        self.tree.heading("claim", text="NEAREST POPULATED (LY)" if mode != MODE_DIRECT
                          else COLUMNS["claim"][0])

    # -------------------------------------------------------------- search --
    def _busy(self) -> bool:
        return bool(self.worker and self.worker.is_alive())

    def start_search(self) -> None:
        if self._busy():
            return
        mode = self.mode_var.get()
        if mode == MODE_TARGET:
            self._start_target_search(self.target_var.get().strip())
            return
        try:
            ref = self.ref_var.get().strip()
            radius = float(self.radius_var.get())
            min_bodies = int(self.min_bodies_var.get())
            max_bodies = int(self.max_bodies_var.get())
            max_results = int(self.max_results_var.get())
            max_bridges = int(self.max_bridges_var.get()) if mode == MODE_BRIDGE else 0
            if not ref:
                raise ValueError("Reference system is required.")
            if max_bodies < min_bodies:
                raise ValueError("Max bodies must be at least min bodies.")
            if mode == MODE_BRIDGE and not 1 <= max_bridges <= 10:
                raise ValueError("Max bridges must be between 1 and 10.")
        except ValueError as exc:
            messagebox.showerror("Invalid input", str(exc))
            return

        purpose = self._purpose_keys[self.purpose_var.get()]
        self._back = None
        self._reset_results(mode, max_bridges, purpose)
        self._start_worker(self._search_worker,
                           ref, radius, min_bodies, max_bodies, max_results,
                           self._picks(), mode, max_bridges, purpose,
                           self.hide_unfit_var.get(), self.as_colonised_var.get(),
                           self._match_any(),
                           plan=self._search_plan(mode, max_results, purpose, max_bridges,
                                                  self._picks(), self._match_any()))

    def _reset_results(self, mode: str, max_bridges: int, purpose: str) -> None:
        self.tree.delete(*self.tree.get_children())
        self.results.clear()
        self._top_iids.clear()
        self.hits.clear()
        self.plans.clear()
        self._replaced.clear()
        self.planning.clear()
        self._nb_cache.clear()
        self._live.clear()
        self.result_mode = mode
        self.result_max_bridges = max_bridges
        self.result_purpose = purpose
        self.hidden = (0, 0)
        self.past_limit = ""
        self._set_more(None)
        self._sort_state = ("score", True)
        self.query = self._settings()
        self.searched_at = time.time()
        self._apply_columns(mode, purpose)
        self._update_back_button()
        self._update_summary()
        self._show_detail(None)
        self._map_changed()

    def _anchor(self) -> dict | None:
        """The system the shown results treat as colonised, if any. Read from
        the search, never the tick box: unticking it doesn't change results
        already shown, and a reopened save keeps its own."""
        return (self.query or {}).get("anchor")

    def _start_target_search(self, name: str, anchor: dict | None = None) -> None:
        if not name:
            messagebox.showerror("Invalid input", "Type the name of the system to look up.")
            return
        try:
            max_bridges = int(self.max_bridges_var.get())
            if not 1 <= max_bridges <= 10:
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid input", "Max bridges must be between 1 and 10.")
            return
        purpose = self._purpose_keys[self.purpose_var.get()]
        self._reset_results(MODE_TARGET, max_bridges, purpose)
        if anchor and self.query is not None:
            self.query["anchor"] = anchor
            self._update_summary()
        plan = [("lookup", 1), ("names", 1), ("dumps", 1), ("recheck", 1),
                ("routes", 1), ("bridgecheck", max_bridges)]
        self._start_worker(self._target_worker, name, max_bridges, purpose, anchor,
                           plan=plan)

    def target_selected(self) -> None:
        """Targeted search on the selected row, keeping the current results
        so Back can return to them."""
        s = self._selected()
        if s is None:
            self._status("Select a system first.")
            return
        if self._busy():
            self._status("Wait for the current search to finish (or press Esc).")
            return
        # A row from a Treat as colonised search keeps it.
        self._open_target(s.name, self._anchor())

    def _open_target(self, name: str, anchor: dict | None) -> None:
        """Targeted search on ``name``, keeping the current results so Back
        can return to them."""
        if self.result_mode != MODE_TARGET:
            back = self._snapshot() if self.results else None
            back_more = self._more if self.results else None
        else:
            back, back_more = self._back, self._back_more
        self.target_var.set(name)
        self.mode_var.set(MODE_TARGET)
        self._on_mode_change()
        self._start_target_search(name, anchor)
        self._back, self._back_more = back, back_more
        self._update_back_button()

    def _start_worker(self, target, *args,
                      plan: list[tuple[str, float]] | None = None) -> None:
        """Run ``target`` in a thread. ``plan`` lists the phases it will go
        through (eta.Estimator) so the loading card can estimate time left."""
        self.cancel_event.clear()
        self.search_btn.config(state="disabled")
        self.cancel_btn.config(state="normal")
        self.progress["value"] = 0
        self.estimator.start(plan or [])
        self._eta_shown = None
        self._loading_text = "Starting…"
        self.notice.hide()
        self._show_loading()
        self.worker = threading.Thread(target=target, args=args, daemon=True)
        self.worker.start()

    def cancel_search(self) -> None:
        self.cancel_event.set()
        self._status("Cancelling…")

    def _neighbours(self, name: str) -> list[dict]:
        """spansh.neighbours with a per-search cache: nearby targets share
        most of their bridge candidates. Systems already re-checked live
        carry their live claim status, so a freshly claimed one is neither
        offered as a bridge nor missed as competition."""
        with self._nb_lock:
            found = self._nb_cache.get(name)
        if found is None:
            found = spansh.neighbours(name)
            with self._nb_lock:
                self._nb_cache[name] = found
        live = self._live
        return [spansh.overlay_live(h, live.get(h["id64"])) for h in found] if live else found

    def _neighbours_toward(self, node: dict, anchor: dict) -> list[dict]:
        """spansh.neighbours_toward with the same cache and live overlay as
        _neighbours (only asked for where a neighbours page was full)."""
        key = ("toward", node["name"], anchor["id64"])
        with self._nb_lock:
            found = self._nb_cache.get(key)
        if found is None:
            found = spansh.neighbours_toward(node, anchor)
            with self._nb_lock:
                self._nb_cache[key] = found
        live = self._live
        return [spansh.overlay_live(h, live.get(h["id64"])) for h in found] if live else found

    def _plan(self, hit: dict, max_bridges: int,
              anchor: dict | None) -> bridging.BridgePlan:
        """bridging.plan_route with this search's helpers. Runs in a worker."""
        return bridging.plan_route(hit, max_bridges, self._neighbours,
                                   spansh.resolve_system_names, self.cancel_event,
                                   avoid=self._flagged_ids(), anchor=anchor,
                                   toward=self._neighbours_toward)

    def _set_more(self, more: dict | None) -> None:
        """Show Check more while candidates are waiting to be checked."""
        self._more = more
        if not hasattr(self, "more_btn"):
            return
        if more and more["hits"]:
            total = len(more["hits"])
            n = min(total, DETAIL_FETCH_LIMIT)
            text = f"Check {n} more" if n == total else f"Check {n} more of {total}"
            likely = more.get("likely")
            if likely is not None:
                # Unchecked candidates are in likeliest-first order.
                n_likely = sum(1 for h in more["hits"] if h["id64"] in likely)
                text = (f"Check {n} unlikely" if not n_likely
                        else f"{text} ({n_likely} likely)")
            self.more_btn.configure(text=text)
            if not self.more_btn.winfo_manager():
                self.more_btn.pack(side="right", padx=(12, 0), before=self._summary_label)
        else:
            self.more_btn.pack_forget()
        self._place_summary()

    def check_more(self) -> None:
        """Fetch full data for the next batch of candidates a must-have
        still needs checking in, and add the ones that have it."""
        if self._busy() or not self._more:
            return
        batch = self._more["hits"][:DETAIL_FETCH_LIMIT]
        self._start_worker(self._more_worker, batch, dict(self._more),
                           plan=[("dumps", len(batch)), ("recheck", RECHECK_LIMIT)])

    def _more_worker(self, batch: list[dict], more: dict) -> None:
        q = self.msg_queue
        picks, purpose = more["picks"], more["purpose"]
        found_by = more.get("found_by")
        wanted = features.joined(features.confirmed_picks(picks), found_by is not None)
        try:
            q.put(("phase", "dumps", len(batch)))
            q.put(("status", f"Fetching full data for {len(batch)} more candidates"))
            dumps = spansh.fetch_dumps_parallel(
                [h["id64"] for h in batch], cancel_event=self.cancel_event,
                progress=lambda done, total: q.put(("progress", done, total)))
            kept, _unchecked, _lacking = features.keep_confirmed(picks, batch, dumps,
                                                                 found_by)
            scored, hit_by_id, unfit = [], {}, 0
            for hit in kept:
                score = self._score_one(hit, dumps[hit["id64"]], purpose,
                                        more["pop_names"].get(hit.get("nearest_populated_id64"), ""))
                if score.purpose_checked and score.purpose and not score.purpose.fits:
                    unfit += 1
                    if more["hide_unfit"]:
                        continue
                scored.append(score)
                hit_by_id[hit["id64"]] = hit
                q.put(("row", score, hit))
            left = ([h for h in batch if h["id64"] not in dumps]
                    + more["hits"][len(batch):])
            q.put(("more", {**more, "hits": left} if left else None))
            if unfit and more["hide_unfit"]:
                q.put(("hidden", self.hidden[0] + unfit, self.hidden[1]))
            top = sorted(scored, key=lambda x: x.base_score, reverse=True)[:RECHECK_LIMIT]
            _claimed, text = self._live_check(top, hit_by_id) if top else (set(), "")
            q.put(("done", f"Checked {len(dumps)} more candidates: {len(kept)} have "
                           f"{wanted}{text}. {len(left)} still not checked."
                           if left else
                           f"Checked {len(dumps)} more candidates: {len(kept)} have "
                           f"{wanted}{text}. All candidates checked."))
        except spansh.SpanshError as exc:
            q.put(("error", str(exc)))
        except Exception as exc:
            q.put(("error", neterrors.message(exc)))

    def _search_plan(self, mode: str, max_results: int, purpose: str,
                     max_bridges: int, picks: list[str],
                     match_any: bool = False) -> list[tuple[str, float]]:
        limit = PURPOSE_DETAIL_LIMIT if purpose != purposes.NONE_KEY else DETAIL_FETCH_LIMIT
        plan = [("lookup", 1)]
        searches = features.body_searches(picks, match_any)
        plan += [("picks", 2 * len(searches))] if searches else []
        plan += [("search", max_results), ("names", 1), ("dumps", min(limit, max_results)),
                 ("recheck", RECHECK_LIMIT)]
        if mode == MODE_BRIDGE:
            plan += [("routes", ROUTE_PLAN_TARGET),
                     ("bridgecheck", ROUTE_PLAN_TARGET * (max_bridges + 1) / 2)]
        return plan

    def _search_worker(self, ref: str, radius: float, min_bodies: int,
                       max_bodies: int, max_results: int, picks: list[str],
                       mode: str, max_bridges: int,
                       purpose: str, hide_unfit: bool, as_colonised: bool = False,
                       match_any: bool = False) -> None:
        q = self.msg_queue
        bridge = mode == MODE_BRIDGE
        use_purpose = purpose != purposes.NONE_KEY
        progress = lambda done, total: q.put(("progress", done, max(total, 1)))  # noqa: E731
        try:
            noun = (f"bridge targets (up to {max_bridges} bridges)" if bridge
                    else "claimable systems")
            # Spansh rejects a reference name it doesn't know, or one typed in
            # the wrong case, with a bare HTTP 400, so resolve it first.
            q.put(("phase", "lookup", 1))
            q.put(("status", f"Looking up {ref}"))
            found = spansh.find_system(ref)
            canonical = found["name"]
            q.put(("ref_xyz", bridging._xyz(found)))
            if canonical != ref:
                q.put(("reference", canonical))
                ref = canonical
            anchor, note = None, ""
            if as_colonised and (found.get("population") or 0) > 0:
                note = f"{ref} is already inhabited, so Treat as colonised changes nothing. "
            elif as_colonised:
                anchor = spansh.colonised_anchor(found)
                q.put(("anchor", anchor))
                noun = (f"bridge targets from {ref} (up to {max_bridges} bridges)" if bridge
                        else f"systems you could claim once {ref} is colonised")
            q.put(("status", "Checking for special surface sites nearby"))
            hop = spansh.CLAIM_RANGE_LY
            spansh.load_surface_sites(ref, radius + (hop * (max_bridges + 1) if bridge else 0))
            names = picked = None
            # Picks the systems search can filter on go into it directly;
            # the rest need a body search first, which yields system names.
            sys_picks, body_picks = features.split_picks(picks, match_any)
            sys_filters = features.system_filters(picks, match_any)
            if body_picks:
                q.put(("phase", "picks",
                       2 * len(features.body_searches(body_picks, match_any))))
                wanted = features.joined(body_picks, match_any)
                q.put(("status", f"Finding systems with: {wanted}"
                       + (f" (searching each of the {len(body_picks)} on its own, so this "
                          f"takes longer)"
                          if match_any and len(body_picks) > 1 else "")))
                picked = spansh.systems_with(body_picks, ref, radius,
                                             cancel_event=self.cancel_event,
                                             progress=progress, match_any=match_any)
                names = list(picked.systems)
                if self.cancel_event.is_set():
                    q.put(("done", "Search cancelled."))
                    return
                if not names:
                    q.put(("done", f"No system within {radius:g} LY has "
                                   f"{'any' if match_any else 'all'} of: {wanted}. Widen "
                                   f"the radius or {'tick another' if match_any else 'untick a'}"
                                   f" must-have."))
                    return
                have = "might have" if features.confirmed_picks(body_picks) else "have"
                q.put(("status", f"{len(names)} systems {have} {wanted}. Checking which "
                                 f"are {noun}"))
            elif sys_picks:
                wanted = features.joined(sys_picks)
                q.put(("status", f"Searching Spansh for {noun} near {ref} with: {wanted}"))
            else:
                q.put(("status", f"Searching Spansh for {noun} near {ref}"))
            q.put(("phase", "search", max_results))
            hits = spansh.search_candidates(
                ref, radius, min_bodies, max_bodies, max_results,
                cancel_event=self.cancel_event,
                progress=progress,
                populated_ly=(hop, hop * (max_bridges + 1)) if bridge else (0.0, hop),
                names=names,
                body_filters=sys_filters,
                anchor=anchor,
            )
            if self.cancel_event.is_set():
                q.put(("done", "Search cancelled."))
                return
            further = None
            if bridge and anchor is None:
                # Systems left out only for needing one more bridge, so a
                # system 1 LY too far isn't silently missing.
                try:
                    further = spansh.count_one_bridge_further(
                        ref, radius, min_bodies, max_bodies, max_bridges, names,
                        sys_filters)
                except Exception:
                    further = None   # only a note: never fail the search over it
                q.put(("past_limit", spansh.past_limit_text(further, max_bridges,
                                                            MAX_BRIDGES_LIMIT)))
            if not hits:
                more = " or raise max bridges" if bridge else ""
                loosen = "tick another must-have" if match_any and picks else "untick a must-have"
                also = (" with " + " + ".join(features.SHORT[k] for k in sys_picks)
                        if sys_picks and names else "")
                extra = (f" {len(names)} systems {have} {wanted}, but none of them "
                         f"are {noun}{also}." if names else "")
                if anchor:
                    # Around the reference only its claim (or bridge) reach
                    # counts: say so once the radius covers it.
                    reach = hop * (max_bridges + 1) if bridge else hop
                    if radius < reach:
                        q.put(("done", f"No systems matched.{extra} Nothing within "
                                       f"{radius:g} LY of {ref} fits. Widen the radius (up "
                                       f"to {reach:g} LY counts here), lower min bodies, "
                                       f"{loosen}{more}."))
                    else:
                        q.put(("done", f"No systems matched.{extra} Nothing within "
                                       f"{reach:g} LY of {ref} fits. Lower min bodies or "
                                       f"{loosen}{more}; a wider radius won't find "
                                       f"more around {ref}."))
                    return
                remote = spansh.too_remote_text(found, radius, max_bridges if bridge else 0)
                if remote:
                    q.put(("done", note + remote, "colonise"))
                    return
                past = spansh.past_limit_text(further, max_bridges, MAX_BRIDGES_LIMIT,
                                              more=False)
                if past:
                    extra += f" {past[0].upper()}{past[1:]}."
                q.put(("done", f"{note}No systems matched.{extra} Widen the radius, lower min "
                               f"bodies, untick a must-have{more}."))
                return

            q.put(("phase", "names", 1))
            q.put(("status", "Looking up where each claim is bought"))
            pop_names = spansh.resolve_system_names(
                [h["nearest_populated_id64"] for h in hits
                 if h.get("nearest_populated_id64") and not h.get("as_colonised")])
            if anchor:
                pop_names[anchor["id64"]] = anchor["name"]

            # Preliminary ranking from search data decides who gets a full dump;
            # with a purpose, rank by the body types that purpose needs.
            prelim = sorted(hits, key=lambda h: -purposes.prelim_rank(purpose, h))
            if picked and picked.evidence and features.confirmed_picks(picks):
                # Must-haves a full record confirms: the systems whose search
                # results look most likely to pass go first (ties keep the rank).
                prelim.sort(key=lambda h: -picked.evidence.get(h.get("name", ""), 0.0))
            limit = PURPOSE_DETAIL_LIMIT if use_purpose else DETAIL_FETCH_LIMIT
            detail_ids = [h["id64"] for h in prelim[:limit]]
            q.put(("phase", "dumps", len(detail_ids)))
            which = (f"all {len(detail_ids)}" if len(detail_ids) == len(hits)
                     else f"the best {len(detail_ids)}")
            q.put(("status", f"Found {len(hits)} candidates. Fetching full data for "
                             f"{which}"))
            dumps = spansh.fetch_dumps_parallel(
                detail_ids,
                cancel_event=self.cancel_event,
                progress=lambda done, total: q.put(("progress", done, total)),
            )
            scored, kept_hits = [], []
            unfit = unchecked = 0
            # Must-haves only a full record can decide (see features.Pick):
            # the searches found systems that might have them; keep the ones
            # whose full record shows them.
            confirm = features.confirmed_picks(picks)
            found_by = picked.found_by() if match_any and picked else None
            if found_by is not None:
                # A system another pick already settles needs no full record.
                prelim_kept, _u, _l = features.keep_confirmed(picks, prelim, {}, found_by)
                settled = {h["id64"] for h in prelim_kept}
            else:
                settled = set()
            later = ([h for h in prelim if h["id64"] not in dumps and h["id64"] not in settled]
                     if confirm else [])
            # When every such must-have can be rated from the search results,
            # say how many of the unchecked candidates look likely.
            rated = bool(confirm and picked) and all(features.PICKS[k].likely for k in confirm)
            likely = ({h["id64"] for h in later
                       if picked.evidence.get(h.get("name", ""), 0.0) >= LIKELY_EVIDENCE}
                      if rated else None)
            q.put(("more", {"hits": later, "pop_names": pop_names, "picks": picks,
                            "purpose": purpose, "hide_unfit": hide_unfit,
                            "likely": likely, "found_by": found_by} if later else None))
            prelim, unconfirmed, lacking = features.keep_confirmed(picks, prelim, dumps,
                                                                   found_by)
            for hit in prelim:
                dump = dumps.get(hit["id64"])
                score = scoring.score_system(hit, dump)
                score.nearest_populated_name = pop_names.get(
                    hit.get("nearest_populated_id64"), "")
                if picks:
                    score.picks_found = (
                        features.found_in(picks, score.name, dump.get("bodies", []))
                        if dump else self._picks_from_search(picks, score.name, hit, picked))
                    if match_any:   # only the ones it has
                        score.picks_found = [p for p in score.picks_found if p[1]]
                if use_purpose:
                    fit = purposes.evaluate(purpose, dump) if dump else None
                    score.purpose = fit
                    score.purpose_checked = fit is not None
                    score.score = score.base_score = fit.score if fit else 0.0
                    if fit is None:
                        unchecked += 1
                    elif not fit.fits:
                        unfit += 1
                    if hide_unfit and (fit is None or not fit.fits):
                        continue
                scored.append(score)
                kept_hits.append(hit)
                q.put(("row", score, hit))
            q.put(("hidden", unfit if hide_unfit else 0, unchecked if hide_unfit else 0))

            summary = f"{len(hits)} candidates, {len(dumps)} fully scored"
            if confirm:
                wanted = features.joined(picks if match_any else confirm, match_any)
                summary += f", {len(dumps) - lacking} have {wanted}"
                if unconfirmed and likely is not None:
                    n_likely = len(likely)
                    summary += (f" ({unconfirmed} more candidates not checked; none of "
                                f"them look likely to have it)" if not n_likely else
                                f" ({unconfirmed} more candidates not checked yet, "
                                f"{n_likely} of them likely: Check more)")
                elif unconfirmed:
                    summary += (f" ({unconfirmed} more candidates not checked yet: "
                                f"Check more)")
            if picked and picked.capped:
                summary = (f"{summary} (a must-have is very common here, so only the "
                           f"nearest {spansh.BODY_SCAN_CAP:,} matching bodies were used)")
            if use_purpose:
                fits = len(dumps) - unfit
                summary += f", {fits} fit the purpose"
            if self.cancel_event.is_set():
                q.put(("done", f"Stopped: {summary}."))
                return

            rankable = [x for x in scored if x.purpose_checked]
            top = sorted(rankable, key=lambda x: x.base_score, reverse=True)[:RECHECK_LIMIT]
            hit_by_id = {h["id64"]: h for h in kept_hits}
            claimed, text = self._live_check(top, hit_by_id)
            summary += text
            if bridge and not self.cancel_event.is_set():
                text, plans = self._plan_best_first(
                    [x for x in rankable if x.id64 not in claimed], hit_by_id, max_bridges,
                    anchor)
                summary += text
                summary += self._check_bridges(plans, hit_by_id, max_bridges, anchor=anchor)
            q.put(("done", f"{note}Done: {summary}."))
        except bridging.RouteCancelled:
            q.put(("done", "Route planning cancelled; select a row to plan its route."))
        except spansh.SpanshError as exc:
            q.put(("error", str(exc)))
        except Exception as exc:  # network failures, bad system name, ...
            q.put(("error", neterrors.message(exc)))


    def _live_check(self, scores: list[scoring.SystemScore],
                    hit_by_id: dict[int, dict]) -> tuple[set[int], str]:
        """Re-check ``scores`` against Spansh's live records (the search index
        can trail them by about an hour). The live fields are laid over each
        system's search hit, which keeps what the live record lacks (permit,
        landmarks). Runs in the worker thread; returns the id64s that turned
        out to be claimed and a summary fragment."""
        q = self.msg_queue
        if not scores:
            return set(), ""
        q.put(("phase", "recheck", len(scores)))
        q.put(("status", f"Checking the top {len(scores)} for claims made in the "
                         "last hour"))
        records = spansh.fetch_live_records(
            [x.id64 for x in scores], cancel_event=self.cancel_event,
            progress=lambda done, total: q.put(("progress", done, total)))
        self._live.update(records)
        claimed = set()
        for x in scores:
            rec = records.get(x.id64)
            if rec is None:
                continue
            why = spansh.claim_problem(spansh.overlay_live(hit_by_id.get(x.id64) or rec, rec))
            if why:
                claimed.add(x.id64)
            q.put(("live", str(x.id64), why, rec.get("updated_at", "")))
        text = f", top {len(records)} re-checked live"
        if claimed:
            text += f" ({len(claimed)} claimed recently)"
        return claimed, text

    def _plan_best_first(self, scored: list[scoring.SystemScore],
                         hit_by_id: dict[int, dict], max_bridges: int,
                         anchor: dict | None = None
                         ) -> tuple[str, dict[str, bridging.BridgePlan]]:
        """Plan routes for the highest-scoring targets until ROUTE_PLAN_TARGET
        of them have a route (targets with no route drop out of the top).
        Runs in the worker thread."""
        q = self.msg_queue
        q.put(("phase", "routes", ROUTE_PLAN_TARGET))
        plans: dict[str, bridging.BridgePlan] = {}
        found = planned = failed = 0
        for s in sorted(scored, key=lambda x: x.base_score, reverse=True):
            if found >= ROUTE_PLAN_TARGET or planned + failed >= ROUTE_PLAN_CAP:
                break
            q.put(("status", f"Planning bridge routes, best first: {s.name}"))
            q.put(("progress", found, ROUTE_PLAN_TARGET))
            try:
                plan = self._plan(hit_by_id[s.id64], max_bridges, anchor)
            except spansh.SpanshError:
                failed += 1  # left unplanned; selecting the row retries
                continue
            planned += 1
            found += plan.status == "ok"
            plans[str(s.id64)] = plan
            q.put(("route", str(s.id64), plan))
        text = f", {planned} routes planned"
        if failed:
            text += f", {failed} failed on Spansh errors"
        return text, plans

    def _check_bridges(self, plans: dict[str, bridging.BridgePlan],
                       hit_by_id: dict[int, dict], max_bridges: int,
                       force: bool = False, anchor: dict | None = None) -> str:
        """Re-check every bridge in ``plans`` live and re-plan any route whose
        bridge has just been claimed. ``force`` re-fetches bridges checked
        earlier too. Runs in the worker thread."""
        q = self.msg_queue
        ids = {b.id64 for p in plans.values() if p.status == "ok" for b in p.bridges}
        if not force:
            ids -= set(self._live)
        if ids and not self.cancel_event.is_set():
            q.put(("phase", "bridgecheck", len(ids)))
            q.put(("status", f"Checking {len(ids)} bridge systems for fresh claims"))
            self._live.update(spansh.fetch_live_records(
                list(ids), cancel_event=self.cancel_event,
                progress=lambda done, total: q.put(("progress", done, total))))
        broken = {iid: p for iid, p in plans.items() if p.status == "ok" and any(
            spansh.claim_problem(self._live.get(b.id64) or {}) or self._is_flagged(b.id64)
            for b in p.bridges)}
        for iid, old in broken.items():
            if self.cancel_event.is_set():
                break
            hit = hit_by_id.get(int(iid))
            if hit is None:
                continue
            q.put(("status", f"A bridge to {hit['name']} was just claimed; re-planning"))
            try:
                plan = self._plan(hit, max_bridges, anchor)
            except spansh.SpanshError:
                continue
            q.put(("route", iid, plan))
        n = len(broken)
        return f", {n} route{'s' if n != 1 else ''} re-planned around new claims" if n else ""

    def _plan_worker(self, iid: str, max_bridges: int | None = None) -> None:
        """Plan one route on demand (row selected, or Plan bridge)."""
        q = self.msg_queue
        hit = self.hits[iid]
        try:
            q.put(("phase", "routes", 1))
            q.put(("status", f"Planning a bridge route to {hit['name']}"))
            anchor = self._anchor()
            plan = self._plan(hit, max_bridges or self.result_max_bridges, anchor)
            q.put(("route", iid, plan))
            if plan.status == "ok":
                self._check_bridges({iid: plan}, {hit["id64"]: hit},
                                    max_bridges or self.result_max_bridges, anchor=anchor)
            q.put(("idle", f"Route to {hit['name']}: {plan.message}"))
        except bridging.RouteCancelled:
            q.put(("route_cancelled", iid))
            q.put(("idle", "Route planning cancelled."))
        except Exception as exc:
            q.put(("route_cancelled", iid))
            q.put(("idle", f"Route planning failed: {neterrors.short(exc)}"))

    def _recheck_worker(self, scores: list[scoring.SystemScore],
                        plans: dict[str, bridging.BridgePlan],
                        hit_by_id: dict[int, dict], max_bridges: int,
                        label: str) -> None:
        """Re-check a reopened session: its claim data may be days old."""
        q = self.msg_queue
        try:
            self._load_sites_for_query(max_bridges)
            claimed, _text = self._live_check(scores, hit_by_id)
            plans = {i: p for i, p in plans.items() if int(i) not in claimed}
            replanned = (self._check_bridges(plans, hit_by_id, max_bridges,
                                             anchor=self._anchor()) if plans else "")
            found = (f"{len(claimed)} claimed since" if claimed
                     else "none claimed since")
            q.put(("idle", f"Reopened your {label}. Re-checked the top {len(scores)} "
                           f"live: {found}{replanned}."))
        except bridging.RouteCancelled:
            q.put(("idle", "Re-check cancelled."))
        except Exception as exc:
            q.put(("idle", f"Couldn't re-check claims ({neterrors.short(exc)}); "
                           "search again before you commit."))

    def _load_sites_for_query(self, max_bridges: int) -> None:
        """Special surface sites for a reopened session's area, so a re-check
        can spot them (spansh.load_surface_sites). Best effort."""
        query = self.query or {}
        hop = spansh.CLAIM_RANGE_LY
        try:
            if self.result_mode == MODE_TARGET and self.results:
                # The target as Spansh spells it (a typed name may differ in case).
                target = next(iter(self.results.values())).name
                spansh.load_surface_sites(target, hop * (max_bridges + 1))
            elif query.get("reference"):
                extra = hop * (max_bridges + 1) if self.result_mode == MODE_BRIDGE else 0
                spansh.load_surface_sites(query["reference"],
                                          float(query.get("radius") or 0) + extra)
        except (spansh.SpanshError, requests.RequestException, ValueError):
            pass

    @staticmethod
    def _picks_from_search(picks: list[str], name: str, hit: dict,
                           picked: spansh.PickResult | None) -> list[tuple[str, list[str]]]:
        """Must-have matches for a system that has no full record: from the
        body search, or from the search hit's bodies for picks the systems
        search filtered on (its bodies carry subtype, type and distance)."""
        out = []
        for key in picks:
            if picked is not None and not features.PICKS[key].in_systems_search:
                out += picked.found(name, [key])
            else:
                out += features.found_in([key], name, hit.get("bodies") or [])
        return out

    def _score_one(self, hit: dict, dump: dict | None, purpose: str,
                   pop_name: str) -> scoring.SystemScore:
        """Score one system from its search hit and full record."""
        score = scoring.score_system(hit, dump)
        score.nearest_populated_name = pop_name
        picks = (self.query or {}).get("picks") or []
        if picks and dump and self.result_mode != MODE_TARGET:
            score.picks_found = features.found_in(picks, score.name, dump.get("bodies", []))
            if (self.query or {}).get("picks_match") == MATCH_ANY:
                score.picks_found = [p for p in score.picks_found if p[1]]
        if purpose != purposes.NONE_KEY:
            fit = purposes.evaluate(purpose, dump) if dump else None
            score.purpose = fit
            score.purpose_checked = fit is not None
            score.score = score.base_score = fit.score if fit else 0.0
        return score

    def _target_worker(self, name: str, max_bridges: int, purpose: str,
                       anchor: dict | None = None) -> None:
        """Targeted search: one system, whatever its state. Scores it, checks
        its claim status live and plans a bridge route if it's out of range.
        ``anchor``: the system a list search treated as colonised."""
        q = self.msg_queue
        try:
            q.put(("phase", "lookup", 1))
            q.put(("status", f"Looking up {name}"))
            hit = spansh.find_system(name)
            name = hit["name"]
            if anchor and hit["id64"] == anchor["id64"]:
                anchor = None   # the system treated as colonised itself
                q.put(("anchor", None))
            hit = spansh.as_if_colonised(hit, anchor)
            pretend = bool(hit.get("as_colonised"))
            spansh.load_surface_sites(name, spansh.CLAIM_RANGE_LY * (max_bridges + 1))
            q.put(("phase", "names", 1))
            q.put(("status", "Finding the nearest inhabited system"))
            pop_id = hit.get("nearest_populated_id64")
            pop_name = (anchor["name"] if pretend else
                        spansh.resolve_system_names([pop_id]).get(pop_id, "")
                        if pop_id else "")
            q.put(("phase", "dumps", 1))
            q.put(("status", f"Fetching full data for {name}"))
            try:
                dump = spansh.fetch_system_dump(hit["id64"])
            except spansh.SpanshError:
                dump = None
            score = self._score_one(hit, dump, purpose, pop_name)
            q.put(("row", score, hit))
            q.put(("select", str(score.id64)))
            if self.cancel_event.is_set():
                q.put(("done", "Stopped."))
                return
            claimed, _text = self._live_check([score], {hit["id64"]: hit})
            status = (f"{name} isn't claimable" if claimed
                      else f"{name} looked up and checked live")
            npd = hit.get("nearest_populated_distance") or 0.0
            if not claimed and bridging.min_bridges(npd) > 0:
                q.put(("phase", "routes", 1))
                where = (f"{anchor['name']} (treated as colonised)" if pretend
                         else "inhabited space")
                q.put(("status", f"{name} is {npd:.1f} LY from {where}. "
                                 "Planning a bridge route"))
                plan = self._plan(hit, max_bridges, anchor)
                q.put(("route", str(score.id64), plan))
                status += self._check_bridges({str(score.id64): plan},
                                              {hit["id64"]: hit}, max_bridges, anchor=anchor)
                status += f"; {plan.message[0].lower() + plan.message[1:]}"
            elif not claimed and pretend:
                status += (f"; it's within {spansh.CLAIM_RANGE_LY:.0f} LY of {anchor['name']}, "
                           f"so you could claim it directly once {anchor['name']} is colonised")
            elif not claimed:
                status += f"; it's within {spansh.CLAIM_RANGE_LY:.0f} LY, so you can claim it directly"
            q.put(("done", status.rstrip(".") + "."))
        except bridging.RouteCancelled:
            q.put(("done", "Route planning cancelled."))
        except spansh.SpanshError as exc:
            q.put(("error", str(exc)))
        except Exception as exc:
            q.put(("error", neterrors.message(exc)))

    def _refresh_worker(self, targets: list[tuple[str, dict, str]], purpose: str,
                        plans: dict[str, bridging.BridgePlan], max_bridges: int) -> None:
        """Refresh live: re-fetch the full record and live claim status of the
        given rows and re-score them. ``targets`` is (iid, hit, claim-system
        name). Bridges of their planned routes are re-checked too."""
        q = self.msg_queue
        try:
            ids = [hit["id64"] for _i, hit, _n in targets]
            q.put(("phase", "dumps", len(ids)))
            q.put(("status", f"Fetching fresh data for {len(ids)} "
                             f"system{'s' if len(ids) != 1 else ''}"))
            dumps = spansh.fetch_dumps_parallel(
                ids, cancel_event=self.cancel_event,
                progress=lambda done, total: q.put(("progress", done, total)),
                fresh=True)   # Refresh live: never the disk cache
            fresh = []
            for iid, hit, pop_name in targets:
                dump = dumps.get(hit["id64"])
                if dump is None:
                    continue  # keep the old score rather than lose data
                score = self._score_one(hit, dump, purpose, pop_name)
                fresh.append(score)
                q.put(("rescored", score))
            if self.cancel_event.is_set():
                q.put(("idle", "Refresh stopped."))
                return
            for _iid, hit, _n in targets:
                self._live.pop(hit["id64"], None)
            claimed, _text = self._live_check(
                fresh or [self.results[i] for i, _h, _n in targets],
                {hit["id64"]: hit for _i, hit, _n in targets})
            replanned = ""
            live_plans = {i: p for i, p in plans.items() if int(i) not in claimed}
            if live_plans:
                replanned = self._check_bridges(
                    live_plans, {h["id64"]: h for _i, h, _n in targets}, max_bridges,
                    force=True, anchor=self._anchor())
            n = len(targets)
            found = f"{len(claimed)} claimed" if claimed else "none claimed"
            q.put(("idle", f"Refreshed {n} system{'s' if n != 1 else ''} live: "
                           f"{found}{replanned}."))
        except bridging.RouteCancelled:
            q.put(("idle", "Refresh cancelled."))
        except Exception as exc:
            q.put(("idle", f"Refresh failed: {neterrors.short(exc)}"))

    # ------------------------------------------------------------ queue/UI --
    def _poll_queue(self) -> None:
        rows_added = False
        try:
            while True:
                msg = self.msg_queue.get_nowait()
                kind = msg[0]
                if kind == "status":
                    self._status(msg[1])
                    self._loading_text = msg[1]
                elif kind == "phase":
                    self.estimator.begin(msg[1], msg[2])
                    self.progress["value"] = 0
                elif kind == "progress":
                    _, done, total = msg
                    self.progress["maximum"] = total
                    self.progress["value"] = done
                    self.estimator.progress(done, total)
                elif kind == "watched":
                    self._on_watch_result(*msg[1:])
                elif kind == "watch_failed":
                    self._watch_thread = None
                    if msg[2]:
                        self._status(f"Couldn't check the watchlist: {msg[1]}")
                    self._refresh_watch_window()
                elif kind == "live":
                    self._set_live(msg[1], msg[2], msg[3])
                elif kind == "raven":
                    if len(msg) > 1:
                        self._raven_pending.discard(msg[1])
                    self._redraw_rows()
                elif kind == "reference":
                    self.ref_var.set(msg[1])
                    if self.query:
                        self.query["reference"] = msg[1]
                elif kind == "ref_xyz":
                    if self.query is not None and msg[1]:
                        self.query["ref_xyz"] = msg[1]
                elif kind == "positions":
                    self._apply_positions(*msg[1:])
                elif kind == "anchor":
                    if self.query is not None:
                        if msg[1]:
                            self.query["anchor"] = msg[1]
                        else:
                            self.query.pop("anchor", None)
                    self._update_summary()
                elif kind == "select":
                    if self.tree.exists(msg[1]):
                        self.tree.selection_set(msg[1])
                        self.tree.see(msg[1])
                elif kind == "rescored":
                    self._replace_score(msg[1])
                elif kind == "row":
                    self._add_row(msg[1], msg[2])
                    rows_added = True
                elif kind == "route":
                    self._set_route(msg[1], msg[2])
                elif kind == "hidden":
                    self.hidden = (msg[1], msg[2])
                    self._update_summary()
                elif kind == "past_limit":
                    self.past_limit = msg[1]
                    self._update_summary()
                elif kind == "more":
                    self._set_more(msg[1])
                elif kind == "route_cancelled":
                    self.planning.discard(msg[1])
                    self._replaced.pop(msg[1], None)
                    self._refresh_detail_if_selected(msg[1])
                elif kind == "done":
                    self._status(msg[1])
                    self._finish()
                    self._explain_empty(*msg[1:])
                    self._watch_after_open()
                    self._schedule_save()
                    if not self.cancel_event.is_set():
                        self._on_select()  # plan a row picked while busy
                elif kind == "idle":
                    self._status(msg[1])
                    self._finish()
                    if not self.cancel_event.is_set():
                        self._on_select()
                elif kind == "whatsnew":
                    self._show_whats_new(msg[1])
                elif kind == "update":
                    self._show_update(msg[1])
                elif kind == "notice":
                    messagebox.showinfo(msg[1], msg[2], parent=self)
                elif kind == "blocklist":
                    self._blocklist_done(*msg[1:])
                elif kind == "update_progress":
                    _, done, total = msg
                    self.progress["maximum"] = max(total, 1)
                    self.progress["value"] = done
                    if total:
                        self._status(f"Downloading update… {done / total:.0%}")
                elif kind == "update_ready":
                    self._finish_update(msg[1])
                elif kind == "update_failed":
                    self.progress["value"] = 0
                    self.update_btn.state(["!disabled"])
                    self._status("Update failed.")
                    messagebox.showerror("Update failed", msg[1])
                elif kind == "error":
                    self._status("Error.")
                    self._finish()
                    messagebox.showerror("Search failed", msg[1])
        except queue.Empty:
            pass
        if rows_added:
            self._resort()
            if self.loading.visible:
                self._show_loading()
        self.after(100, self._poll_queue)

    def _finish(self) -> None:
        self.search_btn.config(state="normal")
        self.cancel_btn.config(state="disabled")
        self.progress["value"] = 0
        self.loading.hide()
        eta.save_rates(self._rates_path, self.estimator.finish())
        self._update_summary()

    def _explain_empty(self, text: str, offer: str = "") -> None:
        """Say in the empty table why a search has nothing to show, where it
        can't be missed. ``offer`` "colonise" adds a button that searches
        again with the reference treated as colonised."""
        if self.tree.get_children():
            return
        if self.hidden[0]:
            text += " Untick Hide systems that don't fit to see the others."
        stopped = self.cancel_event.is_set()
        self.notice.show("Search stopped" if stopped else "Nothing to show", text,
                         ("Treat as colonised and search", self._search_as_colonised)
                         if offer == "colonise" and not stopped else None)

    def _search_as_colonised(self) -> None:
        self.as_colonised_var.set(True)
        self._on_mode_change()
        self.start_search()

    # -------------------------------------------------------- loading card --
    def _show_loading(self) -> None:
        ticking = self.loading.visible
        self.loading.show(corner=bool(self.tree.get_children()))
        if not ticking:
            self._tick_loading()

    def _tick_loading(self) -> None:
        """Refresh the loading card a few times a second while busy."""
        if not self.loading.visible:
            return
        est = self.estimator
        left = est.remaining()
        if left is not None and self._eta_shown is not None:
            # Ease toward new estimates so the countdown doesn't jump about.
            left = 0.6 * max(self._eta_shown - 0.25, 0.0) + 0.4 * left
        self._eta_shown = left
        parts = []
        if est.total > 1 and est.done < est.total:
            parts.append(f"{est.done:.0f} of {est.total:.0f}")
        parts.append(eta.describe(left))
        self.loading.set(self._loading_text or est.label, "  ·  ".join(parts),
                         est.done / est.total if est.total > 1 else None)
        self.after(250, self._tick_loading)

    def _row_values(self, s: scoring.SystemScore, full_route: bool = False) -> list:
        """The table's cells for a system. With full_route the route names
        every step, for copying and exporting; the table has room for the
        first claim only."""
        iid = str(s.id64)
        plan = self.plans.get(iid)
        hv = ", ".join(sorted(set(s.high_value_worlds)))
        if s.terraformables:
            hv = f"{hv + ', ' if hv else ''}{s.terraformables}× terraformable"
        purpose_on = self.result_purpose != purposes.NONE_KEY
        fit = s.purpose
        if s.claimed and self.result_mode != MODE_TARGET:
            score = "claimed"
        elif s.score is None:
            score = "—"
        elif purpose_on and not s.purpose_checked:
            score = "?"
        else:
            score = ("" if s.detailed else "~") + f"{s.score:.1f}"
            if not full_route and iid in self._top_iids:   # the table only, not files
                score = TOP_MARK + score
        pretend = self._as_colonised(iid)
        anchor = self._anchor() or {}
        direct = (f"claimable once {anchor.get('name', 'it')} is colonised" if pretend
                  else "directly claimable")
        if s.claimed:
            bridges, route = "—", f"not claimable: {s.claimed}"
        elif plan is None and bridging.min_bridges(s.nearest_populated) == 0:
            bridges, route = "0", direct
        elif plan is None:
            bridges = f"≥{bridging.min_bridges(s.nearest_populated)}"
            if iid in self.planning:
                route = "planning…"
            else:   # "select row" is for the table; a file just says so
                route = "not planned yet" if full_route else "not planned (select row)"
        elif plan.status == "ok":
            bridges = str(plan.count) + (" ⚠" if plan.competing else "")
            start = (f" from {plan.anchor_name}{COLONISED_MARK}" if plan.anchor_pretend
                     else "")
            steps = (export.route_steps(plan, s.name) if full_route
                     else f"first: {plan.first_claim}{start}")
            route = (f"{'⚠ race · ' if plan.competing else ''}{steps}"
                     f" · avg bridge {plan.avg_bridge_score:.1f}/10")
        elif plan.status == "direct":
            bridges, route = "0", direct
        else:
            bridges, route = "✗", f"no route within {self.result_max_bridges} bridges"
        flagged_bridges = self._flagged_bridges(plan)
        if flagged_bridges and not s.claimed:
            route = f"⚑ route uses a system you flagged ({flagged_bridges[0]}) · {route}"

        values = {
            "score": score,
            "bridges": bridges,
            "name": self._name_marks(s.id64) + s.name,
            "distance": f"{s.distance:.1f}",
            "meta": f"{s.meta_score:.1f}",
            "fit": ((("✓ " if fit.fits else "✗ ") + fit.summary) if fit is not None
                    else "not checked (no full data)"),
            "bodies": s.body_count,
            "landable": s.landable_count if s.detailed else "?",
            "rings": s.ring_summary if s.detailed else "?",
            "hv": hv or ("—" if s.detailed else "?"),
            "anomaly": ", ".join(sorted(set(s.anomalies))) or "—",
            "notable": features.notable_text(s.notable) if s.detailed else "?",
            "bio": s.bio_signals if s.detailed else "?",
            "star": s.main_star or "?",
            "median_ls": f"{s.median_arrival_ls:,.0f}" if s.detailed else "?",
            "claim": (f"{s.nearest_populated_name or '?'}"
                      f"{COLONISED_MARK if self._near_colonised(iid) else ''}"
                      f" ({s.nearest_populated:.1f})"),
            "route": route,
        }
        return [values[c] for c in COLUMNS]

    def _add_row(self, s: scoring.SystemScore, hit: dict) -> None:
        iid = str(s.id64)
        self.notice.hide()
        self.results[iid] = s
        self.hits[iid] = hit
        if self.result_mode != MODE_DIRECT:
            bridging.apply_route(s, self.plans.get(iid))
        if self.tree.exists(iid):
            self.tree.item(iid, values=self._row_values(s))
        else:
            self.tree.insert("", "end", iid=iid, values=self._row_values(s))

    def _set_route(self, iid: str, plan: bridging.BridgePlan) -> None:
        self.planning.discard(iid)
        if not self.tree.exists(iid):
            return  # results were replaced by a newer search
        old = self.plans.get(iid) or self._replaced.pop(iid, None)
        plan.avoided = bridging.carry_avoided(old, plan)
        self.plans[iid] = plan
        self._schedule_save()
        self._watch_route(iid, plan)
        s = self.results[iid]
        bridging.apply_route(s, plan)
        if s.claimed and self.result_mode != MODE_TARGET:
            s.score = None
        self.tree.item(iid, values=self._row_values(s))
        self._resort()
        self._update_summary()
        self._refresh_detail_if_selected(iid)

    def _set_live(self, iid: str, why: str, updated_at: str) -> None:
        """Apply a live re-check result to a row."""
        s = self.results.get(iid)
        if s is None or not self.tree.exists(iid):
            return
        s.claimed, s.live_checked_at = why, updated_at or "unknown"
        if why and self.result_mode != MODE_TARGET:
            s.score = None  # a targeted system keeps its score: you asked about it
        self.tree.item(iid, values=self._row_values(s))
        self._resort()
        self._update_summary()
        self._refresh_detail_if_selected(iid)
        self._schedule_save()

    def _refresh_detail_if_selected(self, iid: str) -> None:
        if self._selected_iid() == iid:
            self._show_detail(self.results.get(iid))

    def _place_summary(self) -> None:
        """Show the summary line while it has text or a button to offer."""
        if not hasattr(self, "_summary_row"):
            return
        if (self.summary_var.get() or self.more_btn.winfo_manager()
                or self.back_btn.winfo_manager()):
            if not self._summary_row.winfo_manager():
                self._summary_row.pack(fill="x", pady=(0, 6), after=self._results_top)
        else:
            self._summary_row.pack_forget()

    def _update_summary(self) -> None:
        anchor = self._anchor()
        if anchor and self.results:
            if not self._colonised_legend.winfo_manager():
                self._colonised_legend.pack(side="left", padx=(0, 16))
        else:
            self._colonised_legend.pack_forget()
        n = len(self.results)
        if not n:
            self.summary_var.set("")
            return
        parts = [f"{n} {'targets' if self.result_mode == MODE_BRIDGE else 'systems'}"]
        anchor = self._anchor()
        if anchor:
            parts.append(f"as if {anchor['name']} were colonised")
        if self.result_mode == MODE_BRIDGE:
            ok = sum(1 for p in self.plans.values() if p.status == "ok")
            parts.append(f"{ok} routes found")
            none = sum(1 for p in self.plans.values() if p.status == "none")
            if none:
                parts.append(f"{none} unreachable")
        claimed = sum(1 for s in self.results.values() if s.claimed)
        if claimed:
            parts.append(f"{claimed} claimed recently")
        flagged = sum(1 for s in self.results.values() if self._is_flagged(s.id64))
        if flagged:
            parts.append(f"{flagged} flagged by you")
        if self.result_mode == MODE_BRIDGE and self.past_limit:
            parts.append(self.past_limit)
        unfit, unchecked = self.hidden
        if unfit or unchecked:
            parts.append(f"hidden: {unfit} didn't fit, {unchecked} not checked")
        scores = [s.score for s in self.results.values()
                  if s.score is not None and not s.claimed and s.purpose_checked
                  and not self._is_flagged(s.id64)]
        if scores:
            parts.append(f"best {max(scores):.1f}")
        self.summary_var.set("  ·  ".join(parts))

    # ----------------------------------------------------------- hover text --
    def _column_at(self, x: int) -> str:
        col = self.tree.identify_column(x)      # "#3": third displayed column
        shown = list(self.tree["displaycolumns"])
        if not shown or shown == ["#all"]:
            shown = list(COLUMNS)
        try:
            return shown[int(col.lstrip("#")) - 1]
        except (ValueError, IndexError):
            return ""

    def _tip_text(self, row: str, key: str) -> str:
        """Hover text for a cell: every sight with its bodies in Notable;
        the whole text of other cells when the column cuts it off."""
        s = self.results.get(row)
        if s is None:
            return ""
        if key == "notable":
            return "\n".join(features.notable_lines(s.notable)) if s.detailed else ""
        if key not in TIP_COLUMNS:
            return ""
        text = str(self.tree.set(row, key))
        if self.fonts.base.measure(text) <= self.tree.column(key, "width") - 12:
            return ""
        return text

    def _on_tree_motion(self, event) -> None:
        row = self.tree.identify_row(event.y)
        key = self._column_at(event.x) if row else ""
        text = self._tip_text(row, key) if row else ""
        if not text:
            self._hide_tip()
            return
        if (row, key) == self._tip_row and self._tip is not None:
            self._tip.geometry(f"+{event.x_root + 16}+{event.y_root + 14}")
            return
        self._hide_tip()
        tip = tk.Toplevel(self)
        tip.wm_overrideredirect(True)
        tip.configure(background=theme.BORDER)
        tk.Label(tip, text=text, justify="left", wraplength=560,
                 background=theme.SURFACE, foreground=theme.TEXT, font=self.fonts.small,
                 padx=8, pady=6).pack(padx=1, pady=1)
        tip.geometry(f"+{event.x_root + 16}+{event.y_root + 14}")
        self._tip, self._tip_row = tip, (row, key)

    def _hide_tip(self) -> None:
        if self._tip is not None:
            self._tip.destroy()
        self._tip, self._tip_row = None, None

    # -------------------------------------------------------------- sorting --
    def _on_heading(self, key: str) -> None:
        prev_key, prev_desc = self._sort_state
        if prev_key == key:
            desc = not prev_desc
        else:
            desc = key in NUMERIC_COLUMNS and key not in ASCENDING_FIRST
        self._sort_state = (key, desc)
        self._resort()

    def _sort_value(self, key: str, raw: str):
        if key == "claim":  # "System Name (12.4)" -> sort by the distance
            m = re.search(r"\(([\d.]+)\)$", raw)
            return float(m.group(1)) if m else -1.0
        if key == "bridges":  # planned "2" < estimate "≥2" < none "✗"
            m = re.match(r"(≥)?(\d+)", raw)
            if not m:
                return 99.0
            return int(m.group(2)) + (0.5 if m.group(1) else 0.0)
        if key == "name":
            for mark in (FLAG_MARK, MAYBE_MARK, WATCH_MARK, RAVEN_MARK):
                raw = raw.removeprefix(mark)
            return raw.lower()
        if key == "notable":  # "3 · ..." -> 3 kinds of sight; "—" none; "?" unknown
            m = re.match(r"(\d+)", raw)
            return float(m.group(1)) if m else (0.0 if raw == "—" else float("-inf"))
        if key in NUMERIC_COLUMNS:
            try:
                return float(raw.removeprefix(TOP_MARK).lstrip("≤~").replace(",", ""))
            except ValueError:
                return float("-inf")  # "—" (no route) / "?" sink to the bottom
        return raw.lower()

    def _resort(self) -> None:
        key, desc = self._sort_state
        col = list(COLUMNS).index(key)
        order = sorted(self.tree.get_children(),
                       key=lambda iid: self._sort_value(
                           key, str(self.tree.item(iid, "values")[col])),
                       reverse=desc)
        for pos, iid in enumerate(order):
            self.tree.move(iid, "", pos)
        for label_key, (label, _w, _a) in COLUMNS.items():
            if label_key == "claim" and self.result_mode != MODE_DIRECT:
                label = "NEAREST POPULATED (LY)"
            arrow = (" ▼" if desc else " ▲") if label_key == key else ""
            self.tree.heading(label_key, text=label + arrow)
        self._restyle_rows()

    def _restyle_rows(self) -> None:
        ranked = sorted((s.score for s in self.results.values()
                         if s.score is not None and not s.claimed and s.purpose_checked
                         and not self._is_flagged(s.id64)),
                        reverse=True)
        top_cut = ranked[2] if len(ranked) >= 3 else (ranked[-1] if ranked else None)
        for pos, iid in enumerate(self.tree.get_children()):
            s = self.results[iid]
            plan = self.plans.get(iid)
            tags = ["stripe_a" if pos % 2 == 0 else "stripe_b"]
            unfit = (self.result_purpose != purposes.NONE_KEY
                     and (s.purpose is None or not s.purpose.fits))
            if self._is_flagged(s.id64):
                tags.append("flagged")   # overrides the other colours
            elif s.score is None or unfit or s.claimed:
                tags.append("dim")
            elif plan is not None and plan.competing:
                tags.append("race")
            elif (top_cut is not None and len(self.results) > 1
                  and s.score >= top_cut):
                tags.append("top")
            if not s.detailed:
                tags.append("estimate")
            self.tree.item(iid, tags=tags)
            if ("top" in tags) != (iid in self._top_iids):
                self._top_iids ^= {iid}
                self.tree.item(iid, values=self._row_values(s))
        self._map_changed()

    # ------------------------------------------------------------- details --
    def _selected_iid(self) -> str | None:
        sel = self.tree.selection()
        return sel[0] if sel else None

    def _selected(self) -> scoring.SystemScore | None:
        iid = self._selected_iid()
        return self.results.get(iid) if iid else None

    def _on_select(self, _event=None) -> None:
        self._update_flag_btn()
        iid = self._selected_iid()
        if (iid and len(self.tree.selection()) == 1
                and self.result_mode == MODE_BRIDGE and iid not in self.plans
                and iid not in self.planning and not self._busy()
                and not self.results[iid].claimed):
            self.planning.add(iid)
            self.tree.item(iid, values=self._row_values(self.results[iid]))
            self._start_worker(self._plan_worker, iid)
        self._show_detail(self._selected())
        self._schedule_raven_check()
        self._map_changed()

    # --------------------------------------------------------------- raven --
    def _schedule_raven_check(self) -> None:
        """Check Raven for the selected system once it has stayed selected
        for a moment, so arrowing through the list doesn't fire a request
        per row. Only ever one system, and raven.py's cache and limits apply."""
        if self._raven_after is not None:
            self.after_cancel(self._raven_after)
            self._raven_after = None
        iid = self._selected_iid()
        if iid and len(self.tree.selection()) == 1 and raven.needs_fetch(int(iid)):
            self._raven_after = self.after(600, lambda: self._start_raven_checks([iid]))

    def _start_raven_checks(self, iids: list[str],
                            max_age: float = raven.SYSTEM_TTL_S) -> None:
        self._raven_after = None
        ids = [int(i) for i in iids if raven.needs_fetch(int(i), max_age)
               and int(i) not in self._raven_pending]
        if not ids:
            return
        self._raven_pending.update(ids)

        def work() -> None:
            for id64 in ids:
                raven.fetch_system(id64, max_age)
                self.msg_queue.put(("raven", id64))

        threading.Thread(target=work, daemon=True).start()
        self._refresh_detail_if_selected(self._selected_iid() or "")

    def _write(self, text: str, *tags: str) -> None:
        self.detail_text.insert("end", text, tags)

    def _copy_button(self, name: str, what: str = "system") -> None:
        """A small Copy button inline in the detail text."""
        btn = ttk.Button(self.detail_text, text="Copy", style="Copy.TButton", width=5,
                         cursor="hand2", command=lambda: self._copy(name, what))
        self.detail_text.window_create("end", window=btn, padx=6, align="center")
        self._copy_buttons.append(btn)

    def _raven_detail(self, id64: int) -> None:
        """One line on what Raven Colonial shows for the system."""
        info = raven.system_info(id64)
        seen = (f" (checked {self._ago(info.checked_at)})" if info is not None else "")
        if raven.has_activity(id64):
            self._write(f"⚠ On Raven Colonial: {raven.describe(id64)}{seen}. ", "warn")
            self._write("Someone may be planning or building here. It's only a hint, not "
                        "proof the system is taken: check the galaxy map before you "
                        "commit.\n", "muted")
            if info is None and id64 in self._raven_pending:
                self._write("Checking Raven Colonial for an architect and structures…\n",
                            "faint")
        elif id64 in self._raven_pending:
            self._write("Checking Raven Colonial for a nickname, architect and "
                        "structures…\n", "faint")
        elif info is not None and not info.found:
            self._write(f"Raven Colonial: nobody has set up this system there{seen}.\n",
                        "faint")
        elif info is not None:
            extra = f" ({raven.describe(id64)})" if raven.describe(id64) else ""
            self._write(f"Raven Colonial: no nickname, architect or structures built"
                        f"{extra}{seen}.\n", "faint")
        elif raven.check_failed(id64):
            self._write("Raven Colonial couldn't be checked just now; it will be tried "
                        "again later.\n", "faint")

    @staticmethod
    def _ago(ts: float) -> str:
        mins = max(0, int((time.time() - ts) // 60))
        if mins < 1:
            return "just now"
        if mins < 60:
            return f"{mins} min ago"
        return f"{mins // 60} h ago"

    def _flag_button(self, id64: int, name: str) -> None:
        """A small Flag / Unflag toggle inline in the detail text, for bridge
        systems that aren't rows in the results."""
        flagged = self._is_flagged(id64)
        btn = ttk.Button(self.detail_text, text="Unflag" if flagged else "⚑ Flag",
                         style="Copy.TButton", width=7, cursor="hand2",
                         command=lambda: self._apply_flags([(str(id64), name)], not flagged))
        self.detail_text.window_create("end", window=btn, align="center")
        self._copy_buttons.append(btn)

    def _show_detail(self, s: scoring.SystemScore | None) -> None:
        t = self.detail_text
        t.config(state="normal")
        t.delete("1.0", "end")
        for btn in self._copy_buttons:
            btn.destroy()
        self._copy_buttons.clear()
        if s is None:
            self._write("Select a system to see its score breakdown and claim route.", "faint")
            t.config(state="disabled")
            self.route_view.message("Select a system to see its claim route")
            return

        target = self.result_mode == MODE_TARGET
        routes = self.result_mode != MODE_DIRECT
        iid = str(s.id64)
        plan = self.plans.get(iid)

        self._write(s.name, "title")
        self._copy_button(s.name)
        near = (f"{s.nearest_populated_name}{COLONISED_MARK}" if self._near_colonised(iid)
                else "inhabited space")
        where = (f"{s.nearest_populated:.1f} LY from {near}" if target
                 else f"{s.distance:.1f} LY from reference")
        self._write(f"  {where}  ·  {s.body_count} bodies  ·  "
                    f"{s.main_star or 'star unknown'}\n", "muted")

        purpose_on = self.result_purpose != purposes.NONE_KEY
        flag = self.flags.get(str(s.id64))
        if flag is not None:
            when = flag.get("at")
            when = (f" on {time.strftime('%d %b %Y', time.localtime(when))}"
                    if isinstance(when, (int, float)) else "")
            self._write("⚑ FLAGGED UNAVAILABLE", "flag")
            self._write(f"   You flagged this system as unavailable{when}. Spansh doesn't "
                        "show a reason, so EDCS still lists it. The flag is only stored "
                        "on this computer; press Unflag to remove it.\n", "bad")
        self._raven_detail(s.id64)
        maybe = blocklist.maybe_claimed(s.id64)
        if maybe and not s.claimed:
            self._write("MAY BE CLAIMED", "flag")
            self._write(f"   A colonisation beacon was seen here on {maybe}. The claim may have "
                        "run out since, so check the galaxy map before you fly out.\n", "bad")
        if s.claimed:
            self._write("NOT CLAIMABLE", "score")
            after = (" Its data is below for reference." if target
                     else " Pick another system.")
            listed = "colonisation beacon" in s.claimed or "doesn't allow" in s.claimed
            source = "" if listed else (", according to Spansh's live data"
                                        + self._seen(s.live_checked_at))
            self._write(f"   {s.claimed[0].upper() + s.claimed[1:]}{source}.{after}\n", "bad")
        if s.claimed and not target:
            pass
        elif purpose_on and not s.purpose_checked:
            self._write("NOT CHECKED", "score")
            self._write(f"   no full system record was fetched (only the top "
                        f"{PURPOSE_DETAIL_LIMIT} candidates for this purpose get one); "
                        f"general meta {s.meta_score:.1f}\n", "muted")
        elif s.score is None:
            self._write("NO ROUTE", "score")
            self._write(f"   no chain of {self.result_max_bridges} or fewer bridges reaches "
                        f"it (score {s.base_score:.1f})\n", "muted")
        else:
            self._write(f"{s.score:.1f}", "score")
            n = s.bridges or 0
            if routes and n and not s.claimed:
                if s.bridge_estimate or plan is None or plan.status != "ok":
                    self._write(f"   needs at least {n} bridge{'s' if n != 1 else ''}; "
                                "the route is planned when you select it\n", "muted")
                else:
                    self._write(f"   reached with {n} bridge{'s' if n != 1 else ''} "
                                f"(average bridge {plan.avg_bridge_score:.1f}/10)\n", "muted")
            elif purpose_on:
                self._write(f"   purpose fit out of 100  ·  general meta "
                            f"{s.meta_score:.1f}\n", "muted")
            else:
                self._write("" if s.detailed else
                            "   search data only; Refresh live fetches the full record",
                            "muted")
                self._write("\n")

        if s.claimed:
            pass
        elif s.live_checked_at:
            self._write("✓ ", "good")
            self._write(f"Still unclaimed in Spansh's live data"
                        f"{self._seen(s.live_checked_at)}. Check the galaxy map's "
                        "colonisation view before you commit.\n", "muted")
        else:
            self._write("Claim status not re-checked live yet (a search checks the top "
                        f"{RECHECK_LIMIT}); use Refresh live to check this one.\n", "faint")

        if purpose_on and s.purpose is not None:
            self._purpose_detail(s)

        if s.claimed:
            self.route_view.message(f"Not claimable: {s.claimed}")
        elif routes and (plan is not None or bridging.min_bridges(s.nearest_populated) > 0):
            mark = (f"{COLONISED_MARK} treated as colonised" if self._near_colonised(iid)
                    else "")
            self._write(f"Nearest populated: {s.nearest_populated_name or 'unknown'}{mark} "
                    f"({s.nearest_populated:.1f} LY; claim range "
                    f"{spansh.CLAIM_RANGE_LY:.0f} LY)\n", "muted")
            self._bridge_detail(s, plan)
        elif self._near_colonised(iid):
            home = s.nearest_populated_name or "the reference system"
            self._write("Claim from: ", "muted")
            self._write(home + COLONISED_MARK, "info")
            self._copy_button(home, "system treated as colonised")
            self._write(f"  {s.nearest_populated:.1f} LY away. It is only treated as "
                        "colonised: once you've colonised it and its port is built, buy "
                        "the claim at its System Colonisation Contact\n", "muted")
            self.route_view.show([
                RouteNode(home + COLONISED_MARK, "start", "once colonised"),
                RouteNode(s.name, "target", "claim from there", hop_in=s.nearest_populated,
                          edge_warn=on_edge(s.nearest_populated)),
            ])
        else:
            self._write("Beacon pickup: ", "muted")
            self._write(f"{s.nearest_populated_name or 'unknown system'}", "info")
            if s.nearest_populated_name:
                self._copy_button(s.nearest_populated_name, "beacon-pickup system")
            self._write(f"  {s.nearest_populated:.1f} LY away; buy the claim at its "
                    "System Colonisation Contact\n", "muted")
            self.route_view.show([
                RouteNode(s.nearest_populated_name or "nearest populated", "start",
                          "beacon pickup"),
                RouteNode(s.name, "target", "claim directly", hop_in=s.nearest_populated,
                          edge_warn=on_edge(s.nearest_populated)),
            ])

        if s.picks_found:
            self._write("YOUR MUST-HAVES\n", "section")
            for label, bodies in s.picks_found:
                self._write("✓ " if bodies else "? ", "good" if bodies else "faint")
                self._write(f"{label}", "bold")
                self._write(f"  {', '.join(bodies) if bodies else 'not in the latest data'}\n",
                            "muted")
        if s.notable:
            self._write("NOTABLE SIGHTS\n", "section")
            for label, bodies in s.notable:
                self._write(f"{label}", "bold")
                self._write(f"  {', '.join(bodies)}\n", "muted")
        elif not s.detailed:
            self._write("NOTABLE SIGHTS\n", "section")
            self._write("Needs the full system record; use Refresh live.\n", "faint")

        self._write(f"GENERAL META BREAKDOWN  ·  {s.meta_score:.1f}\n" if purpose_on
                    else "SCORE BREAKDOWN\n", "section")
        grouped: "OrderedDict[str, list[float]]" = OrderedDict()
        for label, pts in s.breakdown:
            grouped.setdefault(label, []).append(pts)
        rows = [(sum(p), label if len(p) == 1 else f"{len(p)}× {label}")
                for label, p in grouped.items()]
        rows.sort(key=lambda r: -r[0])
        top = max((p for p, _ in rows), default=1.0) or 1.0
        for pts, label in rows:
            self._write(f"{pts:+7.1f} ", "mono")
            self._write("▮" * max(1, round(14 * pts / top)) + " " * (15 - max(1, round(14 * pts / top))),
                    "bar")
            self._write(f"{label}\n")
        t.config(state="disabled")

    @staticmethod
    def _seen(updated_at: str) -> str:
        """' (updated 2 hours ago)' from a Spansh ISO timestamp, or ''."""
        try:
            when = calendar.timegm(time.strptime(updated_at, "%Y-%m-%dT%H:%M:%SZ"))
        except (TypeError, ValueError):
            return ""
        return f" (last report {state.age_text(when)})"

    def _bar(self, frac: float) -> None:
        n = max(1, round(14 * frac)) if frac > 0 else 0
        self._write("▮" * n + " " * (15 - n), "bar")

    def _purpose_detail(self, s: scoring.SystemScore) -> None:
        fit = s.purpose
        name = purposes.PURPOSES[fit.key].name
        self._write(f"PURPOSE FIT  ·  {name.upper()}  ·  "
                    f"{'FITS' if fit.fits else 'DOES NOT FIT'}\n", "section")
        for ok, text in fit.checks:
            self._write("✓ " if ok else "✗ ", "good" if ok else "bad")
            self._write(text + "\n")
        for body, role in fit.roles:
            self._write("▸ ", "faint")
            self._write(body, "bold")
            self._write(f"  {role}\n", "muted")
        for label, pts, max_pts in fit.parts:
            self._write(f"{pts:5.1f}/{max_pts:<3.0f}", "mono")
            self._bar(pts / max_pts if max_pts else 0)
            self._write(f"{label}\n")
        for note in fit.notes:
            self._write(note + "\n", "muted")
        self._write("Economy figures assume a settlement on every "
                    f"estimated ground slot, plus {purposes.ORBITAL_GUESS} orbital "
                    "installations where a setup uses them. Real slot counts and the "
                    "primary port's slot are only known once claimed.\n", "faint")

    def _bridge_detail(self, s: scoring.SystemScore, plan: bridging.BridgePlan | None) -> None:
        iid = str(s.id64)
        if plan is None:
            msg = ("Planning bridge route…" if iid in self.planning
                   else "Route not planned yet; press Plan bridge")
            self.route_view.message(msg)
            return
        if plan.status != "ok":
            self.route_view.message(plan.message)
            self._write(plan.message + "\n", "bad")
            self._avoided_detail(iid, plan)
            return

        pretend = plan.anchor_pretend
        start = (plan.anchor_name or "nearest populated") + (COLONISED_MARK if pretend else "")
        nodes = [RouteNode(start, "start",
                           "once colonised" if pretend else "first claim here")]
        for n, b in enumerate(plan.bridges, 1):
            nodes.append(RouteNode(b.name, "bridge", f"bridge {n} · {b.score:.1f}/10",
                                   hop_in=b.hop_ly, score=b.score,
                                   edge_warn=on_edge(b.hop_ly)))
        nodes.append(RouteNode(s.name, "target", "target", hop_in=plan.final_hop_ly,
                               edge_warn=on_edge(plan.final_hop_ly)))
        self.route_view.show(nodes)

        if any(nd.edge_warn for nd in nodes):
            self._write(f"⚠ A hop of {EDGE_HOP_LY}+ LY sits right on the claim limit; "
                    "confirm the green sphere covers it in-game.\n", "warn")
        for note in plan.competing:
            self._write(f"⚠ {note}\n", "warn")
        for name in self._flagged_bridges(plan):
            self._write(f"⚑ You flagged bridge {name} as unavailable. Press Plan bridge "
                        "to find a route around it.\n", "bad")

        self._write("ROUTE\n", "section")
        self._write("Start  ", "faint")
        self._write((plan.anchor_name or "nearest populated system")
                    + (COLONISED_MARK if pretend else ""), "info")
        if plan.anchor_name:
            self._copy_button(plan.anchor_name, "first-claim system")
        self._write("  only treated as colonised: buy the first claim here once you've "
                    "colonised it and its port is built\n" if pretend
                    else "  buy the first claim here\n", "muted")
        for n, b in enumerate(plan.bridges, 1):
            self._write(f"{n}.  ", "faint")
            self._write(b.name, "bold")
            if self._is_flagged(b.id64):
                self._write(" ⚑ flagged", "bad")
            if raven.has_activity(b.id64):
                self._write(f" ⚠ on Raven: {raven.describe(b.id64)}", "warn")
            self._copy_button(b.name, f"bridge {n} system")
            self._flag_button(b.id64, b.name)
            self._write(f"  {b.score:.1f}/10", "good" if b.score >= 7 else
                    "warn" if b.score >= 4 else "bad")
            self._write(f"   {b.hop_ly:.1f} LY hop\n", "muted")
            self._write("; ".join(b.notes) + "\n", "muted", "indent")
        self._write("Target  ", "faint")
        self._write(s.name, "bold")
        self._copy_button(s.name, "target system")
        self._write(f"  {plan.final_hop_ly:.1f} LY hop\n", "muted")
        self._avoided_detail(iid, plan)
        self._build_plan(plan)

    def _avoided_detail(self, iid: str, plan: bridging.BridgePlan) -> None:
        """Systems the player flagged that this route goes around, with an
        Unflag button: unflagging re-plans the route so it may use them. One
        unflagged since (while busy, or elsewhere) gets a Re-plan button."""
        if not plan.avoided:
            return
        self._write("AVOIDED\n", "section")
        for a in plan.avoided:
            flagged = self._is_flagged(a["id64"])
            self._write("⚑ " if flagged else "   ", "bad")
            self._write(a["name"], "bold")
            self._copy_button(a["name"], "flagged system" if flagged else "system")
            if flagged:
                self._flag_button(a["id64"], a["name"])
                self._write("  flagged by you, so this route goes around it\n", "muted")
            else:
                btn = ttk.Button(self.detail_text, text="Re-plan", style="Copy.TButton",
                                 width=7, cursor="hand2",
                                 command=lambda name=a["name"]: self._replan_routes(
                                     [iid], f"now that {name} is unflagged"))
                self.detail_text.window_create("end", window=btn, align="center")
                self._copy_buttons.append(btn)
                self._write("  no longer flagged, but this route still goes around it\n",
                            "warn")

    def _build_plan(self, plan: bridging.BridgePlan) -> None:
        """What the chain takes to build, and the rules that catch people out."""
        self._write(self._plan_arrow(), "section", "plan_head", "plan_arrow")
        self._write(" BUILD PLAN\n", "section", "plan_head")
        self._write(buildplan.totals(plan.count) + "\n", "bold", "plan_body")
        self._write(buildplan.per_outpost() + "\n", "muted", "plan_body")
        for rule in buildplan.checklist():
            self._write("• " + rule + "\n", "muted", "indent", "plan_body")

    def _plan_arrow(self) -> str:
        return "▾" if self._plan_open else "▸"

    def _toggle_build_plan(self) -> None:
        """Open or close BUILD PLAN; stays that way for the next system."""
        self._plan_open = not self._plan_open
        t = self.detail_text
        t.tag_configure("plan_body", elide=not self._plan_open)
        found = t.tag_ranges("plan_arrow")
        if found:
            t.configure(state="normal")
            t.delete(found[0], found[1])
            t.insert(found[0], self._plan_arrow(), ("section", "plan_head", "plan_arrow"))
            t.configure(state="disabled")

    # --------------------------------------------------------------- actions --
    def _copy(self, text: str, what: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(text)
        self._status(f"Copied {what} “{text}” to clipboard.")

    def _select_all_rows(self, _event=None) -> str:
        self.tree.selection_set(self.tree.get_children())
        return "break"

    def _table_rows(self, iids: list[str]) -> tuple[list[str], list[list[str]],
                                                     list[list[str]], int]:
        """The visible columns of these rows as the table shows them, with
        the marks and styling turned into notes."""
        cols = list(self.tree["displaycolumns"])
        if cols in (["#all"], []):
            cols = list(COLUMNS)
        every = list(COLUMNS)
        headings = [self.tree.heading(c, "text").rstrip(" ▲▼") for c in cols]
        rows, notes = [], []
        for iid in iids:
            s = self.results[iid]
            values = dict(zip(every, (str(v) for v in self._row_values(s, full_route=True))))
            values["name"] = s.name
            row_notes = []
            if self._is_flagged(s.id64):
                row_notes.append("you flagged it unavailable")
            if iid in self.watch["systems"]:
                row_notes.append("on your watchlist")
            if raven.has_activity(s.id64):
                row_notes.append("Raven Colonial shows a nickname, architect or structures")
            if self._as_colonised(iid):
                row_notes.append(f"starts from {(self._anchor() or {}).get('name', '?')}, "
                                 "only treated as colonised (◇)")
            if not s.detailed:
                row_notes.append("search data only, no full record yet")
                values["score"] = values["score"].removeprefix("~")
            rows.append([values[c] for c in cols])
            notes.append(row_notes)
        return headings, rows, notes, cols.index("name")

    def _copy_rows(self) -> None:
        iids = list(self.tree.selection())
        if not iids:
            self._status("Select one or more rows to copy (Ctrl+A selects them all).")
            return
        order = {iid: pos for pos, iid in enumerate(self.tree.get_children())}
        iids.sort(key=lambda iid: order.get(iid, 0))
        headings, rows, notes, name_col = self._table_rows(iids)
        self.clipboard_clear()
        self.clipboard_append(export.as_text(headings, rows, notes, name_col))
        n = len(rows)
        self._status(f"Copied {n} {'system' if n == 1 else 'systems'} to the clipboard.")

    def _export_csv(self) -> None:
        iids = list(self.tree.get_children())
        if not iids:
            self._status("Nothing to export yet; run a search first.")
            return
        q = self.query or {}
        if self.result_mode == MODE_TARGET:
            where = q.get("target") or ""
        else:
            where = f"{q.get('reference') or ''} {q.get('radius') or ''} LY".strip()
        default = export.file_name(["EDCS", where, time.strftime("%Y-%m-%d")])
        path = filedialog.asksaveasfilename(
            parent=self, title="Export results", initialfile=default,
            initialdir=getattr(self, "_export_dir", None) or os.path.expanduser("~"),
            defaultextension=".csv",
            filetypes=[("CSV (Excel, Google Sheets)", "*.csv"), ("All files", "*")])
        if not path:
            return
        headings, rows, notes, _name = self._table_rows(iids)
        stamp = "%Y-%m-%d %H:%M"
        settings = export.settings_rows(
            q, summary=self.summary_var.get(),
            searched=(time.strftime(stamp, time.localtime(self.searched_at))
                      if self.searched_at else ""),
            exported=time.strftime(stamp), app_version=version.VERSION)
        try:
            export.write_csv(path, headings, rows, notes, settings)
        except OSError as exc:
            messagebox.showerror("Export failed", str(exc), parent=self)
            return
        self._export_dir = os.path.dirname(path)
        self._status(f"Exported {len(rows)} systems to {os.path.basename(path)}.")

    def _copy_selection(self) -> None:
        """Ctrl+C: one row copies its name (to paste into the galaxy map),
        several copy the rows as Copy rows does."""
        if len(self.tree.selection()) > 1:
            self._copy_rows()
        else:
            self._copy_name()

    def _copy_name(self) -> None:
        s = self._selected()
        if s:
            self._copy(s.name, "system")

    def _route_names(self, s: scoring.SystemScore) -> list[str]:
        iid = str(s.id64)
        plan = self.plans.get(iid)
        if plan is not None and plan.status == "ok":
            start = plan.anchor_name + (COLONISED_MARK if plan.anchor_pretend else "")
            return ([start] if plan.anchor_name else []) + [
                b.name for b in plan.bridges] + [s.name]
        if self.result_mode == MODE_BRIDGE:
            return []
        start = s.nearest_populated_name + (COLONISED_MARK if self._near_colonised(iid)
                                            else "")
        return ([start] if s.nearest_populated_name else []) + [s.name]

    def _copy_route(self) -> None:
        s = self._selected()
        if not s:
            return
        names = self._route_names(s)
        if len(names) < 2:
            self._status("No route for this row yet; select it in bridge mode to plan one.")
            return
        self.clipboard_clear()
        self.clipboard_append(" → ".join(names))
        self._status(f"Copied the route ({len(names)} systems) to the clipboard.")

    def _open_bridge_plotter(self) -> None:
        s = self._selected()
        if not s:
            return
        plan = self.plans.get(str(s.id64))
        if self._as_colonised(str(s.id64)):
            self._status("Spansh's bridge plotter starts from inhabited space, and "
                         f"{(self._anchor() or {}).get('name', 'this start')} is only "
                         "treated as colonised in this search.")
            return
        source = (plan.anchor_name if plan and plan.anchor_name
                  else s.nearest_populated_name)
        if not source:
            self._status("No populated starting system known for this row.")
            return
        webbrowser.open(spansh.bridge_plotter_url(source, s.name))

    def _open_link(self, site: str) -> None:
        s = self._selected()
        if s:
            webbrowser.open({"spansh": s.spansh_url,
                             "raven": s.raven_url,
                             "inara": s.inara_url,
                             "edsm": s.edsm_url}[site])

    def _status(self, text: str) -> None:
        self.status_var.set(text)

    # ------------------------------------------------------- row actions --
    def refresh_selected(self) -> None:
        """Refresh live data and scores for the selected rows."""
        iids = [i for i in self.tree.selection() if i in self.results]
        if not iids:
            self._status("Select one or more systems to refresh (Ctrl or Shift + click "
                         "for several).")
            return
        if self._busy():
            self._status("Wait for the current search to finish (or press Esc).")
            return
        self._start_raven_checks(iids, raven.REFRESH_MIN_S)
        targets = [(i, self.hits.get(i) or {"id64": int(i), "name": self.results[i].name},
                    self.results[i].nearest_populated_name) for i in iids]
        plans = {i: self.plans[i] for i in iids
                 if i in self.plans and self.plans[i].status == "ok"}
        bridge_ids = {b.id64 for p in plans.values() for b in p.bridges}
        plan = [("dumps", len(iids)), ("recheck", len(iids))] + (
            [("bridgecheck", len(bridge_ids))] if bridge_ids else [])
        self._start_worker(self._refresh_worker, targets, self.result_purpose, plans,
                           self.result_max_bridges or int(self.max_bridges_var.get() or 3),
                           plan=plan)

    def _replace_score(self, fresh: scoring.SystemScore) -> None:
        """Swap in a re-scored system, keeping its route."""
        iid = str(fresh.id64)
        if iid not in self.results or not self.tree.exists(iid):
            return
        self.results[iid] = fresh
        if self.result_mode != MODE_DIRECT:
            bridging.apply_route(fresh, self.plans.get(iid))
        self.tree.item(iid, values=self._row_values(fresh))
        self._resort()
        self._update_summary()
        self._refresh_detail_if_selected(iid)
        self._schedule_save()

    def plan_selected(self) -> None:
        """Plan (or re-plan) a bridge route to the selected system using the
        Max bridges value as it is now."""
        iid = self._selected_iid()
        if not iid or iid not in self.results:
            self._status("Select a system to plan a bridge route to.")
            return
        if self.result_mode == MODE_DIRECT:
            self._status("Direct claims are already in range. Use Targeted search on it "
                         "to see it with bridge planning.")
            return
        if self._busy():
            self._status("Wait for the current search to finish (or press Esc).")
            return
        s = self.results[iid]
        if bridging.min_bridges(s.nearest_populated) == 0:
            if self._near_colonised(iid):
                home = (self._anchor() or {}).get("name", "the reference")
                self._status(f"{s.name} is within claim range of {home}{COLONISED_MARK}: "
                             f"no bridge needed once {home} is colonised.")
            else:
                self._status(f"{s.name} is within claim range already; no bridge needed.")
            return
        try:
            max_bridges = int(self.max_bridges_var.get())
            if not 1 <= max_bridges <= 10:
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid input", "Max bridges must be between 1 and 10.")
            return
        self.result_max_bridges = max(self.result_max_bridges, max_bridges)
        if iid in self.watch["systems"]:
            self._watch_keep.add(iid)   # you asked for this route: keep it
        old = self.plans.pop(iid, None)
        if old is not None:
            self._replaced[iid] = old
        bridging.apply_route(s, None)   # back to "at least N" until re-planned
        self.planning.add(iid)
        self.tree.item(iid, values=self._row_values(s))
        self._show_detail(s)
        self._start_worker(self._plan_worker, iid, max_bridges,
                           plan=[("routes", 1), ("bridgecheck", max_bridges)])

    # ----------------------------------------------------------- watchlist --
    def _save_watch(self) -> None:
        try:
            state.save_watch(self.watch)
        except OSError as exc:
            self._status(f"Couldn't save the watchlist: {exc}")
        self._update_watch_btn()

    def _update_watch_btn(self) -> None:
        new = watchlist.unseen(self.watch["systems"])
        self.watch_btn.configure(text=f"★ Watchlist ({new} new)" if new else "★ Watchlist",
                                 style="SmallAccent.TButton" if new else "Small.TButton")

    def watch_selected(self) -> None:
        """Watch the selected systems, with the route planned to each; if
        they're all watched already, stop watching them."""
        iids = [i for i in self.tree.selection() if i in self.results]
        if not iids:
            self._status("Select one or more systems to watch (Ctrl or Shift + click "
                         "for several).")
            return
        systems = self.watch["systems"]
        names = [self.results[i].name for i in iids]
        what = names[0] if len(names) == 1 else f"{len(names)} systems"
        if all(i in systems for i in iids):
            for i in iids:
                systems.pop(i, None)
            self._save_watch()
            self._redraw_rows()
            self._refresh_watch_window()
            self._status(f"Stopped watching {what}.")
            return
        new = [i for i in iids if i not in systems]
        if len(systems) + len(new) > watchlist.MAX_WATCHED:
            self._status(f"The watchlist holds {watchlist.MAX_WATCHED} systems; remove some "
                         "in Watchlist first.")
            return
        anchor = self._anchor()
        for i in iids:
            s, plan = self.results[i], self.plans.get(i)
            if (plan is None and self.result_mode != MODE_DIRECT
                    and bridging.min_bridges(s.nearest_populated) > 0):
                plan = None   # no route yet: one planned later isn't kept until asked
            elif plan is None:
                plan = bridging.BridgePlan(status="direct")
            taken = {}
            if plan is not None and plan.status == "ok":
                for b in plan.bridges:
                    why = watchlist.live_reason(self._live.get(b.id64) or {})
                    if why:
                        taken[str(b.id64)] = why
            hit = self.hits.get(i) or {}
            locked = ("it needs a permit" if hit.get("needs_permit")
                      else spansh.locked_by_game(hit) if hit else "")
            entry = watchlist.make_entry(
                s.id64, s.name, anchor=anchor, plan=plan, claimed=s.claimed or "",
                raven=raven.describe(s.id64), taken=taken, locked=locked)
            old = systems.get(i)
            if old is not None:
                # Watched again from these results: their start and route now,
                # keeping its history.
                for k in ("added_at", "alerts", "seen", "checked_at"):
                    entry[k] = old.get(k, entry[k])
                if plan is None:
                    entry["bridges"], entry["route_from"] = old["bridges"], old["route_from"]
                    entry["taken"] = old.get("taken", {})
            systems[i] = entry
        self._save_watch()
        self._redraw_rows()
        self._refresh_watch_window()
        self._status(f"Watching {what}. EDCS re-checks the watchlist when it starts; "
                     "Watchlist → Check now does it any time.")

    def _watch_after_open(self) -> None:
        """A watched system opened from the Watchlist was just looked up:
        keep its fresh route and check it (and its bridges) now. The records
        the targeted search fetched are reused, so this costs Spansh nothing."""
        key, self._watch_opened = self._watch_opened, None
        self._watch_keep.discard(key or "")
        entry = self.watch["systems"].get(key or "")
        if entry is None or self.cancel_event.is_set():
            return
        s = self.results.get(key)
        if (s is not None and key not in self.plans and not s.claimed
                and bridging.min_bridges(s.nearest_populated) == 0):
            # In claim range now: the bridges kept for it are no longer needed.
            if watchlist.set_route(entry, bridging.BridgePlan(status="direct")):
                self._save_watch()
        self.check_watchlist(manual=False, only=[key])

    def _watch_route(self, iid: str, plan: bridging.BridgePlan) -> None:
        """A watched system got a route the player asked for (Plan bridge,
        or Open from the Watchlist): keep its bridges from now on, if it was
        planned from the same start as when it was watched."""
        entry = self.watch["systems"].get(iid)
        if entry is None or iid not in self._watch_keep:
            return   # a route EDCS re-planned on its own: the news stays
        self._watch_keep.discard(iid)
        if (entry.get("anchor") or {}).get("id64") != (self._anchor() or {}).get("id64"):
            return
        if watchlist.set_route(entry, plan):
            self._save_watch()
            self._refresh_watch_window()

    def show_watchlist(self) -> None:
        if self._watch_win is not None and self._watch_win.winfo_exists():
            self._watch_win.lift()
        else:
            self._watch_win = watchview.WatchWindow(
                self, self.watch, self.fonts, on_open=self._watch_open,
                on_remove=self._watch_remove,
                on_check=lambda: self.check_watchlist(manual=True))
        self._mark_watch_seen()
        self._refresh_watch_window()

    # ----------------------------------------------------------------- map --
    def show_map(self) -> None:
        win = self._map_win
        if win is not None and win.winfo_exists():
            win.lift()
        else:
            self._map_win = mapview.MapWindow(
                self, self.fonts, on_select=self._map_select,
                on_copy=lambda name: self._copy(name, "system"),
                actions=[("★ Watch / unwatch", self.watch_selected),
                         ("Plan bridge", self.plan_selected),
                         ("⚑ Unavailable", self.flag_selected),
                         ("Unflag", self.unflag_selected)])
            self._map_win.focus_set()
        self._map_pending = False
        self._map_win.update_data(self._map_data())

    def _map_changed(self) -> None:
        """Redraw the map, if it's open, once the current change settles."""
        win = self._map_win
        if win is None or not win.winfo_exists() or self._map_pending:
            return
        self._map_pending = True

        def refresh() -> None:
            self._map_pending = False
            if self._map_win is not None and self._map_win.winfo_exists():
                self._map_win.update_data(self._map_data())
        self.after_idle(refresh)

    def _fetch_missing_positions(self) -> None:
        """Routes planned before EDCS kept positions (and the reference of
        such a search) can't be drawn. Fetch the missing positions once per
        set of results, in one batched lookup, and keep them with the plans."""
        generation = (self.searched_at, self.result_mode)
        if self._positions_for == generation:
            return
        ids: set[int] = set()
        for iid, plan in self.plans.items():
            if plan.status != "ok":
                continue
            ids.update(b.id64 for b in plan.bridges if b.x is None)
            if plan.anchor_xyz is None and plan.anchor_id64 and not plan.anchor_pretend:
                ids.add(plan.anchor_id64)
        ids.update(int(i) for i in self.tree.get_children()
                   if bridging._xyz(self.hits.get(i) or {}) is None)
        query = self.query or {}
        ref = (query.get("reference") if self.result_mode != MODE_TARGET
               and not query.get("ref_xyz") else None)
        # Treat-as-colonised plans already carry the start's position.
        anchor_xyz = bridging._xyz(self._anchor() or {})
        if anchor_xyz:
            for plan in self.plans.values():
                if plan.status == "ok" and plan.anchor_pretend and plan.anchor_xyz is None:
                    plan.anchor_xyz = list(anchor_xyz)
                    self._map_changed()
        self._positions_for = generation
        if not ids and not ref:
            return
        q = self.msg_queue

        def work() -> None:
            coords: dict[int, list[float]] = {}
            ref_xyz = None
            try:
                if ids:
                    spansh.resolve_system_names(sorted(ids))
                    coords = {i: spansh.known_coords(i) for i in ids
                              if spansh.known_coords(i)}
                if ref:
                    ref_xyz = bridging._xyz(spansh.find_system(ref))
            except Exception:   # noqa: BLE001 - positions are only for the map
                pass
            q.put(("positions", generation, coords, ref_xyz))
        threading.Thread(target=work, daemon=True).start()

    def _apply_positions(self, generation, coords: dict[int, list[float]],
                         ref_xyz: list[float] | None) -> None:
        if generation != (self.searched_at, self.result_mode):
            return   # other results are shown now
        for plan in self.plans.values():
            if plan.status != "ok":
                continue
            for b in plan.bridges:
                if b.x is None and b.id64 in coords:
                    b.x, b.y, b.z = coords[b.id64]
            if plan.anchor_xyz is None and plan.anchor_id64 in coords:
                plan.anchor_xyz = list(coords[plan.anchor_id64])
        for iid, hit in self.hits.items():
            if bridging._xyz(hit) is None and int(iid) in coords:
                hit["x"], hit["y"], hit["z"] = coords[int(iid)]
        if ref_xyz and self.query is not None:
            self.query["ref_xyz"] = ref_xyz
        self._schedule_save()
        self._map_changed()

    def _map_select(self, iid: str, add: bool) -> None:
        if not self.tree.exists(iid):
            return
        if add:
            self.tree.selection_toggle(iid)
        else:
            self.tree.selection_set(iid)
        self.tree.focus(iid)
        self.tree.see(iid)

    def _map_data(self) -> mapview.MapData:
        """What the map draws: the rows the table shows, in their colours,
        their planned routes and the system the search started from."""
        data = mapview.MapData(generation=(self.searched_at, self.result_mode))
        for iid in self.tree.get_children():
            s = self.results.get(iid)
            if s is None:
                continue
            xyz = bridging._xyz(self.hits.get(iid) or {})
            if xyz is None:
                data.missing_points += 1
                continue
            tags = self.tree.item(iid, "tags")
            style = next((t for t in ("flagged", "dim", "race", "top") if t in tags),
                         "normal")
            data.points.append(mapview.MapPoint(
                iid, s.name, tuple(xyz), style, s.score,
                WATCH_MARK if iid in self.watch["systems"] else ""))
            plan = self.plans.get(iid)
            if plan is None or plan.status != "ok":
                continue
            stops = [mapview.Stop(plan.anchor_name or "nearest inhabited system",
                                  tuple(plan.anchor_xyz) if plan.anchor_xyz else None,
                                  "start", pretend=plan.anchor_pretend)]
            for b in plan.bridges:
                stops.append(mapview.Stop(
                    b.name, (b.x, b.y, b.z) if b.x is not None else None, "bridge",
                    score=b.score))
            stops.append(mapview.Stop(s.name, tuple(xyz), "target"))
            data.missing_stops += sum(1 for st in stops if st.xyz is None)
            data.routes[iid] = stops
        data.selected = [i for i in self.tree.selection() if i in self.results]
        if data.missing_points or data.missing_stops or (
                self.result_mode != MODE_TARGET and self.query
                and not self.query.get("ref_xyz")):
            self._fetch_missing_positions()
        query = self.query or {}
        anchor = self._anchor()
        if anchor and bridging._xyz(anchor):
            data.reference = mapview.Stop(anchor.get("name", ""),
                                          tuple(bridging._xyz(anchor)), "start",
                                          pretend=True)
        elif query.get("ref_xyz") and self.result_mode != MODE_TARGET:
            data.reference = mapview.Stop(query.get("reference", ""),
                                          tuple(query["ref_xyz"]), "start")
        if data.selected:
            plan = self.plans.get(data.selected[0])
            if plan is not None and plan.status == "ok":
                data.competitors = list(plan.competitors)
        return data

    def _mark_watch_seen(self) -> None:
        win = self._watch_win
        for key, entry in self.watch["systems"].items():
            if not entry.get("seen", True):
                if win is not None:
                    win.fresh.add(key)   # stays bold while the window is open
                entry["seen"] = True
        self._save_watch()

    def _refresh_watch_window(self) -> None:
        win = self._watch_win
        if win is not None and win.winfo_exists():
            win.refresh(checking=bool(self._watch_thread and self._watch_thread.is_alive()))

    def _watch_open(self, key: str) -> None:
        entry = self.watch["systems"].get(key)
        if entry is None:
            return
        if self._busy():
            self._status("Wait for the current search to finish (or press Esc).")
            return
        self._watch_keep.add(key)    # Open re-plans: that route is the one to keep
        self._watch_opened = key
        self._open_target(entry["name"], entry.get("anchor"))

    def _watch_remove(self, keys: list[str]) -> None:
        systems = self.watch["systems"]
        names = [systems.pop(k)["name"] for k in keys if k in systems]
        if not names:
            return
        self._save_watch()
        self._redraw_rows()
        self._refresh_watch_window()
        self._status(f"Stopped watching {names[0] if len(names) == 1 else f'{len(names)} systems'}.")

    def _startup_watch_check(self) -> None:
        if self.watch["systems"] and watchlist.due(self.watch.get("checked_at")):
            self.check_watchlist(manual=False)

    def check_watchlist(self, manual: bool = True, only: list[str] | None = None) -> None:
        """Re-check every watched system (or just ``only``) and the bridges
        kept for it, in a thread of its own so it never holds up a search."""
        systems = self.watch["systems"]
        if only is not None:
            systems = {k: e for k, e in systems.items() if k in only}
        if not systems:
            if manual:
                self._status("Nothing watched yet. Select systems and press ★ Watch.")
            return
        if self._watch_thread is not None and self._watch_thread.is_alive():
            return
        targets, every = watchlist.ids_to_check(systems)
        self._watch_thread = threading.Thread(
            target=self._watch_worker, args=(targets, every, manual, only is None),
            daemon=True)
        self._watch_thread.start()
        if manual:
            bridges = len(every) - len(targets)
            self._status(f"Checking {len(targets)} watched system"
                         f"{'s' if len(targets) != 1 else ''}"
                         + (f" and {bridges} bridges" if bridges else "") + "…")
        self._refresh_watch_window()

    def _watch_worker(self, targets: list[int], every: list[int], manual: bool,
                      full: bool) -> None:
        q = self.msg_queue
        try:
            records = spansh.fetch_live_records(every)
            if every and not records:
                raise spansh.SpanshError("Spansh didn't answer for any of them")
            known = {}
            for t in targets:
                # Within Raven's own cache and limits. Only an answer counts:
                # a skipped or failed fetch says nothing new.
                if raven.fetch_system(t) is not None:
                    known[t] = raven.describe(t)
            q.put(("watched", records, known, manual, full, targets, every))
        except Exception as exc:
            q.put(("watch_failed", neterrors.short(exc), manual))

    def _on_watch_result(self, records: dict[int, dict], raven_text: dict[int, str],
                         manual: bool, full: bool, targets: list[int],
                         every: list[int]) -> None:
        self._watch_thread = None
        now = time.time()
        found = []
        for entry in self.watch["systems"].values():
            found += watchlist.apply_check(entry, records, raven_text, now)
        missed = [t for t in targets if t not in records]
        missed_bridges = len([i for i in every if i not in records]) - len(missed)
        if full and not missed:
            self.watch["checked_at"] = now   # the start-up check can wait an hour
        for id64, rec in records.items():
            if id64 in self._live:
                self._live[id64] = rec        # newer than what the results hold
        if self._watch_win is not None and self._watch_win.winfo_exists():
            self._mark_watch_seen()   # the player is looking at it
        self._save_watch()
        # Rows on screen get the fresh claim status too.
        for id64, rec in records.items():
            iid = str(id64)
            if iid in self.results and self.tree.exists(iid):
                self._live[id64] = rec
                hit = self.hits.get(iid) or rec
                self._set_live(iid, spansh.claim_problem(spansh.overlay_live(hit, rec)),
                               rec.get("updated_at", ""))
        self._refresh_watch_window()
        gaps = []
        if missed:
            gaps.append(f"{len(missed)} watched system{'s' if len(missed) != 1 else ''}")
        if missed_bridges > 0:
            gaps.append(f"{missed_bridges} bridge{'s' if missed_bridges != 1 else ''}")
        gap = (f" Spansh didn't answer for {' and '.join(gaps)}; try Check now again."
               if gaps else "")
        if found:
            more = f" (and {len(found) - 1} more: see ★ Watchlist)" if len(found) > 1 else ""
            self._status(f"Watchlist: {found[0]}{more}.{gap}")
        elif manual:
            self._status(f"Checked {len(targets) - len(missed)} watched systems: nothing "
                         f"has changed.{gap}")

    # --------------------------------------------------------------- flags --
    def _is_flagged(self, id64) -> bool:
        return str(id64) in self.flags

    def _name_marks(self, id64) -> str:
        return ((FLAG_MARK if self._is_flagged(id64) else "")
                + (MAYBE_MARK if blocklist.maybe_claimed(id64) else "")
                + (WATCH_MARK if str(id64) in self.watch["systems"] else "")
                + (RAVEN_MARK if raven.has_activity(id64) else ""))

    def _near_colonised(self, iid: str) -> bool:
        """The row's nearest 'inhabited' system is only treated as colonised."""
        return bool((self.hits.get(iid) or {}).get("as_colonised"))

    def _as_colonised(self, iid: str) -> bool:
        """The row's claim starts from the system treated as colonised: its
        planned route does, or with no route its nearest system is that one."""
        plan = self.plans.get(iid)
        if plan is not None and plan.status == "ok":
            return plan.anchor_pretend
        return self._near_colonised(iid)

    def _redraw_rows(self) -> None:
        """Re-render every row, e.g. after flags or Raven nicknames change."""
        for iid in self.tree.get_children():
            self.tree.item(iid, values=self._row_values(self.results[iid]))
        self._resort()
        self._update_summary()
        self._show_detail(self._selected())
        self._update_flag_btn()

    def _flagged_ids(self) -> frozenset[int]:
        """Flagged systems as id64s, for the bridge planner (worker threads)."""
        return frozenset(int(k) for k in list(self.flags))

    def _flagged_bridges(self, plan: bridging.BridgePlan | None) -> list[str]:
        if plan is None or plan.status != "ok":
            return []
        return [b.name for b in plan.bridges if self._is_flagged(b.id64)]

    def flag_selected(self) -> None:
        """Mark the selected systems as unavailable, on this computer only."""
        self._set_flags(flag=True)

    def unflag_selected(self) -> None:
        self._set_flags(flag=False)

    def _set_flags(self, flag: bool) -> None:
        iids = [i for i in self.tree.selection() if i in self.results]
        if not iids:
            self._status(f"Select one or more systems to {'flag' if flag else 'unflag'} "
                         "(Ctrl or Shift + click for several).")
            return
        self._apply_flags([(iid, self.results[iid].name) for iid in iids], flag)

    def _apply_flags(self, items: list[tuple[str, str]], flag: bool) -> None:
        """Flag or unflag systems given as (id64 string, name) pairs."""
        changed = []
        for iid, name in items:
            if flag and iid not in self.flags:
                self.flags[iid] = {"name": name, "at": time.time()}
                changed.append(name)
            elif not flag and self.flags.pop(iid, None) is not None:
                changed.append(name)
        if not changed:
            self._status("Already flagged." if flag else "None of those are flagged.")
            return
        try:
            state.save_flags(self.flags)
        except OSError as exc:
            self._status(f"Couldn't save flags: {exc}")
        self._redraw_rows()   # rows whose route uses a changed system change too
        what = changed[0] if len(changed) == 1 else f"{len(changed)} systems"
        self._status(f"Flagged {what} as unavailable (saved on this computer only)."
                     if flag else f"Removed the flag from {what}.")
        if flag:
            self._replan_flagged_routes(what)
        else:
            self._replan_unflagged_routes({int(iid) for iid, _ in items}, what)

    def _replan_flagged_routes(self, what: str) -> None:
        """Re-plan every route that now runs through a flagged bridge."""
        iids = [iid for iid, p in self.plans.items()
                if iid in self.hits and self._flagged_bridges(p)]
        if not iids:
            return
        if self._busy():
            self._status(f"Flagged {what}. {len(iids)} route(s) use it as a bridge; "
                         "press Plan bridge on them once the search finishes.")
            return
        for iid in iids:
            self.planning.add(iid)
        self._start_worker(self._replan_worker, iids, self.result_max_bridges,
                           "around your flagged system", plan=[("routes", len(iids))])

    def _replan_unflagged_routes(self, ids: set[int], what: str) -> None:
        """Re-plan the routes that went around a system the player has just
        unflagged, so they may use it again."""
        iids = [iid for iid, p in self.plans.items()
                if iid in self.hits and any(a["id64"] in ids for a in p.avoided)]
        if iids:
            self._replan_routes(iids, f"now that {what} is unflagged")

    def _replan_routes(self, iids: list[str], why: str) -> None:
        iids = [i for i in iids if i in self.hits and i not in self.planning]
        if not iids:
            return
        if self._busy():
            self._status(f"{len(iids)} route(s) can be planned again {why}: wait for the "
                         "current search, then press Re-plan under Avoided.")
            self._refresh_detail_if_selected(iids[0])
            return
        for iid in iids:
            self.planning.add(iid)
        self._start_worker(self._replan_worker, iids, self.result_max_bridges, why,
                           plan=[("routes", len(iids))])

    def _replan_worker(self, iids: list[str], max_bridges: int,
                       why: str = "around your flagged system") -> None:
        q = self.msg_queue
        done = 0
        try:
            q.put(("phase", "routes", len(iids)))
            for n, iid in enumerate(iids):
                hit = self.hits[iid]
                q.put(("status", f"Re-planning the route to {hit['name']} {why}"))
                q.put(("progress", n, len(iids)))
                plan = self._plan(hit, max_bridges, self._anchor())
                q.put(("route", iid, plan))
                done += 1
            q.put(("idle", f"Re-planned {done} route{'s' if done != 1 else ''} {why}."))
        except bridging.RouteCancelled:
            for iid in iids[done:]:
                q.put(("route_cancelled", iid))
            q.put(("idle", "Re-planning cancelled; press Plan bridge to try again."))
        except Exception as exc:
            for iid in iids[done:]:
                q.put(("route_cancelled", iid))
            q.put(("idle", f"Re-planning failed: {neterrors.short(exc)}"))

    def _go_back(self) -> None:
        if self._back is None or self._busy():
            return
        snap, self._back = self._back, None
        self._load_snapshot(snap, "previous results", recheck=False)
        self._set_more(self._back_more)
        self._back_more = None
        self._update_back_button()

    def _update_back_button(self) -> None:
        if self._back is not None and self.result_mode == MODE_TARGET:
            if not self.back_btn.winfo_manager():
                self.back_btn.pack(side="left", padx=(0, 12), before=self._summary_label)
        else:
            self.back_btn.pack_forget()
        self._place_summary()

    # ----------------------------------------------------------- snapshots --
    def _settings(self) -> dict:
        return {
            "mode": self.mode_var.get(),
            "reference": self.ref_var.get().strip(),
            "target": self.target_var.get().strip(),
            "radius": self.radius_var.get(),
            "min_bodies": self.min_bodies_var.get(),
            "max_bodies": self.max_bodies_var.get(),
            "candidates": self.max_results_var.get(),
            "max_bridges": self.max_bridges_var.get(),
            "purpose": self._purpose_keys[self.purpose_var.get()],
            "hide_unfit": self.hide_unfit_var.get(),
            "as_colonised": self.as_colonised_var.get(),
            "picks": self._picks(),
            "picks_match": self.picks_match_var.get(),
        }

    def _apply_settings(self, cfg: dict) -> None:
        names = {key: name for key, name in purposes.CHOICES}
        for var, key in ((self.ref_var, "reference"), (self.target_var, "target"),
                         (self.radius_var, "radius"),
                         (self.min_bodies_var, "min_bodies"),
                         (self.max_bodies_var, "max_bodies"),
                         (self.max_results_var, "candidates"),
                         (self.max_bridges_var, "max_bridges")):
            if key in cfg:
                var.set(str(cfg[key]))
        if "hide_unfit" in cfg:
            self.hide_unfit_var.set(bool(cfg["hide_unfit"]))
        # Always set: a save from before the option means it was off.
        self.as_colonised_var.set(bool(cfg.get("as_colonised", False)))
        picks = cfg.get("picks")
        if picks is None:  # saved before must-haves: the two old toggles
            picks = [k for k, old in (("anomalous", "anomalous"), ("elw", "elw"))
                     if cfg.get(old)]
        for key, var in self.pick_vars.items():
            var.set(key in picks)
        # Always set: a save from before the choice meant everything ticked.
        self.picks_match_var.set(MATCH_ANY if cfg.get("picks_match") == MATCH_ANY
                                 else MATCH_ALL)
        self._on_picks_change()
        if cfg.get("mode") in (MODE_DIRECT, MODE_BRIDGE, MODE_TARGET):
            self.mode_var.set(cfg["mode"])
        if cfg.get("purpose") in names:
            self.purpose_var.set(names[cfg["purpose"]])
        self._on_mode_change()
        self._on_purpose_change()

    def _snapshot(self) -> dict:
        snap: dict = {"settings": self._settings(), "window": {
            "geometry": self.geometry(),
            "sash": self.panes.sashpos(0) if self.panes.winfo_ismapped() else None,
        }}
        if self.results and self.query:
            order = list(self.tree.get_children())
            snap["results"] = {
                "query": self.query,
                "searched_at": self.searched_at,
                "mode": self.result_mode,
                "max_bridges": self.result_max_bridges,
                "purpose": self.result_purpose,
                "hidden": list(self.hidden),
                "sort": list(self._sort_state),
                "selected": self._selected_iid(),
                "scores": [state.score_to_dict(self.results[i]) for i in order
                           if i in self.results],
                "hits": {i: self.hits[i] for i in order if i in self.hits},
                "plans": {i: state.plan_to_dict(p) for i, p in self.plans.items()},
            }
        return snap

    def _schedule_save(self) -> None:
        """Save the session soon; bursts of route updates coalesce into one write."""
        if not self._save_pending:
            self._save_pending = True
            self.after(2000, self._save_session)

    def _save_session(self) -> None:
        self._save_pending = False
        snap = self._snapshot()
        explored = self.explore_page.snapshot()
        if explored:   # the session only: named saves are for colonisation searches
            snap["explore"] = explored
        sniped = self.exobio_page.snapshot()
        if sniped:
            snap["exobio"] = sniped
        try:
            state.save_session(snap)
        except OSError as exc:
            self._status(f"Couldn't save the session: {exc}")

    def _on_close(self) -> None:
        self.cancel_event.set()
        self._save_session()
        self.destroy()

    def _restore_last_session(self) -> None:
        snap = state.load_session()
        if not snap:
            return
        win = snap.get("window") or {}
        if win.get("geometry"):
            try:
                self.geometry(win["geometry"])
            except tk.TclError:
                pass
        if win.get("sash"):
            self.after(300, lambda: self.panes.sashpos(0, int(win["sash"])))
        self.explore_page.restore(snap.get("explore"))
        self.exobio_page.restore(snap.get("exobio"))
        self._load_snapshot(snap, "last session")

    def _load_snapshot(self, snap: dict, label: str, recheck: bool = True) -> None:
        if self._busy():
            messagebox.showinfo(version.APP_NAME, "Wait for the current search to "
                                "finish (or cancel it) before opening a save.")
            return
        results = snap.get("results")
        self._apply_settings((results or {}).get("query") or snap.get("settings") or {})
        if not results:
            return
        try:
            scores, hits, plans = state.restore_results(results)
        except (TypeError, ValueError, KeyError) as exc:
            self._status(f"Couldn't restore the saved results ({exc}); search again.")
            return

        self.tree.delete(*self.tree.get_children())
        self.results.clear()
        self._top_iids.clear()
        self.hits.clear()
        self.planning.clear()
        self._nb_cache.clear()
        self._set_more(None)
        self.plans = plans
        self._replaced.clear()
        self._live.clear()
        self.result_mode = results.get("mode", MODE_DIRECT)
        self.result_max_bridges = int(results.get("max_bridges", 0))
        self.result_purpose = results.get("purpose", purposes.NONE_KEY)
        if self.result_purpose not in purposes.PURPOSES:
            self.result_purpose = purposes.NONE_KEY
        self.hidden = tuple(results.get("hidden", (0, 0)))  # type: ignore[assignment]
        self.past_limit = ""
        self.query = results.get("query")
        self.searched_at = results.get("searched_at")
        sort = results.get("sort") or ["score", True]
        self._sort_state = (sort[0] if sort[0] in COLUMNS else "score", bool(sort[1]))
        self._apply_columns(self.result_mode, self.result_purpose)
        for s in scores:
            iid = str(s.id64)
            self.results[iid] = s
            self.hits[iid] = hits.get(iid, {"id64": s.id64, "name": s.name})
            self.tree.insert("", "end", iid=iid, values=self._row_values(s))
        self._resort()
        self._update_summary()
        self._apply_blocklist()     # the list may have grown since these were saved

        selected = results.get("selected")
        if selected and self.tree.exists(selected):
            self.tree.selection_set(selected)
            self.tree.see(selected)
        else:
            self._show_detail(None)
        when = (f" from {state.age_text(self.searched_at)}" if self.searched_at else "")
        self._status(f"Reopened your {label}{when}.")
        self._update_back_button()
        if recheck:
            self._start_recheck(f"{label}{when}")

    def _start_recheck(self, label: str) -> None:
        """Re-check the top rows of reopened results against live data."""
        if self._busy():
            return
        self._live.clear()
        bridge = self.result_mode in (MODE_BRIDGE, MODE_TARGET)
        top = sorted((x for x in self.results.values()
                      if x.purpose_checked and not x.claimed),
                     key=lambda x: x.base_score, reverse=True)[:RECHECK_LIMIT]
        if not top:
            return
        plans = {i: p for i, p in self.plans.items()
                 if bridge and p.status == "ok" and not self.results[i].claimed}
        hit_by_id = {int(i): h for i, h in self.hits.items()}
        bridge_ids = {b.id64 for p in plans.values() for b in p.bridges}
        plan = [("recheck", len(top))] + ([("bridgecheck", len(bridge_ids))]
                                          if bridge_ids else [])
        self._start_worker(self._recheck_worker, top, plans, hit_by_id,
                           self.result_max_bridges, label, plan=plan)

    def _save_snapshot(self) -> None:
        if not self.results or not self.query:
            self._status("Nothing to save yet; run a search first.")
            return
        q = self.query
        purpose = purposes.PURPOSES.get(q.get("purpose", ""))
        s = self._selected()
        default = " · ".join(filter(None, [
            s.name if s else None,
            "Bridge" if q.get("mode") == MODE_BRIDGE else "Direct",
            f"{q.get('reference')} {q.get('radius')} LY",
            "as colonised" if q.get("anchor") else None,
            purpose.name if purpose else None]))
        name = simpledialog.askstring("Save", "Name this save:", initialvalue=default,
                                      parent=self)
        if not name:
            return
        try:
            state.add_save(name.strip(), self._snapshot())
        except OSError as exc:
            messagebox.showerror("Save failed", str(exc))
            return
        self._status(f"Saved “{name.strip()}”. Open it any time from Saved.")

    def _fill_saves_menu(self) -> None:
        m = self.saves_menu
        m.delete(0, "end")
        saves = state.list_saves()
        if not saves:
            m.add_command(label="No saves yet. Use Save to keep a search.",
                          state="disabled")
            return
        delete = tk.Menu(m, tearoff=False, background=theme.SURFACE_2,
                         foreground=theme.TEXT, activebackground=theme.ACCENT_DIM,
                         activeforeground="#ffd9b3", borderwidth=0)
        for path, name, saved_at in saves:
            label = f"{name}   ({state.age_text(saved_at)})"
            m.add_command(label=label, command=lambda p=path, n=name: self._open_save(p, n))
            delete.add_command(label=label,
                               command=lambda p=path, n=name: self._delete_save(p, n))
        m.add_separator()
        m.add_cascade(label="Delete", menu=delete)

    def _open_save(self, path: str, name: str) -> None:
        snap = state.load_save(path)
        if snap is None:
            messagebox.showerror("Open failed", f"“{name}” couldn't be read.")
            return
        self._load_snapshot(snap, f"save “{name}”")

    def _delete_save(self, path: str, name: str) -> None:
        if messagebox.askyesno("Delete save", f"Delete “{name}”?", parent=self):
            state.delete_save(path)
            self._status(f"Deleted “{name}”.")

    # -------------------------------------------------------------- updates --
    def _check_for_update(self, manual: bool = False) -> None:
        """Runs in a thread, at start-up unless turned off in About. A failed
        automatic check just means no prompt; a manual one says what happened."""
        try:
            release = updater.check()
        except Exception as exc:
            if manual:
                self.msg_queue.put(("notice", "Update check failed",
                                    neterrors.message(exc, "GitHub")))
            return
        if release:
            self.msg_queue.put(("update", release))
        elif manual:
            self.msg_queue.put(("notice", "No update",
                                f"You have the latest version ({version.VERSION})."))

    def _whats_new_check(self) -> None:
        """After an update, show what's new in this version once. The version
        that ran last is in the prefs, or (before 1.5.0) in the session file."""
        previous = (self.prefs.get("seen_version")
                    or (state.load_session() or {}).get("app_version", ""))
        if not updater.just_updated(previous) or not self.prefs["check_updates"]:
            if previous != version.VERSION:
                self._mark_seen()
            return

        def fetch() -> None:
            try:
                notes = updater.notes_for(version.VERSION)
            except Exception:
                return            # offline: try again next start
            self.msg_queue.put(("whatsnew", notes))
        threading.Thread(target=fetch, daemon=True).start()

    def _mark_seen(self) -> None:
        self.prefs["seen_version"] = version.VERSION
        try:
            state.save_prefs(self.prefs)
        except OSError:
            pass

    def _show_whats_new(self, notes: str | None) -> None:
        self._mark_seen()
        if notes:
            notesview.NotesDialog(self, f"What's new in EDCS {version.VERSION}",
                                  "You've been updated. Here's what changed.", notes,
                                  self.fonts, [("Close", "close", True)], wait=False)

    def _show_about(self) -> None:
        def set_check(on: bool) -> None:
            self.prefs["check_updates"] = on
            try:
                state.save_prefs(self.prefs)
            except OSError:
                pass

        def check_now() -> None:
            threading.Thread(target=self._check_for_update, args=(True,),
                             daemon=True).start()

        about.AboutDialog(self, self.prefs["check_updates"], set_check, check_now)

    def _show_update(self, release: updater.Release) -> None:
        self.release = release
        self.update_btn.configure(text=f"UPDATE TO v{release.version}")
        self.update_btn.pack(side="right", anchor="s", padx=(0, 14), pady=(0, 2))

    def _offer_update(self) -> None:
        r = self.release
        if not r:
            return
        title = f"EDCS {r.version} is out"
        if not updater.can_self_update():
            dlg = notesview.NotesDialog(
                self, title, f"You have {version.VERSION}. This copy can't update "
                "itself; get the new version from the download page.", r.notes,
                self.fonts, [("Not now", "no", False), ("Open download page", "yes", True)])
            if dlg.choice == "yes":
                webbrowser.open(r.page)
            return
        if self._busy():
            messagebox.showinfo("Update", "Wait for the current search to finish, "
                                "then try again.", parent=self)
            return
        dlg = notesview.NotesDialog(
            self, title, f"You have {version.VERSION}. Updating downloads it and "
            "restarts EDCS; your current results are kept.", r.notes, self.fonts,
            [("Not now", "no", False), ("Download and restart", "yes", True)])
        if dlg.choice != "yes":
            return
        self.update_btn.state(["disabled"])
        self._status("Downloading update…")

        def work() -> None:
            try:
                path = updater.install(r, progress=lambda d, t: self.msg_queue.put(
                    ("update_progress", d, t)))
            except Exception as exc:
                self.msg_queue.put(("update_failed", neterrors.message(exc, "GitHub")
                                    if isinstance(exc, requests.RequestException)
                                    else str(exc)))
                return
            self.msg_queue.put(("update_ready", path))

        threading.Thread(target=work, daemon=True).start()

    def _finish_update(self, path: str) -> None:
        self._save_session()
        try:
            updater.relaunch(path)
        except OSError as exc:
            messagebox.showinfo("Update installed", "The update is installed but the "
                                f"app couldn't restart itself ({exc}). Start it again "
                                "by hand.", parent=self)
        self.destroy()


def main() -> None:
    if "--version" in sys.argv:
        print(f"{version.APP_NAME} {version.VERSION}")
        return
    app = App()
    if "--smoke-test" in sys.argv:
        # CI: prove the bundle starts (Tk, theme, icon, imports), then quit.
        app.after(2500, app.destroy)
    app.mainloop()


if __name__ == "__main__":
    main()
