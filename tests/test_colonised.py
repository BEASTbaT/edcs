# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Offline tests for Treat as colonised: a reference system counted as
inhabited for one search, so a player can see what a colony there opens up.

Run from the project root:  python3 -m unittest discover tests
"""

import math
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bridging  # noqa: E402
import export  # noqa: E402
import spansh  # noqa: E402

from test_bridging import FakeGalaxy, system  # noqa: E402


def far_system(name, id64, x, y=0.0, real=500.0, **extra):
    """A system deep in empty space: real inhabited space is ``real`` LY off."""
    return system(name, id64, x, y, nearest_populated_distance=real,
                  nearest_populated_id64=1, **extra)


HOME = far_system("Home", 10, 0)
ANCHOR = spansh.colonised_anchor(HOME)


class AsIfColonisedTest(unittest.TestCase):
    def test_anchor_nearer_than_inhabited_space(self):
        hit = far_system("A", 11, 9)
        got = spansh.as_if_colonised(hit, ANCHOR)
        self.assertAlmostEqual(got["nearest_populated_distance"], 9.0)
        self.assertEqual(got["nearest_populated_id64"], 10)
        self.assertTrue(got["as_colonised"])
        # The original is untouched: neighbour searches are cached and shared.
        self.assertEqual(hit["nearest_populated_distance"], 500.0)
        self.assertNotIn("as_colonised", hit)

    def test_inhabited_space_nearer_keeps_the_hit(self):
        hit = far_system("A", 11, 40, real=12.0)
        self.assertIs(spansh.as_if_colonised(hit, ANCHOR), hit)

    def test_only_counts_when_it_saves_bridges(self):
        # Claimable today from real inhabited space 12 LY off: the anchor
        # 4 LY away changes nothing, so it isn't "opened up" by the colony.
        today = far_system("A", 11, 4, real=12.0)
        self.assertIs(spansh.as_if_colonised(today, ANCHOR), today)
        # One bridge from real space, none from the anchor: that counts.
        bridged = far_system("B", 12, 4, real=20.0)
        self.assertTrue(spansh.as_if_colonised(bridged, ANCHOR)["as_colonised"])
        # Same number of bridges either way: real inhabited space stays.
        same = far_system("C", 13, 20, real=25.0)
        self.assertIs(spansh.as_if_colonised(same, ANCHOR), same)

    def test_unknown_distance_and_no_anchor(self):
        hit = far_system("A", 11, 20, real=None)
        self.assertAlmostEqual(spansh.as_if_colonised(hit, ANCHOR)["nearest_populated_distance"], 20.0)
        self.assertIs(spansh.as_if_colonised(hit, None), hit)

    def test_applying_twice_changes_nothing(self):
        once = spansh.as_if_colonised(far_system("A", 11, 9), ANCHOR)
        self.assertIs(spansh.as_if_colonised(once, ANCHOR), once)

    def test_anchor_keeps_what_it_needs(self):
        self.assertEqual(set(ANCHOR), {"name", "id64", "x", "y", "z",
                                       "nearest_populated_distance"})


class FakeSearch:
    """Answers systems searches from a list, honouring the filters the
    search sends (distance from the reference, nearest-populated range,
    coordinate boxes) and recording each payload."""

    def __init__(self, systems):
        self.systems = systems
        self.payloads = []

    def __call__(self, payload):
        self.payloads.append(payload)
        f = payload["filters"]
        ref = next(s for s in self.systems if s["name"] == payload["reference_system"])
        out = []
        for s in self.systems:
            d = math.dist((s["x"], s["y"], s["z"]), (ref["x"], ref["y"], ref["z"]))
            if not float(f["distance"]["min"]) <= d <= float(f["distance"]["max"]):
                continue
            npd = f.get("nearest_populated_distance")
            if npd and not npd["value"][0] <= (s["nearest_populated_distance"] or 0) <= npd["value"][1]:
                continue
            if any(axis in f and not f[axis]["value"][0] <= s[axis] <= f[axis]["value"][1]
                   for axis in "xyz"):
                continue
            out.append(dict(s, distance=d))
        sort = payload["sort"][0]
        if "distance" in sort:
            out.sort(key=lambda h: h["distance"])
        else:
            out.sort(key=lambda h: -h["body_count"])
        size, page = payload["size"], payload["page"]
        return out[page * size:(page + 1) * size], len(out)


class SearchAsColonisedTest(unittest.TestCase):
    def search(self, systems, populated_ly, radius=100.0, anchor=ANCHOR):
        fake = FakeSearch(systems)
        with mock.patch.object(spansh, "_search_page", fake):
            hits = spansh.search_candidates("Home", radius, 1, 999, 50,
                                            populated_ly=populated_ly, anchor=anchor)
        return hits, fake.payloads

    def test_direct_lists_the_claim_range_of_the_reference(self):
        systems = [HOME, far_system("Near", 11, 9), far_system("Edge", 12, 15),
                   far_system("Out", 13, 20)]
        hits, payloads = self.search(systems, (0.0, 15.0))
        self.assertEqual(sorted(h["name"] for h in hits), ["Edge", "Near"])
        self.assertTrue(all(h["as_colonised"] for h in hits))
        # Real inhabited space is 500 LY off: one search, the shell around
        # the reference, without the nearest-populated filter.
        self.assertEqual(len(payloads), 1)
        self.assertNotIn("nearest_populated_distance", payloads[0]["filters"])
        self.assertEqual(payloads[0]["filters"]["distance"], {"min": "0.0", "max": "15.0"})

    def test_bridge_targets_skip_the_claim_range(self):
        systems = [HOME, far_system("Near", 11, 9), far_system("Edge", 12, 15),
                   far_system("Mid", 13, 20), far_system("Far", 14, 44),
                   far_system("Beyond", 15, 46)]
        hits, payloads = self.search(systems, (15.0, 45.0))
        self.assertEqual(sorted(h["name"] for h in hits), ["Far", "Mid"])
        self.assertEqual(payloads[0]["filters"]["distance"], {"min": "15.0", "max": "45.0"})

    def test_radius_caps_the_shell(self):
        _hits, payloads = self.search([HOME], (15.0, 45.0), radius=30.0)
        self.assertEqual(payloads[0]["filters"]["distance"]["max"], "30.0")
        _hits, payloads = self.search([HOME], (15.0, 45.0), radius=10.0)
        self.assertEqual(payloads, [])   # nothing out there to find

    def test_the_reference_is_never_a_result(self):
        hits, _p = self.search([HOME, far_system("Near", 11, 9)], (0.0, 15.0))
        self.assertNotIn("Home", [h["name"] for h in hits])

    def test_near_inhabited_space_both_count(self):
        # The reference sits 30 LY from inhabited space: systems near the
        # bubble stay claimable from it, systems near the reference from that.
        home = far_system("Home", 10, 0, real=30.0)
        anchor = spansh.colonised_anchor(home)
        bubble_side = far_system("Bubble side", 11, -25, real=5.0)
        home_side = far_system("Home side", 12, 10, real=40.0)
        hits, payloads = self.search([home, bubble_side, home_side], (0.0, 15.0),
                                     radius=40.0, anchor=anchor)
        self.assertEqual(len(payloads), 2)
        got = {h["name"]: h for h in hits}
        self.assertEqual(set(got), {"Bubble side", "Home side"})
        self.assertNotIn("as_colonised", got["Bubble side"])
        self.assertTrue(got["Home side"]["as_colonised"])

    def test_what_the_colony_opens_up_comes_first(self):
        # Near the bubble, richer systems claimable today mustn't crowd out
        # the ones the colony opens up when the candidate limit cuts.
        home = far_system("Home", 10, 0, real=30.0)
        anchor = spansh.colonised_anchor(home)
        today = [far_system(f"Today {i}", 20 + i, -25, i, real=5.0) for i in range(3)]
        for t in today:
            t["body_count"] = 50
        opened = far_system("Opened", 12, 10, real=40.0)
        richer = far_system("Opened rich", 13, 12, real=40.0)
        opened["body_count"], richer["body_count"] = 3, 9
        fake = FakeSearch([home, *today, opened, richer])
        with mock.patch.object(spansh, "_search_page", fake):
            hits = spansh.search_candidates("Home", 40.0, 1, 999, 3,
                                            populated_ly=(0.0, 15.0), anchor=anchor)
        self.assertEqual([h["name"] for h in hits], ["Opened rich", "Opened", "Today 0"])

    def test_claimed_systems_are_still_left_out(self):
        hits, _p = self.search([HOME, far_system("Taken", 11, 9, is_being_colonised=True)],
                               (0.0, 15.0))
        self.assertEqual(hits, [])


class NeighboursTowardTest(unittest.TestCase):
    def test_keeps_the_sphere_nearest_the_anchor_first(self):
        node = far_system("Node", 20, 40)
        systems = [HOME, node, far_system("Toward", 21, 28), far_system("Away", 22, 52),
                   far_system("Corner", 23, 30, 12)]   # in the box, outside the sphere
        fake = FakeSearch(systems)
        with mock.patch.object(spansh, "_search_page", fake):
            got = spansh.neighbours_toward(node, ANCHOR)
        names = [h["name"] for h in got]
        self.assertEqual(names[0], "Toward")
        self.assertNotIn("Corner", names)
        self.assertNotIn("Away", names)     # further from the anchor than the node
        self.assertAlmostEqual(got[0]["distance"], 12.0)   # measured from the node
        self.assertEqual(fake.payloads[0]["reference_system"], "Home")


class PlanFromColonisedTest(unittest.TestCase):
    def galaxy(self, *systems):
        pop = {"name": "Pop", "id64": 1, "x": -600.0, "y": 0.0, "z": 0.0,
               "population": 1000}
        return FakeGalaxy([pop, HOME, *systems])

    def test_route_starts_at_the_reference(self):
        g = self.galaxy(system("B", 2, 13), system("T", 3, 26))
        plan = bridging.plan_route(g.get("T"), 3, g.neighbours, g.names, anchor=ANCHOR)
        self.assertEqual(plan.status, "ok")
        self.assertEqual([b.name for b in plan.bridges], ["B"])
        self.assertTrue(plan.anchor_pretend)
        self.assertEqual(plan.anchor_name, "Home")
        self.assertAlmostEqual(plan.anchor_distance, 13.0)
        self.assertAlmostEqual(plan.bridges[0].hop_ly, 13.0)

    def test_without_the_option_there_is_no_route(self):
        g = self.galaxy(system("B", 2, 13), system("T", 3, 26))
        self.assertEqual(bridging.plan_route(g.get("T"), 3, g.neighbours, g.names).status,
                         "none")

    def test_target_in_range_of_the_reference(self):
        g = self.galaxy(system("T", 3, 12))
        plan = bridging.plan_route(g.get("T"), 3, g.neighbours, g.names, anchor=ANCHOR)
        self.assertEqual(plan.status, "direct")
        self.assertTrue(plan.anchor_pretend)
        self.assertIn("Home", plan.message)

    def test_reference_is_not_a_bridge_or_a_rival(self):
        # The reference being claimed (likely the player's own claim) is no
        # warning, and it never shows up as a bridge to itself.
        home = dict(HOME, is_being_colonised=True)
        pop = {"name": "Pop", "id64": 1, "x": -600.0, "y": 0.0, "z": 0.0, "population": 1000}
        g = FakeGalaxy([pop, home, system("B", 2, 13), system("T", 3, 26)])
        plan = bridging.plan_route(g.get("T"), 3, g.neighbours, g.names,
                                   anchor=spansh.colonised_anchor(home))
        self.assertEqual(plan.competing, [])
        self.assertNotIn(10, [b.id64 for b in plan.bridges])
        # Another claim in progress near the target is still a warning.
        g = FakeGalaxy([pop, HOME, system("B", 2, 13), system("T", 3, 26),
                        system("Rival", 4, 30, is_being_colonised=True)])
        plan = bridging.plan_route(g.get("T"), 3, g.neighbours, g.names, anchor=ANCHOR)
        self.assertEqual(len(plan.competing), 1)

    def test_inhabited_space_still_wins_when_nearer(self):
        g = FakeGalaxy([{"name": "Pop", "id64": 1, "x": 0.0, "y": 0.0, "z": 0.0,
                         "population": 1000},
                        system("Home", 10, 200), system("B", 2, 13), system("T", 3, 26)])
        anchor = spansh.colonised_anchor(g.get("Home"))
        plan = bridging.plan_route(g.get("T"), 3, g.neighbours, g.names, anchor=anchor)
        self.assertEqual(plan.status, "ok")
        self.assertFalse(plan.anchor_pretend)
        self.assertEqual(plan.anchor_name, "Pop")

    def test_full_page_asks_toward_the_reference(self):
        g = self.galaxy(system("B", 2, 13), system("T", 3, 26))
        calls = []

        def full_page(name):
            found = g.neighbours(name)
            return found + [system(f"Filler {i}", 1000 + i, 26, 0.5, population=5)
                            for i in range(spansh.NEIGHBOUR_PAGE - len(found))]

        def toward(node, anchor):
            calls.append(node["name"])
            return [h for h in g.neighbours(node["name"]) if h["name"] == "B"]

        plan = bridging.plan_route(g.get("T"), 3, full_page, g.names, anchor=ANCHOR,
                                   toward=toward)
        self.assertEqual(calls, ["T"])
        self.assertEqual([b.name for b in plan.bridges], ["B"])

    def test_no_extra_search_when_the_reference_is_out_of_reach(self):
        far_anchor = spansh.colonised_anchor(far_system("Far home", 10, -200))
        g = self.galaxy(system("B", 2, 13), system("T", 3, 26))

        def full_page(name):
            found = g.neighbours(name)
            return found + [system(f"Filler {i}", 1000 + i, 26, 0.5, population=5)
                            for i in range(spansh.NEIGHBOUR_PAGE - len(found))]

        bridging.plan_route(g.get("T"), 3, full_page, g.names, anchor=far_anchor,
                            toward=lambda *_a: self.fail("anchor can't help"))

    def test_no_extra_search_below_a_full_page(self):
        g = self.galaxy(system("B", 2, 13), system("T", 3, 26))
        plan = bridging.plan_route(g.get("T"), 3, g.neighbours, g.names, anchor=ANCHOR,
                                   toward=lambda *_a: self.fail("not needed"))
        self.assertEqual(plan.status, "ok")


class ExportTest(unittest.TestCase):
    def test_route_marks_the_start(self):
        plan = bridging.BridgePlan(status="ok", anchor_name="Home", anchor_pretend=True,
                                   final_hop_ly=13.0,
                                   bridges=[bridging.BridgeStep("B", 2, 13.0, hop_ly=13.0,
                                                                score=7.0)])
        self.assertEqual(export.route_steps(plan, "T"),
                         "Home ◇ → B (13.0 LY, bridge 7.0/10) → T (13.0 LY)")

    def test_settings_name_it(self):
        anchor = {"name": "Home", "id64": 10}
        area = dict(export.settings_rows({"mode": "bridge", "reference": "Home",
                                          "anchor": anchor}))
        self.assertEqual(area["Treated as colonised"], "Yes (marked ◇)")
        self.assertEqual(dict(export.settings_rows({"mode": "direct", "reference": "Sol"}))
                         ["Treated as colonised"], "No")
        target = dict(export.settings_rows({"mode": "target", "target": "T",
                                            "anchor": anchor}))
        self.assertEqual(target["Treated as colonised"], "Home (marked ◇)")
        self.assertNotIn("Treated as colonised",
                         dict(export.settings_rows({"mode": "target", "target": "T"})))


if __name__ == "__main__":
    unittest.main()
