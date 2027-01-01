# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Dark HUD-style theme for the ttk widgets: near-black panels, one orange
accent, and colour reserved for meaning (good / warn / bad / info)."""

from __future__ import annotations

import os
import sys
import tkinter as tk
from dataclasses import dataclass
from tkinter import font as tkfont
from tkinter import ttk

BG = "#0e1014"          # window
SURFACE = "#161920"     # cards, table
SURFACE_2 = "#1e222b"   # inputs, headings, buttons
HOVER = "#272c37"
BORDER = "#2b303b"
TEXT = "#e4e6eb"
MUTED = "#8a92a0"
FAINT = "#5c6370"
ACCENT = "#ff8a1f"      # orange
ACCENT_HOVER = "#ffa24d"
ACCENT_DIM = "#5c3510"  # menu highlight, text selection
SELECT_ROW = "#2a3d57"  # selected table row: blue, apart from the orange of top 3
ON_ACCENT = "#141414"
GOOD = "#4cc38a"
WARN = "#f2c14e"
BAD = "#ef5f5f"
INFO = "#4fb3ff"
STRIPE_A = "#161920"
STRIPE_B = "#1a1e26"


def quality_colour(score: float, out_of: float = 10.0) -> str:
    """Green / amber / red for a 0..out_of quality score."""
    frac = score / out_of if out_of else 0.0
    return GOOD if frac >= 0.7 else WARN if frac >= 0.4 else BAD


@dataclass
class Fonts:
    base: tkfont.Font
    small: tkfont.Font
    bold: tkfont.Font
    italic: tkfont.Font
    heading: tkfont.Font
    title: tkfont.Font
    big: tkfont.Font
    mono: tkfont.Font


def _pick(available: set[str], preferred: list[str], fallback: str) -> str:
    return next((f for f in preferred if f in available), fallback)


def picture(master, name: str) -> tk.PhotoImage | None:
    """A picture from the assets folder, or None if it can't be read: the app
    works without it. Keep a reference, or Tk drops it."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    try:
        return tk.PhotoImage(master=master, file=os.path.join(base, "assets", name))
    except tk.TclError:
        return None


def apply(root: tk.Tk) -> Fonts:
    available = set(tkfont.families(root))
    ui = _pick(available, ["Segoe UI", "Inter", "Noto Sans", "Cantarell",
                           "DejaVu Sans"], "TkDefaultFont")
    mono = _pick(available, ["Cascadia Mono", "JetBrains Mono", "Consolas",
                             "Noto Sans Mono", "DejaVu Sans Mono"], "TkFixedFont")

    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        tkfont.nametofont(name).configure(family=ui, size=10)
    fonts = Fonts(
        base=tkfont.Font(root, family=ui, size=10),
        small=tkfont.Font(root, family=ui, size=9),
        bold=tkfont.Font(root, family=ui, size=10, weight="bold"),
        italic=tkfont.Font(root, family=ui, size=10, slant="italic"),
        heading=tkfont.Font(root, family=ui, size=9, weight="bold"),
        title=tkfont.Font(root, family=ui, size=16, weight="bold"),
        big=tkfont.Font(root, family=ui, size=13, weight="bold"),
        mono=tkfont.Font(root, family=mono, size=10),
    )

    root.configure(background=BG)
    root.option_add("*TCombobox*Listbox.background", SURFACE_2)

    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure(".", background=BG, foreground=TEXT, fieldbackground=SURFACE_2,
                 bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER,
                 troughcolor=SURFACE, focuscolor=ACCENT, selectbackground=ACCENT_DIM,
                 selectforeground=TEXT, insertcolor=TEXT, font=fonts.base)

    st.configure("TFrame", background=BG)
    st.configure("Card.TFrame", background=SURFACE)
    st.configure("TLabel", background=BG, foreground=TEXT)
    st.configure("Card.TLabel", background=SURFACE)
    st.configure("Muted.TLabel", background=BG, foreground=MUTED)
    st.configure("Warn.TLabel", background=BG, foreground=ACCENT)
    st.configure("CardMuted.TLabel", background=SURFACE, foreground=MUTED)
    st.configure("CardTitle.TLabel", background=SURFACE, foreground=TEXT, font=fonts.title)
    st.configure("CardShout.TLabel", background=SURFACE, foreground=ACCENT, font=fonts.bold)
    st.configure("Section.TLabel", background=SURFACE, foreground=FAINT, font=fonts.heading)
    st.configure("Title.TLabel", background=BG, foreground=ACCENT, font=fonts.title)
    st.configure("Status.TLabel", background=SURFACE_2, foreground=MUTED)
    st.configure("Status.TFrame", background=SURFACE_2)

    for widget in ("TEntry", "TSpinbox"):
        st.configure(widget, fieldbackground=SURFACE_2, foreground=TEXT,
                     bordercolor=BORDER, lightcolor=SURFACE_2, darkcolor=SURFACE_2,
                     insertcolor=TEXT, arrowcolor=MUTED, background=SURFACE_2,
                     padding=(6, 3))
        st.map(widget,
               bordercolor=[("focus", ACCENT)],
               lightcolor=[("focus", ACCENT)],
               fieldbackground=[("disabled", SURFACE)],
               foreground=[("disabled", FAINT)],
               arrowcolor=[("disabled", FAINT), ("active", ACCENT)])

    st.configure("TButton", background=SURFACE_2, foreground=TEXT, bordercolor=BORDER,
                 lightcolor=SURFACE_2, darkcolor=SURFACE_2, padding=(12, 5),
                 focusthickness=0)
    st.map("TButton",
           background=[("disabled", SURFACE), ("pressed", BORDER), ("active", HOVER)],
           foreground=[("disabled", FAINT)],
           bordercolor=[("active", ACCENT)])
    st.configure("Accent.TButton", background=ACCENT, foreground=ON_ACCENT,
                 bordercolor=ACCENT, lightcolor=ACCENT, darkcolor=ACCENT,
                 font=fonts.bold, padding=(20, 5))
    st.map("Accent.TButton",
           background=[("disabled", ACCENT_DIM), ("pressed", ACCENT), ("active", ACCENT_HOVER)],
           foreground=[("disabled", MUTED)],
           bordercolor=[("disabled", ACCENT_DIM)])
    st.configure("Small.TButton", font=fonts.small, padding=(9, 3))
    # A small button asking for attention (the Watchlist has news).
    st.configure("SmallAccent.TButton", background=ACCENT, foreground=ON_ACCENT,
                 bordercolor=ACCENT, lightcolor=ACCENT, darkcolor=ACCENT,
                 font=fonts.small, padding=(9, 3))
    st.map("SmallAccent.TButton",
           background=[("pressed", ACCENT), ("active", ACCENT_HOVER)])
    st.configure("Copy.TButton", font=fonts.small, padding=(6, 0), background=SURFACE,
                 lightcolor=SURFACE, darkcolor=SURFACE, foreground=MUTED)
    st.map("Copy.TButton", foreground=[("active", ACCENT)])
    st.configure("Small.TMenubutton", font=fonts.small, padding=(9, 3), background=SURFACE_2,
                 foreground=TEXT, bordercolor=BORDER, lightcolor=SURFACE_2,
                 darkcolor=SURFACE_2, arrowcolor=ACCENT)
    st.map("Small.TMenubutton", background=[("active", HOVER)],
           bordercolor=[("active", ACCENT)])

    st.configure("TCombobox", fieldbackground=SURFACE_2, background=SURFACE_2,
                 foreground=TEXT, arrowcolor=ACCENT, bordercolor=BORDER,
                 lightcolor=SURFACE_2, darkcolor=SURFACE_2, padding=(6, 3),
                 selectbackground=SURFACE_2, selectforeground=TEXT)
    st.map("TCombobox",
           fieldbackground=[("readonly", SURFACE_2)],
           foreground=[("readonly", TEXT)],
           selectbackground=[("readonly", SURFACE_2)],
           selectforeground=[("readonly", TEXT)],
           bordercolor=[("focus", ACCENT), ("hover", ACCENT)],
           background=[("active", HOVER)])
    # The dropdown list is a classic Tk listbox, styled through the option db.
    root.option_add("*TCombobox*Listbox.background", SURFACE_2)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT_DIM)
    root.option_add("*TCombobox*Listbox.selectForeground", "#ffd9b3")
    root.option_add("*TCombobox*Listbox.font", fonts.base)
    root.option_add("*TCombobox*Listbox.borderWidth", 0)

    for widget in ("TCheckbutton", "TRadiobutton"):
        st.configure(widget, background=SURFACE, foreground=TEXT,
                     indicatorbackground=SURFACE_2, indicatorforeground=ACCENT,
                     upperbordercolor=BORDER, lowerbordercolor=BORDER, focusthickness=0)
        st.map(widget,
               background=[("active", SURFACE)],
               indicatorbackground=[("selected", SURFACE_2), ("active", HOVER)])

    # A small option sitting on a field's label line.
    st.configure("Small.TCheckbutton", font=fonts.small, foreground=MUTED)
    st.map("Small.TCheckbutton", foreground=[("disabled", FAINT), ("selected", ACCENT)])

    # Segmented mode switch built from the Toolbutton layout.
    st.layout("Segment.TRadiobutton", st.layout("Toolbutton"))
    st.configure("Segment.TRadiobutton", background=SURFACE_2, foreground=MUTED,
                 font=fonts.heading, padding=(16, 7), anchor="center",
                 bordercolor=BORDER, lightcolor=SURFACE_2, darkcolor=SURFACE_2)
    st.map("Segment.TRadiobutton",
           background=[("selected", ACCENT), ("active", HOVER)],
           foreground=[("selected", ON_ACCENT), ("active", TEXT)],
           bordercolor=[("selected", ACCENT)])

    linespace = fonts.base.metrics("linespace")
    st.configure("Treeview", background=SURFACE, fieldbackground=SURFACE,
                 foreground=TEXT, bordercolor=BORDER, lightcolor=SURFACE,
                 darkcolor=SURFACE, rowheight=linespace + 10)
    st.map("Treeview",
           background=[("selected", SELECT_ROW)],
           foreground=[("selected", "#e6f0ff")])
    st.configure("Treeview.Heading", background=SURFACE_2, foreground=MUTED,
                 font=fonts.heading, bordercolor=BORDER, lightcolor=SURFACE_2,
                 darkcolor=SURFACE_2, relief="flat", padding=(6, 6))
    st.map("Treeview.Heading",
           background=[("active", HOVER)], foreground=[("active", ACCENT)])

    for orient in ("Vertical", "Horizontal"):
        st.configure(f"{orient}.TScrollbar", background=SURFACE_2, troughcolor=SURFACE,
                     bordercolor=SURFACE, lightcolor=SURFACE_2, darkcolor=SURFACE_2,
                     arrowcolor=MUTED, gripcount=0)
        st.map(f"{orient}.TScrollbar", background=[("active", HOVER)],
               arrowcolor=[("active", ACCENT)])

    st.configure("Accent.Horizontal.TProgressbar", background=ACCENT, troughcolor=BG,
                 bordercolor=SURFACE_2, lightcolor=ACCENT, darkcolor=ACCENT, thickness=6)
    st.configure("TPanedwindow", background=BG)
    st.configure("Sash", sashthickness=8, gripcount=0, background=BG,
                 lightcolor=BG, bordercolor=BG)
    return fonts
