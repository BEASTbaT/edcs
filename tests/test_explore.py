# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import explore  # noqa: E402
import spansh  # noqa: E402


class SizeCodeTest(unittest.TestCase):
    def test_generated_names(self):
        self.assertEqual(explore.size_code("Synuefe ZY-Z c16-8"), "c")
        self.assertEqual(explore.size_code("Kyloarph ZA-O d6-3032"), "d")
        self.assertEqual(explore.size_code("Hyuqau HG-B b6-28"), "b")
        self.assertEqual(explore.size_code("Col 285 Sector AB-C h12"), "h")

    def test_named_systems_have_none(self):
        for name in ("Sol", "HIP 28916", "LP 9-231", "Nu Phoenicis", ""):
            self.assertEqual(explore.size_code(name), "", name)

    def test_row_values(self):
        hit = {"name": "Synuefe ZY-Z c16-8", "distance": 24.83,
               "updated_at": "2019-07-12T08:16:16Z"}
        self.assertEqual(explore.row_values(hit),
                         ["Synuefe ZY-Z c16-8", "24.8", "c", "2019-07-12", ""])
        self.assertEqual(explore.row_values({"name": "Sol"}, explore.NOTE_VISITED),
                         ["Sol", "0.0", "—", "—", "Visited"])


class SizeFilterTest(unittest.TestCase):
    def kept(self, choice):
        names = ["Hyuqau HG-B a6-28", "Hyuqau HG-B b6-28", "Synuefe ZY-Z c16-8",
                 "Kyloarph ZA-O d6-3032", "Col 285 Sector AB-C h12", "HIP 28916"]
        smallest = explore.SIZE_CHOICES[choice]
        return "".join(explore.size_code(n) or "-" for n in names
                       if explore.big_enough({"name": n}, smallest))

    def test_smaller_stars_are_left_out_and_named_systems_kept(self):
        self.assertEqual(self.kept("Any"), "abcdh-")
        self.assertEqual(self.kept("b or larger"), "bcdh-")
        self.assertEqual(self.kept("d or larger"), "dh-")
        self.assertEqual(self.kept("h only"), "h-")


class NearestUnvisitedTest(unittest.TestCase):
    HITS = {"a": {"x": 0, "y": 0, "z": 0}, "b": {"x": 5, "y": 0, "z": 0},
            "c": {"x": 0, "y": 3, "z": 0}, "d": {"x": 1, "y": 0, "z": 0},
            "e": {"name": "no position"}}

    def test_nearest_skipping_visited(self):
        self.assertEqual(explore.nearest_unvisited(self.HITS, "a", set()), ("d", 1.0))
        self.assertEqual(explore.nearest_unvisited(self.HITS, "a", {"d"}), ("c", 3.0))
        self.assertIsNone(explore.nearest_unvisited(self.HITS, "a", {"b", "c", "d"}))
        self.assertIsNone(explore.nearest_unvisited(self.HITS, "e", set()))


class TripOrderTest(unittest.TestCase):
    def test_line_is_flown_in_order(self):
        stops = [("c", (30, 0, 0)), ("a", (10, 0, 0)), ("d", (40, 0, 0)), ("b", (20, 0, 0))]
        order, total = explore.trip_order((0, 0, 0), stops)
        self.assertEqual(order, ["a", "b", "c", "d"])
        self.assertAlmostEqual(total, 40.0)

    def test_two_opt_untangles_nearest_neighbour(self):
        # Nearest neighbour goes to a first, then has to double back for b
        # and on to c; 2-opt finds the shorter b, a, c (or similar).
        stops = [("a", (1, 0, 0)), ("b", (-2, 0, 0)), ("c", (10, 0, 0))]
        order, total = explore.trip_order((0, 0, 0), stops)
        nn_total = 1 + 3 + 12
        self.assertLess(total, nn_total)
        self.assertEqual(sorted(order), ["a", "b", "c"])
        self.assertAlmostEqual(total, 2 + 3 + 9)

    def test_every_stop_once(self):
        stops = [(str(i), ((i * 37) % 11, (i * 13) % 7, i % 5)) for i in range(60)]
        order, total = explore.trip_order((0, 0, 0), stops)
        self.assertEqual(sorted(order), sorted(k for k, _ in stops))
        self.assertGreater(total, 0)

    def test_empty(self):
        self.assertEqual(explore.trip_order((0, 0, 0), []), ([], 0.0))


class UnreportedSearchTest(unittest.TestCase):
    def test_payload_filters_on_no_mapping_value(self):
        p = spansh.unreported_payload("Sol", 100)
        self.assertEqual(p["filters"]["estimated_mapping_value"],
                         {"comparison": "<=>", "value": [0, 0]})
        self.assertEqual(p["filters"]["needs_permit"], {"value": False})
        self.assertEqual(p["filters"]["distance"], {"min": "0", "max": "100"})
        self.assertEqual(p["sort"], [{"distance": {"direction": "asc"}}])
        self.assertEqual(p["reference_system"], "Sol")

    def test_only_systems_without_bodies_pass(self):
        self.assertTrue(spansh.is_unreported({"bodies": [], "estimated_mapping_value": 0}))
        self.assertTrue(spansh.is_unreported({}))
        # A visited single-star system: the arrival scan reported its star.
        self.assertFalse(spansh.is_unreported({"bodies": [{"type": "Star"}], "body_count": 1}))
        self.assertFalse(spansh.is_unreported({"bodies": [], "body_count": 4}))

    def test_search_pages_until_enough(self):
        pages = [([{"id64": i, "bodies": []} for i in range(100)], 250),
                 ([{"id64": 100 + i, "bodies": [{"type": "Star"}] if i % 2 else []}
                   for i in range(100)], 250)]
        seen = []

        def fake(payload):
            seen.append(payload["page"])
            return pages[payload["page"]]
        real = spansh._search_page
        spansh._search_page = fake
        try:
            hits = spansh.search_unreported("Sol", 50, 120)
        finally:
            spansh._search_page = real
        self.assertEqual(seen, [0, 1])
        self.assertEqual(len(hits), 120)
        self.assertTrue(all(not h["bodies"] for h in hits))

    def test_test_entry_is_dropped(self):
        page = ([{"id64": 7780433924818, "name": "Test", "bodies": None, "body_count": None},
                 {"id64": 2, "name": "Synuefe ZY-Z c16-8", "bodies": []}], 2)
        real = spansh._search_page
        spansh._search_page = lambda payload: page
        try:
            hits = spansh.search_unreported("Col 285 Sector SQ-N a36-0", 100, 50)
        finally:
            spansh._search_page = real
        self.assertEqual([h["name"] for h in hits], ["Synuefe ZY-Z c16-8"])
        self.assertTrue(spansh.is_test_entry({"name": " test "}))
        self.assertFalse(spansh.is_test_entry({"name": "Testa"}))


if __name__ == "__main__":
    unittest.main()
