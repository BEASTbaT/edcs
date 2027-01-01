# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""The Map window: the results and their claim routes seen from above.

Galactic x runs left to right and z (toward the core) runs up the screen,
as on EDSM, EDAstro and the other community maps. A flat map hides height,
and two stars that look close can be far apart above or below each other,
so distances are never left to the eye: hops are labelled with their real
3D length, route stops show their height, and hovering a system rings
every system shown that really is within 15 LY of it.

Only data EDCS already has is drawn: no requests are made for the map.
"""

from __future__ import annotations

import math
import os
import time
import tkinter as tk
from dataclasses import dataclass, field
from tkinter import ttk
from typing import Callable, Iterable, Sequence

import sky
import theme

# Redraws are paced to at most about 125 a second (high refresh screens
# included). A gaming mouse reports up to 1000 moves a second, and redrawing
# only once they paused (after_idle) let frames bunch up and stutter.
FRAME_MS = 8
# Turning the 3D view keeps the system names on screen up to this many systems.
TURN_LABELS_UP_TO = 100
# EDCS_MAP_STATS=1 prints frames a second while the map moves, for checking
# smoothness on a given PC.
STATS = bool(os.environ.get("EDCS_MAP_STATS"))

CLAIM_LY = 15.0
EDGE_HOP_LY = 14.9          # same as the route strip: worth checking in-game
SOL = (0.0, 0.0, 0.0)
COLONIA = (-9530.5, -910.28125, 19808.125)   # EDSM, coordinates locked
GALAXY_X = (-45000.0, 45000.0)               # frame used by EDAstro / EDDiscovery
GALAXY_Z = (-20000.0, 70000.0)
MIN_SPAN_LY = 30.0          # most zoomed in: about this many LY across
MAX_LABELS = 40             # result names drawn besides the always-labelled ones

CAPTION_TAIL = ("Only your results and their routes are drawn, not the rest of inhabited "
                "space or other players' colonies, and nearby claims are only what "
                "Spansh has seen. Lines are claim chains, not flight paths. Check claims "
                "in the game's Colonisation map before you commit.")
EXPLORE_TAIL = ("Only the ones in your list are drawn. Someone may still "
                "have been there without reporting it, so check the galaxy map before "
                "you go.")
EXPLORE_CAPTION = ("{what} seen from above, the galactic core toward the top. "
                   + EXPLORE_TAIL)
EXPLORE_CAPTION_3D = ("{what} in 3D. The grid is level with the reference "
                      "system, and a thin line drops from each system to it, so you can see "
                      "what sits above or below. " + EXPLORE_TAIL)
CAPTION = "Your results seen from above, the galactic core toward the top. " + CAPTION_TAIL
CAPTION_3D = ("Your results in 3D. The grid is level with the reference system, and a "
              "thin line drops from each system to it, so you can see what sits above "
              "or below. " + CAPTION_TAIL)
HELP = ("Click a system to select it  ·  right-click for actions  ·  drag to move  ·  "
        "wheel or +/− to zoom  ·  F fits the results, R the selected route")
HELP_3D = ("Click a system to select it  ·  right-click for actions  ·  drag to turn  ·  "
           "Shift+drag to move  ·  wheel or +/− to zoom  ·  F fits the results, R the "
           "selected route")
HEIGHT_LINE = "#323846"

Vec = tuple[float, float, float]


@dataclass
class MapPoint:
    """A result row."""
    key: str                    # the table row's iid
    name: str
    xyz: Vec
    style: str = "normal"       # top, race, dim, flagged or normal (the table's key)
    score: float | None = None
    mark: str = ""              # ★ / ◇ marks the table shows with the name


@dataclass
class Stop:
    """A system on a route (or the reference system)."""
    name: str
    xyz: Vec | None
    kind: str                   # start, bridge or target
    pretend: bool = False       # only treated as colonised
    score: float | None = None  # bridge score 0-10


@dataclass
class MapData:
    points: list[MapPoint] = field(default_factory=list)
    routes: dict[str, list[Stop]] = field(default_factory=dict)   # by target key
    selected: list[str] = field(default_factory=list)
    reference: Stop | None = None
    competitors: list[dict] = field(default_factory=list)          # selected route's
    missing_points: int = 0     # result rows with no known position
    missing_stops: int = 0      # route systems with no known position
    generation: object = None   # changes with each new set of results


# ------------------------------------------------------------- geometry --
def dist(a: Sequence[float], b: Sequence[float]) -> float:
    return math.dist(a, b)


def nice_step(raw: float) -> float:
    """The 1-2-5 step at or above ``raw`` (grid spacing in LY)."""
    if raw <= 0:
        return 1.0
    exp = math.floor(math.log10(raw))
    for m in (1, 2, 5, 10):
        step = m * 10 ** exp
        if step >= raw - 1e-9:
            return float(step)
    return float(10 ** (exp + 1))


def within_reach(centre: Sequence[float], others: Iterable[tuple[object, Sequence[float]]],
                 limit: float = CLAIM_LY) -> list[object]:
    """Keys of the others within ``limit`` LY of centre, in 3D."""
    return [k for k, xyz in others
            if xyz is not None and xyz is not centre and 0 < dist(centre, xyz) <= limit + 1e-6]


def height_text(dy: float) -> str:
    if abs(dy) < 0.5:
        return "level"
    return f"{abs(dy):,.0f} LY {'up' if dy > 0 else 'down'}"


TOP_PITCH = 90.0            # looking straight down: the flat map
TILT_PITCH = 30.0           # the angle the 3D view opens at
MIN_PITCH = -89.0           # can look up from below the plane, not past it
MAX_TURN_PITCH = TOP_PITCH - 0.5   # turning stops short of straight down: only
                                   # the Top-down button returns to the flat map


@dataclass
class View:
    """What the map shows: the LY point at the canvas centre, pixels per LY,
    and the viewing angle. ``yaw`` turns the view around the vertical (y)
    axis; ``pitch`` is how far above the galactic plane the eye sits, 90
    being straight down (the top-down map: x right, z toward the core up).
    The projection is orthographic, so the scale is the same at any depth."""
    cx: float = 0.0
    cy: float = 0.0
    cz: float = 0.0
    scale: float = 4.0
    w: int = 800
    h: int = 600
    yaw: float = 0.0
    pitch: float = TOP_PITCH

    @property
    def flat(self) -> bool:
        return self.pitch >= TOP_PITCH - 1e-9

    def axes(self) -> tuple[Vec, Vec, Vec]:
        """World directions of screen right, screen up and into the screen."""
        yw, pt = math.radians(self.yaw), math.radians(self.pitch)
        right = (math.cos(yw), 0.0, math.sin(yw))
        ahead = (-math.sin(yw), 0.0, math.cos(yw))        # level, away from the eye
        up = (ahead[0] * math.sin(pt), math.cos(pt), ahead[2] * math.sin(pt))
        depth = (ahead[0] * math.cos(pt), -math.sin(pt), ahead[2] * math.cos(pt))
        return right, up, depth

    def to_screen(self, p: Sequence[float]) -> tuple[float, float]:
        right, up, _depth = self.axes()
        d = (p[0] - self.cx, p[1] - self.cy, p[2] - self.cz)
        u = d[0] * right[0] + d[2] * right[2]
        v = d[0] * up[0] + d[1] * up[1] + d[2] * up[2]
        return self.w / 2 + u * self.scale, self.h / 2 - v * self.scale

    def depth(self, p: Sequence[float]) -> float:
        """Larger is further from the eye (drawn first)."""
        _r, _u, depth = self.axes()
        return ((p[0] - self.cx) * depth[0] + (p[1] - self.cy) * depth[1]
                + (p[2] - self.cz) * depth[2])

    def shift(self, dx_px: float, dy_px: float) -> None:
        """Move the view centre by a screen offset (content moves the other way)."""
        right, up, _depth = self.axes()
        a, b = dx_px / self.scale, -dy_px / self.scale
        self.cx += right[0] * a + up[0] * b
        self.cy += up[1] * b
        self.cz += right[2] * a + up[2] * b

    def to_world(self, sx: float, sy: float) -> tuple[float, float]:
        """Galactic x, z under a screen point; exact on the flat map."""
        right, up, _depth = self.axes()
        a, b = (sx - self.w / 2) / self.scale, -(sy - self.h / 2) / self.scale
        return self.cx + right[0] * a + up[0] * b, self.cz + right[2] * a + up[2] * b

    def turn(self, d_yaw: float, d_pitch: float) -> None:
        self.yaw = (self.yaw + d_yaw) % 360.0
        self.pitch = min(max(self.pitch + d_pitch, MIN_PITCH), MAX_TURN_PITCH)

    def clamp(self) -> None:
        lo = self.w / (GALAXY_X[1] - GALAXY_X[0])
        hi = self.w / MIN_SPAN_LY
        self.scale = min(max(self.scale, lo), hi)

    def fit(self, xyzs: Sequence[Sequence[float]], pad: float = 50) -> None:
        if not xyzs:
            return
        self.cx = (min(p[0] for p in xyzs) + max(p[0] for p in xyzs)) / 2
        self.cy = (min(p[1] for p in xyzs) + max(p[1] for p in xyzs)) / 2
        self.cz = (min(p[2] for p in xyzs) + max(p[2] for p in xyzs)) / 2
        right, up, _depth = self.axes()
        us = [(p[0] - self.cx) * right[0] + (p[2] - self.cz) * right[2] for p in xyzs]
        vs = [(p[0] - self.cx) * up[0] + (p[1] - self.cy) * up[1]
              + (p[2] - self.cz) * up[2] for p in xyzs]
        # Centre on what's on screen, not the box (they differ once tilted).
        mid_u, mid_v = (min(us) + max(us)) / 2, (min(vs) + max(vs)) / 2
        self.cx += right[0] * mid_u + up[0] * mid_v
        self.cy += up[1] * mid_v
        self.cz += right[2] * mid_u + up[2] * mid_v
        span_u = max(max(us) - min(us), MIN_SPAN_LY)
        span_v = max(max(vs) - min(vs), MIN_SPAN_LY)
        self.scale = min((self.w - 2 * pad) / span_u, (self.h - 2 * pad) / span_v)
        self.clamp()

    def zoom_at(self, sx: float, sy: float, factor: float) -> None:
        """Zoom, keeping the point under the cursor where it is on screen."""
        old = self.scale
        self.scale *= factor
        self.clamp()
        k = self.scale / old - 1
        self.shift((sx - self.w / 2) * k, (sy - self.h / 2) * k)

    def visible(self, p: Sequence[float], margin: float = 0) -> bool:
        sx, sy = self.to_screen(p)
        return -margin <= sx <= self.w + margin and -margin <= sy <= self.h + margin


def place_labels(wanted: list[tuple[float, float, float, float]],
                 taken: list[tuple[float, float, float, float]] | None = None) -> list[bool]:
    """Greedy label placement: each wanted box (x0, y0, x1, y1), in priority
    order, is kept if it overlaps nothing kept before it."""
    boxes = list(taken or [])
    keep = []
    for b in wanted:
        ok = all(b[2] <= o[0] or b[0] >= o[2] or b[3] <= o[1] or b[1] >= o[3]
                 for o in boxes)
        keep.append(ok)
        if ok:
            boxes.append(b)
    return keep


# --------------------------------------------------------------- window --
STYLE_FILL = {"top": theme.ACCENT, "race": theme.WARN, "dim": theme.FAINT,
              "flagged": theme.BAD, "normal": theme.TEXT}
GRID = "#1d2129"


class MapWindow(tk.Toplevel):
    def __init__(self, parent: tk.Misc, fonts: theme.Fonts,
                 on_select: Callable[[str, bool], None],
                 on_copy: Callable[[str], None],
                 actions: list[tuple[str, Callable[[], None]]],
                 explore: tuple[str, str] | None = None) -> None:
        super().__init__(parent)
        # explore: what the Exploration or Exobiology page lists (one, several),
        # drawn with no routes, claim colours or 15 LY rings.
        self.explore = explore
        self.title(f"Map · {explore[1][:1].upper()}{explore[1][1:]}" if explore else "Map")
        self.configure(bg=theme.BG)
        self.geometry("1050x760")
        self.minsize(640, 480)
        self.fonts = fonts
        self._on_select, self._on_copy, self._actions = on_select, on_copy, actions
        # Pixel sizes were picked at 96 DPI.
        self.px = max(1.0, self.winfo_fpixels("1i") / 96)

        self.data = MapData()
        self.view = View()
        self._generation: object = object()
        # Keep fitting the view to the results as they arrive, until the
        # player moves or zooms the map themselves.
        self._auto = True
        self._hover: tuple[str, object] | None = None
        self._hits: list[tuple[float, float, str, object]] = []   # sx, sy, kind, ref
        self._drag: tuple[int, int, int, int] | None = None
        self._dragged = False
        self._turning = False       # a drag is turning the 3D view (keep redraws light)
        self._pending = False
        self._last_frame = 0.0
        self._hover_at: tuple[int, int] | None = None   # pointer, for the next hover check
        self._stats = {"t": time.perf_counter(), "frames": 0, "ms": 0.0, "events": 0}

        card = ttk.Frame(self, style="Card.TFrame", padding=(14, 10, 14, 10))
        card.pack(fill="both", expand=True, padx=12, pady=12)
        top = ttk.Frame(card, style="Card.TFrame")
        top.pack(fill="x")
        ttk.Label(top, text="MAP", style="Section.TLabel").pack(side="left")
        buttons = [("Close", self.destroy), ("Fit route", self.fit_route),
                   ("Fit results", self.fit_results)]
        if explore:
            buttons = [("Close", self.destroy), ("Fit all", self.fit_results)]
        for text, cmd in buttons:
            ttk.Button(top, text=text, style="Small.TButton", width=0,
                       command=cmd).pack(side="right", padx=2)
        self.mode_btn = ttk.Button(top, text="3D view", style="SmallAccent.TButton", width=0,
                                   command=self.toggle_3d)
        self.mode_btn.pack(side="right", padx=(2, 12))
        self.caption_var = tk.StringVar(value=self._caption())
        caption = ttk.Label(card, textvariable=self.caption_var, style="CardMuted.TLabel",
                            wraplength=980, justify="left")
        caption.pack(fill="x", pady=(6, 6))
        caption.bind("<Configure>", lambda e: caption.configure(
            wraplength=max(e.width - 4, 200)))

        self.canvas = tk.Canvas(card, background=theme.BG, highlightthickness=0,
                                borderwidth=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)
        self.legend = tk.Canvas(card, height=int(26 * self.px), background=theme.SURFACE,
                                highlightthickness=0, borderwidth=0)
        self.legend.pack(fill="x", pady=(6, 0))
        self.legend.bind("<Configure>", lambda e: self._draw_legend(e.width))
        self.status_var = tk.StringVar(value=self._help())
        ttk.Label(card, textvariable=self.status_var, style="CardMuted.TLabel").pack(
            fill="x", pady=(4, 0))

        c = self.canvas
        c.bind("<Configure>", self._on_configure)
        c.bind("<Motion>", self._on_motion)
        c.bind("<Leave>", lambda _e: self._set_hover(None))
        c.bind("<ButtonPress-1>", self._on_press)
        c.bind("<B1-Motion>", self._on_drag)
        c.bind("<ButtonRelease-1>", self._on_release)
        c.bind("<Button-3>", self._on_menu)
        c.bind("<MouseWheel>", self._on_wheel)
        c.bind("<Shift-MouseWheel>", lambda _e: "break")   # sideways scrolling
        self._menu = tk.Menu(self, tearoff=False, background=theme.SURFACE_2,
                             foreground=theme.TEXT, activebackground=theme.ACCENT_DIM,
                             activeforeground="#ffd9b3", borderwidth=0)
        c.bind("<Button-4>", lambda e: self._zoom(e.x, e.y, 1.25))
        c.bind("<Button-5>", lambda e: self._zoom(e.x, e.y, 0.8))
        for key in ("<Key-f>", "<Key-F>"):
            self.bind(key, lambda _e: self.fit_results())
        for key in ("<Key-r>", "<Key-R>"):
            self.bind(key, lambda _e: self.fit_route())
        for key in ("<Key-plus>", "<Key-equal>", "<KP_Add>"):
            self.bind(key, lambda _e: self._zoom(self.view.w / 2, self.view.h / 2, 1.25))
        for key in ("<Key-minus>", "<KP_Subtract>"):
            self.bind(key, lambda _e: self._zoom(self.view.w / 2, self.view.h / 2, 0.8))
        for key, dx, dy in (("Left", -1, 0), ("Right", 1, 0), ("Up", 0, -1), ("Down", 0, 1)):
            self.bind(f"<Key-{key}>", lambda _e, dx=dx, dy=dy: self._pan_keys(dx, dy))
        self.bind("<Escape>", lambda _e: self._set_hover(None))
        self._wheel_acc = 0
        self._draw_legend()

    # ------------------------------------------------------------ data in --
    def update_data(self, data: MapData) -> None:
        old = self.data
        self.data = data
        self._hover = self._find_again(self._hover)   # it pointed into the old data
        if data.generation != self._generation:
            self._generation, self._auto = data.generation, True
        if self._auto:
            self._fit_all()
        elif data.selected and data.selected != old.selected:
            self._reveal(data.selected[0])
        self._schedule()

    def _find_again(self, hover: tuple[str, object] | None) -> tuple[str, object] | None:
        """The hovered system in fresh data, or None if it's gone."""
        if hover is None:
            return None
        kind, thing = hover
        data = self.data
        if kind == "point":
            new = next((p for p in data.points if p.key == thing.key), None)
        elif kind == "competitor":
            new = next((c for c in data.competitors if c.get("id64") == thing.get("id64")),
                       None)
        else:
            stops = [st for k in data.selected for st in data.routes.get(k, ())]
            if data.reference:
                stops.append(data.reference)
            new = next((st for st in stops if st.name == thing.name
                        and st.kind == thing.kind and st.xyz), None)
        return (kind, new) if new is not None else None

    def _point_xyzs(self) -> list[Vec]:
        out = [p.xyz for p in self.data.points]
        ref = self.data.reference
        if ref and ref.xyz:
            out.append(ref.xyz)
        for stops in self.data.routes.values():
            out.extend(s.xyz for s in stops if s.xyz)
        return out

    def _fit_all(self) -> None:
        if self.view.w > 50:
            self.view.fit(self._point_xyzs(), pad=60 * self.px)

    def fit_results(self) -> None:
        self._auto = True
        self._fit_all()
        self._schedule()

    def _fit_route_quiet(self) -> bool:
        key = self.data.selected[0] if self.data.selected else None
        stops = self.data.routes.get(key) if key else None
        xyzs = [s.xyz for s in stops or () if s.xyz]
        if len(xyzs) < 2:
            return False
        self.view.fit(xyzs, pad=90 * self.px)
        self._schedule()
        return True

    def fit_route(self) -> None:
        if self.explore:   # no routes on the exploration map
            return
        self._auto = False
        if not self._fit_route_quiet():
            self.status_var.set("Select a target with a planned route to fit it.")

    def toggle_3d(self) -> None:
        v = self.view
        if v.flat:
            v.yaw, v.pitch = 0.0, TILT_PITCH
            self.mode_btn.configure(text="Top-down")
        else:
            v.yaw, v.pitch = 0.0, TOP_PITCH
            self.mode_btn.configure(text="3D view")
        self.caption_var.set(self._caption())
        if self._auto:
            self._fit_all()     # otherwise the map turns about the spot in view
        self._draw_legend()
        self._schedule()

    def _plane_y(self) -> float:
        """Height of the 3D grid: the reference system's (or the route
        start's), else the middle height of the results, so it stays put
        while the view moves."""
        base = self._height_base()
        if base is not None:
            return base[0]
        ys = sorted(p.xyz[1] for p in self.data.points)
        return ys[len(ys) // 2] if ys else 0.0

    def _reveal(self, key: str) -> None:
        """Pan (never zoom) so a newly selected system is on screen."""
        p = next((p for p in self.data.points if p.key == key), None)
        if p and not self.view.visible(p.xyz, margin=-40 * self.px):
            self.view.cx, self.view.cy, self.view.cz = p.xyz

    # ------------------------------------------------------------ drawing --
    def _schedule(self) -> None:
        if not self._pending:
            self._pending = True
            since = (time.perf_counter() - self._last_frame) * 1000
            self.after(max(1, int(FRAME_MS - since)), self._redraw)

    def _on_configure(self, e) -> None:
        self.view.w, self.view.h = max(e.width, 10), max(e.height, 10)
        if self._auto:
            self._fit_all()
        self._schedule()

    def _height_base(self) -> tuple[float, str] | None:
        """What heights are measured from: the reference system, or failing
        that the selected route's start. None: heights aren't shown."""
        ref = self.data.reference
        if ref and ref.xyz:
            return ref.xyz[1], ref.name
        stops = self.data.routes.get(self.data.selected[0]) if self.data.selected else None
        if stops and stops[0].kind == "start" and stops[0].xyz:
            return stops[0].xyz[1], stops[0].name
        return None

    def _redraw(self) -> None:
        self._pending = False
        if not self.winfo_exists():
            return
        start = time.perf_counter()
        if STATS and start - self._last_frame > 0.25:   # count only while it moves
            self._stats.update(t=start, frames=0, ms=0.0, events=0)
        self._last_frame = start
        self._draw_frame()
        # Paint now rather than when the pointer stops sending events.
        self.canvas.update_idletasks()
        if STATS:
            self._count_frame(start)

    def _count_frame(self, start: float) -> None:
        st = self._stats
        now = time.perf_counter()
        st["frames"] += 1
        st["ms"] += (now - start) * 1000
        if now - st["t"] >= 0.5:
            print(f"map: {st['frames'] / (now - st['t']):.0f} frames/s, "
                  f"{st['ms'] / st['frames']:.1f} ms a frame, "
                  f"{st['events']} pointer events, {len(self.data.points)} systems",
                  flush=True)
            st.update(t=now, frames=0, ms=0.0, events=0)

    def _draw_frame(self) -> None:
        c, v, px = self.canvas, self.view, self.px
        c.delete("all")
        self._hits = []
        self._draw_grid()
        self._height_lines()

        selected = set(self.data.selected)
        sel_key = self.data.selected[0] if self.data.selected else None
        sel_route = self.data.routes.get(sel_key) if sel_key else None

        # Only selected rows' routes are drawn. With several selected, the
        # first gets the full detail and the rest a plain line to compare.
        h = 3 * px
        for key in self._drawn_routes()[1:]:
            stops = self.data.routes[key]
            self._route_line(stops, theme.MUTED, 1)
            for st in stops:
                if not st.xyz or st.kind == "target":
                    continue
                sx, sy = v.to_screen(st.xyz)
                if st.kind == "start":
                    self._diamond(sx, sy, 5 * px, theme.INFO, hollow=st.pretend)
                else:
                    colour = theme.quality_colour(st.score or 0.0)
                    c.create_rectangle(sx - h, sy - h, sx + h, sy + h, fill=colour,
                                       outline=colour)
                self._hits.append((sx, sy, "stop", st))

        labels: list[tuple[float, float, str, str, object]] = []   # sx, sy, text, colour, font
        r = 4 * px
        points = self.data.points
        if not v.flat:   # far systems first, so nearer ones draw over them
            points = sorted(points, key=lambda q: -v.depth(q.xyz))
        for p in points:
            sx, sy = v.to_screen(p.xyz)
            if not (-20 <= sx <= v.w + 20 and -20 <= sy <= v.h + 20):
                continue
            fill = STYLE_FILL.get(p.style, theme.TEXT)
            if p.style == "race":
                c.create_oval(sx - r - 3 * px, sy - r - 3 * px, sx + r + 3 * px,
                              sy + r + 3 * px, outline=theme.WARN, width=1)
            # Shapes as well as colours: dimmed systems are hollow, the top
            # results wear a crown, flagged ones a flag.
            c.create_oval(sx - r, sy - r, sx + r, sy + r,
                          fill="" if p.style == "dim" else fill, outline=fill,
                          width=2 if p.style == "dim" else 1)
            if p.style in ("flagged", "top"):
                c.create_text(sx + r + 2 * px, sy - r - 2 * px,
                              text="⚑" if p.style == "flagged" else "♛", fill=fill,
                              font=self.fonts.small, anchor="sw")
            if p.key in selected:
                rr = r + 6 * px
                c.create_oval(sx - rr, sy - rr, sx + rr, sy + rr, outline=theme.ACCENT,
                              width=2)
            self._hits.append((sx, sy, "point", p))

        if sel_route:
            self._draw_route(sel_route, labels)
            self._draw_competitors()

        ref = self.data.reference
        if ref and ref.xyz and not (sel_route and sel_route[0].xyz
                                    and dist(sel_route[0].xyz, ref.xyz) < 0.01):
            sx, sy = v.to_screen(ref.xyz)
            self._diamond(sx, sy, 6 * px, theme.INFO, hollow=ref.pretend)
            self._hits.append((sx, sy, "stop", ref))
            labels.insert(0, (sx, sy, ref.name + (" ◇" if ref.pretend else "")
                              + "  (reference)", theme.INFO, self.fonts.small, True))

        if not self.explore:
            self._draw_reach()
        if self._hover and self._hover[0] in ("point", "stop", "competitor"):
            sx, sy = self._hover_xy()
            rr = 10 * px
            c.create_oval(sx - rr, sy - rr, sx + rr, sy + rr, outline=theme.TEXT, width=2,
                          tags="ring")
        self._draw_labels(labels, selected)
        c.tag_raise("ring")     # name plates never hide the reach rings
        self._draw_overlay()
        self._update_status()

    def _drawn_routes(self) -> list[str]:
        """Keys of the routes on the map: the selected rows that have one,
        the first selected row first."""
        return [k for k in self.data.selected if k in self.data.routes]

    def _draw_grid(self) -> None:
        c, v, px = self.canvas, self.view, self.px
        step = nice_step(90 * px / v.scale)
        self._grid_step = step
        if v.flat:
            x0, z1 = v.to_world(0, 0)
            x1, z0 = v.to_world(v.w, v.h)
            x = math.floor(x0 / step) * step
            while x <= x1:
                sx, _ = v.to_screen((x, 0.0, v.cz))
                c.create_line(sx, 0, sx, v.h, fill=GRID)
                x += step
            z = math.floor(z0 / step) * step
            while z <= z1:
                _, sy = v.to_screen((v.cx, 0.0, z))
                c.create_line(0, sy, v.w, sy, fill=GRID)
                z += step
            return
        # 3D: a square of grid lines level with the reference system,
        # around the point the view turns about.
        y = self._plane_y()
        reach = max(v.w, v.h) / v.scale * 0.75
        n = max(1, min(int(reach / step), 30))
        mx = math.floor(v.cx / step) * step
        mz = math.floor(v.cz / step) * step
        lo_x, hi_x = mx - n * step, mx + n * step
        lo_z, hi_z = mz - n * step, mz + n * step
        for i in range(-n, n + 1):
            x = mx + i * step
            c.create_line(*v.to_screen((x, y, lo_z)), *v.to_screen((x, y, hi_z)), fill=GRID)
            z = mz + i * step
            c.create_line(*v.to_screen((lo_x, y, z)), *v.to_screen((hi_x, y, z)), fill=GRID)

    def _height_lines(self) -> None:
        """3D only: a thin line from each system to the grid, and a foot mark."""
        if self.view.flat:
            return
        c, v, px = self.canvas, self.view, self.px
        y = self._plane_y()
        seen = set()
        things = [p.xyz for p in self.data.points]
        for key in self._drawn_routes():
            things.extend(st.xyz for st in self.data.routes[key] if st.xyz)
        ref = self.data.reference
        if ref and ref.xyz:
            things.append(ref.xyz)
        f = 1.5 * px
        for xyz in things:
            if xyz in seen:
                continue
            seen.add(xyz)
            top = v.to_screen(xyz)
            foot = v.to_screen((xyz[0], y, xyz[2]))
            if abs(top[1] - foot[1]) + abs(top[0] - foot[0]) < 2:
                continue
            c.create_line(*top, *foot, fill=HEIGHT_LINE)
            c.create_oval(foot[0] - f, foot[1] - f, foot[0] + f, foot[1] + f,
                          fill=HEIGHT_LINE, outline="")

    def _route_line(self, stops: list[Stop], colour: str, width: int) -> None:
        pts = [s.xyz for s in stops if s.xyz]
        for a, b in zip(pts, pts[1:]):
            ax, ay = self.view.to_screen(a)
            bx, by = self.view.to_screen(b)
            self.canvas.create_line(ax, ay, bx, by, fill=colour, width=width)

    def _draw_route(self, stops: list[Stop], labels: list) -> None:
        c, v, px = self.canvas, self.view, self.px
        known = [s for s in stops if s.xyz]
        for a, b in zip(known, known[1:]):
            ax, ay = v.to_screen(a.xyz)
            bx, by = v.to_screen(b.xyz)
            hop = dist(a.xyz, b.xyz)
            warn = hop >= EDGE_HOP_LY
            colour = theme.WARN if warn else theme.MUTED
            c.create_line(ax, ay, bx, by, fill=colour, width=max(2, int(2 * px)),
                          dash=(6, 4) if warn else None, arrow="last",
                          arrowshape=(9 * px, 10 * px, 4 * px))
            # Named only when the hop is long enough on screen to fit it
            # (zoom in to read short ones).
            if math.hypot(bx - ax, by - ay) >= 60 * px:
                mx, my = (ax + bx) / 2, (ay + by) / 2
                c.create_text(mx, my - 9 * px, text=f"{hop:.1f} LY", fill=colour,
                              font=self.fonts.small, tags="hoplabel")
        base = self._height_base()
        for s in known:
            sx, sy = v.to_screen(s.xyz)
            if s.kind == "start":
                self._diamond(sx, sy, 7 * px, theme.INFO, hollow=s.pretend)
            elif s.kind == "bridge":
                colour = theme.quality_colour(s.score or 0.0)
                h = 5 * px
                c.create_rectangle(sx - h, sy - h, sx + h, sy + h, fill=colour, outline=colour)
            else:
                rr = 11 * px
                c.create_oval(sx - rr, sy - rr, sx + rr, sy + rr, outline=theme.ACCENT,
                              width=2)
            self._hits.append((sx, sy, "stop", s))
            name = s.name + (" ◇" if s.pretend else "")
            if s.kind == "start":
                name = "Start: " + name
            elif s.kind == "target":
                name = "Target: " + name
            if base is not None:
                dy = s.xyz[1] - base[0]
                if s.kind != "start" or abs(dy) >= 0.5:
                    name += f"  ({height_text(dy)})"
            colour = theme.INFO if s.kind == "start" else theme.TEXT
            font = self.fonts.bold if s.kind == "target" else self.fonts.small
            # The target is always named; the other stops when there's room.
            labels.insert(0, (sx, sy, name, colour, font, s.kind == "target"))

    def _draw_competitors(self) -> None:
        c, v, px = self.canvas, self.view, self.px
        h = 5 * px
        for comp in self.data.competitors:
            if comp.get("x") is None:
                continue
            sx, sy = v.to_screen((comp["x"], comp["y"], comp["z"]))
            if comp.get("kind") == "populated":
                c.create_line(sx - h, sy - h, sx + h, sy + h, fill=theme.WARN, width=2)
                c.create_line(sx - h, sy + h, sx + h, sy - h, fill=theme.WARN, width=2)
            else:
                c.create_polygon(sx, sy - h - 1, sx + h + 1, sy + h, sx - h - 1, sy + h,
                                 outline=theme.WARN, fill="", width=2)
            self._hits.append((sx, sy, "competitor", comp))

    def _diamond(self, sx: float, sy: float, r: float, colour: str, hollow: bool) -> None:
        self.canvas.create_polygon(sx, sy - r, sx + r, sy, sx, sy + r, sx - r, sy,
                                   fill="" if hollow else colour, outline=colour, width=2)

    def _draw_labels(self, fixed: list, selected: set[str]) -> None:
        """The hovered system, the route's target and the reference are
        always named; then the other route stops, the selection and the best
        results, as many as fit without overlap."""
        c, px = self.canvas, self.px
        hover = self._hover
        wanted: list[tuple[float, float, str, str, object]] = []
        if hover and hover[0] == "point":
            p = hover[1]
            sx, sy = self.view.to_screen(p.xyz)
            wanted.append((sx, sy, p.mark + p.name, theme.TEXT, self.fonts.bold))
        must = [f[:5] for f in fixed if f[5]]
        wanted.extend(must)
        always = len(wanted)
        wanted.extend(f[:5] for f in fixed if not f[5])
        ranked = [h for h in self._hits if h[2] == "point"]
        ranked.sort(key=lambda h: (h[3].key not in selected,
                                   -(h[3].score if h[3].score is not None else -1e9)))
        extra = 0
        # Names of the best results come back on release; with only a few
        # systems they stay, so nothing blinks while the view turns.
        if self._turning and len(ranked) > TURN_LABELS_UP_TO:
            ranked = [h for h in ranked if h[3].key in selected]
        for sx, sy, _kind, p in ranked:
            if p.key in selected or extra < MAX_LABELS:
                if p.key not in selected:
                    extra += 1
                colour = STYLE_FILL.get(p.style, theme.TEXT)
                if p.style == "normal":
                    colour = theme.MUTED
                wanted.append((sx, sy, p.mark + p.name, colour,
                               self.fonts.bold if p.key in selected else self.fonts.small))
        boxes = []
        for sx, sy, text, _colour, font in wanted:
            w = font.measure(text)
            hgt = font.metrics("linespace")
            x0 = sx + 13 * px
            boxes.append((x0 - 2, sy - hgt / 2 - 1, x0 + w + 2, sy + hgt / 2 + 1))
        # The top results and the selection may cover plain result dots;
        # every other name has to fit where it hides no system at all.
        m = 6 * px

        def around(hits):
            return [(sx - m, sy - m, sx + m, sy + m) for sx, sy, _k, _t in hits]
        stops = around(h for h in self._hits if h[2] != "point")
        every = around(self._hits)
        keep = [True] * always
        placed = boxes[:always]
        for i in range(always, len(wanted)):
            p_name = wanted[i]
            major = (i < always + len(fixed) - len(must) or p_name[4] is self.fonts.bold
                     or p_name[3] == theme.ACCENT)
            ok = place_labels([boxes[i]], placed + (stops if major else every))[0]
            keep.append(ok)
            if ok:
                placed.append(boxes[i])
        for i, ((sx, sy, text, colour, font), box, ok) in enumerate(zip(wanted, boxes, keep)):
            if not ok and i >= always:
                continue
            c.create_rectangle(*box, fill=theme.BG, outline="")
            c.create_text(box[0] + 2, sy, text=text, fill=colour, font=font, anchor="w")

    def _hover_xy(self) -> tuple[float, float]:
        kind, thing = self._hover
        if kind == "competitor":
            return self.view.to_screen((thing["x"], thing["y"], thing["z"]))
        return self.view.to_screen(thing.xyz)

    def _all_systems(self) -> list[tuple[object, Vec]]:
        """Every system drawn, once each: results, the selected route, the
        bridges of the other routes, the reference and nearby activity."""
        out: list[tuple[object, Vec]] = []
        seen: set[tuple] = set()

        def add(thing, xyz) -> None:
            spot = tuple(round(c, 2) for c in xyz)
            if spot not in seen:
                seen.add(spot)
                out.append((thing, xyz))

        for p in self.data.points:
            add(p, p.xyz)
        sel_key = self.data.selected[0] if self.data.selected else None
        for key in self._drawn_routes():
            for s in self.data.routes[key]:
                if s.xyz:
                    add(s, s.xyz)
        ref = self.data.reference
        if ref and ref.xyz:
            add(ref, ref.xyz)
        if sel_key in self.data.routes:
            for comp in self.data.competitors:
                if comp.get("x") is not None:
                    add(Stop(comp["name"], (comp["x"], comp["y"], comp["z"]), "competitor"),
                        (comp["x"], comp["y"], comp["z"]))
        return out

    def _draw_reach(self) -> None:
        self._reach_count = None
        if not self._hover:
            return
        kind, thing = self._hover
        if kind == "competitor":
            if thing.get("x") is None:
                return
            name, centre = thing["name"], (thing["x"], thing["y"], thing["z"])
        else:
            name, centre = thing.name, thing.xyz
        if not centre:
            return
        others = [(o, xyz) for o, xyz in self._all_systems() if dist(xyz, centre) > 0.01]
        near = [o for o in within_reach(centre, others)]
        self._reach_count = (name, len(near))
        c, v, px = self.canvas, self.view, self.px
        rr = 9 * px
        for other in near:
            sx, sy = v.to_screen(other.xyz)
            c.create_oval(sx - rr, sy - rr, sx + rr, sy + rr, outline=theme.GOOD,
                          width=2, dash=(3, 2), tags="ring")

    def _draw_overlay(self) -> None:
        c, v, px = self.canvas, self.view, self.px
        # Scale bar: 15 LY, the claim range, unless that's too small to see.
        bar_ly = CLAIM_LY if CLAIM_LY * v.scale >= 25 * px else nice_step(60 * px / v.scale)
        bx, by = 14 * px, v.h - 16 * px
        if v.flat:
            c.create_line(bx, by, bx + bar_ly * v.scale, by, fill=theme.MUTED, width=2)
            for x in (bx, bx + bar_ly * v.scale):
                c.create_line(x, by - 4 * px, x, by + 4 * px, fill=theme.MUTED, width=2)
            label = (f"{bar_ly:,.0f} LY (claim range)"
                     if bar_ly == CLAIM_LY and not self.explore else f"{bar_ly:,.0f} LY")
        else:
            # A tilted view shrinks distances along the line of sight, so a
            # scale bar would mislead; the hop labels give real distances.
            label = "3D view"
            by += 8 * px
        base = self._height_base()
        if base is not None:
            label += f"   ·   heights up or down from {base[1]}"
        c.create_text(bx, by - 8 * px, text=label + f"   ·   grid {self._grid_step:,.0f} LY",
                      fill=theme.MUTED, font=self.fonts.small, anchor="sw")

        # Which way the core is, from the middle of the map.
        core = sky.CORE
        far = dist((v.cx, v.cy, v.cz), core)
        csx, csy = v.to_screen(core)
        dx, dy = csx - v.w / 2, csy - v.h / 2
        on_screen = math.hypot(dx, dy)
        if v.visible(core) or on_screen < 1:
            sx, sy = v.to_screen(core)
            c.create_text(sx, sy, text="✶ Sgr A*", fill=theme.MUTED, font=self.fonts.small)
        else:
            ax, ay = v.w - 70 * px, 26 * px
            ux, uy = dx / on_screen, dy / on_screen
            L = 16 * px
            c.create_line(ax - ux * L, ay - uy * L, ax + ux * L, ay + uy * L,
                          fill=theme.MUTED, width=2, arrow="last",
                          arrowshape=(8 * px, 9 * px, 4 * px))
            item = c.create_text(ax, ay + 24 * px, text=f"Sgr A* {far:,.0f} LY",
                                 fill=theme.MUTED, font=self.fonts.small)
            plate = c.create_rectangle(*c.bbox(item), fill=theme.BG, outline="")
            c.tag_lower(plate, item)

        self._draw_inset()

    def _draw_inset(self) -> None:
        c, v, px = self.canvas, self.view, self.px
        size = 110 * px
        x0, y0 = v.w - size - 10 * px, v.h - size - 10 * px
        c.create_rectangle(x0, y0, x0 + size, y0 + size, fill=theme.SURFACE,
                           outline=theme.BORDER)

        def at(x: float, z: float) -> tuple[float, float]:
            fx = (x - GALAXY_X[0]) / (GALAXY_X[1] - GALAXY_X[0])
            fz = (z - GALAXY_Z[0]) / (GALAXY_Z[1] - GALAXY_Z[0])
            return x0 + fx * size, y0 + (1 - fz) * size

        cx, cy = at(sky.CORE[0], sky.CORE[2])
        c.create_oval(cx - 18 * px, cy - 18 * px, cx + 18 * px, cy + 18 * px,
                      outline=theme.BORDER)
        for (x, _y, z), name, colour, side in ((SOL, "Sol", theme.TEXT, "w"),
                                               (sky.CORE, "Sgr A*", theme.MUTED, "w"),
                                               (COLONIA, "Colonia", theme.INFO, "e")):
            sx, sy = at(x, z)
            c.create_oval(sx - 2 * px, sy - 2 * px, sx + 2 * px, sy + 2 * px, fill=colour,
                          outline=colour)
            off = 4 * px if side == "w" else -4 * px
            c.create_text(sx + off, sy, text=name, fill=colour, font=self.fonts.small,
                          anchor=side)
        # The part of the galaxy on screen now, at least a few pixels big.
        corners = [v.to_world(sx, sy) for sx in (0, v.w) for sy in (0, v.h)]
        ax, ay = at(min(x for x, _ in corners), max(z for _, z in corners))
        bx, by = at(max(x for x, _ in corners), min(z for _, z in corners))
        mx, my = (ax + bx) / 2, (ay + by) / 2
        half_w = max((bx - ax) / 2, 3 * px)
        half_h = max((by - ay) / 2, 3 * px)
        c.create_rectangle(max(mx - half_w, x0), max(my - half_h, y0),
                           min(mx + half_w, x0 + size), min(my + half_h, y0 + size),
                           outline=theme.ACCENT, width=2)

    def _help(self) -> str:
        text = HELP if self.view.flat else HELP_3D
        if self.explore:   # no routes here
            text = text.replace(", R the selected route", "").replace(
                ", R the \nselected route", "").replace("F fits the results, R the selected "
                                                        "route", "F fits them all")
        return text

    def _caption(self) -> str:
        flat = self.view.flat
        if self.explore:
            what = self.explore[1][:1].upper() + self.explore[1][1:]
            return (EXPLORE_CAPTION if flat else EXPLORE_CAPTION_3D).format(what=what)
        return CAPTION if flat else CAPTION_3D

    def _draw_legend(self, width: int | None = None) -> None:
        """The key, wrapped onto as many lines as the window needs."""
        c, px = self.legend, self.px
        c.delete("all")
        width = width or max(c.winfo_width(), 400)
        r, h = 4 * px, 5 * px
        line_h = 22 * px

        def dot(colour):
            return lambda x, y: (c.create_oval(x, y - r, x + 2 * r, y + r, fill=colour,
                                               outline=colour), 2 * r)

        def race(x, y):
            c.create_oval(x, y - r - 2 * px, x + 2 * r + 4 * px, y + r + 2 * px,
                          outline=theme.WARN)
            c.create_oval(x + 2 * px, y - r, x + 2 * px + 2 * r, y + r, fill=theme.WARN,
                          outline=theme.WARN)
            return None, 2 * r + 4 * px

        def hollow(colour):
            return lambda x, y: (c.create_oval(x, y - r, x + 2 * r, y + r,
                                               outline=colour, width=2), 2 * r)

        def top(x, y):
            c.create_oval(x, y - r, x + 2 * r, y + r, fill=theme.ACCENT, outline=theme.ACCENT)
            c.create_text(x + 2 * r + 1 * px, y, text="♛", fill=theme.ACCENT,
                          font=self.fonts.small, anchor="w")
            return None, 2 * r + 12 * px

        def flag(x, y):
            return c.create_text(x, y, text="⚑", fill=theme.BAD, font=self.fonts.small,
                                 anchor="w"), 9 * px

        def start(x, y):
            self._diamond_on(c, x + 6 * px, y, 6 * px)
            return None, 12 * px

        def bridge(x, y):
            return c.create_rectangle(x, y - h, x + 2 * h, y + h, fill=theme.GOOD,
                                      outline=theme.GOOD), 2 * h

        def ring(colour, dash=None):
            return lambda x, y: (c.create_oval(x, y - 7 * px, x + 14 * px, y + 7 * px,
                                               outline=colour, width=2, dash=dash), 14 * px)

        def edge(x, y):
            c.create_line(x, y, x + 22 * px, y, fill=theme.WARN, width=2, dash=(6, 4))
            return None, 22 * px

        def drop(x, y):
            c.create_line(x + 5 * px, y - 8 * px, x + 5 * px, y + 6 * px, fill=HEIGHT_LINE,
                          width=2)
            c.create_oval(x + 3 * px, y + 4 * px, x + 7 * px, y + 8 * px, fill=HEIGHT_LINE,
                          outline="")
            return None, 10 * px

        def cross(x, y):
            c.create_line(x, y - h, x + 2 * h, y + h, fill=theme.WARN, width=2)
            c.create_line(x, y + h, x + 2 * h, y - h, fill=theme.WARN, width=2)
            return None, 2 * h

        def triangle(x, y):
            c.create_polygon(x + h, y - h - 1, x + 2 * h + 1, y + h, x - 1, y + h,
                             outline=theme.WARN, fill="", width=2)
            return None, 2 * h + 1

        items = [(top, "Top 3"), (dot(theme.TEXT), "Result"),
                 (hollow(theme.FAINT), "Claimed, unreachable or unfit"),
                 (race, "Someone claiming near it"), (flag, "Flagged by you"),
                 (start, "Start"), (bridge, "Bridge (colour shows how good it is)"),
                 (ring(theme.ACCENT), "Target"), (edge, "Hop at the 15 LY limit: check in-game"),
                 (cross, "Inhabited near target"),
                 (triangle, "Claim in progress near target"),
                 (ring(theme.GOOD, (3, 2)), "Within 15 LY of the system under the pointer")]
        if self.explore:
            items = [(dot(theme.TEXT), self.explore[0][:1].upper() + self.explore[0][1:]),
                     (hollow(theme.FAINT), "Visited, or reported since"),
                     (start, "Reference"),
                     (ring(theme.ACCENT), "Selected")]
        if not self.view.flat:
            items.append((drop, "Line down or up to the grid (level with the reference)"))
        x, y = 8 * px, 12 * px
        for draw, label in items:
            need = 20 * px + self.fonts.small.measure(label) + 16 * px
            if x > 8 * px and x + need > width:
                x, y = 8 * px, y + line_h
            _item, used = draw(x, y)
            x += used + 5 * px
            item = c.create_text(x, y, text=label, fill=theme.MUTED, font=self.fonts.small,
                                 anchor="w")
            x = c.bbox(item)[2] + 16 * px
        height = int(y + 12 * px)
        if int(c.cget("height")) != height:
            c.configure(height=height)

    @staticmethod
    def _diamond_on(c: tk.Canvas, sx: float, sy: float, r: float) -> None:
        c.create_polygon(sx, sy - r, sx + r, sy, sx, sy + r, sx - r, sy, fill=theme.INFO,
                         outline=theme.INFO)

    def _update_status(self) -> None:
        parts = []
        hover = self._hover
        if hover:
            kind, thing = hover
            if kind == "competitor":
                what = ("inhabited" if thing.get("kind") == "populated"
                        else "claim in progress")
                parts.append(f"{thing['name']} · {what} · {thing.get('distance', 0):.1f} LY "
                             "from the target")
            else:
                bits = [getattr(thing, "mark", "") + thing.name]
                score = getattr(thing, "score", None)
                if kind == "point" and score is not None:
                    bits.append(f"score {score:.1f}")
                base = self._height_base()
                if base is not None and thing.xyz:
                    bits.append(f"{height_text(thing.xyz[1] - base[0])} from {base[1]}")
                sel = self._selected_xyz()
                if sel is not None and thing.xyz and dist(sel, thing.xyz) > 0.01:
                    bits.append(f"{dist(sel, thing.xyz):,.1f} LY from the selected system")
                if self._reach_count:
                    n = self._reach_count[1]
                    bits.append(f"{n} system{'' if n == 1 else 's'} shown within 15 LY")
                parts.append(" · ".join(bits))
        else:
            parts.append(self._help())
        if self.data.missing_points:
            n = self.data.missing_points
            parts.append(f"{n} result{'' if n == 1 else 's'} with no known position")
        n = sum(1 for k in self._drawn_routes() for st in self.data.routes[k]
                if st.xyz is None)
        if n:
            parts.append(f"{n} route system{'' if n == 1 else 's'} not placed yet")
        self.status_var.set("   ·   ".join(parts))

    def _selected_xyz(self) -> Vec | None:
        if not self.data.selected:
            return None
        key = self.data.selected[0]
        p = next((p for p in self.data.points if p.key == key), None)
        return p.xyz if p else None

    # ------------------------------------------------------- interaction --
    def _nearest(self, x: float, y: float) -> tuple[str, object] | None:
        best, best_key = None, ((10 * self.px) ** 2, 1)
        # A result row wins over a route stop drawn on the same spot, so the
        # selected target can still be clicked, Ctrl-clicked and right-clicked.
        for sx, sy, kind, ref in reversed(self._hits):
            key = ((sx - x) ** 2 + (sy - y) ** 2, 0 if kind == "point" else 1)
            if key < best_key:
                best, best_key = (kind, ref), key
        return best

    def _set_hover(self, hit: tuple[str, object] | None) -> None:
        if hit != self._hover:
            self._hover = hit
            self._schedule()

    def _on_motion(self, e) -> None:
        if STATS:
            self._stats["events"] += 1
        if self._drag is None:
            # Look for the system under the pointer once a frame, not on
            # every one of a fast mouse's moves.
            if self._hover_at is None:
                self.after(FRAME_MS, self._check_hover)
            self._hover_at = (e.x, e.y)

    def _check_hover(self) -> None:
        at, self._hover_at = self._hover_at, None
        if at is None or self._drag is not None or not self.winfo_exists():
            return
        self._set_hover(self._nearest(*at))
        self.canvas.configure(cursor="hand2" if self._hover else "crosshair")

    def _on_press(self, e) -> None:
        self.canvas.focus_set()
        self._drag = (e.x, e.y, e.x, e.y)
        self._dragged = False

    def _on_drag(self, e) -> None:
        if STATS:
            self._stats["events"] += 1
        if self._drag is None:
            return
        sx, sy, lx, ly = self._drag
        if not self._dragged and abs(e.x - sx) + abs(e.y - sy) < 4:
            return
        self._dragged = True
        self._auto = False
        if self.view.flat or e.state & 0x0001:     # Shift: move the 3D view
            self.view.shift(-(e.x - lx), -(e.y - ly))
        else:
            self._turning = True
            self.view.turn(-(e.x - lx) * 0.4, (e.y - ly) * 0.4)
        self._drag = (sx, sy, e.x, e.y)
        self._schedule()

    def _on_release(self, e) -> None:
        dragged = self._dragged
        self._drag, self._dragged, self._turning = None, False, False
        if dragged:
            self._schedule()
            return
        hit = self._nearest(e.x, e.y)
        if not hit:
            return
        kind, thing = hit
        if kind == "point":
            self._on_select(thing.key, bool(e.state & 0x0004))   # Ctrl adds/removes
        elif kind in ("stop", "competitor"):
            name = thing["name"] if kind == "competitor" else thing.name
            self._on_copy(name)

    def _on_menu(self, e) -> None:
        hit = self._nearest(e.x, e.y)
        if not hit:
            return
        kind, thing = hit
        name = thing["name"] if kind == "competitor" else thing.name
        menu = self._menu
        menu.delete(0, "end")
        menu.add_command(label=f"Copy “{name}”", command=lambda: self._on_copy(name))
        if kind == "point":
            if thing.key not in self.data.selected:
                self._on_select(thing.key, False)
            menu.add_separator()
            for label, cmd in self._actions:
                menu.add_command(label=label, command=cmd)
        # tk_popup's own grab closes the menu on a click elsewhere.
        menu.tk_popup(e.x_root, e.y_root)

    def _on_wheel(self, e) -> None:
        # Windows sends 120 a notch; touchpads send smaller steps.
        self._wheel_acc += e.delta
        while abs(self._wheel_acc) >= 120:
            step = 1 if self._wheel_acc > 0 else -1
            self._wheel_acc -= 120 * step
            self._zoom(e.x, e.y, 1.25 if step > 0 else 0.8)

    def _zoom(self, x: float, y: float, factor: float) -> None:
        self._auto = False
        self.view.zoom_at(x, y, factor)
        self._schedule()

    def _pan_keys(self, dx: int, dy: int) -> None:
        self._auto = False
        self.view.shift(dx * self.view.w / 8, dy * self.view.w / 8)
        self._schedule()
