# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Collect the licences of everything bundled into a release build.

The Windows exe and the Linux AppImage carry Python, Tcl/Tk and a few
Python packages. Their licences ask for the licence text to travel with the
binary, so the build runs this, bundles the result, and the app shows it
under About > Third-party licences. Run it with the same Python that builds
the release, so the versions match:

    python tools/make_notices.py build/THIRD-PARTY-LICENSES.txt
"""

from __future__ import annotations

import os
import sys
import sysconfig
from importlib import metadata

# Python packages inside the builds: requests and what it pulls in, plus the
# PyInstaller bootloader that starts the program.
PACKAGES = ("requests", "urllib3", "idna", "charset-normalizer", "certifi", "pyinstaller")
LICENCE_WORDS = ("LICENSE", "LICENCE", "COPYING", "NOTICE")
RULE = "=" * 78


def _section(title: str, body: str) -> str:
    return f"{RULE}\n{title}\n{RULE}\n\n{body.strip()}\n\n"


def _read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


def _python() -> str:
    for base in (sys.base_prefix, sysconfig.get_paths().get("stdlib", "")):
        text = _read(os.path.join(base, "LICENSE.txt"))
        if text:
            return text
    return ("Python Software Foundation License Version 2.\n"
            "https://docs.python.org/3/license.html")


def _tcl_tk() -> str:
    """Tcl and Tk ask for their licence to be included verbatim; the texts
    are kept in licenses/ so every build carries them."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    parts = []
    for name in ("Tcl", "Tk"):
        text = _read(os.path.join(root, "licenses", f"{name.lower()}-license.terms"))
        parts.append(f"--- {name} ---\n{(text or '').strip()}")
    return "\n\n".join(parts)


def _package(name: str) -> tuple[str, str] | None:
    try:
        dist = metadata.distribution(name)
    except metadata.PackageNotFoundError:
        return None
    meta = dist.metadata
    licence = meta.get("License-Expression") or meta.get("License") or ""
    if len(licence) > 80:   # some packages paste the whole text in here
        licence = ""
    texts = []
    for f in dist.files or ():
        if any(w in f.name.upper() for w in LICENCE_WORDS):
            text = _read(str(dist.locate_file(f)))
            if text:
                texts.append(f"--- {f.name} ---\n{text.strip()}")
    urls = {}
    for entry in meta.get_all("Project-URL") or ():
        label, _, url = entry.partition(",")
        urls[label.strip().lower()] = url.strip()
    home = meta.get("Home-page") or next(
        (urls[k] for k in ("homepage", "source", "source code", "repository", "code")
         if k in urls), "")
    head = f"{dist.metadata['Name']} {dist.version}"
    if licence:
        head += f" ({licence})"
    body = "\n\n".join(texts) or f"Licence: {licence or 'see the project'}\n{home}"
    if home and texts:
        body = f"{home}\n\n{body}"
    return head, body


def render() -> str:
    out = [
        "Third-party software in EDCS builds\n\n"
        "EDCS itself is licensed under the GNU GPL version 3 or later (see LICENSE\n"
        "and NOTICE). The builds also contain the following software, each under\n"
        "its own licence.\n\n",
        _section(f"Python {sys.version.split()[0]}", _python()),
        _section("Tcl/Tk", _tcl_tk()),
    ]
    for name in PACKAGES:
        found = _package(name)
        if found:
            out.append(_section(*found))
    return "".join(out)


def main() -> None:
    path = sys.argv[1] if len(sys.argv) > 1 else "build/THIRD-PARTY-LICENSES.txt"
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(render())
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
