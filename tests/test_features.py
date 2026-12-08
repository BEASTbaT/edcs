# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import features  # noqa: E402
import scoring  # noqa: E402
import spansh  # noqa: E402

SYS = "Test System"


def body(name, type_="Planet", sub="Rocky body", **kw):
    b = {"name": f"{SYS} {name}", "type": type_, "subType": sub, "bodyId": len(name)}
    b.update(kw)
    return b


BODIES = [
    body("A", "Star", "K (Yellow-Orange) Star", distanceToArrival=0, mainStar=True),
    body("B", "Star", "White Dwarf (DA) Star", distanceToArrival=120),
    body("C", "Star", "M (Red dwarf) Star", distanceToArrival=9000),
    body("1", sub="Earth-like world", atmosphereType="Thick Nitrogen"),
    body("2", sub="High metal content world", isLandable=True,
         atmosphereType="Thin Oxygen", radius=3000, gravity=0.4, surfaceTemperature=200),
    body("3", sub="Rocky body", isLandable=True, atmosphereType="No atmosphere",
         volcanismType="Minor Silicate Vapour Geysers", radius=900, gravity=0.1,
         surfaceTemperature=300, rings=[{"type": "Rocky"}]),
    body("4", sub="Icy body", isLandable=True, atmosphereType="Thin Helium",
         radius=6500, gravity=0.9, surfaceTemperature=80),
    body("5", sub="Class I gas giant", rings=[{"type": "Metallic"}, {"type": "Icy"}]),
    body("6", sub="Gas giant with water-based life"),
    body("7", sub="Rocky body", isLandable=True, atmosphereType="Thin Ammonia and Oxygen",
         radius=1000, gravity=0.2, surfaceTemperature=150),
]


class PickTest(unittest.TestCase):
    def matches(self, key):
        return [features.short_name(b["name"], SYS) for b in BODIES
                if features.PICKS[key].match(b)]

    def test_each_pick(self):
        self.assertEqual(self.matches("elw"), ["1"])
        self.assertEqual(self.matches("atmo"), ["2", "4", "7"])
        self.assertEqual(self.matches("o2h2o"), ["2"])   # ammonia-oxygen doesn't count
        self.assertEqual(self.matches("ringed"), ["3"])
        self.assertEqual(self.matches("volcanic"), ["3"])
        self.assertEqual(self.matches("lava"), ["3"])
        self.assertEqual(self.matches("metallic"), ["5"])
        self.assertEqual(self.matches("icy"), ["5"])
        self.assertEqual(self.matches("anomalous"), ["B"])
        self.assertEqual(self.matches("binary"), ["B"])   # C is too far out

    def test_filters_use_spansh_values(self):
        self.assertIn("Thin Oxygen", features.OXYGEN_OR_WATER)
        self.assertNotIn("Thin Ammonia and Oxygen", features.OXYGEN_OR_WATER)
        self.assertNotIn("No atmosphere", features.ATMOSPHERES)
        self.assertNotIn("No volcanism", features.VOLCANISM)
        self.assertTrue(all("Silicate Vapour" in v for v in features.BLACK_LAVA))
        for pick in features.PICKS.values():
            self.assertIn(pick.key, features.SHORT)

    def test_found_in(self):
        found = features.found_in(["elw", "atmo", "nope"], SYS, BODIES)
        self.assertEqual(found, [("Earth-like world", ["1"]),
                                 ("Landable world with an atmosphere", ["2", "4", "7"])])


class NotableTest(unittest.TestCase):
    def test_sights(self):
        found = dict(features.notable(SYS, BODIES))
        self.assertEqual(found["Oxygen-atmosphere landable"], ["2"])
        self.assertEqual(found["Helium-atmosphere landable"], ["4"])
        self.assertEqual(found["Ringed landable"], ["3"])
        self.assertEqual(found["Black lava world"], ["3"])
        self.assertEqual(found["Large landable world"], ["4"])
        self.assertEqual(found["Gas giant with life"], ["6"])
        self.assertEqual(found["Close second star"], ["B"])
        self.assertNotIn("Water-atmosphere landable", found)

    def test_text(self):
        self.assertEqual(features.notable_text([]), "—")
        self.assertEqual(features.notable_text([("Ringed landable", ["1", "2"]),
                                                ("Black lava world", ["3"])]),
                         "2× Ringed landable, Black lava world")


class SurfaceSlotScoreTest(unittest.TestCase):
    def test_slots_replace_flat_landable_points(self):
        hit = {"name": SYS, "id64": 1, "body_count": len(BODIES)}
        s = scoring.score_system(hit, {"bodies": BODIES})
        self.assertEqual(s.landable_count, 4)
        # Raven's estimate: 2 (size) +1 HMC +2 atmosphere; 1 +1 volcanism;
        # 4 (size) +2 atmosphere; 1 +2 atmosphere.
        self.assertEqual(s.surface_slots, 5 + 2 + 6 + 3)
        labels = dict(s.breakdown)
        self.assertEqual(labels["~16 surface slots on 4 landable bodies"],
                         16 * scoring.POINTS_PER_SURFACE_SLOT)
        self.assertTrue(s.notable)

    def test_search_data_only(self):
        hit = {"name": SYS, "id64": 1, "body_count": 3, "bodies": []}
        s = scoring.score_system(hit, None)
        self.assertEqual((s.surface_slots, s.notable), (0, []))


def fake_bodies(table):
    """A stand-in for spansh._body_page: ``table`` maps pick key to a list of
    (system, body) pairs. Honours the system_name filter and paging."""
    calls = []

    def page(filters, reference, radius, page_no):
        key = next(k for k, p in features.PICKS.items()
                   if all(filters.get(f) == v for f, v in p.filters.items()))
        rows = table[key]
        if "system_name" in filters:
            rows = [r for r in rows if r[0] in filters["system_name"]["value"]]
        calls.append((key, "system_name" in filters, page_no))
        size = spansh.BODY_PAGE
        chunk = rows[page_no * size:(page_no + 1) * size]
        return {"count": len(rows),
                "results": [{"system_name": s, "name": f"{s} {b}"} for s, b in chunk]}
    return page, calls


class SystemsWithTest(unittest.TestCase):
    def test_intersection_and_rarest_first(self):
        table = {
            "elw": [("Alpha", "1"), ("Beta", "2")],
            "icy": [(f"Sys{i}", "1") for i in range(1200)] + [("Alpha", "3"), ("Gamma", "1")],
        }
        page, calls = fake_bodies(table)
        with mock.patch.object(spansh, "_body_page", page):
            r = spansh.systems_with(["icy", "elw"], "Ref", 100)
        self.assertEqual(set(r.systems), {"Alpha"})
        self.assertEqual(r.found("Alpha", ["elw", "icy"]),
                         [("Earth-like world", ["1"]), ("Icy rings", ["3"])])
        # The common pick is searched only among the rare pick's systems.
        self.assertIn(("icy", True, 0), calls)
        self.assertNotIn(("icy", False, 1), calls)
        self.assertEqual(r.capped, [])

    def test_cap(self):
        table = {"icy": [(f"Sys{i}", "1") for i in range(spansh.BODY_SCAN_CAP + 10)]}
        page, calls = fake_bodies(table)
        with mock.patch.object(spansh, "_body_page", page):
            r = spansh.systems_with(["icy"], "Ref", 100)
        self.assertEqual(r.capped, ["icy"])
        self.assertEqual(len(r.systems), spansh.BODY_SCAN_CAP)
        self.assertEqual(len(calls), spansh.BODY_SCAN_CAP // spansh.BODY_PAGE)

    def test_no_picks(self):
        self.assertEqual(spansh.systems_with([], "Ref", 100).systems, {})


if __name__ == "__main__":
    unittest.main()
