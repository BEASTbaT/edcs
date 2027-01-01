# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""The Stratum Tectonicas Sniper: its search, what counts as unreported, the
rows it shows and the warning near the Bubble."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import exobio  # noqa: E402
import spansh  # noqa: E402


def body(n=1, system="Juenae IF-R c7-6034", name="C 7", updated="2020-03-05T10:00:00Z", **more):
    return {"id64": n, "name": f"{system} {name}", "system_name": system, "distance": 147.26,
            "distance_to_arrival": 3927.7, "atmosphere": "Thin Carbon dioxide",
            "gravity": 0.178, "surface_temperature": 170.3, "updated_at": updated,
            "system_x": 1.0, "system_y": 2.0, "system_z": 3.0, **more}


class OlderThanOdysseyTest(unittest.TestCase):
    def test_by_date(self):
        self.assertTrue(spansh.older_than_odyssey(body()))
        self.assertFalse(spansh.older_than_odyssey(body(updated="2021-05-20T00:00:00Z")))
        self.assertFalse(spansh.older_than_odyssey(body(updated=None)))

    def test_known_life_means_someone_was_there(self):
        self.assertFalse(spansh.older_than_odyssey(body(genuses=[{"name": "Stratum"}])))


class SearchTest(unittest.TestCase):
    def search(self, pages, most=10):
        sent = []

        def fake(payload):
            sent.append({**payload})
            return pages[payload["page"]], sum(map(len, pages))
        with mock.patch.object(spansh, "_bodies_search", fake):
            return spansh.search_stratum("Sagittarius A*", 500, most, 20000), sent

    def test_filters(self):
        _found, sent = self.search([[body()]])
        f = sent[0]["filters"]
        self.assertEqual(f["distance_to_arrival"]["value"], [0, 20000])
        self.assertEqual(f["updated_at"]["value"][1], spansh.ODYSSEY_RELEASE)
        # Records from before Odyssey say no world with an atmosphere is landable.
        self.assertNotIn("is_landable", f)

    def test_pages_until_enough(self):
        found, sent = self.search([[body(1), body(2, updated="2024-01-01T00:00:00Z")],
                                   [body(3), body(4)], [body(5)]], most=3)
        self.assertEqual([h["id64"] for h in found], [1, 3, 4])
        self.assertEqual(len(sent), 2)

    def test_hit(self):
        h = spansh.stratum_hit(body())
        self.assertEqual((h["name"], h["body"], h["x"]), ("Juenae IF-R c7-6034", "C 7", 1.0))
        named = spansh.stratum_hit({**body(), "name": "Somewhere Else"})
        self.assertEqual(named["body"], "Somewhere Else")


class PageTextTest(unittest.TestCase):
    def test_row(self):
        row = exobio.row_values(spansh.stratum_hit(body()), "Visited")
        self.assertEqual(row, ["Juenae IF-R c7-6034", "C 7", "147.3", "3,928", "Carbon dioxide",
                               "0.18 g", "170 K", "2020-03-05", "Visited"])
        self.assertEqual(len(row), len(exobio.COLUMNS))

    def test_warning_only_near_the_bubble(self):
        self.assertIn("Sol is too close", exobio.near_bubble_warning("Sol", (0, 0, 0)))
        self.assertIn("500 LY from Sol", exobio.near_bubble_warning("X", (500, 0, 0)))
        self.assertEqual(exobio.near_bubble_warning("X", (3000, 0, 0)), "")
        self.assertEqual(exobio.near_bubble_warning("X", None), "")


if __name__ == "__main__":
    unittest.main()
