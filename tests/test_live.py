# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Offline tests for the time-left estimate and the live claim re-check.

Run from the project root:  python3 -m unittest discover tests
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import eta  # noqa: E402
import spansh  # noqa: E402


class EstimatorTest(unittest.TestCase):
    def test_future_phases_use_rates(self):
        e = eta.Estimator({"search": 0.1, "dumps": 0.5})
        e.start([("search", 100), ("dumps", 10)], now=0.0)
        # Nothing done yet: 100 * 0.1 for search plus 10 * 0.5 for dumps.
        self.assertAlmostEqual(e.remaining(now=0.0), 15.0)

    def test_current_phase_uses_measured_pace(self):
        e = eta.Estimator({"dumps": 0.5})
        e.start([("dumps", 100)], now=0.0)
        e.progress(50, 100)
        # 50 done in 10 s, so 50 more take another 10 s.
        self.assertAlmostEqual(e.remaining(now=10.0), 10.0)

    def test_skipped_phases_drop_out_and_rates_are_learned(self):
        e = eta.Estimator({"search": 0.1, "names": 1.0, "dumps": 0.5})
        e.start([("search", 10), ("names", 1), ("dumps", 10)], now=0.0)
        e.progress(10, 10)
        e.begin("dumps", 10, now=4.0)        # names skipped, search took 4 s
        self.assertAlmostEqual(e.rates["search"], 0.1 + 0.5 * (0.4 - 0.1))
        self.assertAlmostEqual(e.remaining(now=4.0), 5.0)  # names no longer counted

    def test_expect_revises_future_phase(self):
        e = eta.Estimator({"search": 0.1, "dumps": 0.5})
        e.start([("search", 0), ("dumps", 10)], now=0.0)
        e.expect("dumps", 4)
        self.assertAlmostEqual(e.remaining(now=0.0), 2.0)

    def test_describe(self):
        self.assertEqual(eta.describe(None), "estimating time…")
        self.assertEqual(eta.describe(1.0), "almost done")
        self.assertEqual(eta.describe(12.4), "about 12 s left")
        self.assertEqual(eta.describe(300), "about 5 min left")


class ClaimProblemTest(unittest.TestCase):
    def test_reasons(self):
        p = spansh.claim_problem
        self.assertEqual(p({"population": 0}), "")
        self.assertIn("claimed", p({"is_being_colonised": True}))
        self.assertIn("colonised", p({"is_colonised": True}))
        self.assertIn("populated", p({"population": 120}))
        self.assertIn("station", p({"stations": [{"type": "Outpost"}]}))
        self.assertEqual(p({"stations": [{"type": "Drake-Class Carrier"}]}), "")

    def test_systems_the_game_locks(self):
        # Shapes of real records (Spansh, 2026-12-09), all blocked in game.
        lighthouse = {"name": "Jackson's Lighthouse", "population": 0,
                      "allegiance": "Federation", "government": "Confederacy",
                      "controlling_minor_faction": None,
                      "stations": [{"type": "Drake-Class Carrier"}]}
        guardian = {"name": "HIP 41730", "population": 0, "allegiance": "Guardian",
                    "government": "None"}
        for rec in (lighthouse, guardian):
            self.assertIn("doesn't allow colonising", spansh.claim_problem(rec))
            self.assertFalse(spansh.is_truly_unclaimed(rec))
        self.assertIn("Guardian site", spansh.locked_by_game(guardian))
        # Tourist beacon systems have no allegiance; both were blocked in game.
        for name in ("Synuefe RA-L d9-49", "col 285 sector vu-m c8-1"):
            rec = {"name": name, "population": 0}
            self.assertIn("tourist beacon", spansh.claim_problem(rec))
            self.assertFalse(spansh.is_truly_unclaimed(rec))
        # A populated system with a beacon (Sol) is explained by its population.
        self.assertEqual(spansh.locked_by_game({"name": "Sol", "population": 1}), "")
        # An ordinary empty system has no allegiance, and a populated or
        # faction-held one is explained by its population or faction.
        for rec in ({"population": 0}, {"population": 0, "allegiance": None},
                    {"population": 0, "allegiance": "None"}):
            self.assertEqual(spansh.locked_by_game(rec), "")
            self.assertTrue(spansh.is_truly_unclaimed(rec))
        self.assertEqual(spansh.locked_by_game({"population": 5, "allegiance": "Empire"}), "")
        self.assertIn("faction", spansh.claim_problem(
            {"population": 0, "allegiance": "Independent",
             "controlling_minor_faction": "Some Faction"}))

    def test_special_surface_sites(self):
        # HIP 12099 (Jameson's crash site) was blocked in game. Its bodies with
        # an "Other" surface signal come from a body search around the area.
        pages = [{"count": 2, "results": [{"system_name": "HIP 12099"},
                                          {"system_name": "HIP 54181"}]}]
        original = spansh._body_page
        spansh._body_page = lambda filters, ref, radius, page: pages[page]
        try:
            self.assertEqual(spansh.load_surface_sites("Sol", 100), 2)
        finally:
            spansh._body_page = original
        rec = {"name": "hip 12099", "population": 0}
        self.assertIn("surface site", spansh.claim_problem(rec))
        self.assertFalse(spansh.is_truly_unclaimed(rec))
        self.assertTrue(spansh.is_truly_unclaimed({"name": "HIP 12100", "population": 0}))

    def test_site_landmarks(self):
        # Snake Sector GW-W c1-1: the abandoned Holloway Bioscience facility
        # is logged as an "Abandoned Base" landmark on AB 5 b.
        rec = {"name": "Snake Sector GW-W c1-1", "population": 0, "bodies": [
            {"name": "Snake Sector GW-W c1-1 AB 5 a",
             "landmarks": [{"type": "Bark Mounds", "subtype": "Bark Mounds"}]},
            {"name": "Snake Sector GW-W c1-1 AB 5 b",
             "landmarks": [{"type": "Lava Spout", "subtype": "Iron Magma Lava Spout"},
                           {"type": "Abandoned Base", "subtype": "Abandoned Base"}]}]}
        self.assertEqual(spansh.claim_problem(rec), "it has an abandoned base on AB 5 b, "
                                                    "which the game doesn't allow colonising")
        self.assertFalse(spansh.is_truly_unclaimed(rec))
        barnacles = {"name": "X", "population": 0, "bodies": [
            {"name": "X 1", "landmarks": [{"type": "Thargoid Barnacle Barbs",
                                           "subtype": "Thargoid Barnacle Barbs"}]}]}
        self.assertIn("Thargoid site", spansh.claim_problem(barnacles))
        caustic = {"name": "Z", "population": 0, "bodies": [
            {"name": "Z 1", "landmarks": [{"type": "Thargoid",
                                           "subtype": "Thargoid Caustic Generator"}]}]}
        self.assertIn("Thargoid site", spansh.claim_problem(caustic))
        # Life and geology don't block, and neither does the catch-all "Unknown".
        # Guardian ruins and the scout wreck are unproven, so they don't either,
        # and a matching type alone doesn't count: only the subtype was tested.
        plain = {"name": "Y", "population": 0, "bodies": [
            {"name": "Y 1", "landmarks": [{"type": "Bacterium", "subtype": "Bacterium Aurasus"},
                                          {"type": "Unknown", "subtype": "Unknown"},
                                          {"type": "Guardian", "subtype": "Guardian Codex"},
                                          {"type": "Thargoid",
                                           "subtype": "Thargoid Scout Shipwreck"},
                                          {"type": "Thargoid Barnacle Matrix",
                                           "subtype": "Major Thargoid Spire"}]}]}
        self.assertTrue(spansh.is_truly_unclaimed(plain))

    def test_overlay_replaces_claim_fields_only(self):
        hit = {"id64": 1, "name": "A", "body_count": 9, "is_being_colonised": False,
               "stations": [{"type": "Outpost"}]}
        live = {"is_being_colonised": True, "population": 0, "updated_at": "now"}
        merged = spansh.overlay_live(hit, live)
        self.assertTrue(merged["is_being_colonised"])
        self.assertNotIn("stations", merged)     # live record has none
        self.assertEqual(merged["body_count"], 9)
        self.assertIs(spansh.overlay_live(hit, None), hit)


if __name__ == "__main__":
    unittest.main()
