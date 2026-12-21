# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Results table as text to paste into a chat, and as CSV for spreadsheets.

The app hands over the visible columns exactly as the table shows them, so
both always match what the player is looking at. Things the table shows
with symbols or styling (the flag and Raven marks, italic estimates) come
out as words in a Notes column, since neither a chat nor a spreadsheet
carries them.
"""
from __future__ import annotations

import csv
import io
import re

import bridging
import features
import purposes

# Shown in the table when there's nothing or it isn't known; left out of
# the chat text, which is long enough already.
EMPTY = ("", "—", "?")
NOTES = "Notes"


def nice_label(heading: str) -> str:
    """Table headings are in capitals: "DIST LY" -> "Dist LY"."""
    text = heading[:1] + heading[1:].lower()
    return re.sub(r"\b(ly|ls)\b", lambda m: m.group(1).upper(), text)


def as_text(headings: list[str], rows: list[list[str]], notes: list[list[str]],
            name_col: int) -> str:
    """One system per paragraph: its name, then the rest on one line."""
    blocks = []
    for row, row_notes in zip(rows, notes):
        parts = [f"{nice_label(h)}: {v}" for i, (h, v) in enumerate(zip(headings, row))
                 if i != name_col and str(v).strip() not in EMPTY]
        if row_notes:
            parts.append(f"{NOTES}: {'; '.join(row_notes)}")
        # Cells already use "·" inside them, so fields are split by "|".
        blocks.append(f"{row[name_col]}\n{' | '.join(parts)}")
    return "\n\n".join(blocks) + "\n"


def route_steps(plan: bridging.BridgePlan, target: str) -> str:
    """Every step of a planned bridge route, for copying and exporting:
    start → each bridge (jump to it, bridge score) → target (last jump)."""
    start = plan.anchor_name + (" ◇" if plan.anchor_pretend else "")
    parts = [start] if plan.anchor_name else []
    parts += [f"{b.name} ({b.hop_ly:.1f} LY, bridge {b.score:.1f}/10)"
              for b in plan.bridges]
    parts.append(f"{target} ({plan.final_hop_ly:.1f} LY)")
    return " → ".join(parts)


def _cell(value) -> str:
    """Keep spreadsheets from running a cell as a formula. System names come
    from public data, so one starting with = must stay text."""
    text = str(value)
    if text[:1] in ("=", "+", "@") or (text[:1] == "-" and not _is_number(text)):
        return "'" + text
    return text


def _is_number(text: str) -> bool:
    try:
        float(text.replace(",", ""))
        return True
    except ValueError:
        return False


MODES = {"direct": "Direct claims", "bridge": "Bridge targets", "target": "Targeted"}


def settings_rows(query: dict, summary: str = "", searched: str = "",
                  exported: str = "", app_version: str = "") -> list[tuple[str, str]]:
    """The search that produced the list, as the controls name it. Only the
    settings the search used: a targeted search ignores the area ones."""
    mode = query.get("mode", "direct")
    rows = [("Exported by", f"EDCS {app_version}".strip()),
            ("Exported", exported), ("Searched", searched),
            ("Search", MODES.get(mode, mode))]
    anchor = (query.get("anchor") or {}).get("name", "")
    if mode == "target":
        rows.append(("System", query.get("target", "")))
        if anchor:
            rows.append(("Treated as colonised", f"{anchor} (marked ◇)"))
    else:
        rows += [("Reference system", query.get("reference", "")),
                 ("Treated as colonised", "Yes (marked ◇)" if anchor else "No"),
                 ("Radius LY", query.get("radius", "")),
                 ("Bodies", f"{query.get('min_bodies', '')} – {query.get('max_bodies', '')}"),
                 ("Candidates", query.get("candidates", ""))]
    if mode in ("bridge", "target"):
        rows.append(("Max bridges", query.get("max_bridges", "")))
    key = query.get("purpose", purposes.NONE_KEY)
    purpose = purposes.PURPOSES.get(key)
    rows.append(("System purpose", purpose.name if purpose else "None (general meta)"))
    if purpose and mode != "target":
        rows.append(("Hide systems that don't fit", "Yes" if query.get("hide_unfit") else "No"))
    if mode != "target":
        picks = [features.PICKS[k].label for k in query.get("picks") or []
                 if k in features.PICKS]
        any_one = query.get("picks_match") == "any" and len(picks) > 1
        rows.append(("Must have", ("Any one of: " if any_one else "") + "; ".join(picks)
                     or "Anything"))
    rows.append(("Results", " ".join(summary.split())))  # the app pads its dots
    return [(k, str(v)) for k, v in rows if str(v).strip()]


def as_csv(headings: list[str], rows: list[list[str]], notes: list[list[str]],
           settings: list[tuple[str, str]] = ()) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    # The search settings sit above the table, a blank row between, so a
    # file opened weeks later still says what it's a list of.
    for name, value in settings:
        writer.writerow([name, _cell(value)])
    if settings:
        writer.writerow([])
    writer.writerow([nice_label(h) for h in headings] + [NOTES])
    for row, row_notes in zip(rows, notes):
        writer.writerow([_cell(v) for v in row] + [_cell("; ".join(row_notes))])
    return out.getvalue()


def write_csv(path: str, headings: list[str], rows: list[list[str]],
              notes: list[list[str]], settings: list[tuple[str, str]] = ()) -> None:
    # The byte-order mark tells Excel the file is UTF-8, so ✓, ≥ and accented
    # system names don't come out garbled.
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        f.write(as_csv(headings, rows, notes, settings))


def file_name(parts: list[str]) -> str:
    """A default file name from the search, safe on Windows and Linux."""
    text = " ".join(p for p in parts if p)
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", text).strip(" .")
    return (text or "EDCS results") + ".csv"
