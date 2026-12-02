#!/usr/bin/env python3
"""Elite Dangerous Colonization Finder — GUI.

Finds claimable systems near a reference system via the Spansh API and ranks
them by colonization-meta value (building slots, rings, high-value worlds,
signals, layout). Bridge mode instead finds systems beyond the 15 LY claim
range and plans the chain of bridge outposts needed to reach them.
Run with:  python3 app.py
"""

from __future__ import annotations

import queue
import re
import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

import bridging
import scoring
import spansh

DETAIL_FETCH_LIMIT = 60  # top-N candidates that get a full Spansh dump
ROUTE_PLAN_LIMIT = 15    # bridge mode: top-N targets get a route planned up front
EDGE_HOP_LY = 14.9       # hops at least this long are flagged to check in-game

COLUMNS = {
    "score": ("Score", 70, "e"),
    "name": ("System", 180, "w"),
    "distance": ("Dist (LY)", 75, "e"),
    "bridges": ("Bridges", 65, "center"),
    "bodies": ("Bodies", 60, "e"),
    "landable": ("Landable", 70, "e"),
    "rings": ("Rings", 190, "w"),
    "hv": ("High-value worlds", 150, "w"),
    "anomaly": ("Anomalies", 130, "w"),
    "bio": ("Bio", 45, "e"),
    "star": ("Main star", 130, "w"),
    "median_ls": ("Median ls", 80, "e"),
    "claim": ("Beacon pickup (LY)", 180, "w"),
    "route": ("Bridge route", 230, "w"),
}
BRIDGE_ONLY_COLUMNS = ("bridges", "route")

MODE_DIRECT = "direct"
MODE_BRIDGE = "bridge"


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("ED Colonization Finder")
        self.geometry("1360x820")
        self.minsize(1040, 600)

        self.results: dict[str, scoring.SystemScore] = {}
        self.hits: dict[str, dict] = {}                     # raw search hits by iid
        self.plans: dict[str, bridging.BridgePlan] = {}     # bridge mode routes
        self.planning: set[str] = set()                     # iids being planned now
        self.result_mode = MODE_DIRECT                      # mode of the shown results
        self.result_max_bridges = 0
        self._nb_cache: dict[str, list[dict]] = {}
        self._nb_lock = threading.Lock()

        self.worker: threading.Thread | None = None
        self.cancel_event = threading.Event()
        self.msg_queue: queue.Queue = queue.Queue()

        self._build_controls()
        self._build_table()
        self._build_detail()
        self._build_statusbar()
        self._apply_mode_columns(MODE_DIRECT)
        self.after(100, self._poll_queue)

    # ------------------------------------------------------------- layout --
    def _build_controls(self) -> None:
        frame = ttk.Frame(self, padding=(10, 8))
        frame.pack(fill="x")
        top = ttk.Frame(frame)  # own frame so row two's width can't stretch it
        top.pack(fill="x")

        ttk.Label(top, text="Reference system:").grid(row=0, column=0, sticky="w")
        self.ref_var = tk.StringVar(value="Sol")
        ttk.Entry(top, textvariable=self.ref_var, width=24).grid(row=0, column=1, padx=(4, 16))

        ttk.Label(top, text="Search radius (LY):").grid(row=0, column=2, sticky="w")
        self.radius_var = tk.StringVar(value="150")
        ttk.Spinbox(top, from_=10, to=2000, increment=10, textvariable=self.radius_var,
                    width=7).grid(row=0, column=3, padx=(4, 16))

        ttk.Label(top, text="Bodies:").grid(row=0, column=4, sticky="w")
        self.min_bodies_var = tk.StringVar(value="10")
        ttk.Spinbox(top, from_=1, to=999, textvariable=self.min_bodies_var,
                    width=4).grid(row=0, column=5, padx=(4, 2))
        ttk.Label(top, text="–").grid(row=0, column=6)
        self.max_bodies_var = tk.StringVar(value="999")
        ttk.Spinbox(top, from_=1, to=999, textvariable=self.max_bodies_var,
                    width=4).grid(row=0, column=7, padx=(2, 16))

        ttk.Label(top, text="Candidates:").grid(row=0, column=8, sticky="w")
        self.max_results_var = tk.StringVar(value="200")
        ttk.Spinbox(top, from_=50, to=1000, increment=50, textvariable=self.max_results_var,
                    width=6).grid(row=0, column=9, padx=(4, 16))

        mode_row = ttk.Frame(frame)
        mode_row.pack(fill="x", pady=(8, 0))

        self.cancel_btn = ttk.Button(mode_row, text="Cancel", command=self.cancel_search,
                                     state="disabled")
        self.cancel_btn.pack(side="right")
        self.search_btn = ttk.Button(mode_row, text="Search", command=self.start_search)
        self.search_btn.pack(side="right", padx=(4, 4))

        ttk.Label(mode_row, text="Find:").pack(side="left")
        self.mode_var = tk.StringVar(value=MODE_DIRECT)
        ttk.Radiobutton(mode_row, text="Direct claims (within 15 LY)",
                        variable=self.mode_var, value=MODE_DIRECT,
                        command=self._on_mode_change).pack(side="left", padx=(6, 10))
        ttk.Radiobutton(mode_row, text="Bridge targets (out of range)",
                        variable=self.mode_var, value=MODE_BRIDGE,
                        command=self._on_mode_change).pack(side="left", padx=(0, 14))
        ttk.Label(mode_row, text="Max bridges:").pack(side="left")
        self.max_bridges_var = tk.StringVar(value="3")
        self.max_bridges_spin = ttk.Spinbox(mode_row, from_=1, to=10,
                                            textvariable=self.max_bridges_var, width=4)
        self.max_bridges_spin.pack(side="left", padx=(4, 20))

        self.anomalous_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(mode_row, text="Only anomalous (NS/BH/WD/WR)",
                        variable=self.anomalous_var).pack(side="left", padx=(0, 8))
        self.elw_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(mode_row, text="Only ELW",
                        variable=self.elw_var).pack(side="left", padx=(0, 12))

        self.hint_var = tk.StringVar()
        hint = ttk.Label(frame, textvariable=self.hint_var, foreground="#888",
                         justify="left")
        hint.pack(fill="x", pady=(6, 0))
        frame.bind("<Configure>",
                   lambda e: hint.configure(wraplength=max(e.width - 20, 300)))
        self._on_mode_change()

    def _on_mode_change(self) -> None:
        bridge = self.mode_var.get() == MODE_BRIDGE
        self.max_bridges_spin.config(state="normal" if bridge else "disabled")
        common = ("unpopulated, unclaimed, no stations/factions (fleet carriers "
                  "ignored), no permit")
        if bridge:
            self.hint_var.set(
                f"Bridge targets: {common}, more than {spansh.CLAIM_RANGE_LY:.0f} LY "
                "from inhabited space but reachable with the chosen number of bridge "
                f"outposts. Routes are planned for the top {ROUTE_PLAN_LIMIT}; "
                "select any other row to plan its route.")
        else:
            self.hint_var.set(
                f"Hard filters applied automatically: {common}, within "
                f"{spansh.CLAIM_RANGE_LY:.0f} LY of an inhabited system (claimable).")

    def _apply_mode_columns(self, mode: str) -> None:
        if mode == MODE_BRIDGE:
            self.tree["displaycolumns"] = list(COLUMNS)
            self.tree.heading("claim", text="Nearest populated (LY)")
        else:
            self.tree["displaycolumns"] = [c for c in COLUMNS
                                           if c not in BRIDGE_ONLY_COLUMNS]
            self.tree.heading("claim", text=COLUMNS["claim"][0])

    def _build_table(self) -> None:
        wrapper = ttk.Frame(self, padding=(10, 0))
        wrapper.pack(fill="both", expand=True)

        self.tree = ttk.Treeview(wrapper, columns=list(COLUMNS), show="headings",
                                 selectmode="browse")
        for key, (label, width, anchor) in COLUMNS.items():
            self.tree.heading(key, text=label,
                              command=lambda k=key: self._sort_by(k))
            self.tree.column(key, width=width, anchor=anchor,
                             stretch=(key in ("rings", "hv", "route")))

        vsb = ttk.Scrollbar(wrapper, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Double-1>", lambda _e: self._open_link("spansh"))
        self._sort_state = ("score", True)

    def _build_detail(self) -> None:
        frame = ttk.LabelFrame(self, text="System details", padding=8)
        frame.pack(fill="x", padx=10, pady=(6, 0))

        self.detail_text = tk.Text(frame, height=12, wrap="word", state="disabled",
                                   relief="flat", background=self.cget("background"))
        dsb = ttk.Scrollbar(frame, orient="vertical", command=self.detail_text.yview)
        self.detail_text.configure(yscrollcommand=dsb.set)
        self.detail_text.pack(side="left", fill="both", expand=True)
        dsb.pack(side="left", fill="y")

        btns = ttk.Frame(frame)
        btns.pack(side="right", fill="y", padx=(8, 0))
        ttk.Button(btns, text="Copy name", command=self._copy_name).pack(fill="x", pady=2)
        ttk.Button(btns, text="Copy beacon system",
                   command=self._copy_beacon_name).pack(fill="x", pady=2)
        ttk.Button(btns, text="Copy first bridge",
                   command=self._copy_first_bridge).pack(fill="x", pady=2)
        ttk.Button(btns, text="Spansh bridge plotter",
                   command=self._open_bridge_plotter).pack(fill="x", pady=2)
        ttk.Button(btns, text="Open in Raven Colonial",
                   command=lambda: self._open_link("raven")).pack(fill="x", pady=2)
        ttk.Button(btns, text="Open in Spansh",
                   command=lambda: self._open_link("spansh")).pack(fill="x", pady=2)
        ttk.Button(btns, text="Open in Inara",
                   command=lambda: self._open_link("inara")).pack(fill="x", pady=2)
        ttk.Button(btns, text="Open in EDSM",
                   command=lambda: self._open_link("edsm")).pack(fill="x", pady=2)

    def _build_statusbar(self) -> None:
        bar = ttk.Frame(self, padding=(10, 6))
        bar.pack(fill="x")
        self.status_var = tk.StringVar(value="Ready. Enter a reference system and hit Search.")
        ttk.Label(bar, textvariable=self.status_var).pack(side="left")
        self.progress = ttk.Progressbar(bar, length=260, mode="determinate")
        self.progress.pack(side="right")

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
        self.result_mode = mode
        self.result_max_bridges = max_bridges
        self._apply_mode_columns(mode)
        self._show_detail(None)
        self._start_worker(self._search_worker,
                           ref, radius, min_bodies, max_bodies, max_results,
                           self.anomalous_var.get(), self.elw_var.get(),
                           mode, max_bridges)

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
                       only_elw: bool, mode: str, max_bridges: int) -> None:
        q = self.msg_queue
        bridge = mode == MODE_BRIDGE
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

            # Preliminary ranking from search data decides who gets a full dump.
            prelim = sorted(hits, key=lambda h: -(h.get("body_count") or 0))
            detail_ids = [h["id64"] for h in prelim[:DETAIL_FETCH_LIMIT]]
            q.put(("status", f"{len(hits)} candidates found. Fetching details for "
                             f"top {len(detail_ids)}…"))
            dumps = spansh.fetch_dumps_parallel(
                detail_ids,
                cancel_event=self.cancel_event,
                progress=lambda done, total: q.put(("progress", done, total)),
            )
            scored = []
            for hit in prelim:
                score = scoring.score_system(hit, dumps.get(hit["id64"]))
                score.nearest_populated_name = pop_names.get(
                    hit.get("nearest_populated_id64"), "")
                scored.append(score)
                q.put(("row", score, hit))

            summary = (f"{len(hits)} candidates, {len(dumps)} fully scored")
            if bridge and not self.cancel_event.is_set():
                top = sorted(scored, key=lambda s: -s.score)[:ROUTE_PLAN_LIMIT]
                hit_by_id = {h["id64"]: h for h in hits}
                planned = failed = 0
                for i, s in enumerate(top, 1):
                    q.put(("status", f"Planning bridge routes {i}/{len(top)}: {s.name}…"))
                    q.put(("progress", i - 1, len(top)))
                    try:
                        plan = bridging.plan_route(
                            hit_by_id[s.id64], max_bridges, self._neighbours,
                            spansh.resolve_system_names, self.cancel_event)
                    except spansh.SpanshError:
                        failed += 1  # left unplanned; selecting the row retries
                        continue
                    q.put(("route", str(s.id64), plan))
                    planned += 1
                summary += f", {planned} routes planned (select others to plan)"
                if failed:
                    summary += f", {failed} failed on Spansh errors"
            q.put(("done", f"Done — {summary}. Click a column to sort; "
                           "double-click a row for Spansh."))
        except bridging.RouteCancelled:
            q.put(("done", "Route planning cancelled; select a row to plan its route."))
        except spansh.SpanshError as exc:
            q.put(("error", str(exc)))
        except Exception as exc:  # network failures, bad system name, ...
            q.put(("error", f"{type(exc).__name__}: {exc}"))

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
                elif kind == "route":
                    self._set_route(msg[1], msg[2])
                elif kind == "route_cancelled":
                    self.planning.discard(msg[1])
                    self._refresh_detail_if_selected(msg[1])
                elif kind == "done":
                    self._status(msg[1])
                    self._finish()
                    self._sort_by("score", force_desc=True)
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
        self.after(100, self._poll_queue)

    def _finish(self) -> None:
        self.search_btn.config(state="normal")
        self.cancel_btn.config(state="disabled")
        self.progress["value"] = 0

    def _add_row(self, s: scoring.SystemScore, hit: dict) -> None:
        iid = str(s.id64)
        self.results[iid] = s
        self.hits[iid] = hit
        hv = ", ".join(sorted(set(s.high_value_worlds)))
        if s.terraformables:
            hv = f"{hv + ', ' if hv else ''}{s.terraformables}× terraformable"
        values = {
            "score": f"{s.score:.1f}" if s.detailed else f"~{s.score:.1f}",
            "name": s.name,
            "distance": f"{s.distance:.1f}",
            "bridges": f"≥{bridging.min_bridges(s.nearest_populated)}",
            "bodies": s.body_count,
            "landable": s.landable_count if s.detailed else "?",
            "rings": s.ring_summary if s.detailed else "?",
            "hv": hv or ("—" if s.detailed else "?"),
            "anomaly": ", ".join(sorted(set(s.anomalies))) or "—",
            "bio": s.bio_signals if s.detailed else "?",
            "star": s.main_star or "?",
            "median_ls": f"{s.median_arrival_ls:,.0f}" if s.detailed else "?",
            "claim": f"{s.nearest_populated_name or '?'} ({s.nearest_populated:.1f})",
            "route": "not planned yet (select row)",
        }
        self.tree.insert("", "end", iid=iid, values=[values[c] for c in COLUMNS])

    def _set_route(self, iid: str, plan: bridging.BridgePlan) -> None:
        self.planning.discard(iid)
        if not self.tree.exists(iid):
            return  # results were replaced by a newer search
        self.plans[iid] = plan
        if plan.status == "ok":
            bridges = str(plan.count) + (" ⚠" if plan.competing else "")
            route = (f"{'⚠ race · ' if plan.competing else ''}"
                     f"avg bridge {plan.avg_bridge_score:.1f}/10 · "
                     f"first: {plan.first_claim}")
        elif plan.status == "direct":
            bridges, route = "0", "directly claimable"
        else:
            bridges = "✗"
            route = f"no route within {self.result_max_bridges} bridges"
        self.tree.set(iid, "bridges", bridges)
        self.tree.set(iid, "route", route)
        self._refresh_detail_if_selected(iid)

    def _refresh_detail_if_selected(self, iid: str) -> None:
        sel = self.tree.selection()
        if sel and sel[0] == iid:
            self._show_detail(self.results.get(iid))

    def _sort_by(self, key: str, force_desc: bool = False) -> None:
        numeric = key in ("score", "distance", "bodies", "landable", "bio",
                          "median_ls", "claim", "bridges")
        # Fewest bridges / nearest first reads better than biggest first.
        ascending_first = key in ("bridges", "distance")
        col_index = list(COLUMNS).index(key)
        prev_key, prev_desc = self._sort_state
        if force_desc:
            desc = True
        elif prev_key == key:
            desc = not prev_desc
        else:
            desc = numeric and not ascending_first

        def sort_value(iid: str):
            raw = str(self.tree.item(iid, "values")[col_index])
            if key == "claim":  # "System Name (12.4)" -> sort by the distance
                m = re.search(r"\(([\d.]+)\)$", raw)
                return float(m.group(1)) if m else -1.0
            if key == "bridges":  # planned "2" < estimate "≥2" < none "✗"
                m = re.match(r"(≥)?(\d+)", raw)
                if not m:
                    return 99.0
                return int(m.group(2)) + (0.5 if m.group(1) else 0.0)
            if numeric:
                try:
                    return float(raw.lstrip("~").replace(",", ""))
                except ValueError:
                    return -1.0
            return raw.lower()

        order = sorted(self.tree.get_children(), key=sort_value, reverse=desc)
        for pos, iid in enumerate(order):
            self.tree.move(iid, "", pos)
        self._sort_state = (key, desc)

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
            self._start_worker(self._plan_worker, iid)
        self._show_detail(self._selected())

    def _route_lines(self, s: scoring.SystemScore) -> list[str]:
        iid = str(s.id64)
        plan = self.plans.get(iid)
        if plan is None:
            state = ("planning…" if iid in self.planning
                     else "queued; plans when the current task finishes")
            return [f"Bridge route: {state}"]
        if plan.status != "ok":
            return [f"Bridge route: {plan.message}"]

        lines = [f"Bridge route: {plan.message}",
                 f"  Start   {plan.anchor_name or 'nearest populated system'} "
                 "(buy the first claim at its System Colonisation Contact)"]
        edge = False
        for n, b in enumerate(plan.bridges, 1):
            edge |= b.hop_ly >= EDGE_HOP_LY
            lines.append(f"  {n}. {b.name}  ·  {b.hop_ly:.1f} LY hop  ·  bridge "
                         f"{b.score:.1f}/10  ·  {'; '.join(b.notes)}")
        edge |= plan.final_hop_ly >= EDGE_HOP_LY
        lines.append(f"  →  {s.name}  ·  {plan.final_hop_ly:.1f} LY hop")
        if edge:
            lines.append(f"  ⚠ A hop of {EDGE_HOP_LY}+ LY sits right on the claim "
                         "limit; confirm the green sphere covers it in-game.")
        for note in plan.competing:
            lines.append(f"  ⚠ {note}")
        return lines

    def _show_detail(self, s: scoring.SystemScore | None) -> None:
        self.detail_text.config(state="normal")
        self.detail_text.delete("1.0", "end")
        if s is None:
            self.detail_text.insert("1.0", "Select a system to see its score breakdown.")
        else:
            lines = [f"{s.name}  —  score {s.score:.1f}"
                     f"  ({'full data' if s.detailed else 'search data only — '
                        'true score is likely higher'})"]
            if self.result_mode == MODE_BRIDGE:
                lines.append(
                    f"{s.distance:.1f} LY from reference · nearest populated "
                    f"{s.nearest_populated_name or 'unknown system'} is "
                    f"{s.nearest_populated:.1f} LY away (claim range "
                    f"{spansh.CLAIM_RANGE_LY:.0f} LY): at least "
                    f"{bridging.min_bridges(s.nearest_populated)} bridge(s) needed")
                lines.append("")
                lines += self._route_lines(s)
            else:
                lines.append(
                    f"{s.distance:.1f} LY from reference · beacon pickup at "
                    f"{s.nearest_populated_name or 'unknown system'} "
                    f"({s.nearest_populated:.1f} LY away, claim range "
                    f"{spansh.CLAIM_RANGE_LY:.0f} LY)")
            lines += ["", "Score breakdown:"]
            lines += [f"  {pts:+6.1f}  {label}" for label, pts in s.breakdown]
            self.detail_text.insert("1.0", "\n".join(lines))
        self.detail_text.config(state="disabled")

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
