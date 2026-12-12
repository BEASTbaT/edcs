# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Offline tests for the Raven Colonial nickname list and its traffic rules.

Run from the project root:  python3 -m unittest discover tests
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import requests  # noqa: E402

import raven  # noqa: E402

DAY = 86400
LIST = [{"id64": 1, "name": "Alpha", "nickname": "Home Base", "pos": [0, 0, 0]},
        {"id64": 2, "name": "Beta", "nickname": "Beta"},          # same as name
        {"id64": 3, "name": "Gamma", "nickname": "  "},            # blank
        {"id64": "x", "name": "Bad", "nickname": "Bad id"},
        {"id64": 4, "name": "Delta", "nickname": "D" * 200}]


def response(status=200, body=LIST):
    r = mock.Mock(status_code=status)
    r.json.return_value = body
    return r


class RavenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {"XDG_CONFIG_HOME": self.tmp.name, "APPDATA": self.tmp.name}
        self.env = mock.patch.dict(os.environ, env)
        self.env.start()
        raven._install({})

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_parse(self):
        got = raven.parse(LIST)
        self.assertEqual(got["1"], "Home Base")
        self.assertNotIn("2", got)
        self.assertNotIn("3", got)
        self.assertEqual(len(got["4"]), raven.MAX_LEN)
        self.assertEqual(raven.parse({"not": "a list"}), {})

    def test_downloads_once_then_waits_two_days(self):
        with mock.patch.object(raven.requests, "get", return_value=response()) as get:
            self.assertTrue(raven.refresh_if_stale(now=1000 * DAY))
            self.assertEqual(raven.nickname(1), "Home Base")
            self.assertIsNone(raven.nickname(2))
            # Within two days: no request at all, even across restarts.
            raven._install({})
            raven.load_cached()
            self.assertEqual(raven.nickname(1), "Home Base")
            self.assertFalse(raven.refresh_if_stale(now=1001.9 * DAY))
            self.assertEqual(get.call_count, 1)
            self.assertTrue(raven.refresh_if_stale(now=1002.1 * DAY))
            self.assertEqual(get.call_count, 2)
            self.assertIn("EDCS", get.call_args.kwargs["headers"]["User-Agent"])

    def test_failure_keeps_old_list_and_backs_off(self):
        with mock.patch.object(raven.requests, "get", return_value=response()):
            raven.refresh_if_stale(now=1000 * DAY)
        for failure in (response(status=429), requests.ConnectionError("down")):
            raven._install({})
            raven.load_cached()
            start = 1003 * DAY if isinstance(failure, mock.Mock) else 1010 * DAY
            side = {"return_value": failure} if isinstance(failure, mock.Mock) \
                else {"side_effect": failure}
            with mock.patch.object(raven.requests, "get", **side) as get:
                self.assertFalse(raven.refresh_if_stale(now=start))
                self.assertEqual(raven.nickname(1), "Home Base")   # old list kept
                # No retry for six hours, however often EDCS starts.
                self.assertFalse(raven.refresh_if_stale(now=start + 5 * 3600))
                self.assertEqual(get.call_count, 1)
                raven.refresh_if_stale(now=start + 7 * 3600)
                self.assertEqual(get.call_count, 2)

    # ----------------------------------------------------- per-system checks --
    def _reset_systems(self):
        raven._systems.clear()
        raven._failed.clear()
        raven._paused_until = 0.0
        raven._last_request = 0.0

    def test_parse_system(self):
        rec = {"architect": "Somebody", "sites": [
            {"status": "complete"}, {"status": "complete"}, {"status": "build"},
            {"status": "plan"}, {"status": "demolish"}, "junk"]}
        info = raven.parse_system(rec, now=5.0)
        self.assertEqual((info.found, info.architect, info.built, info.building, info.planned),
                         (True, "Somebody", 2, 1, 1))
        self.assertTrue(info.active)
        planned_only = raven.parse_system({"architect": None, "sites": [{"status": "plan"}]}, 5.0)
        self.assertFalse(planned_only.active)     # a plan alone doesn't set the ⚠

    def test_system_answers_are_reused_for_twelve_hours(self):
        self._reset_systems()
        rec = {"architect": "Somebody", "sites": [{"status": "complete"}]}
        with mock.patch.object(raven.requests, "get", return_value=response(body=rec)) as get, \
                mock.patch.object(raven.time, "sleep"):
            info = raven.fetch_system(7)
            self.assertTrue(raven.has_activity(7))
            self.assertIn("architect CMDR Somebody", raven.describe(7))
            self.assertIn("1 structure built", raven.describe(7))
            raven.fetch_system(7)                      # fresh: no second request
            self.assertEqual(get.call_count, 1)
            self.assertIn("/api/v2/system/7", get.call_args.args[0])
            # Saved to disk and reloaded after a restart, still no request.
            raven._systems.clear()
            raven.load_cached_systems(now=info.checked_at + 11 * 3600)
            self.assertTrue(raven.has_activity(7))
            self.assertFalse(raven.needs_fetch(7, now=info.checked_at + 11 * 3600))
            self.assertTrue(raven.needs_fetch(7, now=info.checked_at + 13 * 3600))
            # Refresh live may re-check after ten minutes, not before.
            self.assertFalse(raven.needs_fetch(7, raven.REFRESH_MIN_S, now=info.checked_at + 300))
            self.assertTrue(raven.needs_fetch(7, raven.REFRESH_MIN_S, now=info.checked_at + 700))

    def test_unknown_system_is_cached_too(self):
        self._reset_systems()
        with mock.patch.object(raven.requests, "get", return_value=response(status=404)) as get, \
                mock.patch.object(raven.time, "sleep"):
            info = raven.fetch_system(8)
            raven.fetch_system(8)
        self.assertFalse(info.found)
        self.assertFalse(raven.has_activity(8))
        self.assertEqual(get.call_count, 1)

    def test_rate_limit_pauses_all_system_checks(self):
        self._reset_systems()
        with mock.patch.object(raven.requests, "get", return_value=response(status=429)) as get, \
                mock.patch.object(raven.time, "sleep"):
            self.assertIsNone(raven.fetch_system(9))
            self.assertTrue(raven.check_failed(9))
            self.assertIsNone(raven.fetch_system(10))  # a different system: still paused
            self.assertEqual(get.call_count, 1)
        self.assertTrue(raven.needs_fetch(10, now=raven._paused_until + 1))

    def test_requests_are_spaced_out(self):
        self._reset_systems()
        with mock.patch.object(raven.requests, "get", return_value=response(status=404)), \
                mock.patch.object(raven.time, "sleep") as sleep:
            raven.fetch_system(11)
            raven.fetch_system(12)
        self.assertTrue(sleep.called)
        self.assertLessEqual(sleep.call_args.args[0], raven.MIN_GAP_S)

    def test_damaged_cache_is_ignored(self):
        with open(raven.cache_path(), "w", encoding="utf-8") as fh:
            fh.write("{not json")
        raven.load_cached()
        self.assertIsNone(raven.nickname(1))


if __name__ == "__main__":
    unittest.main()
