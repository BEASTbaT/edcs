# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import spansh  # noqa: E402


def hit(i, near, **extra):
    return {"id64": i, "name": f"S{i}", "nearest_populated_distance": near, **extra}


class TooRemoteTest(unittest.TestCase):
    REF = {"name": "Far", "population": 0, "nearest_populated_distance": 3547.5}

    def test_far_out_suggests_treat_as_colonised(self):
        text = spansh.too_remote_text(self.REF, 60)
        self.assertIn("claimed yet", text)
        self.assertIn("3,548 LY", text)
        self.assertIn("Treat as colonised", text)
        self.assertIn("3 bridges", spansh.too_remote_text(self.REF, 60, 3))
        self.assertIn("1 bridge:", spansh.too_remote_text(self.REF, 60, 1))

    def test_says_nothing_when_something_could_be_in_reach(self):
        near = {**self.REF, "nearest_populated_distance": 74.9}
        self.assertEqual(spansh.too_remote_text(near, 60), "")
        self.assertNotEqual(spansh.too_remote_text(near, 59), "")
        self.assertEqual(spansh.too_remote_text(near, 59, 1), "")

    def test_inhabited_or_unknown_reference(self):
        self.assertEqual(spansh.too_remote_text({**self.REF, "population": 5}, 60), "")
        self.assertEqual(spansh.too_remote_text({"name": "X"}, 60), "")


class OneBridgeFurtherTest(unittest.TestCase):
    def run_with(self, page, count, **kw):
        seen = []

        def fake(payload):
            seen.append(payload)
            return page, count
        real = spansh._search_page
        spansh._search_page = fake
        try:
            got = spansh.count_one_bridge_further("Sol", 100, 1, 999, 3, **kw)
        finally:
            spansh._search_page = real
        return got, seen

    def test_counts_the_next_band(self):
        page = [hit(1, 61.0), hit(2, 70.0), hit(3, 64.0, is_colonised=True)]
        got, seen = self.run_with(page, 3)
        self.assertEqual(got, (2, False))      # the colonised one doesn't count
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["filters"]["nearest_populated_distance"]["value"],
                         [60.0, 75.0])

    def test_scaled_when_more_than_a_page(self):
        page = [hit(i, 65.0) for i in range(80)] + [hit(i, 65.0, is_colonised=True)
                                                     for i in range(80, 100)]
        got, _ = self.run_with(page, 500)
        self.assertEqual(got, (400, True))

    def test_names(self):
        got, seen = self.run_with([hit(1, 62.0)], 1, names=["S1", "S1"])
        self.assertEqual(got, (1, False))
        self.assertEqual(seen[0]["filters"]["name"], {"value": ["S1"]})
        self.assertIsNone(spansh.count_one_bridge_further(
            "Sol", 100, 1, 999, 3, names=[f"N{i}" for i in range(spansh.NAME_CHUNK + 1)]))

    def test_text(self):
        self.assertEqual(spansh.past_limit_text((12, False), 3, 10),
                         "12 more need at least 4 bridges (raise Max bridges to 4 to see them)")
        self.assertEqual(spansh.past_limit_text((1, False), 3, 10, more=False),
                         "1 system needs at least 4 bridges (raise Max bridges to 4 to see them)")
        self.assertEqual(spansh.past_limit_text((400, True), 10, 10),
                         "about 400 more need at least 11 bridges")
        self.assertEqual(spansh.past_limit_text((0, False), 3, 10), "")
        self.assertEqual(spansh.past_limit_text(None, 3, 10), "")


if __name__ == "__main__":
    unittest.main()
