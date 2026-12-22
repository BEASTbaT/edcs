# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""The Must have drop-down: a panel that stays open while ticking.

A Tk menu closes on every click, which makes ticking several must-haves a
chore. This panel looks like the menu (groups on the left, their picks on
the right, shown on hover) but closes only on Done, Escape, a click outside
it, or a second click on its button.
"""

from __future__ import annotations

import tkinter as tk
from collections import Counter
from tkinter import ttk
from typing import Callable

import features
import theme

# A thin orange outline on whatever has keyboard focus.
FOCUS_RING = dict(highlightthickness=1, highlightcolor=theme.ACCENT,
                  highlightbackground=theme.SURFACE_2)


class PickPanel:
    def __init__(self, button: ttk.Menubutton, pick_vars: dict[str, tk.BooleanVar],
                 match_var: tk.StringVar, choices: list[tuple[str, str]],
                 on_change: Callable[[], None]) -> None:
        self.button = button
        self.pick_vars = pick_vars
        self.match_var = match_var
        self.choices = choices
        self.on_change = on_change
        self.top: tk.Toplevel | None = None
        self._group_labels: dict[str, tk.Label] = {}
        self._group_frames: dict[str, tk.Frame] = {}
        self._current = ""
        self._group_checks: dict[str, list[tk.Widget]] = {}
        self._just_closed = False
        button.bind("<ButtonPress-1>", self._on_button, add=False)
        button.bind("<KeyPress-space>", self._on_button, add=False)
        button.bind("<KeyPress-Return>", self._on_button, add=False)
        # Moving or resizing the window closes it, as a menu would.
        button.winfo_toplevel().bind("<Configure>", self._on_root_moved, add="+")

    # ------------------------------------------------------------- open/close --
    def _on_button(self, _event=None) -> str:
        if self.top is not None:
            self.close()
        elif not self._just_closed and "disabled" not in self.button.state():
            self.open()
        return "break"   # keep ttk's own menubutton handling out of it

    def is_open(self) -> bool:
        return self.top is not None

    def open(self) -> None:
        root = self.button.winfo_toplevel()
        top = self.top = tk.Toplevel(root, background=theme.BORDER)
        top.withdraw()
        top.overrideredirect(True)
        top.transient(root)
        body = tk.Frame(top, background=theme.SURFACE_2)
        body.pack(fill="both", expand=True, padx=1, pady=1)
        self._build(body)
        top.update_idletasks()
        x = self.button.winfo_rootx()
        y = self.button.winfo_rooty() + self.button.winfo_height() + 2
        # Keep it on screen: open upward or shift left when it would not fit.
        w, h = top.winfo_reqwidth(), top.winfo_reqheight()
        sw, sh = top.winfo_screenwidth(), top.winfo_screenheight()
        if x + w > sw:
            x = max(0, sw - w)
        if y + h > sh:
            y = max(0, self.button.winfo_rooty() - h - 2)
        top.geometry(f"+{x}+{y}")
        top.deiconify()
        top.lift()
        top.bind("<Escape>", lambda _e: self.close())
        top.bind("<ButtonPress>", self._maybe_outside)
        top.focus_force()
        self._group_labels[self._current].focus_set()   # keyboard starts at the groups
        try:
            top.grab_set()   # clicks elsewhere in the app arrive here, to close it
        except tk.TclError:
            pass

    def close(self) -> None:
        if self.top is None:
            return
        top, self.top = self.top, None
        try:
            top.grab_release()
        except tk.TclError:
            pass
        top.destroy()
        self._group_labels.clear()
        self._group_frames.clear()
        self._group_checks.clear()
        # The click that closed it may also land on the button: don't reopen.
        self._just_closed = True
        self.button.after(250, self._clear_just_closed)
        try:
            self.button.focus_set()
        except tk.TclError:
            pass

    def _clear_just_closed(self) -> None:
        self._just_closed = False

    def _maybe_outside(self, event: tk.Event) -> None:
        top = self.top
        if top is None:
            return
        x, y = event.x_root, event.y_root
        inside = (top.winfo_rootx() <= x < top.winfo_rootx() + top.winfo_width()
                  and top.winfo_rooty() <= y < top.winfo_rooty() + top.winfo_height())
        if not inside:
            on_button = (self.button.winfo_rootx() <= x
                         < self.button.winfo_rootx() + self.button.winfo_width()
                         and self.button.winfo_rooty() <= y
                         < self.button.winfo_rooty() + self.button.winfo_height())
            self.close()
            if on_button:
                self._just_closed = True

    def _on_root_moved(self, event: tk.Event) -> None:
        if self.top is not None and event.widget is self.button.winfo_toplevel():
            self.close()

    # ------------------------------------------------------------------ build --
    def _check(self, parent: tk.Widget, text: str, var: tk.Variable,
               **kw) -> tk.Checkbutton:
        opts = dict(text=text, variable=var, anchor="w", background=theme.SURFACE_2,
                    foreground=theme.TEXT, activebackground=theme.HOVER,
                    activeforeground=theme.TEXT, selectcolor=theme.SURFACE,
                    borderwidth=0, padx=8, pady=3, command=self._changed, **FOCUS_RING)
        opts.update(kw)
        return tk.Checkbutton(parent, **opts)

    def _build(self, body: tk.Frame) -> None:
        heads: list[tk.Widget] = []   # the choices and single picks above the groups
        for value, text in self.choices:
            radio = tk.Radiobutton(body, text=text, value=value, variable=self.match_var,
                                   anchor="w", background=theme.SURFACE_2,
                                   foreground=theme.TEXT, activebackground=theme.HOVER,
                                   activeforeground=theme.TEXT, selectcolor=theme.SURFACE,
                                   borderwidth=0, padx=8, pady=3, command=self._changed,
                                   **FOCUS_RING)
            radio.pack(fill="x")
            heads.append(radio)
        self._rule(body)

        groups: list[str] = []
        sizes = Counter(p.group for p in features.PICKS.values())
        for key, pick in features.PICKS.items():
            if sizes[pick.group] == 1:   # a group of one is a pick of its own
                check = self._check(body, pick.label, self.pick_vars[key])
                check.pack(fill="x")
                heads.append(check)
            elif pick.group not in groups:
                groups.append(pick.group)
        self._rule(body)

        split = tk.Frame(body, background=theme.SURFACE_2)
        split.pack(fill="both", expand=True)
        left = tk.Frame(split, background=theme.SURFACE_2)
        left.grid(row=0, column=0, sticky="ns")
        tk.Frame(split, background=theme.BORDER, width=1).grid(row=0, column=1, sticky="ns")
        right = tk.Frame(split, background=theme.SURFACE_2)
        right.grid(row=0, column=2, sticky="nsew")
        for group in groups:
            lbl = tk.Label(left, text=group, anchor="w", background=theme.SURFACE_2,
                           foreground=theme.TEXT, padx=10, pady=3, cursor="hand2",
                           takefocus=1, **FOCUS_RING)
            lbl.pack(fill="x")
            lbl.bind("<Enter>", lambda _e, g=group: self._show(g))
            lbl.bind("<ButtonPress-1>", lambda _e, g=group: self._show(g))
            self._group_labels[group] = lbl
            frame = tk.Frame(right, background=theme.SURFACE_2)
            frame.grid(row=0, column=0, sticky="nsew")   # stacked: sized to the biggest
            checks = []
            for key, pick in features.PICKS.items():
                if pick.group == group:
                    check = self._check(frame, pick.label, self.pick_vars[key])
                    check.pack(fill="x")
                    checks.append(check)
            self._group_frames[group] = frame
            self._group_checks[group] = checks
        self._rule(body)
        self._keys(heads, groups)

        foot = tk.Frame(body, background=theme.SURFACE_2)
        foot.pack(fill="x", padx=6, pady=5)
        ttk.Button(foot, text="Done", style="SmallAccent.TButton",
                   command=self.close).pack(side="right")
        ttk.Button(foot, text="Clear all", style="Small.TButton",
                   command=self._clear).pack(side="right", padx=(0, 6))
        self._show(self._current if self._current in groups else groups[0])
        self._mark_groups()

    # ------------------------------------------------------------- keyboard --
    def _keys(self, heads: list[tk.Widget], groups: list[str]) -> None:
        """Arrow keys, as in a menu: up and down within a column, right from
        a group into its picks, left back out. Space ticks; Tab also works."""
        labels = [self._group_labels[g] for g in groups]
        # One highlight for mouse and keyboard: pointing at something moves
        # the focus there, and whatever has focus shows the hover colour.
        for w in heads + [c for g in groups for c in self._group_checks[g]]:
            w.bind("<Enter>", lambda _e, w=w: w.focus_set(), add="+")
            w.bind("<FocusIn>", lambda _e, w=w: w.configure(state="active"), add="+")
            w.bind("<FocusOut>", lambda _e, w=w: w.configure(state="normal"), add="+")
        for lbl in labels:
            lbl.bind("<Enter>", lambda _e, w=lbl: w.focus_set(), add="+")

        def column(widgets: list[tk.Widget], before=None, after=None) -> None:
            for i, w in enumerate(widgets):
                up = widgets[i - 1].focus_set if i else before
                down = widgets[i + 1].focus_set if i + 1 < len(widgets) else after
                if up:
                    w.bind("<Up>", lambda _e, f=up: (f(), "break")[1])
                if down:
                    w.bind("<Down>", lambda _e, f=down: (f(), "break")[1])

        column(heads, after=lambda: self._group_labels[self._current].focus_set())
        column(labels, before=heads[-1].focus_set if heads else None)
        for group, lbl in zip(groups, labels):
            lbl.bind("<FocusIn>", lambda _e, g=group: self._show(g))
            for key in ("<Right>", "<Return>", "<space>"):
                lbl.bind(key, lambda _e, g=group: (self._group_checks[g][0].focus_set(),
                                                   "break")[1])
            checks = self._group_checks[group]
            column(checks)
            for check in checks:
                check.bind("<Left>", lambda _e, w=lbl: (w.focus_set(), "break")[1])
                check.bind("<Return>", lambda _e, w=check: (w.invoke(), "break")[1])

    @staticmethod
    def _rule(parent: tk.Widget) -> None:
        tk.Frame(parent, background=theme.BORDER, height=1).pack(fill="x", pady=2)

    def _show(self, group: str) -> None:
        self._current = group
        self._group_frames[group].tkraise()
        for g, lbl in self._group_labels.items():
            lbl.configure(background=theme.ACCENT_DIM if g == group else theme.SURFACE_2)
        for g, checks in self._group_checks.items():   # Tab skips the hidden groups
            for check in checks:
                check.configure(takefocus=1 if g == group else 0)
        self._mark_groups()

    def _mark_groups(self) -> None:
        """Group names show how many of their picks are ticked."""
        ticked = Counter(features.PICKS[k].group for k, v in self.pick_vars.items() if v.get())
        for group, lbl in self._group_labels.items():
            n = ticked.get(group, 0)
            lbl.configure(text=f"{group}  ({n})" if n else group)
            if group != self._current:
                lbl.configure(foreground=theme.ACCENT if n else theme.TEXT)
            else:
                lbl.configure(foreground="#ffd9b3")

    def _changed(self) -> None:
        self._mark_groups()
        self.on_change()

    def _clear(self) -> None:
        for var in self.pick_vars.values():
            var.set(False)
        self._changed()
