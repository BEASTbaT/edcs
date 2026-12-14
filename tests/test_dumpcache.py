# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Offline tests for the disk cache of Spansh system records.

Run from the project root:  python3 -m unittest discover tests
"""

import os
import random
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import dumpcache  # noqa: E402
import spansh  # noqa: E402

DAY = 86400


def record(id64: int, bodies: int = 5) -> dict:
    return {"id64": id64, "name": f"Sys {id64}",
            "bodies": [{"name": f"Sys {id64} {n}", "type": "Planet"} for n in range(bodies)]}


class DumpCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {"XDG_CACHE_HOME": self.tmp.name, "LOCALAPPDATA": self.tmp.name}
        self.env = mock.patch.dict(os.environ, env)
        self.env.start()
        dumpcache.close()

    def tearDown(self):
        dumpcache.close()
        self.env.stop()
        self.tmp.cleanup()

    def test_round_trip_and_expiry(self):
        dumpcache.put(1, record(1), now=1000.0)
        self.assertEqual(dumpcache.get(1, now=1000.0 + 13 * DAY), record(1))
        self.assertIsNone(dumpcache.get(1, now=1000.0 + 15 * DAY))
        self.assertIsNone(dumpcache.get(2, now=1000.0))
        count, size = dumpcache.stats()
        self.assertEqual(count, 1)
        self.assertGreater(size, 0)
        # Survives a restart.
        dumpcache.close()
        self.assertEqual(dumpcache.get(1, now=1001.0), record(1))
        dumpcache.clear()
        self.assertEqual(dumpcache.stats()[0], 0)

    def test_trims_least_recently_used_past_the_cap(self):
        rng = random.Random(4)
        # Incompressible names so each record has a predictable size.
        big = lambda i: {"id64": i, "bodies": [{"name": "".join(  # noqa: E731
            rng.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(12000))}]}
        with mock.patch.object(dumpcache, "MAX_BYTES", 30_000), \
                mock.patch.object(dumpcache, "TRIM_TO_BYTES", 20_000):
            for i in range(1, 8):
                dumpcache.put(i, big(i), now=1000.0 + i)
                if i == 3:
                    dumpcache.get(1, now=1100.0)   # 1 was used recently: keep it
            self.assertLessEqual(dumpcache._total, 30_000)
            self.assertIsNotNone(dumpcache.get(1, now=1200.0))
            self.assertTrue(dumpcache.get(2, now=1200.0) is None)   # oldest use: dropped
            self.assertIsNotNone(dumpcache.get(7, now=1200.0))

    def test_tidy_drops_expired(self):
        dumpcache.put(1, record(1), now=1000.0)
        dumpcache.put(2, record(2), now=1000.0 + 10 * DAY)
        dumpcache.tidy(now=1000.0 + 15 * DAY)
        self.assertEqual(dumpcache.stats()[0], 1)

    def test_damaged_file_is_replaced(self):
        with open(dumpcache.db_path(), "wb") as fh:
            fh.write(b"not a database at all" * 100)
        self.assertIsNone(dumpcache.get(1))
        dumpcache.put(1, record(1))
        self.assertEqual(dumpcache.get(1), record(1))

    def test_unusable_cache_is_left_alone(self):
        with mock.patch.object(dumpcache, "_open", side_effect=sqlite3.OperationalError):
            self.assertIsNone(dumpcache.get(1))
            dumpcache.put(1, record(1))        # must not raise
            self.assertEqual(dumpcache.stats()[0], 0)
            self.assertEqual(dumpcache._open.call_count, 1)   # tried once, not per call

    def test_spansh_uses_cache_and_refresh_bypasses_it(self):
        resp = mock.Mock(status_code=200)
        resp.json.side_effect = lambda: {"system": record(9)}
        with mock.patch.object(spansh._session, "get", return_value=resp) as get, \
                mock.patch.object(spansh, "_throttled_wait"):
            first = spansh.fetch_dumps_parallel([9])
            again = spansh.fetch_dumps_parallel([9])
            self.assertEqual(first, again)
            self.assertEqual(get.call_count, 1)          # second search: from disk
            spansh.fetch_system_dump(9)
            self.assertEqual(get.call_count, 1)
            spansh.fetch_dumps_parallel([9], fresh=True)  # Refresh live
            self.assertEqual(get.call_count, 2)

    def test_live_check_reuses_only_a_just_fetched_dump(self):
        resp = mock.Mock(status_code=200)
        resp.json.side_effect = lambda: {"system": record(9)}
        with mock.patch.object(spansh._session, "get", return_value=resp) as get, \
                mock.patch.object(spansh, "_throttled_wait"):
            spansh.fetch_dumps_parallel([9])                 # scoring
            live = spansh.fetch_live_records([9])            # straight after
            self.assertEqual(get.call_count, 1)
            self.assertIn(9, live)
            later = time.time() + spansh.LIVE_REUSE_S + 1
            with mock.patch.object(dumpcache.time, "time", return_value=later):
                spansh.fetch_live_records([9])
                spansh.fetch_dumps_parallel([9])             # still fine for scoring
            self.assertEqual(get.call_count, 2)

    def test_search_pages_kept_for_a_day(self):
        payload = {"filters": {"subtype": {"value": ["Water world"]}}, "page": 0}
        page = {"count": 1, "results": [{"name": "A 1", "system_name": "A"}]}
        dumpcache.put_search(payload, page, now=1000.0)
        same = {"page": 0, "filters": {"subtype": {"value": ["Water world"]}}}
        self.assertEqual(dumpcache.get_search(same, now=1000.0 + DAY - 60), page)
        self.assertIsNone(dumpcache.get_search(same, now=1000.0 + DAY))
        self.assertIsNone(dumpcache.get_search({**payload, "page": 1}, now=1000.0))
        # Storing a new page drops the expired ones; clearing drops all.
        self.assertEqual(dumpcache.search_pages(now=1000.0), 1)
        self.assertEqual(dumpcache.search_pages(now=1000.0 + DAY), 0)
        dumpcache.put_search({**payload, "page": 1}, page, now=1000.0 + 2 * DAY)
        rows = dumpcache._db().execute("SELECT COUNT(*) FROM searches").fetchone()[0]
        self.assertEqual(rows, 1)
        dumpcache.clear()
        self.assertIsNone(dumpcache.get_search({**payload, "page": 1}, now=1000.0 + 2 * DAY))

    def test_body_search_asks_spansh_once(self):
        resp = mock.Mock(status_code=200)
        resp.json.return_value = {"count": 1, "results": [
            {"name": "A 1", "system_name": "A", "subtype": "Water world", "rings": []}]}
        with mock.patch.object(spansh._session, "post", return_value=resp) as post, \
                mock.patch.object(spansh, "_throttled_wait"):
            first = spansh._body_page({"subtype": {"value": ["Water world"]}}, "Sol", 20, 0)
            again = spansh._body_page({"subtype": {"value": ["Water world"]}}, "Sol", 20, 0)
            self.assertEqual(post.call_count, 1)
            self.assertEqual(first, again)
            self.assertEqual(first["results"], [{"name": "A 1", "system_name": "A"}])
            spansh._body_page({"subtype": {"value": ["Water world"]}}, "Sol", 30, 0)
            self.assertEqual(post.call_count, 2)     # another area: asked again


if __name__ == "__main__":
    unittest.main()
