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

import math
import os
import queue
import re
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk

import export
import mapview
import neterrors
from loading import LoadingCard, NoticeCard
import spansh
import state
import theme
import version

# The map draws every result; past about 1000 systems turning the 3D view
# gets sluggish on an average PC (measured 2026-12-20: 19 ms a redraw at
# 1000, 41 ms at 2000 on a fast desktop).
MAX_RESULTS = 1000

# Copy as trip polishes the nearest-neighbour order with 2-opt up to this
# many systems; past it the polish takes too long to wait for.
TWO_OPT_LIMIT = 150

# The letter after the sector code in a generated name (… AB-C d12-3) is the
# size class of the system's main star: a for the smallest stars, h for the
# largest. Named systems don't have one.
_SIZE_CODE = re.compile(r"\b[A-Z]{2}-[A-Z] ([a-h])\d+(?:-\d+)?$")

COLUMNS = {
    "name": ("SYSTEM", 300, "w"),
    "distance": ("DIST LY", 90, "e"),
    "size": ("STAR SIZE", 90, "center"),
    "heard": ("LAST HEARD OF", 130, "center"),
    "note": ("NOTE", 130, "center"),
}

NOTE_VISITED = "Visited"
NOTE_REPORTED = "Reported since"

# How long the buttons' confirmation stays beside them.
CONFIRM_MS = 6000

NEXT_ORDER = ("“Visited, next” takes you to the nearest system in the list you haven't visited, "
              "whichever way it's sorted, so each trip stays short.")

# The star size filter: what the dropdown says, and the smallest letter shown.
SIZE_CHOICES = {"Any": "", **{f"{c} or larger": c for c in "bcdefg"}, "h only": "h"}

TITLE = "Unreported Systems Finder"
TAGLINE = "Finds star systems nobody has reported visiting, so you can be the first to explore them."
ABOUT = ("Nobody running a tool like EDMC or EDDiscovery has reported arriving in these: Spansh "
         "only knows them from routes plotted through them. Someone without those tools may "
         "still have been there first, so check the galaxy map before you go.")


def size_code(name: str) -> str:
    """The star size letter in a generated system name, or "" for a named one."""
    m = _SIZE_CODE.search(name or "")
    return m.group(1) if m else ""


def big_enough(hit: dict, smallest: str) -> bool:
    """Whether the main star is of size ``smallest`` or larger ("" for any).
    A named system's size isn't known, so it always passes."""
    code = size_code(hit.get("name") or "")
    return not code or code >= smallest


def heard_date(hit: dict) -> str:
    """When Spansh last heard of the system, as a date."""
    return (hit.get("updated_at") or "")[:10]


def row_values(hit: dict, note: str = "") -> list[str]:
    return [hit.get("name") or "", f"{hit.get('distance') or 0.0:.1f}",
            size_code(hit.get("name") or "") or "—", heard_date(hit) or "—", note]


Vec = tuple[float, float, float]


def trip_order(start: Vec, stops: list[tuple[str, Vec]]) -> tuple[list[str], float]:
    """A short order to visit ``stops`` (key, position) in, setting out from
    ``start``, and its length in LY. Nearest neighbour first, then 2-opt
    (reversing stretches of the trip while that shortens it) for trips of up
    to TWO_OPT_LIMIT systems. The trip ends at its last system."""
    left = list(stops)
    order: list[tuple[str, Vec]] = []
    here = start
    while left:
        i = min(range(len(left)), key=lambda j: math.dist(here, left[j][1]))
        here = left[i][1]
        order.append(left.pop(i))
    if len(order) <= TWO_OPT_LIMIT:
        pts = [start] + [xyz for _k, xyz in order]
        n = len(pts)
        improved = True
        while improved:
            improved = False
            for i in range(1, n - 1):
                for j in range(i + 1, n):
                    a, b, c = pts[i - 1], pts[i], pts[j]
                    before = math.dist(a, b)
                    after = math.dist(a, c)
                    if j + 1 < n:
                        d = pts[j + 1]
                        before += math.dist(c, d)
                        after += math.dist(b, d)
                    if after < before - 1e-9:
                        pts[i:j + 1] = pts[i:j + 1][::-1]
                        order[i - 1:j] = order[i - 1:j][::-1]
                        improved = True
    total, here = 0.0, start
    for _k, xyz in order:
        total += math.dist(here, xyz)
        here = xyz
    return [k for k, _xyz in order], total


def nearest_unvisited(hits: dict[str, dict], here: str,
                      skip: set[str] | dict) -> tuple[str, float] | None:
    """The system in ``hits`` nearest to ``here`` (both by key) that isn't
    ``here`` or in ``skip``, and how far it is in LY."""
    h = hits.get(here)
    if h is None or "x" not in h:
        return None
    at = (h["x"], h["y"], h["z"])
    best: tuple[str, float] | None = None
    for k, o in hits.items():
        if k == here or k in skip or "x" not in o:
            continue
        d = math.dist(at, (o["x"], o["y"], o["z"]))
        if best is None or d < best[1]:
            best = (k, d)
    return best


class ExplorePage(ttk.Frame):
    """Shown instead of the colonisation page when Exploration is picked.
    The Exobiology page (exobio.py) is built on it: the class attributes and
    the methods under "what is listed" are what differs between the two."""

    COLUMNS = COLUMNS
    TITLE = TITLE
    TAGLINE = TAGLINE
    SHOUT = ""   # a line in orange under the tagline
    HEADING = "UNREPORTED SYSTEMS"
    LISTED = ("unreported system", "unreported systems")   # one, several
    THING = ("system", "systems")
    ABOUT = ABOUT
    NEXT_ORDER = NEXT_ORDER
    FOOTNOTE = ("Star size comes from the system's name: a for the smallest stars up to h "
                "for the largest. Named systems have none.")
    RADIUS = "100"
    VISITED_FILE = "visited"

    def __init__(self, master, fonts, reference: str = "Sol", on_change=None) -> None:
        super().__init__(master)
        self.fonts = fonts
        self._on_change = on_change or (lambda: None)
        self.hits: dict[str, dict] = {}
        # Marked as visited by the player, kept between searches (by id64).
        self.visited: dict[str, dict] = state.load_visited(self.VISITED_FILE)
        # Reported since the search, found by Check again.
        self.reported: set[str] = set()
        self._q: queue.Queue = queue.Queue()
        self._cancel: threading.Event | None = None
        self._worker: threading.Thread | None = None
        self._query: dict = {}
        self._searched_at = 0.0
        self._export_dir = ""
        self._sort = ("distance", False)
        self._hint = ""            # beside the buttons, for the selection
        self._confirmed: tuple[tuple, str] | None = None   # shown instead: (selection, text)
        self._confirm_job: str | None = None
        self._ref_xyz: tuple[float, float, float] | None = None
        self._map_win: mapview.MapWindow | None = None
        self._generation: object = object()
        self._build(reference)
        self._update_summary()

    # ------------------------------------------------------ what is listed --
    def _row(self, hit: dict, note: str = "") -> list[str]:
        return row_values(hit, note)

    def _sort_value(self, hit: dict, key: str):
        """What a column sorts on, or None to sort on the text it shows."""
        return (hit.get("distance") or 0.0) if key == "distance" else None

    def _label(self, hit: dict) -> str:
        return hit["name"]

    def _count(self, hits) -> str:
        return f"{len(hits)} {self.THING[len(hits) != 1]}"

    def _find(self, query: dict, cancel, progress) -> list[dict]:
        return spansh.search_unreported(query["reference"], query["radius"], query["max"],
                                        cancel, progress)

    def _look_up(self, ids: list[int], cancel) -> dict[int, dict]:
        return spansh.lookup_systems(ids, cancel)

    def _unreported(self, record: dict) -> bool:
        return spansh.is_unreported(record)

    def _extra_fields(self, row) -> None:
        """More search fields, after the shared ones."""

    def _extra_query(self, query: dict) -> str:
        """Put the extra fields in ``query``. Returns what's wrong with them, or ""."""
        return ""

    def _build_filter(self, top) -> None:
        ttk.Label(top, text="Star size", style="CardMuted.TLabel").pack(side="left",
                                                                        padx=(14, 6))
        self.size_var = tk.StringVar(value="Any")
        self.size_box = ttk.Combobox(top, textvariable=self.size_var, state="readonly",
                                     values=list(SIZE_CHOICES), width=11)
        self.size_box.pack(side="left")
        self.size_box.bind("<<ComboboxSelected>>", lambda _e: self._on_size())

    def _filtered(self) -> dict[str, dict]:
        """The results the star size filter lets through."""
        smallest = SIZE_CHOICES[self.size_var.get()]
        return {i: h for i, h in self.hits.items() if big_enough(h, smallest)}

    def _filter_settings(self) -> dict:
        return {"size": self.size_var.get()}

    def _restore_filter(self, data: dict) -> None:
        if data.get("size") in list(SIZE_CHOICES):
            self.size_var.set(data["size"])

    def _export_settings(self) -> list[tuple[str, str]]:
        return [("Star size", self.size_var.get())]

    def _url(self, hit: dict) -> str:
        return f"https://spansh.co.uk/system/{hit['id64']}"

    def _restore_query(self, saved: dict, query: dict) -> None:
        """Read the extra fields of a saved search into ``query`` and the page."""

    def _searched(self) -> None:
        """Called when the results or the reference changed."""

    # -------------------------------------------------------------- layout --
    def _field(self, parent, label: str) -> ttk.Frame:
        box = ttk.Frame(parent, style="Card.TFrame")
        box.pack(side="left", padx=(0, 18), anchor="s")
        ttk.Label(box, text=label, style="Section.TLabel").pack(anchor="w", pady=(0, 3))
        return box

    def _build(self, reference: str) -> None:
        card = ttk.Frame(self, style="Card.TFrame", padding=(14, 10, 14, 10))
        card.pack(fill="x", padx=16, pady=(8, 0))
        # What this page is for, before anything else on it.
        ttk.Label(card, text=self.TITLE, style="CardTitle.TLabel").pack(anchor="w")
        tagline = ttk.Label(card, text=self.TAGLINE, style="Card.TLabel", justify="left")
        tagline.pack(fill="x", pady=(2, 0))
        self._card_labels = [tagline]
        self.shout_var = tk.StringVar(value=self.SHOUT)
        if self.SHOUT:
            shout = ttk.Label(card, textvariable=self.shout_var, style="CardShout.TLabel", justify="left")
            shout.pack(fill="x", pady=(6, 0))
            self._card_labels.append(shout)
        row = ttk.Frame(card, style="Card.TFrame")
        row.pack(fill="x", pady=(12, 0))
        box = self._field(row, "REFERENCE SYSTEM")
        self.ref_var = tk.StringVar(value=reference)
        entry = ttk.Entry(box, textvariable=self.ref_var, width=26)
        entry.pack()
        entry.bind("<Return>", lambda _e: self.start_search())
        box = self._field(row, "RADIUS LY")
        self.radius_var = tk.StringVar(value=self.RADIUS)
        ttk.Spinbox(box, from_=10, to=1000, increment=10, textvariable=self.radius_var,
                    width=6).pack()
        box = self._field(row, "RESULTS")
        self.max_var = tk.StringVar(value="200")
        ttk.Spinbox(box, from_=10, to=MAX_RESULTS, increment=10, textvariable=self.max_var,
                    width=6).pack()
        self._extra_fields(row)
        self.cancel_btn = ttk.Button(row, text="Cancel", command=self.cancel,
                                     state="disabled")
        self.cancel_btn.pack(side="right", anchor="s")
        self.search_btn = ttk.Button(row, text="SEARCH", style="Accent.TButton",
                                     command=self.start_search)
        self.search_btn.pack(side="right", anchor="s", padx=(0, 6))
        about = ttk.Label(card, text=self.ABOUT, style="CardMuted.TLabel", justify="left")
        about.pack(fill="x", pady=(10, 0))
        self._card_labels.append(about)
        if self.NEXT_ORDER:
            order = ttk.Label(card, text=self.NEXT_ORDER, style="CardMuted.TLabel",
                              justify="left")
            order.pack(fill="x", pady=(4, 0))
            self._card_labels.append(order)


        def wrap(event) -> None:
            for label in self._card_labels:
                label.configure(wraplength=max(event.width - 30, 300))
        card.bind("<Configure>", wrap)

        results = ttk.Frame(self, style="Card.TFrame", padding=(10, 8, 10, 10))
        results.pack(fill="both", expand=True, padx=16, pady=(10, 0))
        top = ttk.Frame(results, style="Card.TFrame")
        top.pack(fill="x", pady=(0, 6))
        ttk.Label(top, text=self.HEADING, style="Section.TLabel").pack(side="left")
        ttk.Button(top, text="Map", style="SmallAccent.TButton", width=0,
                   command=self.show_map).pack(side="left", padx=(14, 2))
        ttk.Button(top, text="Export CSV", style="Small.TButton", width=0,
                   command=self.export_csv).pack(side="left", padx=2)
        self.hide_visited_var = tk.BooleanVar(value=False)
        self.hide_check = ttk.Checkbutton(top, text="Hide visited",
                                          variable=self.hide_visited_var,
                                          style="Small.TCheckbutton", command=self._refill)
        self.hide_check.pack(side="left", padx=(14, 0))
        self._build_filter(top)
        # Shown while any system is marked visited.
        self.clear_btn = ttk.Button(top, text="Clear visited", style="Small.TButton",
                                    width=0, command=self.clear_visited)
        self.summary_var = tk.StringVar(value="")
        ttk.Label(top, textvariable=self.summary_var,
                  style="CardMuted.TLabel").pack(side="right")

        # The selected system with its own Copy button, so it's plain how to
        # get a name into the galaxy map.
        pick = ttk.Frame(results, style="Card.TFrame")
        pick.pack(side="bottom", fill="x", pady=(8, 0))
        self.pick_var = tk.StringVar()
        tk.Label(pick, textvariable=self.pick_var, foreground=theme.TEXT,
                 background=theme.SURFACE, font=self.fonts.bold).pack(side="left")
        self.copy_btn = ttk.Button(pick, text="Copy name", style="SmallAccent.TButton",
                                   width=0, command=self.copy_names)
        self.trip_btn = ttk.Button(pick, text="Copy as trip", style="SmallAccent.TButton",
                                   width=0, command=self.copy_trip)
        self.visit_btn = ttk.Button(pick, text="Mark visited", style="Small.TButton",
                                    width=0, command=self.toggle_visited)
        self.next_btn = ttk.Button(pick, text="Visited, next", style="Small.TButton",
                                   width=0, command=self.visited_next)
        self.check_btn = ttk.Button(pick, text="Check again", style="Small.TButton",
                                    width=0, command=self.check_again)
        self.spansh_btn = ttk.Button(pick, text="Spansh", style="Small.TButton", width=0,
                                     command=self.open_spansh)
        self.pick_hint = tk.Label(pick, foreground=theme.MUTED, background=theme.SURFACE,
                                  font=self.fonts.small)
        self.pick_hint.configure(anchor="w")   # in a small window, lose the end, not the start
        self.pick_hint.pack(side="left", padx=(10, 0))
        if self.FOOTNOTE:
            tk.Label(results, text=self.FOOTNOTE, foreground=theme.MUTED,
                     background=theme.SURFACE,
                     font=self.fonts.small).pack(side="bottom", anchor="w", pady=(6, 0))
        table = ttk.Frame(results, style="Card.TFrame")
        table.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(table, columns=list(self.COLUMNS), show="headings",
                                 selectmode="extended")
        for key, (title, width, anchor) in self.COLUMNS.items():
            self.tree.heading(key, text=title, anchor=anchor,
                              command=lambda k=key: self._on_heading(k))
            self.tree.column(key, width=width, anchor=anchor, stretch=key == "name")
        self.tree.tag_configure("a", background=theme.STRIPE_A)
        self.tree.tag_configure("b", background=theme.STRIPE_B)
        self.tree.tag_configure("done", foreground=theme.FAINT)
        sb = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.loading = LoadingCard(table, self.fonts)
        self.notice = NoticeCard(self, table, self.fonts)
        self.tree.bind("<Control-c>", lambda _e: self.copy_names())
        self.tree.bind("<Double-1>", lambda _e: self.copy_names())
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._on_select())
        self.tree.bind("<Button-3>", self._row_menu)
        self._menu = tk.Menu(self, tearoff=False, background=theme.SURFACE_2,
                             foreground=theme.TEXT, activebackground=theme.ACCENT_DIM,
                             activeforeground="#ffd9b3", borderwidth=0)

        bar = ttk.Frame(self, style="Status.TFrame", padding=(16, 5))
        # Placed before the results, so in a small window they shrink and the
        # bar stays in sight.
        bar.pack(side="bottom", fill="x", pady=(10, 0), before=results)
        self.status_var = tk.StringVar(
            value="Pick a reference system and radius, then hit Search.")
        self._on_select()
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
            messagebox.showerror("Invalid input", "Radius and results must be numbers.",
                                 parent=self)
            return
        if not ref:
            messagebox.showerror("Invalid input", "Enter a reference system first.",
                                 parent=self)
            return
        if not 1 <= radius <= 1000 or not 1 <= max_results <= MAX_RESULTS:
            messagebox.showerror("Invalid input", "Keep the radius between 1 and 1000 LY "
                                 f"and the results between 1 and {MAX_RESULTS}.", parent=self)
            return
        query = {"reference": ref, "radius": radius, "max": max_results}
        wrong = self._extra_query(query)
        if wrong:
            messagebox.showerror("Invalid input", wrong, parent=self)
            return
        self._query = query
        self._cancel = threading.Event()
        self.search_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self.progress.configure(maximum=max_results, value=0)
        self.status_var.set(f"Searching within {radius:g} LY of {ref}…")
        self.notice.hide()
        self.loading.set(self.status_var.get(), "", None)
        self.loading.show(corner=bool(self.tree.get_children()))
        self._worker = threading.Thread(target=self._search, daemon=True,
                                        args=(dict(query), self._cancel))
        self._worker.start()
        self.after(100, self._poll)

    def _search(self, query: dict, cancel: threading.Event) -> None:
        def progress(done: int, total: int) -> None:
            self._q.put(("progress", done, total))
        try:
            # Spansh rejects a reference name it doesn't know, or one typed in
            # the wrong case, with a bare HTTP 400, so resolve it first.
            r = spansh.find_system(query["reference"])
            if r["name"] != query["reference"]:
                query["reference"] = r["name"]
                self._q.put(("reference", r["name"]))
            ref_xyz = (r["x"], r["y"], r["z"]) if "x" in r else None   # for the map
            hits = self._find(query, cancel, progress)
            self._q.put(("done", hits, cancel.is_set(), ref_xyz))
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
                    if self.loading.visible:
                        self.loading.set(self.status_var.get(), f"{msg[1]} of {msg[2]}",
                                         msg[1] / max(msg[2], 1))
                elif msg[0] == "reference":
                    self.ref_var.set(msg[1])
                    self._query["reference"] = msg[1]
                elif msg[0] == "done":
                    self._ref_xyz = msg[3]
                    self._show(msg[1], msg[2])
                elif msg[0] == "checked":
                    self._checked(msg[1], msg[2], msg[3])
                elif msg[0] == "error":
                    what = "Search failed" if self.loading.visible else "Check failed"
                    self._idle()
                    self.status_var.set(msg[1])
                    messagebox.showerror(what, msg[1], parent=self)
        except queue.Empty:
            pass
        if self.busy() or not self._q.empty():
            self.after(100, self._poll)

    def _idle(self) -> None:
        self.loading.hide()
        self.search_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")
        self.progress.stop()
        self.progress.configure(mode="determinate", value=0)

    def cancel(self) -> None:
        if self._cancel is not None:
            self._cancel.set()
            self.status_var.set("Cancelling…")

    def _show(self, hits: list[dict], cancelled: bool) -> None:
        self._idle()
        self._searched_at = time.time()
        self.hits = {str(h["id64"]): h for h in hits if h.get("id64")}
        self.reported = set()
        self._generation = object()
        self._fill()
        self._on_select()
        self._update_summary()
        self._searched()
        self._on_change()
        q = self._query
        n = len(self.hits)
        if cancelled:
            self.status_var.set(f"Cancelled: showing the {n} found so far.")
        elif n:
            self.status_var.set(f"Found {n} {self.LISTED[n != 1]}, nearest first.")
        else:
            self.status_var.set(f"No {self.LISTED[1]} within {q['radius']:g} LY of "
                                f"{q['reference']}. Try a bigger radius or another area.")
        if not n:
            self.notice.show("Search stopped" if cancelled else "Nothing to show",
                             self.status_var.get())

    def _on_size(self) -> None:
        self.size_box.selection_clear()
        self._refill()

    def _shown(self) -> dict[str, dict]:
        """The results in the list: past the filter, and not hidden as visited."""
        hide = self.hide_visited_var.get()
        return {i: h for i, h in self._filtered().items()
                if not (hide and i in self.visited)}

    def _update_summary(self) -> None:
        if self.visited:
            self.clear_btn.pack(side="left", padx=(8, 0), after=self.hide_check)
        else:
            self.clear_btn.pack_forget()
        q = self._query
        n = len(self.hits)
        if not n:
            self.summary_var.set("")
            return
        shown = len(self._shown())
        parts = [self._count(self.hits.values()) if shown == n
                 else f"{shown} of {n} {self.THING[n != 1]}"]
        visited = sum(1 for i in self.hits if i in self.visited)
        if visited:
            parts.append(f"{visited} visited" + (" (hidden)" if self.hide_visited_var.get()
                                                 else ""))
        if self.reported:
            parts.append(f"{len(self.reported)} reported since")
        # Last, as a small window cuts the end off and the search shows it too.
        parts.append(f"within {q['radius']:g} LY of {q['reference']}")
        self.summary_var.set("  ·  ".join(parts))

    def _note(self, iid: str) -> str:
        if iid in self.visited:
            return NOTE_VISITED
        return NOTE_REPORTED if iid in self.reported else ""

    def _fill(self) -> None:
        self.tree.delete(*self.tree.get_children())
        key, desc = self._sort
        col = list(self.COLUMNS).index(key)

        def sort_key(kv):
            v = self._sort_value(kv[1], key)
            return v if v is not None else self._row(kv[1], self._note(kv[0]))[col].lower()
        rows = sorted(self._shown().items(), key=sort_key, reverse=desc)
        for i, (iid, h) in enumerate(rows):
            note = self._note(iid)
            tags = ("a" if i % 2 == 0 else "b",) + (("done",) if note else ())
            self.tree.insert("", "end", iid=iid, values=self._row(h, note), tags=tags)
        if rows or not self.hits:
            self.notice.hide()
        elif self._filtered():
            self.notice.show("All visited", f"You've visited every {self.THING[0]} in this "
                             "list. Untick Hide visited to see them.")
        else:
            self.notice.show("No stars that large", "Every system this search found has a "
                             "smaller star. Pick a smaller star size, or search again with "
                             "more results or a bigger radius.")

    def _refill(self) -> None:
        """Redraw the rows, keeping the selection."""
        picked = self.tree.selection()
        self._fill()
        keep = [i for i in picked if self.tree.exists(i)]
        if keep:
            self.tree.selection_set(keep)
            self.tree.see(keep[0])
        self._on_select()
        self._update_summary()

    def _on_heading(self, key: str) -> None:
        prev, desc = self._sort
        self._sort = (key, not desc if prev == key else key == "heard")
        self._refill()

    # ------------------------------------------------------------- actions --
    def _all_visited(self) -> bool:
        picked = self.tree.selection()
        return bool(picked) and all(i in self.visited for i in picked)

    def _on_select(self) -> None:
        picked = self._selected()
        for b in (self.copy_btn, self.trip_btn, self.visit_btn, self.next_btn,
                  self.check_btn, self.spansh_btn):
            b.pack_forget()
        if not picked:
            self.pick_var.set("")
            self._hint = (f"Select a {self.THING[0]} to copy its name for the galaxy map (or "
                          "double-click it)." if self.hits else "")
            self._show_hint()
            self._map_changed()
            return
        if len(picked) == 1:
            self.pick_var.set(self._label(picked[0]))
            self.copy_btn.configure(text="Copy name")
            shown = [self.copy_btn, self.visit_btn, self.next_btn, self.check_btn,
                     self.spansh_btn]
            hint = ("Paste it into the galaxy map's search. Visited, next marks it and "
                    "copies the nearest one in the list you haven't visited.")
        else:
            self.pick_var.set(f"{len(picked)} {self.THING[1]} selected")
            self.copy_btn.configure(text="Copy names")
            shown = [self.copy_btn, self.trip_btn, self.visit_btn, self.check_btn]
            hint = "Copy as trip puts them in a short order to fly, one name per line."
        self.visit_btn.configure(text="Unmark visited" if self._all_visited()
                                 else "Mark visited")
        for i, b in enumerate(shown):
            b.pack(side="left", padx=(10 if i == 0 else 2, 2), before=self.pick_hint)
        self._hint = hint
        self._show_hint()
        self._map_changed()

    def _confirm(self, text: str) -> None:
        """Say beside the buttons what one just did, for a few seconds or
        until something else is selected."""
        self._confirmed = (self.tree.selection(), f"✓ {text}")
        if self._confirm_job:
            self.after_cancel(self._confirm_job)
        self._confirm_job = self.after(CONFIRM_MS, self._confirm_over)
        self._show_hint()

    def _confirm_over(self) -> None:
        self._confirm_job = self._confirmed = None
        if self.tree.selection():
            self._show_hint()

    def _show_hint(self) -> None:
        said = self._confirmed
        if said and said[0] == self.tree.selection():
            self.pick_hint.configure(text=said[1], foreground=theme.GOOD, font=self.fonts.bold)
        else:
            self.pick_hint.configure(text=self._hint, foreground=theme.MUTED,
                                     font=self.fonts.small)

    def _row_menu(self, event) -> None:
        row = self.tree.identify_row(event.y)
        if not row:
            return
        if row not in self.tree.selection():
            self.tree.selection_set(row)
            self.tree.focus(row)
        m = self._menu
        m.delete(0, "end")
        many = len(self.tree.selection()) > 1
        m.add_command(label="Copy names" if many else "Copy name", command=self.copy_names)
        if many:
            m.add_command(label="Copy as trip", command=self.copy_trip)
        m.add_command(label="Unmark visited" if self._all_visited() else "Mark visited",
                      command=self.toggle_visited)
        if not many:
            m.add_command(label="Visited, next", command=self.visited_next)
        m.add_command(label="Check again", command=self.check_again)
        m.add_separator()
        m.add_command(label="Open on Spansh", command=self.open_spansh)
        m.add_command(label="Show on map", command=self.show_map)
        m.tk_popup(event.x_root, event.y_root)
        m.grab_release()

    # ----------------------------------------------------------------- map --
    def show_map(self) -> None:
        if not self.hits:
            self.status_var.set("Run a search first: the map shows its results.")
            return
        win = self._map_win
        if win is not None and win.winfo_exists():
            win.lift()
        else:
            self._map_win = mapview.MapWindow(
                self, self.fonts, on_select=self._map_select,
                on_copy=self._copy_one,
                actions=[("Copy name", self.copy_names),
                         ("Mark or unmark visited", self.toggle_visited),
                         ("Visited, next", self.visited_next),
                         ("Check again", self.check_again),
                         ("Open on Spansh", self.open_spansh)],
                explore=self.LISTED)
            self._map_win.focus_set()
        self._map_win.update_data(self._map_data())

    def _map_changed(self) -> None:
        win = self._map_win
        if win is not None and win.winfo_exists():
            win.update_data(self._map_data())

    def _map_data(self) -> mapview.MapData:
        shown = self._shown()
        points = [mapview.MapPoint(key=iid, name=h["name"], xyz=(h["x"], h["y"], h["z"]),
                                   style="dim" if self._note(iid) else "normal")
                  for iid, h in shown.items() if "x" in h]
        ref = None
        if self._ref_xyz is not None:
            ref = mapview.Stop(self._query.get("reference", ""), self._ref_xyz, "start")
        missing = sum(1 for h in shown.values() if "x" not in h)
        return mapview.MapData(points=points, selected=list(self.tree.selection()),
                               reference=ref, missing_points=missing,
                               generation=self._generation)

    def _map_select(self, iid: str, add: bool) -> None:
        if not self.tree.exists(iid):
            return
        if add:
            self.tree.selection_toggle(iid)
        else:
            self.tree.selection_set(iid)
        self.tree.focus(iid)
        self.tree.see(iid)

    def _copy_one(self, name: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(name)
        self.status_var.set(f"Copied “{name}” to clipboard.")

    def _selected(self) -> list[dict]:
        return [self.hits[i] for i in self.tree.selection() if i in self.hits]

    def copy_names(self) -> None:
        picked = self._selected()
        if not picked:
            self.status_var.set("Select one or more systems first.")
            return
        names = list(dict.fromkeys(h["name"] for h in picked))
        self.clipboard_clear()
        self.clipboard_append("\n".join(names))
        self.status_var.set(f"Copied “{names[0]}” to clipboard." if len(names) == 1
                            else f"Copied {len(names)} system names to clipboard.")
        self._confirm("Copied" if len(names) == 1 else f"Copied {len(names)} names")

    def copy_trip(self) -> None:
        # Once per system, as several worlds can share one.
        picked = list({self.hits[i]["name"]: (i, self.hits[i])
                       for i in self.tree.selection() if i in self.hits}.values())
        stops = [(i, (h["x"], h["y"], h["z"])) for i, h in picked if "x" in h]
        if len(stops) < 2:
            self.copy_names()
            return
        start = self._ref_xyz
        if start is None:   # set out from the one nearest the reference
            first = min(picked, key=lambda kv: kv[1].get("distance") or 0.0)[0]
            start = next(xyz for i, xyz in stops if i == first)
        order, total = trip_order(start, stops)
        self.clipboard_clear()
        self.clipboard_append("\n".join(self.hits[i]["name"] for i in order))
        frm = (f" from {self._query.get('reference', '')}" if self._ref_xyz is not None
               else "")
        self.status_var.set(f"Copied a trip of {len(order)} systems, about {total:,.0f} LY"
                            f"{frm}. Plot them in the galaxy map one after another.")
        self._confirm(f"Copied {len(order)} names, about {total:,.0f} LY{frm}")

    def toggle_visited(self) -> None:
        picked = [i for i in self.tree.selection() if i in self.hits]
        if not picked:
            self.status_var.set("Select one or more systems first.")
            return
        if self._all_visited():
            for i in picked:
                self.visited.pop(i, None)
            done = "Unmarked"
        else:
            for i in picked:
                self.visited.setdefault(i, {"name": self._label(self.hits[i]),
                                            "at": time.time()})
            done = "Marked"
        if not self._save_visited():
            return
        self._refill()
        self._map_changed()
        what = f"“{self._label(self.hits[picked[0]])}”" if len(picked) == 1 \
            else f"{len(picked)} {self.THING[1]}"
        self.status_var.set(f"{done} {what} as visited." if done == "Marked"
                            else f"{done} {what}.")

    def _save_visited(self) -> bool:
        try:
            state.save_visited(self.visited, self.VISITED_FILE)
            return True
        except OSError as exc:
            self.status_var.set(f"Couldn't save the visited marks: {exc}")
            return False

    def visited_next(self) -> None:
        """Mark the selected system visited, then select and copy the nearest
        one in the list not yet visited, ready for the galaxy map."""
        picked = [i for i in self.tree.selection() if i in self.hits]
        if len(picked) != 1:
            self.status_var.set(f"Select the one {self.THING[0]} you've just visited.")
            return
        here = picked[0]
        self.visited.setdefault(here, {"name": self._label(self.hits[here]),
                                       "at": time.time()})
        if not self._save_visited():
            return
        nxt = nearest_unvisited(self._filtered(), here, set(self.visited) | self.reported)
        self._refill()
        self._map_changed()
        done = f"Marked “{self._label(self.hits[here])}” as visited."
        if nxt is None:
            self.status_var.set(done + " That was the last one in this list.")
            self._confirm("Visited. That was the last one in this list.")
            return
        iid, ly = nxt
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        self.tree.see(iid)
        name = self.hits[iid]["name"]
        self.clipboard_clear()
        self.clipboard_append(name)
        if name == self.hits[here]["name"]:
            self.status_var.set(f"{done} Next: “{self._label(self.hits[iid])}”, in the same "
                                f"system.")
            self._confirm("Next one is in the same system")
            return
        self.status_var.set(f"{done} Next: “{name}”, {ly:.1f} LY away, copied to clipboard.")
        self._confirm(f"Copied, {ly:.1f} LY away")

    def clear_visited(self) -> None:
        n = len(self.visited)
        if not n:
            return
        if not messagebox.askyesno(
                "Clear visited",
                f"Remove the visited mark from all {n} {self.THING[n != 1]}, "
                f"including ones from earlier searches?", parent=self):
            return
        self.visited = {}
        if not self._save_visited():
            return
        self._refill()
        self._map_changed()
        self.status_var.set("Cleared all visited marks.")

    def check_again(self) -> None:
        """Ask Spansh about the selected systems again, in case someone has
        reported them since the search."""
        if self.busy():
            return
        ids = [i for i in self.tree.selection() if i in self.hits]
        if not ids:
            self.status_var.set("Select one or more systems first.")
            return
        self._cancel = threading.Event()
        self.search_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self.progress.configure(mode="indeterminate")
        self.progress.start(15)
        self.status_var.set(f"Checking {len(ids)} {self.THING[len(ids) != 1]} "
                            f"on Spansh…")
        self._worker = threading.Thread(target=self._check, daemon=True,
                                        args=(ids, self._cancel))
        self._worker.start()
        self.after(100, self._poll)

    def _check(self, ids: list[str], cancel: threading.Event) -> None:
        try:
            found = self._look_up([int(i) for i in ids], cancel)
            self._q.put(("checked", ids, found, cancel.is_set()))
        except spansh.SpanshError as exc:
            self._q.put(("error", str(exc)))
        except Exception as exc:
            self._q.put(("error", neterrors.message(exc)))

    def _checked(self, ids: list[str], found: dict[int, dict], cancelled: bool) -> None:
        self._idle()
        if cancelled:
            self.status_var.set("Check cancelled.")
            return
        newly = []
        for i in ids:
            hit, now = self.hits.get(i), found.get(int(i))
            if hit is None or now is None:
                continue
            if now.get("updated_at"):
                hit["updated_at"] = now["updated_at"]
            if self._unreported(now):
                self.reported.discard(i)
            else:
                if i not in self.reported:
                    newly.append(self._label(hit))
                self.reported.add(i)
        self._refill()
        self._map_changed()
        self._on_change()
        gone = sum(1 for i in ids if i in self.reported)
        if not gone:
            self.status_var.set("Still unreported." if len(ids) == 1
                                else f"All {len(ids)} are still unreported.")
        elif len(ids) == 1:
            self.status_var.set(f"“{self._label(self.hits[ids[0]])}” has been reported since "
                                f"your search: someone got there first.")
        else:
            self.status_var.set(f"{gone} of {len(ids)} have been reported since your "
                                f"search" + (f": {', '.join(newly[:3])}"
                                             + ("…" if len(newly) > 3 else "")
                                             if newly else "") + ".")

    # ------------------------------------------------------------- session --
    def snapshot(self) -> dict | None:
        """The results, for the session file, so they're back on the next start."""
        if not self.hits or not self._query:
            return None
        return {"query": self._query, "searched_at": self._searched_at,
                "ref_xyz": list(self._ref_xyz) if self._ref_xyz else None,
                "hits": list(self.hits.values()), "reported": sorted(self.reported),
                "sort": list(self._sort), "selected": list(self.tree.selection()),
                "hide_visited": self.hide_visited_var.get(), **self._filter_settings()}

    def restore(self, data) -> None:
        if not isinstance(data, dict) or self.busy():
            return
        try:
            q = data["query"]
            query = {"reference": str(q["reference"]), "radius": float(q["radius"]),
                     "max": int(q["max"])}
            hits = {str(h["id64"]): h for h in data.get("hits") or []
                    if isinstance(h, dict) and h.get("id64") and h.get("name")
                    and not spansh.is_test_entry(h)}
            ref = data.get("ref_xyz")
            ref_xyz = (float(ref[0]), float(ref[1]), float(ref[2])) if ref else None
            searched_at = float(data.get("searched_at") or 0)
            self._restore_query(q, query)
        except (KeyError, IndexError, TypeError, ValueError):
            return
        if not hits:
            return
        self._query, self.hits, self._ref_xyz = query, hits, ref_xyz
        self._searched_at = searched_at
        self.reported = {str(i) for i in data.get("reported") or []} & set(hits)
        sort = data.get("sort")
        if isinstance(sort, list) and len(sort) == 2 and sort[0] in self.COLUMNS:
            self._sort = (sort[0], bool(sort[1]))
        self.hide_visited_var.set(bool(data.get("hide_visited")))
        self._restore_filter(data)
        self.ref_var.set(query["reference"])
        self.radius_var.set(f"{query['radius']:g}")
        self.max_var.set(str(query["max"]))
        self._generation = object()
        self._fill()
        keep = [i for i in data.get("selected") or [] if self.tree.exists(str(i))]
        if keep:
            self.tree.selection_set(keep)
            self.tree.see(keep[0])
        self._on_select()
        self._update_summary()
        self._searched()
        when = f" from {state.age_text(searched_at)}" if searched_at else ""
        self.status_var.set(f"Reopened your last search{when}. Use Check again on a {self.THING[0]} "
                            f"before you fly there.")

    def open_spansh(self) -> None:
        picked = self._selected()
        if picked:
            webbrowser.open(self._url(picked[0]))
        else:
            self.status_var.set("Select a system first.")

    def export_csv(self) -> None:
        iids = list(self.tree.get_children())
        if not iids:
            self.status_var.set("Nothing to export yet: run a search first.")
            return
        q = self._query
        default = export.file_name([f"EDCS {self.LISTED[1]}", q.get("reference", ""),
                                    f"{q.get('radius', 0):g} LY", time.strftime("%Y-%m-%d")])
        path = filedialog.asksaveasfilename(
            parent=self, title=f"Export {self.LISTED[1]}", initialfile=default,
            initialdir=self._export_dir or os.path.expanduser("~"), defaultextension=".csv",
            filetypes=[("CSV (Excel, Google Sheets)", "*.csv"), ("All files", "*")])
        if not path:
            return
        rows = [self._row(self.hits[i]) for i in iids]
        stamp = "%Y-%m-%d %H:%M"
        settings = [("Search", self.LISTED[1][:1].upper() + self.LISTED[1][1:]),
                    ("Reference system", q.get("reference", "")),
                    ("Radius LY", f"{q.get('radius', 0):g}"),
                    *self._export_settings(),
                    ("Searched", time.strftime(stamp, time.localtime(self._searched_at))),
                    ("Exported", time.strftime(stamp)),
                    ("EDCS version", version.VERSION)]
        try:
            export.write_csv(path, [t for t, _w, _a in self.COLUMNS.values()], rows,
                             [[] for _ in rows], settings)
        except OSError as exc:
            messagebox.showerror("Export failed", str(exc), parent=self)
            return
        self._export_dir = os.path.dirname(path)
        self.status_var.set(f"Exported {len(rows)} {self.THING[len(rows) != 1]} to {os.path.basename(path)}.")
