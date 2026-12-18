# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bridging  # noqa: E402
import buildplan  # noqa: E402


class BuildPlanTest(unittest.TestCase):
    def test_one_outpost_fits_one_carrier(self):
        self.assertLessEqual(buildplan.OUTPOST_TONNES, buildplan.CARRIER_TONNES)

    def test_totals_scale_with_bridges(self):
        self.assertEqual(buildplan.totals(1),
                         "1 bridge outpost · 21,835 t of cargo · about 25 M cr in "
                         "claim fees · one fleet-carrier load each")
        self.assertEqual(buildplan.totals(3),
                         "3 bridge outposts · 65,505 t of cargo · about 75 M cr in "
                         "claim fees · one fleet-carrier load each")

    def test_credits(self):
        self.assertEqual(buildplan.credits(25_000_000), "25 M cr")
        self.assertEqual(buildplan.credits(250_000_000), "250 M cr")
        self.assertEqual(buildplan.credits(1_250_000_000), "1.25 bn cr")

    def test_bridging_uses_the_same_figure(self):
        self.assertEqual(bridging.OUTPOST_TONNES, buildplan.OUTPOST_TONNES)

    def test_checklist_covers_the_deadlines(self):
        text = " ".join(buildplan.checklist())
        self.assertIn("target's own claim", buildplan.per_outpost())
        for phrase in ("squadron", "24 hours", "fee is lost", "4 weeks",
                       "medium landing pads", "faction"):
            self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
