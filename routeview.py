"""Canvas strip that draws a claim route: populated start -> bridges -> target.

Edges carry the hop distance; hops on the claim limit are drawn amber and
dashed. Bridge nodes are coloured by bridge score.
"""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass

import theme


@dataclass
class RouteNode:
    name: str
    kind: str                  # "start", "bridge", "target"
    caption: str = ""          # second line under the name
    hop_in: float | None = None  # LY from the previous node
    score: float | None = None   # bridge score 0-10
    edge_warn: bool = False      # hop on the claim limit


class RouteView(tk.Canvas):
    HEIGHT = 112

    def __init__(self, master, fonts: theme.Fonts) -> None:
        super().__init__(master, height=self.HEIGHT, background=theme.SURFACE,
                         highlightthickness=0, borderwidth=0)
        self.fonts = fonts
        self._nodes: list[RouteNode] = []
        self._message = ""
        self.bind("<Configure>", lambda _e: self._redraw())

    def show(self, nodes: list[RouteNode]) -> None:
        self._nodes, self._message = nodes, ""
        self._redraw()

    def message(self, text: str) -> None:
        self._nodes, self._message = [], text
        self._redraw()

    def _fit(self, text: str, font, width: float) -> str:
        if font.measure(text) <= width:
            return text
        while text and font.measure(text + "…") > width:
            text = text[:-1]
        return text + "…"

    def _redraw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), 200)
        h = self.HEIGHT
        if not self._nodes:
            self.create_text(w / 2, h / 2, text=self._message, fill=theme.FAINT,
                             font=self.fonts.italic)
            return

        n = len(self._nodes)
        # Each node gets an equal slot; end nodes sit half a label in from
        # the edges so their names aren't clipped.
        label_w = max(min(w / n - 14, 240), 60)
        margin = label_w / 2 + 8
        span = (w - 2 * margin) / max(n - 1, 1)
        xs = [margin + i * span for i in range(n)] if n > 1 else [w / 2]
        y = 38

        for i in range(1, n):
            node = self._nodes[i]
            x0, x1 = xs[i - 1], xs[i]
            colour = theme.WARN if node.edge_warn else theme.BORDER
            self.create_line(x0 + 12, y, x1 - 12, y, fill=colour, width=2,
                             dash=(5, 3) if node.edge_warn else None,
                             arrow="last", arrowshape=(8, 9, 4))
            if node.hop_in is not None:
                self.create_text((x0 + x1) / 2, y - 13, text=f"{node.hop_in:.1f} LY",
                                 fill=theme.WARN if node.edge_warn else theme.MUTED,
                                 font=self.fonts.small)

        for x, node in zip(xs, self._nodes):
            if node.kind == "start":
                r, fill, ring = 7, theme.INFO, theme.INFO
            elif node.kind == "target":
                r, fill, ring = 10, theme.ACCENT, theme.ACCENT
                self.create_oval(x - 15, y - 15, x + 15, y + 15, outline=theme.ACCENT_DIM,
                                 width=2)
            else:
                fill = theme.quality_colour(node.score or 0.0)
                r, ring = 8, fill
            self.create_oval(x - r, y - r, x + r, y + r, fill=fill, outline=ring)
            name_font = self.fonts.bold if node.kind == "target" else self.fonts.small
            self.create_text(x, y + 26, text=self._fit(node.name, name_font, label_w),
                             fill=theme.TEXT, font=name_font)
            if node.caption:
                cap_colour = (theme.quality_colour(node.score) if node.score is not None
                              else theme.MUTED)
                self.create_text(x, y + 44, text=self._fit(node.caption, self.fonts.small,
                                                           label_w),
                                 fill=cap_colour, font=self.fonts.small)
