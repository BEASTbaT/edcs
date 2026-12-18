# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Offline tests for the bridge planner, using a fake galaxy instead of Spansh.

Run from the project root:  python3 -m unittest discover tests
"""

import math
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bridging  # noqa: E402
import scoring  # noqa: E402

POP = {"name": "Pop", "id64": 1, "x": 0.0, "y": 0.0, "z": 0.0, "population": 1000}


def system(name, id64, x, y=0.0, *, star="M (Red dwarf) Star", companion_ls=None,
           **extra):
    bodies = [{"type": "Star", "is_main_star": True, "subtype": star,
               "distance_to_arrival": 0.0}]
    if companion_ls is not None:
        bodies.append({"type": "Star", "is_main_star": False,
                       "subtype": "L (Brown dwarf) Star",
                       "distance_to_arrival": companion_ls})
    hit = {"name": name, "id64": id64, "x": float(x), "y": float(y), "z": 0.0,
           "population": 0, "body_count": len(bodies), "bodies": bodies}
    hit.update(extra)
    return hit


class FakeGalaxy:
    """Nearest-populated distances are computed from the populated systems."""

    def __init__(self, systems):
        self.systems = systems
        self.calls = []
        populated = [s for s in systems if s.get("population")]
        for s in systems:
            near = min(populated, key=lambda p: self._d(s, p))
            s["nearest_populated_distance"] = self._d(s, near)
            s["nearest_populated_id64"] = near["id64"]

    @staticmethod
    def _d(a, b):
        return math.dist((a["x"], a["y"], a["z"]), (b["x"], b["y"], b["z"]))

    def neighbours(self, name):
        self.calls.append(name)
        ref = next(s for s in self.systems if s["name"] == name)
        out = []
        for s in self.systems:
            d = self._d(ref, s)
            if d <= 15.0:
                out.append(dict(s, distance=d))
        return sorted(out, key=lambda h: h["nearest_populated_distance"])

    def names(self, ids):
        return {s["id64"]: s["name"] for s in self.systems if s["id64"] in ids}

    def get(self, name):
        return next(s for s in self.systems if s["name"] == name)


class MinBridgesTest(unittest.TestCase):
    def test_bounds(self):
        self.assertEqual(bridging.min_bridges(10.0), 0)
        self.assertEqual(bridging.min_bridges(15.0), 0)   # exactly in range
        self.assertEqual(bridging.min_bridges(15.01), 1)
        self.assertEqual(bridging.min_bridges(30.0), 1)
        self.assertEqual(bridging.min_bridges(44.9), 2)


class ScoopableTest(unittest.TestCase):
    def test_classes(self):
        self.assertTrue(scoring.is_scoopable("M (Red dwarf) Star"))
        self.assertTrue(scoring.is_scoopable("K (Yellow-Orange giant) Star"))
        for s in ("MS-type Star", "White Dwarf (DA) Star", "Neutron Star",
                  "Black Hole", "L (Brown dwarf) Star", "T Tauri Star", "", None):
            self.assertFalse(scoring.is_scoopable(s), s)


class PlanRouteTest(unittest.TestCase):
    def test_one_bridge(self):
        g = FakeGalaxy([POP, system("B", 2, 13), system("T", 3, 26)])
        plan = bridging.plan_route(g.get("T"), 3, g.neighbours, g.names)
        self.assertEqual(plan.status, "ok")
        self.assertEqual([b.name for b in plan.bridges], ["B"])
        self.assertEqual(plan.anchor_name, "Pop")
        self.assertAlmostEqual(plan.final_hop_ly, 13.0)
        self.assertAlmostEqual(plan.bridges[0].hop_ly, 13.0)

    def test_backtracks_past_attractive_dead_end(self):
        # "Shiny" passes the distance bound and scores best as the last
        # bridge, but B1 is 15.65 LY from it, so it leads nowhere; the planner
        # must back off and go through the lower-scoring "Plain".
        g = FakeGalaxy([
            POP,
            system("B1", 2, 14, y=-3),
            system("Plain", 3, 28, y=-3, companion_ls=40000),
            system("Shiny", 4, 28, y=4),
            system("T", 5, 42),
        ])
        target = g.get("T")
        shiny = bridging.score_bridge(g.get("Shiny")).score
        plain = bridging.score_bridge(g.get("Plain")).score
        self.assertGreater(shiny, plain)
        plan = bridging.plan_route(target, 3, g.neighbours, g.names)
        self.assertEqual(plan.status, "ok")
        self.assertEqual([b.name for b in plan.bridges], ["B1", "Plain"])
        self.assertIn("Shiny", g.calls)  # it really was tried first

    def test_prefers_better_bridge(self):
        g = FakeGalaxy([
            POP,
            system("Far", 2, 13, companion_ls=40000),
            system("Red", 3, 12, y=1),
            system("T", 4, 25),
        ])
        plan = bridging.plan_route(g.get("T"), 2, g.neighbours, g.names)
        self.assertEqual([b.name for b in plan.bridges], ["Red"])

    def test_skips_unclaimable_and_needs_more_bridges(self):
        # Direct-line bridge is taken (has a faction); a 2-hop detour exists.
        g = FakeGalaxy([
            POP,
            system("Taken", 2, 13, controlling_minor_faction="Someone"),
            system("D1", 3, 10, y=-8),
            system("D2", 4, 20, y=-6),
            system("T", 5, 26),
        ])
        plan = bridging.plan_route(g.get("T"), 3, g.neighbours, g.names)
        self.assertEqual(plan.status, "ok")
        self.assertEqual([b.name for b in plan.bridges], ["D1", "D2"])

    def test_avoids_flagged_bridges(self):
        # Same layout as above, but the direct-line bridge is only flagged
        # by the player; the planner must still detour.
        g = FakeGalaxy([
            POP,
            system("Flagged", 2, 13),
            system("D1", 3, 10, y=-8),
            system("D2", 4, 20, y=-6),
            system("T", 5, 26),
        ])
        plan = bridging.plan_route(g.get("T"), 3, g.neighbours, g.names)
        self.assertEqual([b.name for b in plan.bridges], ["Flagged"])
        plan = bridging.plan_route(g.get("T"), 3, g.neighbours, g.names, avoid={2})
        self.assertEqual(plan.status, "ok")
        self.assertEqual([b.name for b in plan.bridges], ["D1", "D2"])
        plan = bridging.plan_route(g.get("T"), 3, g.neighbours, g.names, avoid={2, 3})
        self.assertEqual(plan.status, "none")

    def test_no_route_within_limit(self):
        g = FakeGalaxy([POP, system("B1", 2, 14), system("B2", 3, 28),
                        system("T", 4, 42)])
        plan = bridging.plan_route(g.get("T"), 1, g.neighbours, g.names)
        self.assertEqual(plan.status, "none")
        plan = bridging.plan_route(g.get("T"), 2, g.neighbours, g.names)
        self.assertEqual(plan.status, "ok")

    def test_gap_too_wide(self):
        g = FakeGalaxy([POP, system("B1", 2, 14), system("T", 3, 40)])
        plan = bridging.plan_route(g.get("T"), 5, g.neighbours, g.names)
        self.assertEqual(plan.status, "none")

    def test_direct_target(self):
        g = FakeGalaxy([POP, system("T", 2, 12)])
        plan = bridging.plan_route(g.get("T"), 3, g.neighbours, g.names)
        self.assertEqual(plan.status, "direct")
        self.assertEqual(g.calls, [])

    def test_flags_competing_claim(self):
        g = FakeGalaxy([POP, system("B", 2, 13), system("T", 3, 26),
                        system("Rival", 4, 20, y=5, is_being_colonised=True)])
        plan = bridging.plan_route(g.get("T"), 2, g.neighbours, g.names)
        self.assertEqual(len(plan.competing), 1)
        self.assertIn("Rival", plan.competing[0])

    def test_cancel(self):
        g = FakeGalaxy([POP, system("B", 2, 13), system("T", 3, 26)])
        ev = threading.Event()
        ev.set()
        with self.assertRaises(bridging.RouteCancelled):
            bridging.plan_route(g.get("T"), 2, g.neighbours, g.names, ev)

    def test_companion_star_lowers_bridge_score(self):
        near = bridging.score_bridge(system("A", 1, 0))
        far = bridging.score_bridge(system("B", 2, 0, companion_ls=200000))
        self.assertGreater(near.score, far.score)


class ApplyRouteTest(unittest.TestCase):
    def _score(self, base=100.0, npd=26.0):
        s = scoring.SystemScore(name="T", id64=1, distance=0.0, nearest_populated=npd)
        s.score = s.base_score = base
        return s

    def test_bridges_do_not_lower_the_score(self):
        s = self._score(npd=26.0)
        bridging.apply_route(s, None)
        self.assertTrue(s.bridge_estimate)
        self.assertEqual((s.bridges, s.score), (1, 100.0))
        plan = bridging.BridgePlan(status="ok", bridges=[
            bridging.BridgeStep(name="B", id64=2, nearest_populated=13, score=4.0),
            bridging.BridgeStep(name="C", id64=3, nearest_populated=20, score=2.0)])
        bridging.apply_route(s, plan)
        self.assertFalse(s.bridge_estimate)
        self.assertEqual((s.bridges, s.score), (2, 100.0))

    def test_no_route_has_no_score_until_replanned(self):
        s = self._score()
        bridging.apply_route(s, bridging.BridgePlan(status="none"))
        self.assertIsNone(s.score)
        bridging.apply_route(s, bridging.BridgePlan(status="direct"))
        self.assertEqual((s.bridges, s.score), (0, 100.0))




class CarryAvoidedTest(unittest.TestCase):
    """A re-planned route remembers the flagged systems it goes around, so
    the player can unflag them from the route again."""

    def plan(self, *bridges, avoided=(), skipped=(), status="ok"):
        return bridging.BridgePlan(
            status=status, avoided=[dict(a) for a in avoided], planned_around=list(skipped),
            bridges=[bridging.BridgeStep(name=n, id64=i, nearest_populated=10.0)
                     for n, i in bridges])

    def test_flagged_bridge_is_remembered(self):
        old = self.plan(("A", 1), ("B", 2))
        new = self.plan(("A", 1), ("C", 3), skipped=[2])
        self.assertEqual(bridging.carry_avoided(old, new), [{"name": "B", "id64": 2}])

    def test_survives_a_second_replan(self):
        old = self.plan(("A", 1), ("C", 3), avoided=[{"name": "B", "id64": 2}], skipped=[2])
        new = self.plan(("D", 4), ("E", 5), skipped=[2, 3])
        got = bridging.carry_avoided(old, new)
        self.assertEqual(sorted(a["id64"] for a in got), [2, 3])

    def test_not_skipped_or_back_in_the_route_is_dropped(self):
        old = self.plan(("A", 1), avoided=[{"name": "B", "id64": 2},
                                           {"name": "C", "id64": 3}])
        new = self.plan(("C", 3), skipped=[3])          # B was unflagged first
        self.assertEqual(bridging.carry_avoided(old, new), [])

    def test_unflagged_during_the_replan_still_shows(self):
        # The planner skipped B; whether B is flagged now doesn't matter.
        old = self.plan(("A", 1), ("B", 2))
        new = self.plan(("A", 1), ("C", 3), skipped=[2])
        self.assertEqual(bridging.carry_avoided(old, new), [{"name": "B", "id64": 2}])

    def test_kept_when_no_route_is_left(self):
        old = self.plan(("A", 1))
        new = self.plan(status="none", skipped=[1])
        self.assertEqual(bridging.carry_avoided(old, new), [{"name": "A", "id64": 1}])

    def test_first_plan_avoids_nothing(self):
        self.assertEqual(bridging.carry_avoided(None, self.plan(("A", 1), skipped=[9])), [])

    def test_planner_records_what_it_skipped(self):
        g = FakeGalaxy([dict(POP), system("B1", 2, 14), system("T", 3, 27)])
        plan = bridging.plan_route(g.get("T"), 3, g.neighbours, g.names, avoid={77, 5})
        self.assertEqual(plan.planned_around, [5, 77])


if __name__ == "__main__":
    unittest.main()
