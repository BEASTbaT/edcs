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
                         ["Synuefe ZY-Z c16-8", "24.8", "c", "2019-07-12"])
        self.assertEqual(explore.row_values({"name": "Sol"}), ["Sol", "0.0", "—", "—"])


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


if __name__ == "__main__":
    unittest.main()
