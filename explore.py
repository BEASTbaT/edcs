# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""The Exploration page: systems nobody has reported arriving in.

Spansh learns about many systems only from plotted routes that EDDN tools
pass on, so it has their name and position but no bodies. Arriving in a
system scans its main star by itself, so a system with no bodies at all has
never had a reported visit (see spansh.search_unreported). Players without
those tools leave no trace, so these are candidates, not certain firsts.
"""
from __future__ import annotations

import os
import queue
import re
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk

import export
import neterrors
import spansh
import theme
import version

# The letter after the sector code in a generated name (… AB-C d12-3) is the
# size class of the system's main star: a for the smallest stars, h for the
# largest. Named systems don't have one.
_SIZE_CODE = re.compile(r"\b[A-Z]{2}-[A-Z] ([a-h])\d+(?:-\d+)?$")

COLUMNS = {
    "name": ("SYSTEM", 300, "w"),
    "distance": ("DIST LY", 90, "e"),
    "size": ("STAR SIZE", 90, "center"),
    "heard": ("LAST HEARD OF", 130, "center"),
}

ABOUT = ("Systems nobody running a tool like EDMC or EDDiscovery has reported arriving in: "
         "Spansh only knows them from routes plotted through them. Someone without those "
         "tools may still have been there first, so check the galaxy map before you go.")


def size_code(name: str) -> str:
    """The star size letter in a generated system name, or "" for a named one."""
    m = _SIZE_CODE.search(name or "")
    return m.group(1) if m else ""


def heard_date(hit: dict) -> str:
    """When Spansh last heard of the system, as a date."""
    return (hit.get("updated_at") or "")[:10]


def row_values(hit: dict) -> list[str]:
    return [hit.get("name") or "", f"{hit.get('distance') or 0.0:.1f}",
            size_code(hit.get("name") or "") or "—", heard_date(hit) or "—"]


class ExplorePage(ttk.Frame):
    """Shown instead of the colonisation page when Exploration is picked."""

    def __init__(self, master, fonts, reference: str = "Sol") -> None:
        super().__init__(master)
        self.fonts = fonts
        self.hits: dict[str, dict] = {}
        self._q: queue.Queue = queue.Queue()
        self._cancel: threading.Event | None = None
        self._worker: threading.Thread | None = None
        self._query: dict = {}
        self._searched_at = 0.0
        self._export_dir = ""
        self._sort = ("distance", False)
        self._build(reference)

    # -------------------------------------------------------------- layout --
    def _field(self, parent, label: str) -> ttk.Frame:
        box = ttk.Frame(parent, style="Card.TFrame")
        box.pack(side="left", padx=(0, 18), anchor="s")
        ttk.Label(box, text=label, style="Section.TLabel").pack(anchor="w", pady=(0, 3))
        return box

    def _build(self, reference: str) -> None:
        card = ttk.Frame(self, style="Card.TFrame", padding=(14, 10, 14, 10))
        card.pack(fill="x", padx=16, pady=(8, 0))
        row = ttk.Frame(card, style="Card.TFrame")
        row.pack(fill="x")
        box = self._field(row, "REFERENCE SYSTEM")
        self.ref_var = tk.StringVar(value=reference)
        entry = ttk.Entry(box, textvariable=self.ref_var, width=26)
        entry.pack()
        entry.bind("<Return>", lambda _e: self.start_search())
        box = self._field(row, "RADIUS LY")
        self.radius_var = tk.StringVar(value="100")
        ttk.Spinbox(box, from_=10, to=1000, increment=10, textvariable=self.radius_var,
                    width=6).pack()
        box = self._field(row, "RESULTS")
        self.max_var = tk.StringVar(value="200")
        ttk.Spinbox(box, from_=10, to=1000, increment=10, textvariable=self.max_var,
                    width=6).pack()
        self.cancel_btn = ttk.Button(row, text="Cancel", command=self.cancel,
                                     state="disabled")
        self.cancel_btn.pack(side="right", anchor="s")
        self.search_btn = ttk.Button(row, text="SEARCH", style="Accent.TButton",
                                     command=self.start_search)
        self.search_btn.pack(side="right", anchor="s", padx=(0, 6))
        about = ttk.Label(card, text=ABOUT, style="CardMuted.TLabel", justify="left")
        about.pack(fill="x", pady=(10, 0))
        card.bind("<Configure>", lambda e: about.configure(wraplength=max(e.width - 30, 300)))

        results = ttk.Frame(self, style="Card.TFrame", padding=(10, 8, 10, 10))
        results.pack(fill="both", expand=True, padx=16, pady=(10, 0))
        top = ttk.Frame(results, style="Card.TFrame")
        top.pack(fill="x", pady=(0, 6))
        ttk.Label(top, text="UNREPORTED SYSTEMS", style="Section.TLabel").pack(side="left")
        for text, cmd in (("Copy name", self.copy_names), ("Spansh", self.open_spansh),
                          ("Export CSV", self.export_csv)):
            ttk.Button(top, text=text, style="Small.TButton", width=0,
                       command=cmd).pack(side="left", padx=(14 if text == "Copy name" else 2, 2))
        self.summary_var = tk.StringVar(value="")
        ttk.Label(top, textvariable=self.summary_var,
                  style="CardMuted.TLabel").pack(side="right")

        tk.Label(results, text="Star size comes from the system's name: a for the smallest "
                               "stars up to h for the largest. Named systems have none.",
                 foreground=theme.MUTED, background=theme.SURFACE,
                 font=self.fonts.small).pack(side="bottom", anchor="w", pady=(6, 0))
        table = ttk.Frame(results, style="Card.TFrame")
        table.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(table, columns=list(COLUMNS), show="headings",
                                 selectmode="extended")
        for key, (title, width, anchor) in COLUMNS.items():
            self.tree.heading(key, text=title, anchor=anchor,
                              command=lambda k=key: self._on_heading(k))
            self.tree.column(key, width=width, anchor=anchor, stretch=key == "name")
        self.tree.tag_configure("a", background=theme.STRIPE_A)
        self.tree.tag_configure("b", background=theme.STRIPE_B)
        sb = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Control-c>", lambda _e: self.copy_names())
        self.tree.bind("<Double-1>", lambda _e: self.copy_names())

        bar = ttk.Frame(self, style="Status.TFrame", padding=(16, 5))
        bar.pack(fill="x", pady=(10, 0))
        self.status_var = tk.StringVar(
            value="Pick a reference system and radius, then hit Search.")
        ttk.Label(bar, textvariable=self.status_var, style="Status.TLabel").pack(side="left")
        self.progress = ttk.Progressbar(bar, length=260, mode="determinate",
                                        style="Accent.Horizontal.TProgressbar")
        self.progress.pack(side="right")

    # -------------------------------------------------------------- search --
    def busy(self) -> bool:
        return self._worker is not None and self._worker.is_alive()

    def start_search(self) -> None:
        if self.busy():
            return
        ref = self.ref_var.get().strip()
        try:
            radius = float(self.radius_var.get())
            max_results = int(self.max_var.get())
        except ValueError:
            self.status_var.set("Radius and results must be numbers.")
            return
        if not ref:
            self.status_var.set("Enter a reference system first.")
            return
        if not 1 <= radius <= 1000 or not 1 <= max_results <= 1000:
            self.status_var.set("Keep the radius and results between 1 and 1000.")
            return
        self._query = {"reference": ref, "radius": radius, "max": max_results}
        self._cancel = threading.Event()
        self.search_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self.progress.configure(maximum=max_results, value=0)
        self.status_var.set(f"Searching within {radius:g} LY of {ref}…")
        self._worker = threading.Thread(target=self._search, daemon=True,
                                        args=(ref, radius, max_results, self._cancel))
        self._worker.start()
        self.after(100, self._poll)

    def _search(self, ref: str, radius: float, max_results: int,
                cancel: threading.Event) -> None:
        def progress(done: int, total: int) -> None:
            self._q.put(("progress", done, total))
        try:
            hits = spansh.search_unreported(ref, radius, max_results, cancel, progress)
            self._q.put(("done", hits, cancel.is_set()))
        except spansh.SpanshError as exc:
            self._q.put(("error", str(exc)))
        except Exception as exc:  # network trouble: explain it plainly
            self._q.put(("error", neterrors.message(exc)))

    def _poll(self) -> None:
        try:
            while True:
                msg = self._q.get_nowait()
                if msg[0] == "progress":
                    self.progress.configure(maximum=max(msg[2], 1), value=msg[1])
                elif msg[0] == "done":
                    self._show(msg[1], msg[2])
                elif msg[0] == "error":
                    self._idle()
                    self.status_var.set(msg[1])
        except queue.Empty:
            pass
        if self.busy() or not self._q.empty():
            self.after(100, self._poll)

    def _idle(self) -> None:
        self.search_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")
        self.progress.configure(value=0)

    def cancel(self) -> None:
        if self._cancel is not None:
            self._cancel.set()
            self.status_var.set("Cancelling…")

    def _show(self, hits: list[dict], cancelled: bool) -> None:
        self._idle()
        self._searched_at = time.time()
        self.hits = {str(h["id64"]): h for h in hits if h.get("id64")}
        self._fill()
        q = self._query
        n = len(self.hits)
        self.summary_var.set(f"{n} systems within {q['radius']:g} LY of {q['reference']}"
                             if n else "")
        if cancelled:
            self.status_var.set(f"Cancelled: showing the {n} found so far.")
        elif n:
            self.status_var.set(f"Found {n} unreported systems, nearest first.")
        else:
            self.status_var.set(f"No unreported systems within {q['radius']:g} LY of "
                                f"{q['reference']}. Try a bigger radius or another area.")

    def _fill(self) -> None:
        self.tree.delete(*self.tree.get_children())
        key, desc = self._sort
        col = list(COLUMNS).index(key)

        def sort_key(h: dict):
            v = row_values(h)[col]
            return float(v) if key == "distance" else v.lower()
        for i, (iid, h) in enumerate(sorted(self.hits.items(), key=lambda kv: sort_key(kv[1]),
                                            reverse=desc)):
            self.tree.insert("", "end", iid=iid, values=row_values(h),
                             tags=("a" if i % 2 == 0 else "b",))

    def _on_heading(self, key: str) -> None:
        prev, desc = self._sort
        self._sort = (key, not desc if prev == key else key == "heard")
        self._fill()

    # ------------------------------------------------------------- actions --
    def _selected(self) -> list[dict]:
        return [self.hits[i] for i in self.tree.selection() if i in self.hits]

    def copy_names(self) -> None:
        picked = self._selected()
        if not picked:
            self.status_var.set("Select one or more systems first.")
            return
        self.clipboard_clear()
        self.clipboard_append("\n".join(h["name"] for h in picked))
        self.status_var.set(f"Copied “{picked[0]['name']}” to clipboard." if len(picked) == 1
                            else f"Copied {len(picked)} system names to clipboard.")

    def open_spansh(self) -> None:
        picked = self._selected()
        if picked:
            webbrowser.open(f"https://spansh.co.uk/system/{picked[0]['id64']}")
        else:
            self.status_var.set("Select a system first.")

    def export_csv(self) -> None:
        iids = list(self.tree.get_children())
        if not iids:
            self.status_var.set("Nothing to export yet: run a search first.")
            return
        q = self._query
        default = export.file_name(["EDCS unreported", q.get("reference", ""),
                                    f"{q.get('radius', 0):g} LY", time.strftime("%Y-%m-%d")])
        path = filedialog.asksaveasfilename(
            parent=self, title="Export unreported systems", initialfile=default,
            initialdir=self._export_dir or os.path.expanduser("~"), defaultextension=".csv",
            filetypes=[("CSV (Excel, Google Sheets)", "*.csv"), ("All files", "*")])
        if not path:
            return
        rows = [row_values(self.hits[i]) for i in iids]
        stamp = "%Y-%m-%d %H:%M"
        settings = [("Search", "Unreported systems"),
                    ("Reference system", q.get("reference", "")),
                    ("Radius LY", f"{q.get('radius', 0):g}"),
                    ("Searched", time.strftime(stamp, time.localtime(self._searched_at))),
                    ("Exported", time.strftime(stamp)),
                    ("EDCS version", version.VERSION)]
        try:
            export.write_csv(path, [t for t, _w, _a in COLUMNS.values()], rows,
                             [[] for _ in rows], settings)
        except OSError as exc:
            messagebox.showerror("Export failed", str(exc), parent=self)
            return
        self._export_dir = os.path.dirname(path)
        self.status_var.set(f"Exported {len(rows)} systems to {os.path.basename(path)}.")
