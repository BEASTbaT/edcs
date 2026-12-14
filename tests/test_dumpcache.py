# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Offline tests for the disk cache of Spansh system records.

Run from the project root:  python3 -m unittest discover tests
"""

import os
import random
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

    def test_damaged_file_means_no_cache(self):
        with open(dumpcache.db_path(), "wb") as fh:
            fh.write(b"not a database at all" * 100)
        self.assertIsNone(dumpcache.get(1))
        dumpcache.put(1, record(1))        # must not raise
        self.assertEqual(dumpcache.stats()[0], 0)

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


if __name__ == "__main__":
    unittest.main()
