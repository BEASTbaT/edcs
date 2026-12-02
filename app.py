#!/usr/bin/env python3
"""Elite Dangerous Colonization Finder — GUI.

Finds claimable systems near a reference system via the Spansh API and ranks
them by colonization-meta value (building slots, rings, high-value worlds,
signals, layout). Bridge mode instead finds systems beyond the 15 LY claim
range, plans the chain of bridge outposts needed to reach them, and discounts
their score per bridge. Run with:  python3 app.py
"""

from __future__ import annotations

import queue
import re
import threading
import tkinter as tk
import webbrowser
from collections import OrderedDict
from tkinter import messagebox, ttk

import bridging
import purposes
import scoring
import spansh
import theme
from routeview import RouteNode, RouteView

DETAIL_FETCH_LIMIT = 60  # top-N candidates that get a full Spansh dump
PURPOSE_DETAIL_LIMIT = 100  # ...when a purpose is chosen (fit needs full data)
ROUTE_PLAN_TARGET = 15   # bridge mode: plan until the top N have real routes
ROUTE_PLAN_CAP = 40      # ...but never more than this many routes up front
EDGE_HOP_LY = 14.9       # hops at least this long are flagged to check in-game


def on_edge(hop_ly: float) -> bool:
    """Judged on the one-decimal value shown, so a hop labelled 14.9 is flagged."""
    return round(hop_ly, 1) >= EDGE_HOP_LY


COLUMNS = {
    "score": ("SCORE", 80, "e"),
    "bridges": ("BRIDGES", 75, "center"),
    "name": ("SYSTEM", 200, "w"),
    "distance": ("DIST LY", 75, "e"),
    "base": ("BASE", 70, "e"),
    "meta": ("META", 65, "e"),
    "fit": ("PURPOSE FIT", 260, "w"),
    "bodies": ("BODIES", 65, "e"),
    "landable": ("LAND", 55, "e"),
    "rings": ("RINGS", 190, "w"),
    "hv": ("HIGH-VALUE WORLDS", 160, "w"),
    "anomaly": ("ANOMALIES", 120, "w"),
    "bio": ("BIO", 45, "e"),
    "star": ("MAIN STAR", 140, "w"),
    "median_ls": ("MEDIAN LS", 85, "e"),
    "claim": ("BEACON PICKUP (LY)", 200, "w"),
    "route": ("BRIDGE ROUTE", 260, "w"),
}
BRIDGE_ONLY_COLUMNS = ("bridges", "base", "route")
PURPOSE_ONLY_COLUMNS = ("meta", "fit")
NUMERIC_COLUMNS = ("score", "distance", "base", "meta", "bodies", "landable", "bio",
                   "median_ls", "claim", "bridges")
ASCENDING_FIRST = ("bridges", "distance")  # fewest / nearest first reads better

MODE_DIRECT = "direct"
MODE_BRIDGE = "bridge"


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("ED Colonization Finder")
        self.geometry("1400x900")
        self.minsize(1100, 680)
        self.fonts = theme.apply(self)

        self.results: dict[str, scoring.SystemScore] = {}
        self.hits: dict[str, dict] = {}                     # raw search hits by iid
        self.plans: dict[str, bridging.BridgePlan] = {}     # bridge mode routes
        self.planning: set[str] = set()                     # iids being planned now
        self.result_mode = MODE_DIRECT                      # mode of the shown results
        self.result_max_bridges = 0
        self.result_purpose = purposes.NONE_KEY
        self.hidden = (0, 0)                                # (didn't fit, not checked)
        self._nb_cache: dict[str, list[dict]] = {}
        self._nb_lock = threading.Lock()

        self.worker: threading.Thread | None = None
        self.cancel_event = threading.Event()
        self.msg_queue: queue.Queue = queue.Queue()
        self._sort_state = ("score", True)

        self._build_header()
        self._build_controls()
        self._build_body()
        self._build_statusbar()
        self._on_mode_change()
        self._on_purpose_change()
        self._apply_columns(MODE_DIRECT, purposes.NONE_KEY)
        self._show_detail(None)
        self.after(100, self._poll_queue)

    # ------------------------------------------------------------- layout --
    def _build_header(self) -> None:
        hdr = ttk.Frame(self, padding=(16, 12, 16, 4))
        hdr.pack(fill="x")
        left = ttk.Frame(hdr)
        left.pack(side="left")
        ttk.Label(left, text="COLONIZATION FINDER", style="Title.TLabel").pack(anchor="w")
        ttk.Label(left, text="Elite Dangerous claim & bridge scout  ·  live data from Spansh",
                  style="Muted.TLabel").pack(anchor="w")

        self.mode_var = tk.StringVar(value=MODE_DIRECT)
        seg = ttk.Frame(hdr)
        seg.pack(side="right", anchor="s", pady=(0, 2))
        for text, value in (("DIRECT CLAIMS", MODE_DIRECT), ("BRIDGE TARGETS", MODE_BRIDGE)):
            ttk.Radiobutton(seg, text=text, value=value, variable=self.mode_var,
                            style="Segment.TRadiobutton",
                            command=self._on_mode_change).pack(side="left")

    def _field(self, parent, label: str) -> ttk.Frame:
        box = ttk.Frame(parent, style="Card.TFrame")
        box.pack(side="left", padx=(0, 18), anchor="s")
        lbl = ttk.Label(box, text=label, style="Section.TLabel")
        lbl.pack(anchor="w", pady=(0, 3))
        box.label = lbl  # type: ignore[attr-defined]
        return box

    def _build_controls(self) -> None:
        card = ttk.Frame(self, style="Card.TFrame", padding=(14, 10, 14, 10))
        card.pack(fill="x", padx=16, pady=(8, 0))
        row = ttk.Frame(card, style="Card.TFrame")
        row.pack(fill="x")

        box = self._field(row, "REFERENCE SYSTEM")
        self.ref_var = tk.StringVar(value="Sol")
        ref_entry = ttk.Entry(box, textvariable=self.ref_var, width=26)
        ref_entry.pack()
        ref_entry.bind("<Return>", lambda _e: self.start_search())

        box = self._field(row, "RADIUS LY")
        self.radius_var = tk.StringVar(value="150")
        ttk.Spinbox(box, from_=10, to=2000, increment=10, textvariable=self.radius_var,
                    width=6).pack()

        box = self._field(row, "BODIES")
        inner = ttk.Frame(box, style="Card.TFrame")
        inner.pack()
        self.min_bodies_var = tk.StringVar(value="10")
        ttk.Spinbox(inner, from_=1, to=999, textvariable=self.min_bodies_var,
                    width=4).pack(side="left")
        ttk.Label(inner, text=" – ", style="CardMuted.TLabel").pack(side="left")
        self.max_bodies_var = tk.StringVar(value="999")
        ttk.Spinbox(inner, from_=1, to=999, textvariable=self.max_bodies_var,
                    width=4).pack(side="left")

        box = self._field(row, "CANDIDATES")
        self.max_results_var = tk.StringVar(value="200")
        ttk.Spinbox(box, from_=50, to=1000, increment=50, textvariable=self.max_results_var,
                    width=5).pack()

        self.bridges_box = self._field(row, "MAX BRIDGES")
        self.max_bridges_var = tk.StringVar(value="3")
        self.max_bridges_spin = ttk.Spinbox(self.bridges_box, from_=1, to=10,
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
        self.hide_unfit_check.pack(side="left", padx=(0, 14))
        self.anomalous_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(inner, text="Anomalous stars only", variable=self.anomalous_var
                        ).pack(side="left", padx=(0, 10))
        self.elw_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(inner, text="Earth-like world only", variable=self.elw_var
                        ).pack(side="left")

        self.purpose_blurb_var = tk.StringVar()
        blurb = ttk.Label(row2, textvariable=self.purpose_blurb_var, style="CardMuted.TLabel",
                          justify="left")
        blurb.pack(side="left", fill="x", expand=True, anchor="s", pady=(0, 4))
        # Wrap to the space the label actually gets, not the whole row.
        blurb.bind("<Configure>", lambda e: blurb.configure(wraplength=max(e.width - 4, 150)))

        self.hint_var = tk.StringVar()
        hint = ttk.Label(card, textvariable=self.hint_var, style="CardMuted.TLabel",
                         justify="left")
        hint.pack(fill="x", pady=(10, 0))
        card.bind("<Configure>", lambda e: hint.configure(wraplength=max(e.width - 30, 300)))

        self.bind("<Escape>", lambda _e: self.cancel_search() if self._busy() else None)

    def _build_body(self) -> None:
        panes = ttk.PanedWindow(self, orient="vertical")
        panes.pack(fill="both", expand=True, padx=16, pady=(10, 0))

        # --- results
        results = ttk.Frame(panes, style="Card.TFrame", padding=(10, 8, 10, 10))
        top = ttk.Frame(results, style="Card.TFrame")
        top.pack(fill="x", pady=(0, 6))
        ttk.Label(top, text="RESULTS", style="Section.TLabel").pack(side="left")
        self.summary_var = tk.StringVar(value="")
        ttk.Label(top, textvariable=self.summary_var, style="CardMuted.TLabel").pack(side="right")

        table = ttk.Frame(results, style="Card.TFrame")
        table.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(table, columns=list(COLUMNS), show="headings",
                                 selectmode="browse")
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

        self.tree.tag_configure("stripe_a", background=theme.STRIPE_A)
        self.tree.tag_configure("stripe_b", background=theme.STRIPE_B)
        self.tree.tag_configure("top", foreground=theme.ACCENT)
        self.tree.tag_configure("race", foreground=theme.WARN)
        self.tree.tag_configure("dim", foreground=theme.FAINT)
        self.tree.tag_configure("estimate", font=self.fonts.italic)

        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Double-1>", lambda _e: self._open_link("spansh"))
        self.tree.bind("<Control-c>", lambda _e: self._copy_name())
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
        for group, buttons in (
            ("COPY", (("Name", self._copy_name),
                      ("Start system", self._copy_beacon_name),
                      ("First bridge", self._copy_first_bridge))),
            ("OPEN", (("Spansh", lambda: self._open_link("spansh")),
                      ("Bridge plotter", self._open_bridge_plotter),
                      ("Raven", lambda: self._open_link("raven")),
                      ("Inara", lambda: self._open_link("inara")),
                      ("EDSM", lambda: self._open_link("edsm")))),
        ):
            ttk.Label(actions, text=group, style="Section.TLabel").pack(side="left",
                                                                         padx=(14, 6))
            for text, cmd in buttons:
                ttk.Button(actions, text=text, style="Small.TButton",
                           command=cmd).pack(side="left", padx=2)

        self.route_view = RouteView(details, self.fonts)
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
        bar = ttk.Frame(self, style="Status.TFrame", padding=(16, 5))
        bar.pack(fill="x", pady=(10, 0))
        self.status_var = tk.StringVar(value="Ready. Enter a reference system and hit Search.")
        ttk.Label(bar, textvariable=self.status_var, style="Status.TLabel").pack(side="left")
        self.progress = ttk.Progressbar(bar, length=260, mode="determinate",
                                        style="Accent.Horizontal.TProgressbar")
        self.progress.pack(side="right")

    def _on_mode_change(self) -> None:
        bridge = self.mode_var.get() == MODE_BRIDGE
        self.max_bridges_spin.config(state="normal" if bridge else "disabled")
        self.bridges_box.label.configure(  # type: ignore[attr-defined]
            foreground=theme.ACCENT if bridge else theme.FAINT)
        common = ("unpopulated, unclaimed, no stations or factions (fleet carriers "
                  "ignored), no permit")
        if bridge:
            self.hint_var.set(
                f"Bridge targets: {common}; more than {spansh.CLAIM_RANGE_LY:.0f} LY from "
                "inhabited space but reachable within the bridge limit. Score = base × "
                f"{1 - bridging.BRIDGE_COST_MIN:.2f}–{1 - bridging.BRIDGE_COST_MAX:.2f} "
                "per bridge (better bridge systems cost less). Routes are planned best-"
                f"first until the top {ROUTE_PLAN_TARGET} are real; ≤ marks a best-case "
                "score whose route isn't planned yet (select the row to plan it).")
        else:
            self.hint_var.set(
                f"Direct claims: {common}; within {spansh.CLAIM_RANGE_LY:.0f} LY of an "
                "inhabited system, so claimable right now. Enter runs the search, Esc "
                "cancels, double-click opens Spansh.")

    def _on_purpose_change(self) -> None:
        key = self._purpose_keys[self.purpose_var.get()]
        if key == purposes.NONE_KEY:
            self.purpose_blurb_var.set("Ranks by the general colonisation meta (slots, "
                                       "rings, valuable worlds, signals, layout).")
            self.hide_unfit_check.state(["disabled"])
        else:
            p = purposes.PURPOSES[key]
            self.purpose_blurb_var.set(f"{p.blurb} Score = purpose fit out of 100; the "
                                       "general meta stays in the META column.")
            self.hide_unfit_check.state(["!disabled"])

    def _apply_columns(self, mode: str, purpose: str) -> None:
        hidden = set()
        if mode != MODE_BRIDGE:
            hidden |= set(BRIDGE_ONLY_COLUMNS)
        if purpose == purposes.NONE_KEY:
            hidden |= set(PURPOSE_ONLY_COLUMNS)
        self.tree["displaycolumns"] = [c for c in COLUMNS if c not in hidden]
        self.tree.heading("claim", text="NEAREST POPULATED (LY)" if mode == MODE_BRIDGE
                          else COLUMNS["claim"][0])

    # -------------------------------------------------------------- search --
    def _busy(self) -> bool:
        return bool(self.worker and self.worker.is_alive())

    def start_search(self) -> None:
        if self._busy():
            return
        mode = self.mode_var.get()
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

        self.tree.delete(*self.tree.get_children())
        self.results.clear()
        self.hits.clear()
        self.plans.clear()
        self.planning.clear()
        self._nb_cache.clear()
        purpose = self._purpose_keys[self.purpose_var.get()]
        self.result_mode = mode
        self.result_max_bridges = max_bridges
        self.result_purpose = purpose
        self.hidden = (0, 0)
        self._sort_state = ("score", True)
        self._apply_columns(mode, purpose)
        self._update_summary()
        self._show_detail(None)
        self._start_worker(self._search_worker,
                           ref, radius, min_bodies, max_bodies, max_results,
                           self.anomalous_var.get(), self.elw_var.get(),
                           mode, max_bridges, purpose, self.hide_unfit_var.get())

    def _start_worker(self, target, *args) -> None:
        self.cancel_event.clear()
        self.search_btn.config(state="disabled")
        self.cancel_btn.config(state="normal")
        self.progress["value"] = 0
        self.worker = threading.Thread(target=target, args=args, daemon=True)
        self.worker.start()

    def cancel_search(self) -> None:
        self.cancel_event.set()
        self._status("Cancelling…")

    def _neighbours(self, name: str) -> list[dict]:
        """spansh.neighbours with a per-search cache: nearby targets share
        most of their bridge candidates."""
        with self._nb_lock:
            if name in self._nb_cache:
                return self._nb_cache[name]
        found = spansh.neighbours(name)
        with self._nb_lock:
            self._nb_cache[name] = found
        return found

    def _search_worker(self, ref: str, radius: float, min_bodies: int,
                       max_bodies: int, max_results: int, only_anomalous: bool,
                       only_elw: bool, mode: str, max_bridges: int,
                       purpose: str, hide_unfit: bool) -> None:
        q = self.msg_queue
        bridge = mode == MODE_BRIDGE
        use_purpose = purpose != purposes.NONE_KEY
        try:
            wanted = [w for w, on in (("anomalous", only_anomalous),
                                      ("ELW", only_elw)) if on]
            noun = (f"bridge targets (≤{max_bridges} bridges)" if bridge
                    else "claimable systems")
            what = " ".join(wanted + [noun])
            q.put(("status", f"Searching {what} near {ref}…"))
            hop = spansh.CLAIM_RANGE_LY
            hits = spansh.search_candidates(
                ref, radius, min_bodies, max_bodies, max_results,
                require_anomalous=only_anomalous,
                require_elw=only_elw,
                cancel_event=self.cancel_event,
                progress=lambda done, total: q.put(("progress", done, max(total, 1))),
                populated_ly=(hop, hop * (max_bridges + 1)) if bridge else (0.0, hop),
            )
            if self.cancel_event.is_set():
                q.put(("done", "Search cancelled."))
                return
            if not hits:
                more = " or raise max bridges" if bridge else ""
                q.put(("done", "No systems matched. Widen the radius, lower min "
                               f"bodies, relax the toggles{more}."))
                return

            q.put(("status", "Resolving nearest-populated system names…"))
            pop_names = spansh.resolve_system_names(
                [h["nearest_populated_id64"] for h in hits
                 if h.get("nearest_populated_id64")])

            # Preliminary ranking from search data decides who gets a full dump;
            # with a purpose, rank by the body types that purpose needs.
            prelim = sorted(hits, key=lambda h: -purposes.prelim_rank(purpose, h))
            limit = PURPOSE_DETAIL_LIMIT if use_purpose else DETAIL_FETCH_LIMIT
            detail_ids = [h["id64"] for h in prelim[:limit]]
            q.put(("status", f"{len(hits)} candidates found. Fetching details for "
                             f"top {len(detail_ids)}…"))
            dumps = spansh.fetch_dumps_parallel(
                detail_ids,
                cancel_event=self.cancel_event,
                progress=lambda done, total: q.put(("progress", done, total)),
            )
            scored, kept_hits = [], []
            unfit = unchecked = 0
            for hit in prelim:
                dump = dumps.get(hit["id64"])
                score = scoring.score_system(hit, dump)
                score.nearest_populated_name = pop_names.get(
                    hit.get("nearest_populated_id64"), "")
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
            if use_purpose:
                fits = len(dumps) - unfit
                summary += f", {fits} fit the purpose"
            if bridge and not self.cancel_event.is_set():
                summary += self._plan_best_first(
                    [x for x in scored if x.purpose_checked], kept_hits, max_bridges)
            q.put(("done", f"Done: {summary}."))
        except bridging.RouteCancelled:
            q.put(("done", "Route planning cancelled; select a row to plan its route."))
        except spansh.SpanshError as exc:
            q.put(("error", str(exc)))
        except Exception as exc:  # network failures, bad system name, ...
            q.put(("error", f"{type(exc).__name__}: {exc}"))

    def _plan_best_first(self, scored: list[scoring.SystemScore], hits: list[dict],
                         max_bridges: int) -> str:
        """Plan routes in order of best-case score until the top
        ROUTE_PLAN_TARGET reachable targets all have real routes: once the
        next best case can't beat the Nth planned score, nothing unplanned
        can reach the top N. Runs in the worker thread."""
        q = self.msg_queue
        hit_by_id = {h["id64"]: h for h in hits}

        def best_case(s: scoring.SystemScore) -> float:
            return s.base_score * bridging.bridge_factor(
                bridging.min_bridges(s.nearest_populated))

        actual: list[float] = []
        planned = failed = 0
        for s in sorted(scored, key=best_case, reverse=True):
            if planned + failed >= ROUTE_PLAN_CAP:
                break
            if len(actual) >= ROUTE_PLAN_TARGET:
                nth = sorted(actual, reverse=True)[ROUTE_PLAN_TARGET - 1]
                if best_case(s) <= nth:
                    break
            q.put(("status", f"Planning bridge routes, best first ({planned + 1}): "
                             f"{s.name}…"))
            q.put(("progress", min(len(actual), ROUTE_PLAN_TARGET), ROUTE_PLAN_TARGET))
            try:
                plan = bridging.plan_route(
                    hit_by_id[s.id64], max_bridges, self._neighbours,
                    spansh.resolve_system_names, self.cancel_event)
            except spansh.SpanshError:
                failed += 1  # left unplanned; selecting the row retries
                continue
            planned += 1
            if plan.status == "ok":
                actual.append(s.base_score * bridging.bridge_factor(
                    plan.count, plan.avg_bridge_score))
            q.put(("route", str(s.id64), plan))
        text = f", {planned} routes planned"
        if failed:
            text += f", {failed} failed on Spansh errors"
        return text

    def _plan_worker(self, iid: str) -> None:
        """Plan one route on demand (row selected in bridge mode)."""
        q = self.msg_queue
        hit = self.hits[iid]
        try:
            q.put(("status", f"Planning bridge route to {hit['name']}…"))
            plan = bridging.plan_route(hit, self.result_max_bridges, self._neighbours,
                                       spansh.resolve_system_names, self.cancel_event)
            q.put(("route", iid, plan))
            q.put(("idle", f"Route to {hit['name']}: {plan.message}"))
        except bridging.RouteCancelled:
            q.put(("route_cancelled", iid))
            q.put(("idle", "Route planning cancelled."))
        except Exception as exc:
            q.put(("route_cancelled", iid))
            q.put(("idle", f"Route planning failed: {type(exc).__name__}: {exc}"))

    # ------------------------------------------------------------ queue/UI --
    def _poll_queue(self) -> None:
        rows_added = False
        try:
            while True:
                msg = self.msg_queue.get_nowait()
                kind = msg[0]
                if kind == "status":
                    self._status(msg[1])
                elif kind == "progress":
                    _, done, total = msg
                    self.progress["maximum"] = total
                    self.progress["value"] = done
                elif kind == "row":
                    self._add_row(msg[1], msg[2])
                    rows_added = True
                elif kind == "route":
                    self._set_route(msg[1], msg[2])
                elif kind == "hidden":
                    self.hidden = (msg[1], msg[2])
                    self._update_summary()
                elif kind == "route_cancelled":
                    self.planning.discard(msg[1])
                    self._refresh_detail_if_selected(msg[1])
                elif kind == "done":
                    self._status(msg[1])
                    self._finish()
                    if not self.cancel_event.is_set():
                        self._on_select()  # plan a row picked while busy
                elif kind == "idle":
                    self._status(msg[1])
                    self._finish()
                    if not self.cancel_event.is_set():
                        self._on_select()
                elif kind == "error":
                    self._status("Error.")
                    self._finish()
                    messagebox.showerror("Search failed", msg[1])
        except queue.Empty:
            pass
        if rows_added:
            self._resort()
        self.after(100, self._poll_queue)

    def _finish(self) -> None:
        self.search_btn.config(state="normal")
        self.cancel_btn.config(state="disabled")
        self.progress["value"] = 0
        self._update_summary()

    def _row_values(self, s: scoring.SystemScore) -> list:
        iid = str(s.id64)
        plan = self.plans.get(iid)
        hv = ", ".join(sorted(set(s.high_value_worlds)))
        if s.terraformables:
            hv = f"{hv + ', ' if hv else ''}{s.terraformables}× terraformable"
        bridge_mode = self.result_mode == MODE_BRIDGE

        purpose_on = self.result_purpose != purposes.NONE_KEY
        fit = s.purpose
        if s.score is None:
            score = "—"
        elif purpose_on and not s.purpose_checked:
            score = "?"
        else:
            score = (("≤" if bridge_mode and s.bridge_estimate else "")
                     + ("" if s.detailed else "~") + f"{s.score:.1f}")
        if plan is None:
            bridges = f"≥{bridging.min_bridges(s.nearest_populated)}"
            route = "planning…" if iid in self.planning else "not planned (select row)"
        elif plan.status == "ok":
            bridges = str(plan.count) + (" ⚠" if plan.competing else "")
            route = (f"{'⚠ race · ' if plan.competing else ''}first: {plan.first_claim}"
                     f" · avg bridge {plan.avg_bridge_score:.1f}/10")
        elif plan.status == "direct":
            bridges, route = "0", "directly claimable"
        else:
            bridges, route = "✗", f"no route within {self.result_max_bridges} bridges"

        values = {
            "score": score,
            "bridges": bridges,
            "name": s.name,
            "distance": f"{s.distance:.1f}",
            "base": f"{s.base_score:.1f}" if s.purpose_checked else "?",
            "meta": f"{s.meta_score:.1f}",
            "fit": ((("✓ " if fit.fits else "✗ ") + fit.summary) if fit is not None
                    else "not checked (no full data)"),
            "bodies": s.body_count,
            "landable": s.landable_count if s.detailed else "?",
            "rings": s.ring_summary if s.detailed else "?",
            "hv": hv or ("—" if s.detailed else "?"),
            "anomaly": ", ".join(sorted(set(s.anomalies))) or "—",
            "bio": s.bio_signals if s.detailed else "?",
            "star": s.main_star or "?",
            "median_ls": f"{s.median_arrival_ls:,.0f}" if s.detailed else "?",
            "claim": f"{s.nearest_populated_name or '?'} ({s.nearest_populated:.1f})",
            "route": route,
        }
        return [values[c] for c in COLUMNS]

    def _add_row(self, s: scoring.SystemScore, hit: dict) -> None:
        iid = str(s.id64)
        self.results[iid] = s
        self.hits[iid] = hit
        if self.result_mode == MODE_BRIDGE:
            bridging.apply_bridge_cost(s, None)
        self.tree.insert("", "end", iid=iid, values=self._row_values(s))

    def _set_route(self, iid: str, plan: bridging.BridgePlan) -> None:
        self.planning.discard(iid)
        if not self.tree.exists(iid):
            return  # results were replaced by a newer search
        self.plans[iid] = plan
        s = self.results[iid]
        bridging.apply_bridge_cost(s, plan)
        self.tree.item(iid, values=self._row_values(s))
        self._resort()
        self._update_summary()
        self._refresh_detail_if_selected(iid)

    def _refresh_detail_if_selected(self, iid: str) -> None:
        if self._selected_iid() == iid:
            self._show_detail(self.results.get(iid))

    def _update_summary(self) -> None:
        n = len(self.results)
        if not n:
            self.summary_var.set("")
            return
        parts = [f"{n} {'targets' if self.result_mode == MODE_BRIDGE else 'systems'}"]
        if self.result_mode == MODE_BRIDGE:
            ok = sum(1 for p in self.plans.values() if p.status == "ok")
            parts.append(f"{ok} routes found")
            none = sum(1 for p in self.plans.values() if p.status == "none")
            if none:
                parts.append(f"{none} unreachable")
        unfit, unchecked = self.hidden
        if unfit or unchecked:
            parts.append(f"hidden: {unfit} didn't fit, {unchecked} not checked")
        scores = [s.score for s in self.results.values()
                  if s.score is not None and not s.bridge_estimate and s.purpose_checked]
        if scores:
            parts.append(f"best {max(scores):.1f}")
        self.summary_var.set("  ·  ".join(parts))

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
        if key in NUMERIC_COLUMNS:
            try:
                return float(raw.lstrip("≤~").replace(",", ""))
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
            if label_key == "claim" and self.result_mode == MODE_BRIDGE:
                label = "NEAREST POPULATED (LY)"
            arrow = (" ▼" if desc else " ▲") if label_key == key else ""
            self.tree.heading(label_key, text=label + arrow)
        self._restyle_rows()

    def _restyle_rows(self) -> None:
        ranked = sorted((s.score for s in self.results.values()
                         if s.score is not None and not s.bridge_estimate
                         and s.purpose_checked),
                        reverse=True)
        top_cut = ranked[2] if len(ranked) >= 3 else (ranked[-1] if ranked else None)
        for pos, iid in enumerate(self.tree.get_children()):
            s = self.results[iid]
            plan = self.plans.get(iid)
            tags = ["stripe_a" if pos % 2 == 0 else "stripe_b"]
            unfit = (self.result_purpose != purposes.NONE_KEY
                     and (s.purpose is None or not s.purpose.fits))
            if s.score is None or unfit:
                tags.append("dim")
            elif plan is not None and plan.competing:
                tags.append("race")
            elif (top_cut is not None and not s.bridge_estimate
                  and s.score >= top_cut):
                tags.append("top")
            if s.bridge_estimate or not s.detailed:
                tags.append("estimate")
            self.tree.item(iid, tags=tags)

    # ------------------------------------------------------------- details --
    def _selected_iid(self) -> str | None:
        sel = self.tree.selection()
        return sel[0] if sel else None

    def _selected(self) -> scoring.SystemScore | None:
        iid = self._selected_iid()
        return self.results.get(iid) if iid else None

    def _on_select(self, _event=None) -> None:
        iid = self._selected_iid()
        if (iid and self.result_mode == MODE_BRIDGE and iid not in self.plans
                and iid not in self.planning and not self._busy()):
            self.planning.add(iid)
            self.tree.item(iid, values=self._row_values(self.results[iid]))
            self._start_worker(self._plan_worker, iid)
        self._show_detail(self._selected())

    def _write(self, text: str, *tags: str) -> None:
        self.detail_text.insert("end", text, tags)

    def _show_detail(self, s: scoring.SystemScore | None) -> None:
        t = self.detail_text
        t.config(state="normal")
        t.delete("1.0", "end")
        if s is None:
            self._write("Select a system to see its score breakdown and claim route.", "faint")
            t.config(state="disabled")
            self.route_view.message("Select a system to see its claim route")
            return

        bridge_mode = self.result_mode == MODE_BRIDGE
        plan = self.plans.get(str(s.id64))

        self._write(s.name, "title")
        self._write(f"   {s.distance:.1f} LY from reference  ·  {s.body_count} bodies  ·  "
                f"{s.main_star or 'star unknown'}\n", "muted")

        purpose_on = self.result_purpose != purposes.NONE_KEY
        if purpose_on and not s.purpose_checked:
            self._write("NOT CHECKED", "score")
            self._write(f"   no full system record was fetched (only the top "
                        f"{PURPOSE_DETAIL_LIMIT} candidates for this purpose get one); "
                        f"general meta {s.meta_score:.1f}\n", "muted")
        elif s.score is None:
            self._write("NO ROUTE", "score")
            self._write(f"   base score {s.base_score:.1f}, but no chain of "
                    f"{self.result_max_bridges} or fewer bridges reaches it\n", "muted")
        else:
            self._write(("≤ " if bridge_mode and s.bridge_estimate else "")
                    + f"{s.score:.1f}", "score")
            if bridge_mode and s.bridges:
                if s.bridge_estimate:
                    self._write(f"   best case: base {s.base_score:.1f} × "
                            f"{s.bridge_factor:.2f} for at least {s.bridges} perfect "
                            "bridge(s); planning the route sets the real score\n", "muted")
                else:
                    self._write(f"   base {s.base_score:.1f} × {s.bridge_factor:.2f} for "
                            f"{s.bridges} bridge{'s' if s.bridges != 1 else ''} "
                            f"(avg bridge {plan.avg_bridge_score:.1f}/10)\n", "muted")
            elif purpose_on:
                self._write(f"   purpose fit out of 100  ·  general meta "
                            f"{s.meta_score:.1f}\n", "muted")
            else:
                self._write("" if s.detailed else
                        "   search data only; the true score is likely higher", "muted")
                self._write("\n")

        if purpose_on and s.purpose is not None:
            self._purpose_detail(s)

        if bridge_mode:
            self._write(f"Nearest populated: {s.nearest_populated_name or 'unknown'} "
                    f"({s.nearest_populated:.1f} LY; claim range "
                    f"{spansh.CLAIM_RANGE_LY:.0f} LY)\n", "muted")
            self._bridge_detail(s, plan)
        else:
            self._write("Beacon pickup: ", "muted")
            self._write(f"{s.nearest_populated_name or 'unknown system'}", "info")
            self._write(f"  ({s.nearest_populated:.1f} LY away; buy the claim at its "
                    "System Colonisation Contact)\n", "muted")
            self.route_view.show([
                RouteNode(s.nearest_populated_name or "nearest populated", "start",
                          "beacon pickup"),
                RouteNode(s.name, "target", "claim directly", hop_in=s.nearest_populated,
                          edge_warn=on_edge(s.nearest_populated)),
            ])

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
        if bridge_mode and not purpose_on and s.score is not None and s.bridges:
            cost = s.base_score - s.score
            self._write(f"{-cost:+7.1f} ", "neg")
            self._write(" " * 15, "mono")
            self._write(f"bridge cost ({'best case, ' if s.bridge_estimate else ''}"
                    f"{s.bridges} bridge{'s' if s.bridges != 1 else ''})\n", "bad")
        t.config(state="disabled")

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
        if self.result_mode == MODE_BRIDGE and s.score is not None and s.bridges:
            self._write(f"{s.score - s.base_score:+9.1f} ", "neg")
            self._write(" " * 15, "mono")
            self._write(f"bridge cost ({'best case, ' if s.bridge_estimate else ''}"
                        f"{s.bridges} bridge{'s' if s.bridges != 1 else ''})\n", "bad")
        for note in fit.notes:
            self._write(note + "\n", "muted")
        self._write("Slot counts are Raven Colonial's estimate; the primary port's "
                    "slot is unknown until claimed.\n", "faint")

    def _bridge_detail(self, s: scoring.SystemScore, plan: bridging.BridgePlan | None) -> None:
        iid = str(s.id64)
        if plan is None:
            msg = ("Planning bridge route…" if iid in self.planning
                   else "Route queued; plans when the current task finishes")
            self.route_view.message(msg)
            return
        if plan.status != "ok":
            self.route_view.message(plan.message)
            self._write(plan.message + "\n", "bad")
            return

        nodes = [RouteNode(plan.anchor_name or "nearest populated", "start", "first claim here")]
        for n, b in enumerate(plan.bridges, 1):
            nodes.append(RouteNode(b.name, "bridge", f"bridge {n} · {b.score:.1f}/10",
                                   hop_in=b.hop_ly, score=b.score,
                                   edge_warn=on_edge(b.hop_ly)))
        nodes.append(RouteNode(s.name, "target", "target", hop_in=plan.final_hop_ly,
                               edge_warn=on_edge(plan.final_hop_ly)))
        self.route_view.show(nodes)

        self._write(plan.message + "\n", "muted")
        if any(nd.edge_warn for nd in nodes):
            self._write(f"⚠ A hop of {EDGE_HOP_LY}+ LY sits right on the claim limit; "
                    "confirm the green sphere covers it in-game.\n", "warn")
        for note in plan.competing:
            self._write(f"⚠ {note}\n", "warn")

        self._write("BRIDGES\n", "section")
        for n, b in enumerate(plan.bridges, 1):
            self._write(f"{n}. ", "faint")
            self._write(b.name, "bold")
            self._write(f"   {b.score:.1f}/10", "good" if b.score >= 7 else
                    "warn" if b.score >= 4 else "bad")
            self._write(f"   {b.hop_ly:.1f} LY hop\n", "muted")
            self._write("; ".join(b.notes) + "\n", "muted", "indent")

    # --------------------------------------------------------------- actions --
    def _copy(self, text: str, what: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(text)
        self._status(f"Copied {what} “{text}” to clipboard.")

    def _copy_name(self) -> None:
        s = self._selected()
        if s:
            self._copy(s.name, "system")

    def _copy_beacon_name(self) -> None:
        s = self._selected()
        if not s:
            return
        if self.result_mode == MODE_BRIDGE:
            plan = self.plans.get(str(s.id64))
            if plan and plan.anchor_name:
                self._copy(plan.anchor_name, "first-claim system")
            else:
                self._status("Plan the bridge route first; the first claim is "
                             "bought at the system the route starts from.")
            return
        if not s.nearest_populated_name:
            self._status("No beacon-pickup system name known for this row.")
            return
        self._copy(s.nearest_populated_name, "beacon-pickup system")

    def _copy_first_bridge(self) -> None:
        s = self._selected()
        if not s:
            return
        plan = self.plans.get(str(s.id64))
        if plan and plan.first_claim:
            self._copy(plan.first_claim, "first bridge system")
        else:
            self._status("No planned bridge route for this row (bridge mode only).")

    def _open_bridge_plotter(self) -> None:
        s = self._selected()
        if not s:
            return
        plan = self.plans.get(str(s.id64))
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


if __name__ == "__main__":
    App().mainloop()
