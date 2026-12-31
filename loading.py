# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Loading card shown over the results table while a search runs: a
spinner, what's happening, how far along it is and roughly how long is
left. Centred while the table is empty; once rows arrive it shrinks to a
corner so the results stay readable. And the card that takes its place when
the search found nothing to list."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

import theme


class LoadingCard(tk.Frame):
    SIZE = 34

    def __init__(self, master, fonts: theme.Fonts) -> None:
        super().__init__(master, background=theme.SURFACE_2,
                         highlightthickness=1, highlightbackground=theme.BORDER)
        self.fonts = fonts
        self._angle = 0
        self._job: str | None = None
        self.visible = False
        self._corner = False

        self.spinner = tk.Canvas(self, width=self.SIZE, height=self.SIZE,
                                 background=theme.SURFACE_2, highlightthickness=0)
        self.spinner.grid(row=0, column=0, rowspan=3, padx=(16, 12), pady=14)
        # Fixed width so the card doesn't resize with every system name.
        self.title = tk.Label(self, text="", background=theme.SURFACE_2,
                              foreground=theme.TEXT, font=fonts.bold, anchor="w",
                              justify="left", width=46, wraplength=420)
        self.title.grid(row=0, column=1, sticky="w", padx=(0, 18), pady=(12, 0))
        self.detail = tk.Label(self, text="", background=theme.SURFACE_2,
                               foreground=theme.MUTED, font=fonts.small, anchor="w")
        self.detail.grid(row=1, column=1, sticky="w", padx=(0, 18))
        self.bar = ttk.Progressbar(self, length=280, mode="determinate",
                                   style="Accent.Horizontal.TProgressbar")
        self.bar.grid(row=2, column=1, sticky="we", padx=(0, 18), pady=(6, 12))

    def show(self, corner: bool) -> None:
        if self.visible and corner == self._corner:
            return
        self._corner = corner
        if corner:
            self.place(relx=1.0, rely=1.0, x=-28, y=-28, anchor="se")
        else:
            self.place(relx=0.5, rely=0.45, anchor="center")
        self.lift()
        if not self.visible:
            self.visible = True
            self._spin()

    def hide(self) -> None:
        self.visible = False
        self.bar.stop()
        self.bar.configure(mode="determinate", value=0)
        self.place_forget()
        if self._job:
            self.after_cancel(self._job)
            self._job = None

    def set(self, title: str, detail: str, fraction: float | None) -> None:
        self.title.configure(text=title)
        self.detail.configure(text=detail)
        if fraction is None:
            if str(self.bar.cget("mode")) != "indeterminate":
                self.bar.configure(mode="indeterminate")
                self.bar.start(15)
        else:
            if str(self.bar.cget("mode")) == "indeterminate":
                self.bar.stop()
            self.bar.configure(mode="determinate", maximum=1.0,
                               value=max(0.0, min(fraction, 1.0)))

    def _spin(self) -> None:
        if not self.visible:
            return
        c, s = self.spinner, self.SIZE
        c.delete("all")
        c.create_oval(4, 4, s - 4, s - 4, outline=theme.BORDER, width=4)
        c.create_arc(4, 4, s - 4, s - 4, start=self._angle, extent=100,
                     style="arc", outline=theme.ACCENT, width=4)
        self._angle = (self._angle - 12) % 360
        self._job = self.after(40, self._spin)


class NoticeCard(tk.Frame):
    """Shown in the middle of an empty table when a search has nothing to
    list: why, and a button for the way on if there is one."""

    def __init__(self, master, over, fonts: theme.Fonts) -> None:
        """``over`` is the widget to sit on. ``master`` is one around it, so
        a table squeezed flat in a small window doesn't cut the card off."""
        super().__init__(master, background=theme.SURFACE_2,
                         highlightthickness=2, highlightbackground=theme.ACCENT)
        self._over = over
        self.title = tk.Label(self, background=theme.SURFACE_2, foreground=theme.ACCENT,
                              font=fonts.big)
        self.title.pack(padx=28, pady=(16, 4))
        self.text = tk.Label(self, background=theme.SURFACE_2, foreground=theme.TEXT,
                             font=fonts.base, justify="center", wraplength=560)
        self.text.pack(padx=28, pady=(0, 18))
        self.button = ttk.Button(self, style="Accent.TButton", width=0)

    def show(self, title: str, text: str, action: tuple[str, object] | None = None) -> None:
        """``action`` is a button's (label, command)."""
        self.title.configure(text=title)
        self.text.configure(text=text)
        self.button.pack_forget()
        if action:
            self.button.configure(text=action[0], command=action[1])
            self.button.pack(pady=(0, 18))
        self.place(in_=self._over, relx=0.5, rely=0.5, anchor="center")
        self.lift()

    def hide(self) -> None:
        self.place_forget()
