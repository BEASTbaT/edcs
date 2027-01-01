# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
import datetime
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import blocklist  # noqa: E402
import make_blocklist  # noqa: E402


def sample(generated, **parts):
    return {"format": 1, "generated": generated, **parts}


class BlocklistTest(unittest.TestCase):
    def setUp(self):
        self.saved = (blocklist._systems, blocklist._generated)
        blocklist._systems, blocklist._generated = {}, ""

    def tearDown(self):
        blocklist._systems, blocklist._generated = self.saved

    def test_parse(self):
        systems, generated = blocklist.parse(sample(
            "2026-12-26T03:40:00Z", eddb2={"HR 560": "a crashed Sidewinder", "X": "a tourist beacon"},
            eddn={"x": "a listening post"}))
        self.assertEqual(generated, "2026-12-26T03:40:00Z")
        self.assertEqual(systems["hr 560"], "a crashed Sidewinder")
        self.assertEqual(systems["x"], "a listening post")     # EDDN wins
        for bad in ({}, {"format": 2, "eddn": {"a": "b"}}, sample("2026-12-26T00:00:00Z"),
                    "not a dict"):
            with self.assertRaises(ValueError):
                blocklist.parse(bad)

    def test_newer_list_wins(self):
        self.assertTrue(blocklist._use(sample("2026-12-25T00:00:00Z", eddn={"a": "x"})))
        self.assertFalse(blocklist._use(sample("2026-12-24T00:00:00Z", eddn={"b": "y"})))
        self.assertEqual(blocklist.held_site("A"), "x")
        self.assertEqual(blocklist.held_site("b"), "")
        self.assertTrue(blocklist._use(sample("2026-12-26T00:00:00Z", eddn={"b": "y"})))
        self.assertEqual(blocklist.held_site("a"), "")

    def test_age_and_staleness(self):
        self.assertIsNone(blocklist.age_days())
        self.assertTrue(blocklist.is_stale())
        self.assertIn("missing", blocklist.describe())
        now = datetime.datetime.now(datetime.timezone.utc)
        blocklist._use(sample((now - datetime.timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                              eddn={"a": "x"}))
        self.assertFalse(blocklist.is_stale())
        self.assertIn("today", blocklist.describe())
        blocklist._use(sample((now + datetime.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                              eddn={"a": "x"}))
        later = now + datetime.timedelta(days=5)
        self.assertGreater(blocklist.age_days(later), blocklist.STALE_AFTER_DAYS)


class MakeBlocklistTest(unittest.TestCase):
    def test_fixed_signals(self):
        import bz2
        import json
        import tempfile
        lines = [
            {"message": {"StarSystem": "HIP 114458", "signals": [
                {"SignalName": "Generation Ship Achlys", "SignalType": "Megaship"}]}},
            {"message": {"StarSystem": "Ross 859", "signals": [
                {"SignalName": "Generation Ship  Odysseus", "SignalType": "Megaship"}]}},
            {"message": {"StarSystem": "HIP 73773", "signals": [
                {"SignalName": "$ListeningPost:#index=1;", "SignalType": "Generic"}]}},
            {"message": {"StarSystem": "Synuefe RA-E b45-5", "signals": [
                {"SignalName": "Guardian Beacon", "SignalType": "Generic"}]}},
            {"message": {"StarSystem": "Eol Prou IW-W e1-1110",
                         "StarPos": [-9293.0, -963.0, 19530.0], "signals": [
                {"SignalName": "$ListeningPost:#index=1;", "SignalType": "Generic"}]}},
            {"message": {"StarSystem": "HIP 44101", "signals": [
                {"SignalName": "Baliza", "SignalType": "Generic"}]}},
            {"message": {"StarSystem": "Cuspoor", "signals": [
                {"SignalName": "Ancient History", "SignalType": "TouristBeacon"}]}},
            {"message": {"StarSystem": "Sol", "signals": [
                {"SignalName": "Banner Class Bulk Cargo Ship X", "SignalType": "Megaship"},
                {"SignalName": "$MULTIPLAYER_SCENARIO42_TITLE;", "SignalType": "Generic"}]}},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "day.jsonl.bz2")
            with bz2.open(path, "wt", encoding="utf-8") as fh:
                fh.write("\n".join(json.dumps(x) for x in lines) + "\n")
            found = make_blocklist.fixed_signals([path])
        self.assertEqual(found, {"HIP 114458": "the generation ship Achlys",
                                 "Ross 859": "the generation ship Odysseus",
                                 "HIP 73773": "a listening post",
                                 "Synuefe RA-E b45-5": "a Guardian beacon",
                                 "HIP 44101": "a beacon"})


    def test_misplaced(self):
        seen_at = {"LP 855-10": [[56.0, 18.0, 27.0], [9.5, 3.2, -1.1]],
                   "Synuefe BE-R c21-20": [[-9530.5, -910.28125, 19808.125]],
                   "Nowhere Known": [[1.0, 2.0, 3.0]]}
        positions = {"LP 855-10": (9.5, 3.2, -1.1),
                     "Synuefe BE-R c21-20": (300.0, -120.0, -700.0)}
        self.assertEqual(make_blocklist.misplaced(seen_at, positions), {"Synuefe BE-R c21-20"})


if __name__ == "__main__":
    unittest.main()
