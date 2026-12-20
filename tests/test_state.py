# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Offline tests for session snapshots and the updater's version logic.

Run from the project root:  python3 -m unittest discover tests
"""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bridging  # noqa: E402
import purposes  # noqa: E402
import scoring  # noqa: E402
import state  # noqa: E402
import updater  # noqa: E402


def sample_score() -> scoring.SystemScore:
    s = scoring.SystemScore(name="Test", id64=42, distance=12.5, nearest_populated=21.0,
                            breakdown=[("Rings", 4.0)], high_value_worlds=["ELW"])
    s.purpose = purposes.PurposeFit(key="supply", score=71.0, fits=True,
                                    checks=[(True, "four markets")],
                                    parts=[("Markets", 20.0, 40.0)],
                                    roles=[("Test 1", "refinery port")])
    return s


def sample_plan() -> bridging.BridgePlan:
    return bridging.BridgePlan(
        status="ok", anchor_name="Home", final_hop_ly=9.0,
        bridges=[bridging.BridgeStep(name="Hop A", id64=1, nearest_populated=14.0,
                                     hop_ly=14.0, score=7.5, notes=["scoopable"])])


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {"XDG_CONFIG_HOME": self.tmp.name, "APPDATA": self.tmp.name}
        self.env = mock.patch.dict(os.environ, env)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_flags_round_trip(self):
        self.assertEqual(state.load_flags(), {})
        state.save_flags({"42": {"name": "Test", "at": 1.5}})
        self.assertEqual(state.load_flags(), {"42": {"name": "Test", "at": 1.5}})
        state.save_flags({})
        self.assertEqual(state.load_flags(), {})

    def test_visited_round_trip(self):
        self.assertEqual(state.load_visited(), {})
        state.save_visited({"7": {"name": "Synuefe ZY-Z c16-8", "at": 2.0}})
        self.assertEqual(state.load_visited(), {"7": {"name": "Synuefe ZY-Z c16-8", "at": 2.0}})

    def test_damaged_flags_file_is_ignored(self):
        with open(state.flags_path(), "w", encoding="utf-8") as fh:
            fh.write("{not json")
        self.assertEqual(state.load_flags(), {})

    def test_round_trip_through_json(self):
        results = {"scores": [state.score_to_dict(sample_score())],
                   "hits": {"42": {"id64": 42, "name": "Test"}},
                   "plans": {"42": state.plan_to_dict(sample_plan())}}
        state.save_session({"settings": {"mode": "bridge"}, "results": results})
        snap = state.load_session()
        self.assertEqual(snap["settings"]["mode"], "bridge")
        scores, hits, plans = state.restore_results(snap["results"])
        s, p = scores[0], plans["42"]
        self.assertEqual((s.name, s.id64, s.purpose.score), ("Test", 42, 71.0))
        self.assertEqual(s.purpose.checks[0][1], "four markets")
        self.assertEqual(p.first_claim, "Hop A")
        self.assertEqual(p.bridges[0].notes, ["scoopable"])
        self.assertEqual(hits["42"]["name"], "Test")

    def test_unknown_fields_are_ignored(self):
        d = state.score_to_dict(sample_score())
        d["field_from_the_future"] = 1
        self.assertEqual(state.score_from_dict(d).name, "Test")

    def test_bad_file_is_ignored(self):
        with open(state.session_path(), "w") as fh:
            fh.write("{not json")
        self.assertIsNone(state.load_session())
        with open(state.session_path(), "w") as fh:
            json.dump({"format": 999}, fh)
        self.assertIsNone(state.load_session())

    def test_named_saves(self):
        state.add_save("First", {"settings": {}})
        state.add_save("Second / with odd chars", {"settings": {}})
        names = sorted(n for _p, n, _t in state.list_saves())
        self.assertEqual(names, ["First", "Second / with odd chars"])
        path = state.list_saves()[0][0]
        state.delete_save(path)
        self.assertEqual(len(state.list_saves()), 1)

    def test_prefs_default_and_round_trip(self):
        self.assertEqual(state.load_prefs(),
                         {"check_updates": True, "seen_version": "", "hidden_columns": [],
                          "page": "colonisation"})
        state.save_prefs({"check_updates": False, "seen_version": "1.5.0",
                          "hidden_columns": ["star"], "junk": 1})
        self.assertEqual(state.load_prefs(), {"check_updates": False, "seen_version": "1.5.0",
                                              "hidden_columns": ["star"],
                                              "page": "colonisation"})

    def test_age_text(self):
        self.assertEqual(state.age_text(1000, now=1030), "just now")
        self.assertEqual(state.age_text(0, now=7200), "2 hours ago")
        self.assertEqual(state.age_text(0, now=3 * 86400), "3 days ago")


class VersionTest(unittest.TestCase):
    def test_compare(self):
        self.assertTrue(updater.is_newer("v1.0.1", "1.0.0"))
        self.assertTrue(updater.is_newer("1.10.0", "1.9.3"))
        self.assertFalse(updater.is_newer("v1.0.0", "1.0.0"))
        self.assertFalse(updater.is_newer("0.9", "1.0.0"))

    def test_release_notes_drop_the_policy_footer(self):
        body = ("Faster searches.\n\n<!-- edcs:footer -->\n---\n"
                "[Privacy policy](https://example.org)")
        self.assertEqual(updater.release_notes(body), "Faster searches.")
        self.assertEqual(updater.release_notes("  Just notes \n"), "Just notes")

    def test_source_run_cannot_self_update(self):
        self.assertFalse(getattr(sys, "frozen", False))
        self.assertIsNone(updater.installed_file())
        self.assertFalse(updater.can_self_update())


if __name__ == "__main__":
    unittest.main()
