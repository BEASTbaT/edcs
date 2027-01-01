# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Release notes, shown readably: the update prompt and "What's new".

Release notes are written in the Markdown GitHub shows on the release page.
This draws the parts release notes use: headings (#, ##, ###), bullets (-
or *), paragraphs, **bold**, `code` and [links](https://...). Anything else
shows as plain text, so a note never goes missing.
"""

from __future__ import annotations

import re
import tkinter as tk
import webbrowser
from tkinter import ttk

import theme

_INLINE = re.compile(r"\*\*(.+?)\*\*|`([^`]+)`|\[([^\]]+)\]\((https?://[^)\s]+)\)")
_COMMENT = re.compile(r"<!--.*?-->", re.S)


def parse(markdown: str) -> list[tuple[str, str]]:
    """The notes as blocks: (kind, text), kind being h1, h2, h3, bullet or
    para. Lines of a paragraph are joined; blank lines end blocks."""
    blocks: list[tuple[str, str]] = []
    para: list[str] = []

    def flush() -> None:
        if para:
            blocks.append(("para", " ".join(para)))
            para.clear()

    for raw in _COMMENT.sub("", markdown).replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        heading = re.match(r"(#{1,3})\s+(.*)", line)
        bullet = re.match(r"[-*•]\s+(.*)", line)
        if not line:
            flush()
        elif heading:
            flush()
            blocks.append((f"h{len(heading.group(1))}", heading.group(2).strip()))
        elif bullet:
            flush()
            blocks.append(("bullet", bullet.group(1)))
        elif re.fullmatch(r"-{3,}|\*{3,}", line):
            flush()
        elif blocks and blocks[-1][0] == "bullet" and raw[:1] in (" ", "\t"):
            blocks[-1] = ("bullet", f"{blocks[-1][1]} {line}")   # wrapped bullet
        else:
            para.append(line)
    flush()
    return blocks


def spans(text: str) -> list[tuple[str, str, str]]:
    """Inline pieces of a block: (text, style, link) with style "", bold or
    code, and link the URL for a link."""
    out, pos = [], 0
    for m in _INLINE.finditer(text):
        if m.start() > pos:
            out.append((text[pos:m.start()], "", ""))
        if m.group(1):
            out.append((m.group(1), "bold", ""))
        elif m.group(2):
            out.append((m.group(2), "code", ""))
        else:
            out.append((m.group(3), "link", m.group(4)))
        pos = m.end()
    if pos < len(text):
        out.append((text[pos:], "", ""))
    return out


def render(text: tk.Text, markdown: str, fonts: theme.Fonts) -> None:
    """Fill a Text widget with formatted notes and make it read-only."""
    text.configure(state="normal")
    text.delete("1.0", "end")
    text.tag_configure("h1", font=fonts.title, spacing1=4, spacing3=8)
    text.tag_configure("h2", font=fonts.heading, foreground=theme.ACCENT,
                       spacing1=12, spacing3=4)
    text.tag_configure("h3", font=fonts.bold, spacing1=10, spacing3=2)
    text.tag_configure("para", spacing1=2, spacing3=6)
    indent = fonts.base.measure("•") + 18          # wrapped lines line up with the text
    text.tag_configure("bullet", lmargin1=8, lmargin2=8 + indent, spacing1=1, spacing3=3,
                       tabs=(8 + indent,))
    text.tag_configure("bold", font=fonts.bold)
    text.tag_configure("code", font=fonts.mono, foreground=theme.MUTED)
    text.tag_configure("link", foreground=theme.INFO, underline=True)
    text.tag_bind("link", "<Enter>", lambda _e: text.configure(cursor="hand2"))
    text.tag_bind("link", "<Leave>", lambda _e: text.configure(cursor=""))
    for n, (kind, body) in enumerate(parse(markdown)):
        if n:
            text.insert("end", "\n")
        if kind == "bullet":
            text.insert("end", "•\t", ("bullet",))
        for piece, style, url in spans(body):
            tags = (kind, style) if style else (kind,)
            if url:
                tag = f"url{text.index('end')}"
                text.tag_bind(tag, "<Button-1>", lambda _e, u=url: webbrowser.open(u))
                tags += (tag,)
            text.insert("end", piece, tags)
    text.configure(state="disabled")


class NotesDialog(tk.Toplevel):
    """A window showing release notes with a row of buttons. ``buttons`` is
    [(label, value, primary)]; ``choice`` is the value clicked (None if
    closed). Modal when ``wait`` is true."""

    def __init__(self, parent: tk.Misc, title: str, subtitle: str, notes: str,
                 fonts: theme.Fonts, buttons: list[tuple[str, str, bool]],
                 wait: bool = True) -> None:
        super().__init__(parent)
        self.choice: str | None = None
        self.title(title)
        self.configure(background=theme.BG)
        self.transient(parent)
        self.minsize(460, 300)
        card = ttk.Frame(self, style="Card.TFrame", padding=18)
        card.pack(fill="both", expand=True, padx=10, pady=10)
        ttk.Label(card, text=title, style="Card.TLabel", font=fonts.title).pack(anchor="w")
        if subtitle:
            ttk.Label(card, text=subtitle, style="CardMuted.TLabel").pack(anchor="w",
                                                                          pady=(2, 10))
        body = ttk.Frame(card, style="Card.TFrame")
        body.pack(fill="both", expand=True)
        self.text = tk.Text(body, wrap="word", width=68, height=18, relief="flat",
                            borderwidth=0, highlightthickness=0, padx=4, pady=4,
                            background=theme.SURFACE, foreground=theme.TEXT,
                            font=fonts.base, cursor="")
        bar = ttk.Scrollbar(body, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=bar.set)
        self.text.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        render(self.text, notes or "No release notes.", fonts)
        row = ttk.Frame(card, style="Card.TFrame")
        row.pack(fill="x", pady=(14, 0))
        for label, value, primary in reversed(buttons):
            ttk.Button(row, text=label, style="Accent.TButton" if primary else "TButton",
                       command=lambda v=value: self._pick(v)).pack(side="right",
                                                                   padx=(8, 0))
        self.bind("<Escape>", lambda _e: self._pick(None))
        self.protocol("WM_DELETE_WINDOW", lambda: self._pick(None))
        self.update_idletasks()
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - self.winfo_width()) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - self.winfo_height()) // 3)
        self.geometry(f"+{x}+{y}")
        if wait:
            self.grab_set()
            self.wait_window()

    def _pick(self, value: str | None) -> None:
        self.choice = value
        self.destroy()
