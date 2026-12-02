#!/usr/bin/env python3
"""Elite Dangerous Colonization Finder — GUI.

Finds claimable systems near a reference system via the Spansh API and ranks
them by colonization-meta value (building slots, rings, high-value worlds,
signals, layout). Run with:  python3 app.py
"""

from __future__ import annotations

import queue
import re
import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

import scoring
import spansh

DETAIL_FETCH_LIMIT = 60  # top-N candidates that get a full Spansh dump

COLUMNS = {
    "score": ("Score", 70, "e"),
    "name": ("System", 180, "w"),
    "distance": ("Dist (LY)", 75, "e"),
    "bodies": ("Bodies", 60, "e"),
    "landable": ("Landable", 70, "e"),
    "rings": ("Rings", 190, "w"),
    "hv": ("High-value worlds", 150, "w"),
    "anomaly": ("Anomalies", 130, "w"),
    "bio": ("Bio", 45, "e"),
    "star": ("Main star", 130, "w"),
    "median_ls": ("Median ls", 80, "e"),
    "claim": ("Beacon pickup (LY)", 180, "w"),
}


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("ED Colonization Finder")
        self.geometry("1280x760")
        self.minsize(980, 560)

        self.results: dict[str, scoring.SystemScore] = {}
        self.worker: threading.Thread | None = None
        self.cancel_event = threading.Event()
        self.msg_queue: queue.Queue = queue.Queue()

        self._build_controls()
        self._build_table()
        self._build_detail()
        self._build_statusbar()
        self.after(100, self._poll_queue)

    # ------------------------------------------------------------- layout --
    def _build_controls(self) -> None:
        frame = ttk.Frame(self, padding=(10, 8))
        frame.pack(fill="x")

        ttk.Label(frame, text="Reference system:").grid(row=0, column=0, sticky="w")
        self.ref_var = tk.StringVar(value="Sol")
        ttk.Entry(frame, textvariable=self.ref_var, width=24).grid(row=0, column=1, padx=(4, 16))

        ttk.Label(frame, text="Search radius (LY):").grid(row=0, column=2, sticky="w")
        self.radius_var = tk.StringVar(value="150")
        ttk.Spinbox(frame, from_=10, to=2000, increment=10, textvariable=self.radius_var,
                    width=7).grid(row=0, column=3, padx=(4, 16))

        ttk.Label(frame, text="Bodies:").grid(row=0, column=4, sticky="w")
        self.min_bodies_var = tk.StringVar(value="10")
        ttk.Spinbox(frame, from_=1, to=999, textvariable=self.min_bodies_var,
                    width=4).grid(row=0, column=5, padx=(4, 2))
        ttk.Label(frame, text="–").grid(row=0, column=6)
        self.max_bodies_var = tk.StringVar(value="999")
        ttk.Spinbox(frame, from_=1, to=999, textvariable=self.max_bodies_var,
                    width=4).grid(row=0, column=7, padx=(2, 16))

        ttk.Label(frame, text="Candidates:").grid(row=0, column=8, sticky="w")
        self.max_results_var = tk.StringVar(value="200")
        ttk.Spinbox(frame, from_=50, to=1000, increment=50, textvariable=self.max_results_var,
                    width=6).grid(row=0, column=9, padx=(4, 16))

        self.anomalous_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(frame, text="Only anomalous (NS/BH/WD/WR)",
                        variable=self.anomalous_var).grid(row=0, column=10, padx=(0, 8))
        self.elw_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(frame, text="Only ELW",
                        variable=self.elw_var).grid(row=0, column=11, padx=(0, 12))

        self.search_btn = ttk.Button(frame, text="Search", command=self.start_search)
        self.search_btn.grid(row=0, column=12, padx=(4, 4))
        self.cancel_btn = ttk.Button(frame, text="Cancel", command=self.cancel_search,
                                     state="disabled")
        self.cancel_btn.grid(row=0, column=13)

        hint = ("Hard filters applied automatically: unpopulated, unclaimed, no stations/"
                "factions (fleet carriers ignored), no permit, "
                f"within {spansh.CLAIM_RANGE_LY:.0f} LY of an inhabited system (claimable).")
        ttk.Label(frame, text=hint, foreground="#888").grid(
            row=1, column=0, columnspan=14, sticky="w", pady=(6, 0))

    def _build_table(self) -> None:
        wrapper = ttk.Frame(self, padding=(10, 0))
        wrapper.pack(fill="both", expand=True)

        self.tree = ttk.Treeview(wrapper, columns=list(COLUMNS), show="headings",
                                 selectmode="browse")
        for key, (label, width, anchor) in COLUMNS.items():
            self.tree.heading(key, text=label,
                              command=lambda k=key: self._sort_by(k))
            self.tree.column(key, width=width, anchor=anchor, stretch=(key in ("rings", "hv")))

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

        self.detail_text = tk.Text(frame, height=8, wrap="word", state="disabled",
                                   relief="flat", background=self.cget("background"))
        self.detail_text.pack(side="left", fill="both", expand=True)

        btns = ttk.Frame(frame)
        btns.pack(side="right", fill="y", padx=(8, 0))
        ttk.Button(btns, text="Copy name", command=self._copy_name).pack(fill="x", pady=2)
        ttk.Button(btns, text="Copy beacon system",
                   command=self._copy_beacon_name).pack(fill="x", pady=2)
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
    def start_search(self) -> None:
        if self.worker and self.worker.is_alive():
            return
        try:
            ref = self.ref_var.get().strip()
            radius = float(self.radius_var.get())
            min_bodies = int(self.min_bodies_var.get())
            max_bodies = int(self.max_bodies_var.get())
            max_results = int(self.max_results_var.get())
            if not ref:
                raise ValueError("Reference system is required.")
            if max_bodies < min_bodies:
                raise ValueError("Max bodies must be at least min bodies.")
        except ValueError as exc:
            messagebox.showerror("Invalid input", str(exc))
            return

        self.tree.delete(*self.tree.get_children())
        self.results.clear()
        self._show_detail(None)
        self.cancel_event.clear()
        self.search_btn.config(state="disabled")
        self.cancel_btn.config(state="normal")
        self.progress["value"] = 0

        self.worker = threading.Thread(
            target=self._search_worker,
            args=(ref, radius, min_bodies, max_bodies, max_results,
                  self.anomalous_var.get(), self.elw_var.get()),
            daemon=True,
        )
        self.worker.start()

    def cancel_search(self) -> None:
        self.cancel_event.set()
        self._status("Cancelling…")

    def _search_worker(self, ref: str, radius: float, min_bodies: int,
                       max_bodies: int, max_results: int, only_anomalous: bool,
                       only_elw: bool) -> None:
        q = self.msg_queue
        try:
            wanted = [w for w, on in (("anomalous", only_anomalous),
                                      ("ELW", only_elw)) if on]
            what = " ".join(wanted + ["claimable systems"])
            q.put(("status", f"Searching {what} near {ref}…"))
            hits = spansh.search_candidates(
                ref, radius, min_bodies, max_bodies, max_results,
                require_anomalous=only_anomalous,
                require_elw=only_elw,
                cancel_event=self.cancel_event,
                progress=lambda done, total: q.put(("progress", done, max(total, 1))),
            )
            if self.cancel_event.is_set():
                q.put(("done", "Search cancelled."))
                return
            if not hits:
                q.put(("done", "No claimable systems matched. Widen the radius, "
                               "lower min bodies, or relax the toggles."))
                return

            q.put(("status", "Resolving beacon-pickup system names…"))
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
            for hit in prelim:
                score = scoring.score_system(hit, dumps.get(hit["id64"]))
                score.nearest_populated_name = pop_names.get(
                    hit.get("nearest_populated_id64"), "")
                q.put(("row", score))
            q.put(("done", f"Done — {len(hits)} candidates, "
                           f"{len(dumps)} fully scored. Click a column to sort; "
                           f"double-click a row for Spansh."))
        except spansh.SpanshError as exc:
            q.put(("error", str(exc)))
        except Exception as exc:  # network failures, bad system name, ...
            q.put(("error", f"{type(exc).__name__}: {exc}"))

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
                    self._add_row(msg[1])
                elif kind == "done":
                    self._status(msg[1])
                    self._finish()
                    self._sort_by("score", force_desc=True)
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

    def _add_row(self, s: scoring.SystemScore) -> None:
        self.results[str(s.id64)] = s
        hv = ", ".join(sorted(set(s.high_value_worlds)))
        if s.terraformables:
            hv = f"{hv + ', ' if hv else ''}{s.terraformables}× terraformable"
        self.tree.insert("", "end", iid=str(s.id64), values=(
            f"{s.score:.1f}" if s.detailed else f"~{s.score:.1f}",
            s.name,
            f"{s.distance:.1f}",
            s.body_count,
            s.landable_count if s.detailed else "?",
            s.ring_summary if s.detailed else "?",
            hv or ("—" if s.detailed else "?"),
            ", ".join(sorted(set(s.anomalies))) or "—",
            s.bio_signals if s.detailed else "?",
            s.main_star or "?",
            f"{s.median_arrival_ls:,.0f}" if s.detailed else "?",
            f"{s.nearest_populated_name or '?'} ({s.nearest_populated:.1f})",
        ))

    def _sort_by(self, key: str, force_desc: bool = False) -> None:
        numeric = key in ("score", "distance", "bodies", "landable", "bio",
                          "median_ls", "claim")
        col_index = list(COLUMNS).index(key)
        prev_key, prev_desc = self._sort_state
        desc = True if force_desc else (not prev_desc if prev_key == key else numeric)

        def sort_value(iid: str):
            raw = str(self.tree.item(iid, "values")[col_index])
            if key == "claim":  # "System Name (12.4)" -> sort by the distance
                m = re.search(r"\(([\d.]+)\)$", raw)
                return float(m.group(1)) if m else -1.0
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
    def _selected(self) -> scoring.SystemScore | None:
        sel = self.tree.selection()
        return self.results.get(sel[0]) if sel else None

    def _on_select(self, _event=None) -> None:
        self._show_detail(self._selected())

    def _show_detail(self, s: scoring.SystemScore | None) -> None:
        self.detail_text.config(state="normal")
        self.detail_text.delete("1.0", "end")
        if s is None:
            self.detail_text.insert("1.0", "Select a system to see its score breakdown.")
        else:
            lines = [f"{s.name}  —  score {s.score:.1f}"
                     f"  ({'full data' if s.detailed else 'search data only — '
                        'true score is likely higher'})",
                     f"{s.distance:.1f} LY from reference · beacon pickup at "
                     f"{s.nearest_populated_name or 'unknown system'} "
                     f"({s.nearest_populated:.1f} LY away, claim range "
                     f"{spansh.CLAIM_RANGE_LY:.0f} LY)", ""]
            lines += [f"  {pts:+6.1f}  {label}" for label, pts in s.breakdown]
            self.detail_text.insert("1.0", "\n".join(lines))
        self.detail_text.config(state="disabled")

    def _copy_name(self) -> None:
        s = self._selected()
        if s:
            self.clipboard_clear()
            self.clipboard_append(s.name)
            self._status(f"Copied “{s.name}” to clipboard.")

    def _copy_beacon_name(self) -> None:
        s = self._selected()
        if s:
            if not s.nearest_populated_name:
                self._status("No beacon-pickup system name known for this row.")
                return
            self.clipboard_clear()
            self.clipboard_append(s.nearest_populated_name)
            self._status(f"Copied beacon-pickup system “{s.nearest_populated_name}” "
                         "to clipboard.")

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
