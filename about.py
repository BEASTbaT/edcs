# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""The About window: version, licence, privacy, and the update-check switch.

The GPL asks an interactive program to show its copyright, that there is no
warranty, and where the licence is; the licence texts of everything bundled
into a build are viewable here offline. Automatic network use is described,
and the start-up update check can be turned off.
"""

from __future__ import annotations

import os
import sys
import tkinter as tk
import webbrowser
from tkinter import ttk
from typing import Callable

import dumpcache
import theme
import version

REPO_URL = f"https://github.com/{version.RELEASES_REPO}"
PRIVACY_URL = f"{REPO_URL}#privacy-policy"
SUPPORT_URL = "https://ko-fi.com/beastbat"

PRIVACY = ("EDCS sends the searches you make to Spansh, re-checks the systems in "
           "your last session when you reopen it, downloads Raven Colonial's public "
           "list of system nicknames and asks Raven about systems you select, re-checks "
           "the systems on your watchlist with both when EDCS starts (at most once an "
           "hour) and when you ask, and "
           "(if the option below is on) asks GitHub at start-up whether a newer "
           "version exists, and once after an update fetches what's new in it. It "
           "sends no personal data or game files, and has no analytics or tracking.")


def bundled(name: str) -> str:
    """Path of a file shipped with the app (inside a build, or the source tree)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def _read(name: str) -> str | None:
    try:
        with open(bundled(name), encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


def licence_text() -> str:
    parts = [_read("NOTICE"), _read("LICENSE")]
    text = "\n\n".join(p.strip() for p in parts if p)
    return text or f"See {REPO_URL}/blob/main/LICENSE"


def third_party_text() -> str:
    text = _read("THIRD-PARTY-LICENSES.txt")
    if text:
        return text
    try:   # running from source: build the list from what's installed
        import make_notices
        return make_notices.render()
    except Exception as exc:
        return f"Couldn't list third-party licences ({exc})."


def show_text(parent: tk.Misc, title: str, text: str) -> None:
    """A read-only, scrollable text window."""
    win = tk.Toplevel(parent)
    win.title(title)
    win.configure(bg=theme.BG)
    win.geometry("760x560")
    frame = ttk.Frame(win, padding=8)
    frame.pack(fill="both", expand=True)
    box = tk.Text(frame, wrap="word", bg=theme.SURFACE, fg=theme.TEXT,
                  insertbackground=theme.TEXT, relief="flat", padx=10, pady=8,
                  highlightthickness=0)
    bar = ttk.Scrollbar(frame, command=box.yview)
    box.configure(yscrollcommand=bar.set)
    bar.pack(side="right", fill="y")
    box.pack(side="left", fill="both", expand=True)
    box.insert("1.0", text)
    box.configure(state="disabled")
    win.bind("<Escape>", lambda _e: win.destroy())


class AboutDialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc, check_updates: bool,
                 on_check_updates: Callable[[bool], None],
                 on_check_now: Callable[[], None]) -> None:
        super().__init__(parent)
        self.title(f"About {version.APP_NAME}")
        self.configure(bg=theme.BG)
        self.resizable(False, False)
        self.transient(parent)
        card = ttk.Frame(self, style="Card.TFrame", padding=(20, 16, 20, 16))
        card.pack(fill="both", expand=True, padx=12, pady=12)

        def label(text: str, style: str = "Card.TLabel", pad: int = 0) -> None:
            ttk.Label(card, text=text, style=style, wraplength=460,
                      justify="left").pack(anchor="w", pady=(pad, 0))

        top = ttk.Frame(card, style="Card.TFrame")
        top.pack(anchor="w")
        self._logo = theme.picture(self, "logo.png")
        if self._logo:
            ttk.Label(top, image=self._logo, style="Card.TLabel").pack(side="left",
                                                                      padx=(0, 16))
        names = ttk.Frame(top, style="Card.TFrame")
        names.pack(side="left")
        ttk.Label(names, text=f"{version.APP_NAME} {version.VERSION}",
                  style="Card.TLabel", font=("TkDefaultFont", 14, "bold"),
                  foreground=theme.ACCENT).pack(anchor="w")
        ttk.Label(names, text=version.APP_FULL_NAME, style="CardMuted.TLabel").pack(anchor="w")
        label("Copyright (C) 2026 BEASTbaT", pad=10)
        label("EDCS is free software: you can redistribute it and/or modify it under "
              "the GNU General Public License, version 3 or (at your option) any later "
              "version. It comes with ABSOLUTELY NO WARRANTY.", "CardMuted.TLabel", 4)
        label("PRIVACY", "Section.TLabel", 12)
        label(PRIVACY, "CardMuted.TLabel", 2)

        self.check_var = tk.BooleanVar(value=check_updates)
        row = ttk.Frame(card, style="Card.TFrame")
        row.pack(anchor="w", fill="x", pady=(10, 0))
        ttk.Checkbutton(row, text="Check for updates when EDCS starts",
                        variable=self.check_var,
                        command=lambda: on_check_updates(self.check_var.get())
                        ).pack(side="left")
        ttk.Button(row, text="Check now", style="Small.TButton",
                   command=on_check_now).pack(side="left", padx=(12, 0))

        cache_row = ttk.Frame(card, style="Card.TFrame")
        cache_row.pack(anchor="w", fill="x", pady=(10, 0))
        self.cache_var = tk.StringVar()
        ttk.Label(cache_row, textvariable=self.cache_var,
                  style="CardMuted.TLabel").pack(side="left")
        ttk.Button(cache_row, text="Clear cache", style="Small.TButton",
                   command=self._clear_cache).pack(side="left", padx=(12, 0))
        self._show_cache()

        links = ttk.Frame(card, style="Card.TFrame")
        links.pack(anchor="w", pady=(14, 0))
        for text, action in (
                ("Source code", lambda: webbrowser.open(REPO_URL)),
                ("Licence", lambda: show_text(self, "EDCS licence", licence_text())),
                ("Third-party licences",
                 lambda: show_text(self, "Third-party licences", third_party_text())),
                ("Privacy policy", lambda: webbrowser.open(PRIVACY_URL))):
            ttk.Button(links, text=text, style="Small.TButton",
                       command=action).pack(side="left", padx=(0, 6))
        self._cup = theme.picture(self, "kofi.png")
        ttk.Button(links, text="Support EDCS", style="SmallAccent.TButton",
                   image=self._cup or "", compound="left",
                   command=lambda: webbrowser.open(SUPPORT_URL)).pack(side="left")

        label("Elite Dangerous is a trademark of Frontier Developments plc. EDCS is a "
              "fan-made tool and isn't affiliated with or endorsed by Frontier "
              "Developments.", "CardMuted.TLabel", 14)
        ttk.Button(card, text="Close", command=self.destroy).pack(anchor="e", pady=(14, 0))
        self.bind("<Escape>", lambda _e: self.destroy())

    def _show_cache(self) -> None:
        count, size = dumpcache.stats()
        pages = dumpcache.search_pages()
        cap = dumpcache.MAX_BYTES // (1024 * 1024)
        searches = (f" and {pages:,} search result page{'s' if pages != 1 else ''} "
                    "from the last day" if pages else "")
        self.cache_var.set(f"Data cache: {count:,} systems{searches}, "
                           f"{size / (1024 * 1024):.1f} MB (kept under {cap} MB)")

    def _clear_cache(self) -> None:
        dumpcache.clear()
        self._show_cache()
