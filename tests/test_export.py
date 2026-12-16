# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
import csv
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bridging  # noqa: E402
import export  # noqa: E402

HEADINGS = ["SCORE", "SYSTEM", "DIST LY", "ANOMALIES", "MEDIAN LS"]
ROWS = [["52.8", "Synuefe OU-M d8-19", "12.4", "—", "1,204"],
        ["41.0", "=HYPERLINK(\"x\")", "30.1", "?", "880"]]
NOTES = [["you flagged it unavailable"], []]


class ExportTest(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(export.nice_label("DIST LY"), "Dist LY")
        self.assertEqual(export.nice_label("MEDIAN LS"), "Median LS")
        self.assertEqual(export.nice_label("NEAREST POPULATED (LY)"),
                         "Nearest populated (LY)")
        self.assertEqual(export.nice_label("HIGH-VALUE WORLDS"), "High-value worlds")

    def test_text_for_chat(self):
        text = export.as_text(HEADINGS, ROWS, NOTES, name_col=1)
        first, second = text.strip().split("\n\n")
        self.assertEqual(first, "Synuefe OU-M d8-19\nScore: 52.8 | Dist LY: 12.4 | "
                                "Median LS: 1,204 | Notes: you flagged it unavailable")
        # Empty and unknown cells are left out; no notes, no Notes part.
        self.assertNotIn("Anomalies", second)
        self.assertNotIn("Notes", second)

    def test_csv(self):
        data = list(csv.reader(io.StringIO(export.as_csv(HEADINGS, ROWS, NOTES))))
        self.assertEqual(data[0], ["Score", "System", "Dist LY", "Anomalies",
                                   "Median LS", "Notes"])
        self.assertEqual(data[1], ROWS[0] + ["you flagged it unavailable"])
        # A name that looks like a formula stays text in a spreadsheet.
        self.assertEqual(data[2][1], "'=HYPERLINK(\"x\")")
        self.assertEqual(data[2][-1], "")

    def test_formula_guard_keeps_numbers(self):
        self.assertEqual(export._cell("-3.5"), "-3.5")
        self.assertEqual(export._cell("-1,204"), "-1,204")
        self.assertEqual(export._cell("-foo"), "'-foo")
        self.assertEqual(export._cell("+1"), "'+1")
        self.assertEqual(export._cell("@x"), "'@x")

    def test_file_is_utf8_with_bom(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "out.csv")
            export.write_csv(path, ["FIT"], [["✓ fits"]], [[]])
            with open(path, "rb") as f:
                raw = f.read()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertIn("✓ fits".encode(), raw)

    def test_route_names_every_step(self):
        plan = bridging.BridgePlan(
            status="ok", anchor_name="Synuefe CP-Z c16-14", final_hop_ly=8.3,
            bridges=[bridging.BridgeStep("Synuefe OU-M d8-32", 1, 8.8, hop_ly=8.8, score=10.0),
                     bridging.BridgeStep("Synuefe CP-Z c16-2", 2, 12.0, hop_ly=13.2,
                                         score=7.5)])
        self.assertEqual(
            export.route_steps(plan, "Synuefe IK-X b34-1"),
            "Synuefe CP-Z c16-14 → Synuefe OU-M d8-32 (8.8 LY, bridge 10.0/10) → "
            "Synuefe CP-Z c16-2 (13.2 LY, bridge 7.5/10) → Synuefe IK-X b34-1 (8.3 LY)")

    def test_settings_for_an_area_search(self):
        query = {"mode": "bridge", "reference": "Synuefe OU-M d8-19", "target": "ignored",
                 "radius": "60", "min_bodies": "10", "max_bodies": "999",
                 "candidates": "200", "max_bridges": "2", "purpose": "scenic",
                 "hide_unfit": True, "picks": ["black_lava", "gone_in_a_later_version"]}
        rows = dict(export.settings_rows(query, summary="38 targets  ·  best 52.8", searched="2026-12-16 21:05",
                                         exported="2026-12-17 09:00", app_version="1.5.0"))
        self.assertEqual(rows["Exported by"], "EDCS 1.5.0")
        self.assertEqual(rows["Search"], "Bridge targets")
        self.assertEqual(rows["Reference system"], "Synuefe OU-M d8-19")
        self.assertEqual(rows["Bodies"], "10 – 999")
        self.assertEqual(rows["Max bridges"], "2")
        self.assertEqual(rows["System purpose"], "Scenic home base (WIP)")
        self.assertEqual(rows["Hide systems that don't fit"], "Yes")
        self.assertEqual(rows["Must have"], "Black lava world (jet black with glowing magma)")
        self.assertEqual(rows["Results"], "38 targets · best 52.8")
        self.assertNotIn("System", rows)

    def test_settings_for_other_searches(self):
        direct = dict(export.settings_rows({"mode": "direct", "reference": "Sol", "radius": "40",
                                            "purpose": "none", "picks": []}))
        self.assertNotIn("Max bridges", direct)
        self.assertNotIn("Hide systems that don't fit", direct)
        self.assertEqual(direct["System purpose"], "None (general meta)")
        self.assertEqual(direct["Must have"], "Anything")
        target = dict(export.settings_rows({"mode": "target", "target": "HIP 31225",
                                            "reference": "Sol", "max_bridges": "3",
                                            "purpose": "scenic", "picks": ["black_lava"]}))
        self.assertEqual(target["System"], "HIP 31225")
        for unused in ("Reference system", "Radius LY", "Must have",
                       "Hide systems that don't fit"):
            self.assertNotIn(unused, target)

    def test_settings_above_the_table(self):
        text = export.as_csv(HEADINGS, ROWS, NOTES, [("Search", "Direct claims"),
                                                     ("Reference system", "=odd")])
        data = list(csv.reader(io.StringIO(text)))
        self.assertEqual(data[:3], [["Search", "Direct claims"],
                                    ["Reference system", "'=odd"], []])
        self.assertEqual(data[3][0], "Score")

    def test_file_name(self):
        self.assertEqual(export.file_name(["EDCS", "Synuefe OU-M d8-19 50 LY", "2026-12-16"]),
                         "EDCS Synuefe OU-M d8-19 50 LY 2026-12-16.csv")
        self.assertEqual(export.file_name(["EDCS", 'a/b:c*?"<>|', ""]), "EDCS abc.csv")
        self.assertEqual(export.file_name([""]), "EDCS results.csv")


if __name__ == "__main__":
    unittest.main()
