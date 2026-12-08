# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Seconds-left estimate for a multi-step search.

A search runs in phases (search pages, full records, re-check, routes...).
Each phase has a rate in seconds per unit of work. The phase in progress is
estimated from its own measured pace once it has made some progress; the
phases still to come use the rate learned from earlier searches (or a
default the first time). Learned rates are kept between runs.
"""

from __future__ import annotations

import json
import os
import time

# Seconds per unit of work, used until a phase has been timed on this machine.
DEFAULT_RATES = {
    "lookup": 1.5,       # one system looked up by name
    "picks": 1.0,        # per body-search request for must-have picks
    "search": 0.03,      # per candidate found (a 100-hit page takes ~1.4 s)
    "names": 1.5,        # per batch of up to 100 names
    "dumps": 0.2,        # per full system record, 4 at a time
    "recheck": 0.2,      # per live claim check, 4 at a time
    "routes": 1.5,       # per planned bridge route
    "bridgecheck": 0.2,  # per bridge system re-checked
}

PHASE_LABELS = {
    "lookup": "Looking up the system",
    "picks": "Finding systems with your must-haves",
    "search": "Searching Spansh",
    "names": "Looking up claim systems",
    "dumps": "Fetching full system data",
    "recheck": "Checking for fresh claims",
    "routes": "Planning bridge routes",
    "bridgecheck": "Checking bridges for fresh claims",
}

_MIN_ELAPSED = 0.8   # don't trust a phase's own pace before this
_LEARN = 0.5         # weight of the newest measurement when learning a rate


class Estimator:
    def __init__(self, rates: dict[str, float] | None = None) -> None:
        self.rates = dict(DEFAULT_RATES)
        if rates:
            self.rates.update({k: float(v) for k, v in rates.items()
                               if k in DEFAULT_RATES and float(v) > 0})
        self.plan: list[list] = []        # [key, expected units] still to come
        self.key: str | None = None
        self.total = 0.0
        self.done = 0.0
        self.started = 0.0

    # --------------------------------------------------------- lifecycle --
    def start(self, plan: list[tuple[str, float]], now: float | None = None) -> None:
        self.plan = [[k, float(u)] for k, u in plan]
        self.key = None
        if self.plan:
            self.begin(self.plan[0][0], self.plan[0][1], now)

    def begin(self, key: str, total: float, now: float | None = None) -> None:
        """Enter phase ``key`` with ``total`` units. Phases listed before it
        in the plan are treated as finished (some get skipped)."""
        now = time.monotonic() if now is None else now
        self._learn(now)
        keys = [k for k, _u in self.plan]
        if key in keys:
            self.plan = self.plan[keys.index(key) + 1:]
        self.key, self.total, self.done, self.started = key, float(total), 0.0, now

    def progress(self, done: float, total: float | None = None) -> None:
        self.done = float(done)
        if total:
            self.total = float(total)

    def expect(self, key: str, units: float) -> None:
        """Revise the expected size of a phase still to come."""
        for item in self.plan:
            if item[0] == key:
                item[1] = float(units)

    def finish(self, now: float | None = None) -> dict[str, float]:
        self._learn(time.monotonic() if now is None else now)
        self.key, self.plan = None, []
        return dict(self.rates)

    def _learn(self, now: float) -> None:
        if self.key and self.done > 0 and self.done >= self.total * 0.5:
            measured = (now - self.started) / self.done
            old = self.rates.get(self.key, measured)
            self.rates[self.key] = old + _LEARN * (measured - old)

    # ---------------------------------------------------------- estimate --
    def remaining(self, now: float | None = None) -> float | None:
        if self.key is None:
            return None
        now = time.monotonic() if now is None else now
        elapsed = now - self.started
        rate = self.rates.get(self.key, 1.0)
        left_units = max(self.total - self.done, 0.0)
        if self.done > 0 and elapsed >= _MIN_ELAPSED:
            current = elapsed / self.done * left_units
        else:
            current = max(self.total * rate - elapsed, 0.0)
        future = sum(u * self.rates.get(k, 1.0) for k, u in self.plan)
        return current + future

    @property
    def label(self) -> str:
        return PHASE_LABELS.get(self.key or "", "Working")


def describe(seconds: float | None) -> str:
    if seconds is None:
        return "estimating time…"
    if seconds < 3:
        return "almost done"
    if seconds < 90:
        return f"about {round(seconds)} s left"
    return f"about {round(seconds / 60)} min left"


def load_rates(path: str) -> dict[str, float]:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return {k: float(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def save_rates(path: str, rates: dict[str, float]) -> None:
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(rates, fh)
        os.replace(tmp, path)
    except OSError:
        pass
