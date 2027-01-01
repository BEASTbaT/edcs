# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Plain-language explanations for network failures.

A raw "ConnectionError: ('Connection aborted.', PermissionError(13, ...))"
means nothing to most users. The common causes each get a short summary
and a next step; the technical text is kept as a detail line for bug
reports.
"""

from __future__ import annotations

import sys

import requests

# WSAEACCES: Windows refuses the socket, almost always a firewall or
# antivirus rule against this program. Python reports it as errno 13.
_BLOCKED_WINERRORS = {10013}


def _chain(exc: BaseException):
    """The exception and everything wrapped inside it: causes, contexts,
    args, and urllib3's ``reason``."""
    seen: set[int] = set()
    todo: list[object] = [exc]
    while todo:
        e = todo.pop()
        if not isinstance(e, BaseException) or id(e) in seen:
            continue
        seen.add(id(e))
        yield e
        todo.extend([e.__cause__, e.__context__, getattr(e, "reason", None), *e.args])


def _blocked(exc: BaseException) -> bool:
    for e in _chain(exc):
        if getattr(e, "winerror", None) in _BLOCKED_WINERRORS:
            return True
        if isinstance(e, PermissionError):
            return True
    return False


def explain(exc: BaseException, what: str = "Spansh") -> tuple[str, str]:
    """(summary, advice) for a failure while talking to ``what``. Advice is
    empty when there's nothing useful to suggest."""
    if isinstance(exc, requests.ConnectionError) and _blocked(exc):
        system = "Windows" if sys.platform == "win32" else "Your system"
        where = ("Windows Security > Firewall & network protection > Allow an app "
                 "through firewall, or your antivirus's blocked or quarantined list"
                 if sys.platform == "win32" else "your firewall or security software")
        return (f"{system} blocked EDCS from connecting to {what}.",
                "A firewall or antivirus is most likely stopping it. Allow EDCS in "
                f"{where}, then try again.")
    if isinstance(exc, requests.Timeout):
        return (f"{what} didn't answer in time.",
                "It may be busy. Try again in a minute.")
    if isinstance(exc, requests.ConnectionError):
        return (f"Couldn't reach {what}.",
                "Check your internet connection and try again. If other sites work, "
                f"{what} may be down for a moment.")
    return (f"{type(exc).__name__}: {exc}", "")


def message(exc: BaseException, what: str = "Spansh") -> str:
    """A dialog message: the explanation, then the technical details."""
    summary, advice = explain(exc, what)
    if not advice:
        return summary
    return f"{summary} {advice}\n\nDetails: {type(exc).__name__}: {exc}"


def short(exc: BaseException, what: str = "Spansh") -> str:
    """One line for the status bar."""
    return explain(exc, what)[0]
