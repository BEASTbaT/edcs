# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Offline tests for the watchlist: what a check reports as news.

Run from the project root:  python3 -m unittest discover tests
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bridging  # noqa: E402
import state  # noqa: E402
import watchlist  # noqa: E402

FREE = {"population": 0, "stations": []}
CLAIMED = {"population": 0, "stations": [], "is_being_colonised": True}


def plan(*bridges, start="Pop", pretend=False):
    return bridging.BridgePlan(
        status="ok", anchor_name=start, anchor_pretend=pretend,
        bridges=[bridging.BridgeStep(name, id64, 10.0) for name, id64 in bridges])


class EntryTest(unittest.TestCase):
    def test_new_entry_keeps_the_route(self):
        e = watchlist.make_entry(1, "Target", plan=plan(("B1", 2), ("B2", 3)), now=100.0)
        self.assertEqual([b["name"] for b in e["bridges"]], ["B1", "B2"])
        self.assertEqual(e["route_from"], "Pop")
        self.assertTrue(e["seen"])
        self.assertIsNone(e["checked_at"])

    def test_route_from_a_pretend_colony_is_marked(self):
        e = watchlist.make_entry(1, "T", plan=plan(("B1", 2), start="Home", pretend=True))
        self.assertEqual(e["route_from"], "Home ◇")

    def test_only_a_planned_route_replaces_the_kept_one(self):
        e = watchlist.make_entry(1, "T", plan=plan(("B1", 2)))
        self.assertFalse(watchlist.set_route(e, None))
        self.assertFalse(watchlist.set_route(e, bridging.BridgePlan(status="none")))
        self.assertEqual(e["bridges"], [{"id64": 2, "name": "B1"}])
        self.assertFalse(watchlist.set_route(e, plan(("B1", 2))))   # same route
        e["taken"] = {"2": "it has been colonised"}
        self.assertTrue(watchlist.set_route(e, plan(("B9", 9))))
        self.assertEqual(e["taken"], {})   # the taken bridge isn't on the route now
        # Now in claim range: the bridges kept for it go.
        self.assertTrue(watchlist.set_route(e, bridging.BridgePlan(status="direct")))
        self.assertEqual((e["bridges"], e["route_from"]), ([], ""))

    def test_ids_to_check(self):
        systems = {"1": watchlist.make_entry(1, "A", plan=plan(("B", 5))),
                   "2": watchlist.make_entry(2, "C", plan=plan(("B", 5), ("D", 6)))}
        targets, every = watchlist.ids_to_check(systems)
        self.assertEqual(targets, [1, 2])
        self.assertEqual(every, [1, 2, 5, 6])


class CheckTest(unittest.TestCase):
    def test_nothing_changed(self):
        e = watchlist.make_entry(1, "T", plan=plan(("B1", 2)))
        self.assertEqual(watchlist.apply_check(e, {1: FREE, 2: FREE}, {1: ""}, now=5.0), [])
        self.assertEqual(e["checked_at"], 5.0)
        self.assertEqual(watchlist.status(e), ("✓ Still unclaimed", "good"))
        self.assertTrue(e["seen"])

    def test_target_claimed(self):
        e = watchlist.make_entry(1, "T")
        found = watchlist.apply_check(e, {1: CLAIMED}, {})
        self.assertEqual(found, [f"T: {watchlist.IN_PROGRESS}"])
        self.assertFalse(e["seen"])
        self.assertEqual(watchlist.status(e)[1], "bad")
        # Reported once, not on every check after.
        self.assertEqual(watchlist.apply_check(e, {1: CLAIMED}, {}), [])

    def test_bridge_taken_then_free_again(self):
        e = watchlist.make_entry(1, "T", plan=plan(("B1", 2), ("B2", 3)))
        found = watchlist.apply_check(e, {1: FREE, 2: FREE, 3: CLAIMED}, {})
        self.assertEqual(len(found), 1)
        self.assertIn("B2, a bridge on your route to T", found[0])
        text, kind = watchlist.status(e)
        self.assertEqual(kind, "warn")
        self.assertIn("B2 claimed (yours?", text)
        found = watchlist.apply_check(e, {3: FREE}, {})   # the claim fell through
        self.assertEqual(found, ["B2, a bridge on your route to T, is free again"])
        self.assertEqual(e["taken"], {})

    def test_target_free_again(self):
        e = watchlist.make_entry(1, "T")
        watchlist.apply_check(e, {1: CLAIMED}, {})
        found = watchlist.apply_check(e, {1: FREE}, {})
        self.assertEqual(len(found), 1)
        self.assertIn("T is claimable again", found[0])
        self.assertEqual(watchlist.status(e)[1], "good")

    def test_locks_live_records_cant_see_stay(self):
        e = watchlist.make_entry(1, "T", claimed="it needs a permit", locked="it needs a permit")
        self.assertEqual(watchlist.apply_check(e, {1: FREE}, {}), [])
        self.assertEqual(e["claimed"], "it needs a permit")

    def test_raven_activity_is_a_hint(self):
        e = watchlist.make_entry(1, "T", raven="")
        found = watchlist.apply_check(e, {1: FREE}, {1: "architect CMDR X"})
        self.assertEqual(found, ["T on Raven Colonial: architect CMDR X"])
        self.assertIn("a hint, not a claim", watchlist.status(e)[0])

    def test_what_the_player_saw_isnt_news(self):
        e = watchlist.make_entry(1, "T", claimed="it has been colonised", raven="nicknamed “Home”",
                                 taken={"2": "it is populated"}, plan=plan(("B1", 2)))
        rec = {"population": 0, "stations": [], "is_colonised": True}
        self.assertEqual(watchlist.apply_check(e, {1: rec, 2: {"population": 5}},
                                               {1: "nicknamed “Home”"}), [])

    def test_unreached_systems_keep_what_was_known(self):
        e = watchlist.make_entry(1, "T", claimed="it has been colonised")
        e["checked_at"] = 1.0
        self.assertEqual(watchlist.apply_check(e, {}, {}, now=9.0), [])
        self.assertEqual(e["claimed"], "it has been colonised")
        self.assertEqual(e["checked_at"], 1.0)

    def test_alerts_are_capped(self):
        e = watchlist.make_entry(1, "T")
        for n in range(watchlist.MAX_ALERTS + 5):
            watchlist.apply_check(e, {}, {1: f"nicknamed “{n}”"})
        self.assertEqual(len(e["alerts"]), watchlist.MAX_ALERTS)

    def test_unseen_and_due(self):
        systems = {"1": watchlist.make_entry(1, "A"), "2": watchlist.make_entry(2, "B")}
        watchlist.apply_check(systems["2"], {2: CLAIMED}, {})
        self.assertEqual(watchlist.unseen(systems), 1)
        self.assertTrue(watchlist.due(None))
        self.assertFalse(watchlist.due(1000.0, now=1000.0 + 600))
        self.assertTrue(watchlist.due(1000.0, now=1000.0 + watchlist.STARTUP_MIN_AGE_S))


class NormaliseTest(unittest.TestCase):
    def test_bad_entries(self):
        self.assertIsNone(watchlist.normalise("1", "not a dict"))
        self.assertIsNone(watchlist.normalise("abc", {"name": "T"}))
        self.assertIsNone(watchlist.normalise("1", {"id64": 1}))   # no name
        e = watchlist.normalise("7", {"name": "T", "bridges": [{"id64": "2", "name": "B"},
                                                             {"name": "no id"}, "junk"],
                                      "taken": ["wrong"], "alerts": "wrong",
                                      "added_at": "yesterday", "seen": False,
                                      "anchor": {"name": "A"}})
        self.assertEqual(e["id64"], 7)
        self.assertEqual(e["bridges"], [{"id64": 2, "name": "B"}])
        self.assertEqual((e["taken"], e["alerts"], e["added_at"]), ({}, [], 0.0))
        self.assertFalse(e["seen"])
        self.assertIsNone(e["anchor"])
        # A normalised entry works with every function.
        watchlist.apply_check(e, {7: CLAIMED, 2: FREE}, {7: "x"})
        watchlist.status(e)


class StorageTest(unittest.TestCase):
    def test_round_trip_and_bad_files(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(state, "config_dir", lambda: tmp):
            self.assertEqual(state.load_watch(), {"systems": {}, "checked_at": None})
            data = {"systems": {"1": watchlist.make_entry(1, "T", plan=plan(("B", 2)))},
                    "checked_at": 50.0}
            state.save_watch(data)
            back = state.load_watch()
            self.assertEqual(back["checked_at"], 50.0)
            self.assertEqual(back["systems"]["1"]["bridges"], [{"id64": 2, "name": "B"}])
            state.save_watch({"systems": {"1": {"name": "broken"}, "x": {"id64": "y"}},
                              "checked_at": "soon"})
            back = state.load_watch()
            self.assertEqual(list(back["systems"]), ["1"])   # the unusable one is dropped
            self.assertEqual(back["systems"]["1"]["name"], "broken")
            self.assertIsNone(back["checked_at"])
            with open(state.watch_path(), "w", encoding="utf-8") as fh:
                fh.write("not json")
            self.assertEqual(state.load_watch()["systems"], {})


if __name__ == "__main__":
    unittest.main()
