# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Offline tests for the map: its geometry, and the positions route plans
keep so the map can draw them.

Run from the project root:  python3 -m unittest discover tests
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bridging  # noqa: E402
import mapview  # noqa: E402
import spansh  # noqa: E402
import state  # noqa: E402

from test_bridging import POP, FakeGalaxy, system  # noqa: E402


class GeometryTest(unittest.TestCase):
    def test_nice_steps(self):
        self.assertEqual(mapview.nice_step(0.7), 1.0)
        self.assertEqual(mapview.nice_step(13), 20.0)
        self.assertEqual(mapview.nice_step(20), 20.0)
        self.assertEqual(mapview.nice_step(31), 50.0)
        self.assertEqual(mapview.nice_step(600), 1000.0)

    def test_reach_is_three_dimensional(self):
        centre = (0.0, 0.0, 0.0)
        others = [("level", (14.0, 0.0, 0.0)),
                  ("above", (5.0, 20.0, 0.0)),     # looks 5 LY away from above
                  ("edge", (0.0, 0.0, 15.0)),
                  ("self", centre)]
        self.assertEqual(mapview.within_reach(centre, others), ["level", "edge"])

    def test_screen_round_trip_and_north_up(self):
        v = mapview.View(cx=100.0, cz=-50.0, scale=3.0, w=800, h=600)
        sx, sy = v.to_screen((110.0, 7.0, -40.0))
        self.assertGreater(sx, 400)          # +x to the right
        self.assertLess(sy, 300)             # +z (toward the core) up
        x, z = v.to_world(sx, sy)
        self.assertAlmostEqual(x, 110.0)
        self.assertAlmostEqual(z, -40.0)

    def test_zoom_keeps_the_point_under_the_cursor(self):
        v = mapview.View(cx=0.0, cz=0.0, scale=2.0, w=800, h=600)
        before = v.to_world(650, 120)
        v.zoom_at(650, 120, 1.25)
        after = v.to_world(650, 120)
        self.assertAlmostEqual(before[0], after[0])
        self.assertAlmostEqual(before[1], after[1])

    def test_zoom_limits(self):
        v = mapview.View(w=900, h=600, scale=1.0)
        v.zoom_at(0, 0, 1e6)
        self.assertAlmostEqual(v.scale, 900 / mapview.MIN_SPAN_LY)
        v.zoom_at(0, 0, 1e-9)
        self.assertAlmostEqual(v.scale, 900 / 90000)

    def test_fit_shows_everything(self):
        v = mapview.View(w=800, h=600)
        pts = [(-200.0, 5.0, 40.0), (300.0, -9.0, 400.0), (0.0, 0.0, 0.0)]
        v.fit(pts, pad=50)
        for p in pts:
            self.assertTrue(v.visible(p))

    def test_fit_one_system_does_not_zoom_forever(self):
        v = mapview.View(w=800, h=600)
        v.fit([(10.0, 0.0, 10.0)])
        self.assertLessEqual(v.scale, 800 / mapview.MIN_SPAN_LY)

    def test_zoom_in_3d_keeps_the_point_under_the_cursor(self):
        v = mapview.View(cx=5.0, cy=-3.0, cz=8.0, scale=2.0, w=800, h=600,
                         yaw=40.0, pitch=25.0)
        p = (60.0, -3.0, 30.0)
        sx, sy = v.to_screen(p)
        v.zoom_at(sx, sy, 1.5)
        after = v.to_screen(p)
        self.assertAlmostEqual(after[0], sx, places=6)
        self.assertAlmostEqual(after[1], sy, places=6)

    def test_flat_view_ignores_height(self):
        v = mapview.View(cx=0.0, cz=0.0, scale=2.0, w=800, h=600)
        self.assertTrue(v.flat)
        a = v.to_screen((10.0, -500.0, 20.0))
        b = v.to_screen((10.0, 500.0, 20.0))
        self.assertAlmostEqual(a[0], b[0])
        self.assertAlmostEqual(a[1], b[1])

    def test_tilted_view_shows_height(self):
        v = mapview.View(scale=2.0, w=800, h=600, pitch=30.0)
        self.assertFalse(v.flat)
        low = v.to_screen((0.0, 0.0, 0.0))
        high = v.to_screen((0.0, 20.0, 0.0))
        self.assertAlmostEqual(low[0], high[0])
        self.assertLess(high[1], low[1])          # higher up the screen
        # Seen from the side, the near system is in front.
        self.assertLess(v.depth((0.0, 0.0, -50.0)), v.depth((0.0, 0.0, 50.0)))

    def test_turning_stops_at_straight_down_and_below(self):
        v = mapview.View(pitch=30.0)
        v.turn(370.0, 500.0)
        self.assertAlmostEqual(v.yaw, 10.0)
        self.assertEqual(v.pitch, mapview.MAX_TURN_PITCH)
        self.assertFalse(v.flat)       # turning never lands in the flat map
        v.turn(0.0, -1000.0)
        self.assertEqual(v.pitch, mapview.MIN_PITCH)

    def test_moving_the_view_follows_the_screen(self):
        v = mapview.View(scale=4.0, w=800, h=600, yaw=70.0, pitch=35.0)
        p = (12.0, 3.0, -9.0)
        sx, sy = v.to_screen(p)
        v.shift(-40, 25)                           # drag the content right and down
        nx, ny = v.to_screen(p)
        self.assertAlmostEqual(nx - sx, 40)
        self.assertAlmostEqual(ny - sy, -25)

    def test_fit_in_3d_shows_everything(self):
        v = mapview.View(w=800, h=600, yaw=125.0, pitch=20.0)
        pts = [(-200.0, 80.0, 40.0), (300.0, -90.0, 400.0), (0.0, 0.0, 0.0)]
        v.fit(pts, pad=50)
        for p in pts:
            self.assertTrue(v.visible(p))

    def test_labels_never_overlap(self):
        boxes = [(0, 0, 50, 10), (40, 5, 90, 15), (60, 0, 100, 10), (0, 20, 50, 30)]
        self.assertEqual(mapview.place_labels(boxes), [True, False, True, True])
        self.assertEqual(mapview.place_labels(boxes, taken=[(0, 0, 5, 5)]),
                         [False, True, False, True])

    def test_height_text(self):
        self.assertEqual(mapview.height_text(0.2), "level")
        self.assertEqual(mapview.height_text(12.4), "12 LY up")
        self.assertEqual(mapview.height_text(-1500), "1,500 LY down")


class RoutePositionsTest(unittest.TestCase):
    def test_bridges_start_and_rivals_keep_their_positions(self):
        claim = system("Rival", 9, 34, y=3.0, is_being_colonised=True)
        g = FakeGalaxy([dict(POP), system("B1", 2, 14), system("B2", 3, 27, y=2.0),
                        system("T", 4, 40), claim])
        with mock.patch.dict(spansh._coords, {1: [0.0, 0.0, 0.0]}):   # name lookup
            plan = bridging.plan_route(g.get("T"), 3, g.neighbours, g.names)
        self.assertEqual(plan.status, "ok")
        self.assertEqual([(b.name, b.x, b.y) for b in plan.bridges],
                         [("B1", 14.0, 0.0), ("B2", 27.0, 2.0)])
        self.assertEqual(plan.anchor_xyz, [0.0, 0.0, 0.0])
        self.assertEqual(len(plan.competitors), 1)
        rival = plan.competitors[0]
        self.assertEqual((rival["name"], rival["kind"], rival["x"], rival["y"]),
                         ("Rival", "claim", 34.0, 3.0))
        self.assertEqual(len(plan.competing), 1)

    def test_start_position_from_the_name_lookup(self):
        spansh._coords[777] = [1.0, 2.0, 3.0]
        try:
            self.assertEqual(spansh.known_coords(777), [1.0, 2.0, 3.0])
            self.assertIsNone(spansh.known_coords(None))
        finally:
            spansh._coords.pop(777, None)

    def test_saved_plans_keep_positions_and_old_ones_still_load(self):
        g = FakeGalaxy([dict(POP), system("B1", 2, 14), system("T", 4, 27)])
        with mock.patch.dict(spansh._coords, {1: [0.0, 0.0, 0.0]}):
            plan = bridging.plan_route(g.get("T"), 3, g.neighbours, g.names)
        back = state.plan_from_dict(state.plan_to_dict(plan))
        self.assertEqual(back.bridges[0].x, 14.0)
        self.assertEqual(back.anchor_xyz, [0.0, 0.0, 0.0])
        old = state.plan_to_dict(plan)
        old.pop("anchor_xyz")
        old.pop("competitors")
        for b in old["bridges"]:
            for k in ("x", "y", "z"):
                b.pop(k)
        legacy = state.plan_from_dict(old)
        self.assertIsNone(legacy.bridges[0].x)
        self.assertIsNone(legacy.anchor_xyz)
        self.assertEqual(legacy.competitors, [])


if __name__ == "__main__":
    unittest.main()
