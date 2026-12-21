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
        ctx = features._System(BODIES)
        return [features.short_name(b["name"], SYS) for b in BODIES
                if features.PICKS[key].match(b, ctx)]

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

    def test_air_picks(self):
        self.assertEqual(self.matches("air_oxygen"), ["2"])
        self.assertEqual(self.matches("helium_air"), ["4"])
        self.assertEqual(self.matches("air_ammonia"), [])   # a mix, not ammonia air
        self.assertEqual(self.matches("air_nitrogen"), [])  # the Earth-like isn't landable

    def test_gas_of(self):
        self.assertEqual(features.gas_of("Hot thin Sulphur dioxide"), "Sulphur dioxide")
        self.assertEqual(features.gas_of("Thin Argon-rich"), "Argon")
        self.assertEqual(features.gas_of("Thin Ammonia and Oxygen"), "Ammonia and Oxygen")
        for gas, atmos in features.GAS_ATMOSPHERES.items():
            self.assertTrue(atmos, gas)
            self.assertIn(f"Thin {gas}" if gas != "Silicate vapour"
                          else "Hot thin Silicate vapour", atmos)

    def test_filters_use_spansh_values(self):
        self.assertIn("Thin Oxygen", features.OXYGEN_OR_WATER)
        self.assertNotIn("Thin Ammonia and Oxygen", features.OXYGEN_OR_WATER)
        self.assertNotIn("No atmosphere", features.ATMOSPHERES)
        self.assertNotIn("No volcanism", features.VOLCANISM)
        self.assertTrue(all("Silicate Vapour" in v for v in features.SILICATE_GEYSERS))
        for pick in features.PICKS.values():
            self.assertIn(pick.key, features.SHORT)

    def test_found_in(self):
        found = features.found_in(["elw", "atmo", "nope"], SYS, BODIES)
        self.assertEqual(found, [("Earth-like world", ["1"]),
                                 ("Landable with any atmosphere", ["2", "4", "7"])])


class BlackLavaTest(unittest.TestCase):
    # Numbers from worlds checked in game on 2026-12-16 (see features.py).
    def lava(self, temp, atm, co2, sub="High metal content world"):
        comp = {"Silicates": 100.0 - co2, "Carbon dioxide": co2} if co2 else {"Silicates": 100.0}
        return body("2", sub=sub, surfaceTemperature=temp, surfacePressure=atm,
                    atmosphereType="Hot thick Silicate vapour", atmosphereComposition=comp,
                    volcanismType="Major Silicate Vapour Geysers")

    def black(self, b):
        return bool(features.PICKS["black_lava"].match(b, features._System([b])))

    def test_in_game_results(self):
        self.assertTrue(self.black(self.lava(3906, 12656, 0.743)))      # OU-M d8-18 2
        self.assertTrue(self.black(self.lava(4444, 38870, 2.01)))       # GL-W c18-18 2
        self.assertTrue(self.black(self.lava(4579, 35206, 0)))          # KO-O d7-22 1
        self.assertTrue(self.black(self.lava(4404, 30665, 0)))          # HIP 34155 1
        self.assertFalse(self.black(self.lava(2849, 26477, 0)))         # AK-Y c17-17 1
        self.assertFalse(self.black(self.lava(3439, 5244, 0)))          # RA-L d9-18 1
        self.assertFalse(self.black(self.lava(3949, 14529, 2.9)))       # NU-M d8-79 2
        self.assertFalse(self.black(self.lava(3862, 12697, 11.3)))      # OU-M d8-102 2
        self.assertFalse(self.black(self.lava(5188, 120972, 0.2)))      # RA-L d9-18 2
        self.assertFalse(self.black(self.lava(6840, 1446460, 0)))       # OU-M d8-57 1
        self.assertFalse(self.black(self.lava(4000, 20000, 0, sub="Metal-rich body")))

    def test_search_and_slim(self):
        pick = features.PICKS["black_lava"]
        self.assertTrue(pick.confirm)
        result = {"name": "X 1", "system_name": "X",
                  "atmosphere_composition": [{"name": "Carbon dioxide", "share": 11.3},
                                             {"name": "Silicates", "share": 88.7}]}
        self.assertEqual(pick.likely(result), 0.0)
        slim = spansh._slim(result)
        self.assertAlmostEqual(slim["co2"], 11.3)
        self.assertEqual(pick.likely(slim), 0.0)
        self.assertEqual(pick.likely({"name": "X 2", "co2": 0.5}), 1.0)
        self.assertEqual(features.co2_share({"name": "no air"}), 0.0)


class NotableTest(unittest.TestCase):
    def test_sights(self):
        found = dict(features.notable(SYS, BODIES))
        self.assertEqual(found["Oxygen or water air landable"], ["2"])
        self.assertEqual(found["Helium-atmosphere landable"], ["4"])
        self.assertEqual(found["Ringed landable"], ["3"])
        self.assertEqual(found["Silicate geyser world"], ["3"])
        self.assertEqual(found["Large landable world"], ["4"])
        self.assertEqual(found["Gas giant with life"], ["6"])
        self.assertEqual(found["Close second star"], ["B"])
        self.assertEqual(found["White dwarf"], ["B"])

    def test_text(self):
        self.assertEqual(features.notable_text([]), "—")
        self.assertEqual(features.notable_text([("Ringed landable", ["1", "2"]),
                                                ("Silicate geyser world", ["3"])]),
                         "2 · 2× Ringed landable, Silicate geyser world")
        self.assertEqual(features.notable_lines([("Ringed landable", ["1", "2"])]),
                         ["Ringed landable: 1, 2"])

    def test_likely_ratings(self):
        gg = {"type": "Planet", "subtype": "Class I gas giant"}
        close = {"parents": [gg], "semi_major_axis": 150000 / features.AU_KM,
                 "radius": 1000, "is_rotational_period_tidally_locked": True}
        self.assertEqual(features._likely_fixed(close), 1.0)
        self.assertEqual(features._likely_fixed({**close, "is_rotational_period_tidally_locked": False}), 0.0)
        far = {**close, "semi_major_axis": 2_000_000 / features.AU_KM}
        self.assertLess(features._likely_fixed(far), 0.1)
        self.assertEqual(features._likely_nested({"parents": [gg, gg, gg]}), 1.0)
        self.assertEqual(features._likely_nested({"parents": [gg, {"type": "Star"}]}), 0.0)

    def test_unchecked_sights_say_wip(self):
        self.assertTrue(features.PICKS["rings_above"].label.endswith("(WIP)"))
        self.assertTrue(features.PICKS["rings_above"].sight.endswith("(WIP)"))
        self.assertFalse(features.PICKS["fixed_planet"].label.endswith("(WIP)"))
        self.assertFalse(features.PICKS["pink_ww"].sight.endswith("(WIP)"))


KM = 1 / features.AU_KM     # semiMajorAxis is in AU; ring radii are in metres


def sky_body(body_id, name, sub="Rocky body", parents=(), **kw):
    b = {"bodyId": body_id, "name": f"{SYS} {name}", "subType": sub,
         "type": "Star" if sub.endswith("Star") else "Planet", "parents": list(parents)}
    b.update(kw)
    return b


STAR = {"Star": 0}
SKY = [
    sky_body(0, "A", "K (Yellow-Orange) Star", solarRadius=0.8),
    # A ringed giant: one tidally locked moon inside the rings, one tilted
    # moon outside them, and an Earth-like moon.
    sky_body(1, "1", "Class I gas giant", [STAR], radius=70_000, semiMajorAxis=1.0,
             rings=[{"type": "Icy", "innerRadius": 100_000e3, "outerRadius": 200_000e3}]),
    sky_body(2, "1 a", parents=[{"Planet": 1}, STAR], isLandable=True, radius=1000,
             rotationalPeriodTidallyLocked=True, semiMajorAxis=150_000 * KM),
    sky_body(3, "1 b", parents=[{"Planet": 1}, STAR], isLandable=True, radius=1000,
             orbitalInclination=-150, semiMajorAxis=300_000 * KM),
    sky_body(4, "1 c", "Earth-like world", [{"Planet": 1}, STAR], radius=5000,
             semiMajorAxis=900_000 * KM),
    sky_body(5, "1 a a a", parents=[{"Planet": 9}, {"Planet": 8}, {"Planet": 2}, STAR],
             isLandable=True),
    # A ringed water world with a landable moon.
    sky_body(6, "2", "Water world", [STAR], radius=6000, semiMajorAxis=2.0,
             rings=[{"type": "Rocky", "innerRadius": 10_000e3, "outerRadius": 20_000e3}]),
    sky_body(7, "2 a", parents=[{"Planet": 6}, STAR], isLandable=True, radius=1000,
             semiMajorAxis=100_000 * KM),
    # Two landable planets around a shared barycentre, 8,000 km apart.
    sky_body(8, "3", parents=[{"Null": 20}, STAR], isLandable=True, radius=2000,
             semiMajorAxis=4000 * KM),
    sky_body(9, "4", parents=[{"Null": 20}, STAR], isLandable=True, radius=2000,
             semiMajorAxis=4000 * KM),
    # Close to the star, and a far orbit that dives in close.
    sky_body(10, "5", parents=[STAR], isLandable=True, radius=1000,
             semiMajorAxis=1_500_000 * KM),
    sky_body(11, "6", parents=[STAR], isLandable=True, radius=1000,
             orbitalEccentricity=0.9, semiMajorAxis=20_000_000 * KM),
    sky_body(12, "B", "M (Red dwarf) Star", [{"Null": 21}], rings=[{"type": "Rocky"}]),
    sky_body(13, "C", "L (Brown dwarf) Star", [{"Null": 21}], rings=[{"type": "Rocky"}]),
    sky_body(14, "7", parents=[STAR], isLandable=True,
             signals={"genuses": ["$Codex_Ent_Brancae_Name;", "$Codex_Ent_Bacterial_Genus_Name;"]}),
]


class SkySightTest(unittest.TestCase):
    def test_angle(self):
        # The Moon seen from Earth's surface: about half a degree.
        self.assertAlmostEqual(features._angle(1737.4, 384_400, 6371), 0.53, places=2)
        self.assertEqual(features._angle(100, 50), 180.0)   # touching
        self.assertEqual(features._angle(0, 50), 0.0)

    def test_sights(self):
        found = dict(features.notable(SYS, SKY))
        self.assertEqual(found["Huge planet fixed in the sky"], ["1 a (56°)"])
        self.assertEqual(found["Moon inside its planet's rings (WIP)"], ["1 a"])
        self.assertEqual(found["Rings seen from above (WIP)"], ["1 b"])   # 150° folds to 30°
        self.assertEqual(found["Earth-like moon"], ["1 c"])
        self.assertEqual(found["Moon of a moon of a moon"], ["1 a a a"])
        self.assertEqual(found["Ringed water world"], ["2"])
        self.assertEqual(found["Water world in the sky (WIP)"], ["2 a (6.9°)"])
        self.assertEqual(found["Binary partner fills the sky (WIP)"], ["3 (39°)", "4 (39°)"])
        self.assertEqual(found["Huge star in the sky (WIP)"], ["5 (44°)"])
        self.assertEqual(found["Landable that skims its star (WIP)"], ["6"])
        self.assertEqual(found["Ringed star"], ["B"])               # not the brown dwarf
        self.assertEqual(found["Brain trees"], ["7"])
        for absent in ("Earth-like world in the sky (WIP)", "Ringed Earth-like world",
                       "Crystalline shards", "Anemones"):
            self.assertNotIn(absent, found)

    def test_untilted_or_unlocked_moons_are_not_sights(self):
        found = dict(features.notable(SYS, SKY))
        # 1 b is close but not tidally locked; 1 a orbits in the ring plane.
        self.assertNotIn("1 b", " ".join(found["Huge planet fixed in the sky"]))
        self.assertNotIn("1 a", found["Rings seen from above (WIP)"])

    def test_pink_water_world(self):
        def ww(body_id, parents, atmo="Thick Argon-rich"):
            return sky_body(body_id, str(body_id), "Water world", parents, atmosphereType=atmo)
        bodies = [
            sky_body(0, "A", "L (Brown dwarf) Star", spectralClass="L9"),
            sky_body(1, "B", "M (Red dwarf) Star", [{"Null": 50}]),
            sky_body(2, "C", "T (Brown dwarf) Star", [{"Null": 50}]),
            ww(3, [{"Null": 7}, {"Star": 0}]),         # binary planet under the dwarf
            ww(4, [{"Star": 0}], atmo="Thin Carbon dioxide-rich"),
            ww(5, [{"Star": 1}]),                      # red dwarf light
            ww(6, [{"Null": 50}]),                     # around both stars: unclear
        ]
        found = dict(features.notable(SYS, bodies))
        self.assertEqual(found["Pink water world"], ["3 (L9 brown dwarf)"])

    def test_no_parents_no_sights(self):
        # Search-hit style bodies (no orbits) must not break or match.
        hit_bodies = [{"name": f"{SYS} 1", "subtype": "Water world", "type": "Planet"}]
        self.assertEqual(features.notable(SYS, hit_bodies), [])


RSUN = 1 / features.SUN_RADIUS_KM   # solarRadius is in solar radii
ODD = [
    sky_body(0, "A", "Neutron Star", solarRadius=10 * RSUN),
    sky_body(1, "1", parents=[STAR], isLandable=True, radius=150, rotationalPeriod=0.05,
             semiMajorAxis=0.5),
    sky_body(2, "2", "Earth-like world", [STAR]),
    sky_body(3, "3", "Earth-like world", [STAR]),
    sky_body(4, "4", "Earth-like world", [STAR], distanceToArrival=0),
    sky_body(5, "5", "Metal-rich body", [STAR], terraformingState="Terraformable"),
    sky_body(6, "6", parents=[STAR], isLandable=True,
             signals={"genuses": ["$Codex_Ent_Electricae_Genus_Name;"]}),
    sky_body(7, "B", "C Star", [{"Null": 40}], solarRadius=1.0, semiMajorAxis=1.5 / 215.03),
    sky_body(8, "C", "M (Red giant) Star", [{"Null": 40}], solarRadius=1.0,
             semiMajorAxis=1.5 / 215.03),
]


class OddSightTest(unittest.TestCase):
    def test_sights(self):
        found = dict(features.notable(SYS, ODD))
        self.assertEqual(found["Tiny landable"], ["1"])
        self.assertEqual(found["Fast-spinning landable"], ["1"])
        self.assertEqual(found["Landable orbiting an exotic star (WIP)"], ["1 (neutron star)", "6 (neutron star)"])
        self.assertEqual(found["Three or more Earth-like worlds"], ["2", "3", "4"])
        self.assertEqual(found["You arrive at a planet"], ["4"])
        self.assertEqual(found["Terraformable metal-rich body"], ["5"])
        self.assertEqual(found["Electricae (glowing)"], ["6"])
        self.assertEqual(found["Neutron star"], ["A"])
        self.assertEqual(found["Carbon star"], ["B"])
        self.assertEqual(found["Giant or supergiant star"], ["C"])
        # 3 solar radii apart, centre to centre: a 1-radius gap.
        self.assertEqual(found["Two stars nearly touching"], ["B", "C"])
        self.assertNotIn("Six or more water worlds", found)

    def test_two_earth_likes_are_not_three(self):
        found = dict(features.found_in(["many_elw"], SYS, ODD[:4]))
        self.assertEqual(found["Three or more Earth-like worlds"], [])

    def test_any_sight_and_confirmation(self):
        self.assertTrue(features.has_all(["any_sight"], SYS, ODD))
        dull = [sky_body(0, "A", "K (Yellow-Orange) Star"), sky_body(1, "1", parents=[STAR])]
        self.assertFalse(features.has_all(["any_sight"], SYS, dull))
        self.assertEqual(features.confirmed_picks(["elw", "fixed_planet", "pink_ww", "nope"]),
                         ["fixed_planet", "pink_ww"])

    def test_every_pick_can_be_searched(self):
        for key, pick in features.PICKS.items():
            self.assertIn(key, features.SHORT)
            if key != "any_sight":
                self.assertTrue(pick.bodies or pick.systems, key)

    def test_body_searches(self):
        units = features.body_searches(["inside_rings", "many_elw", "elw"])
        self.assertEqual([(u, k, n) for u, k, _f, n in units],
                         [("inside_rings", "inside_rings", 1),
                          ("inside_rings#1", "inside_rings", 1),
                          ("many_elw", "many_elw", 3)])


class KeepConfirmedTest(unittest.TestCase):
    def test_drops_unchecked_and_lacking(self):
        hits = [{"id64": i, "name": SYS} for i in (1, 2, 3)]
        dumps = {1: {"bodies": ODD}, 2: {"bodies": ODD[:2]}}   # 3 has no full record
        # No pick needs confirming: every hit passes, checked or not.
        self.assertEqual(features.keep_confirmed(["elw", "many_elw"], hits, dumps), (hits, 0, 0))
        kept, unchecked, lacking = features.keep_confirmed(["exotic_host"], hits, dumps)
        self.assertEqual(([h["id64"] for h in kept], unchecked, lacking), ([1, 2], 1, 0))
        kept, unchecked, lacking = features.keep_confirmed(["touching_stars"], hits, dumps)
        self.assertEqual(([h["id64"] for h in kept], unchecked, lacking), ([1], 1, 1))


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


def fake_bodies(table, match_any=False):
    """A stand-in for spansh._body_page: ``table`` maps a body search (see
    features.body_searches) to a list of (system, body) pairs. Honours the
    system_name filter and paging."""
    calls = []
    units = features.body_searches(list(table and [u.split("#")[0] for u in table]),
                                   match_any)

    def page(filters, reference, radius, page_no):
        bare = {f: v for f, v in filters.items() if f != "system_name"}
        key = next(u for u, _k, f, _n in units if f == bare)
        rows = table[key]
        if "system_name" in filters:
            rows = [r for r in rows if r[0] in filters["system_name"]["value"]]
        calls.append((key, "system_name" in filters, page_no))
        size = spansh.BODY_PAGE
        chunk = rows[page_no * size:(page_no + 1) * size]
        return {"count": len(rows),
                "results": [{"system_name": r[0], "name": f"{r[0]} {r[1]}",
                             **(r[2] if len(r) > 2 else {})} for r in chunk]}
    return page, calls


class SystemsWithTest(unittest.TestCase):
    def test_evidence_counts_likely_bodies(self):
        gg = {"type": "Planet", "subtype": "Class I gas giant"}
        locked = {"parents": [gg], "semi_major_axis": 150000 / features.AU_KM,
                  "radius": 1000, "is_rotational_period_tidally_locked": True}
        page, _calls = fake_bodies({"fixed_planet": [
            ("Alpha", "1 a", locked), ("Alpha", "1 b", locked),
            ("Beta", "2 a", {**locked, "is_rotational_period_tidally_locked": False})]})
        with mock.patch.object(spansh, "_body_page", page):
            r = spansh.systems_with(["fixed_planet"], "Sol", 50)
        self.assertEqual(set(r.systems), {"Alpha", "Beta"})
        self.assertEqual(r.evidence.get("Alpha"), 2.0)
        self.assertEqual(r.evidence.get("Beta", 0.0), 0.0)

    def test_intersection_and_rarest_first(self):
        table = {
            "metallic": [("Alpha", "1"), ("Beta", "2")],
            "icy": [(f"Sys{i}", "1") for i in range(1200)] + [("Alpha", "3"), ("Gamma", "1")],
        }
        page, calls = fake_bodies(table)
        with mock.patch.object(spansh, "_body_page", page):
            r = spansh.systems_with(["icy", "metallic"], "Ref", 100)
        self.assertEqual(set(r.systems), {"Alpha"})
        self.assertEqual(r.found("Alpha", ["metallic", "icy"]),
                         [("Metallic rings", ["1"]), ("Icy rings", ["3"])])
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
        # Systems-search picks need no body search.
        self.assertEqual(spansh.systems_with(["elw", "carbon"], "Ref", 100).systems, {})

    def test_bodies_needed(self):
        elws = [("Alpha", "1"), ("Alpha", "2"), ("Alpha", "3"), ("Beta", "1"), ("Beta", "2")]
        page, _calls = fake_bodies({"many_elw": elws})
        with mock.patch.object(spansh, "_body_page", page):
            r = spansh.systems_with(["many_elw"], "Ref", 100)
        self.assertEqual(set(r.systems), {"Alpha"})   # Beta has only two

    def test_two_bodies_in_one_system(self):
        # A moon near rings needs a landable close orbit and a ringed body.
        table = {"inside_rings": [("Alpha", "1 a"), ("Beta", "2 a")],
                 "inside_rings#1": [("Alpha", "1"), ("Gamma", "1")]}
        page, _calls = fake_bodies(table)
        with mock.patch.object(spansh, "_body_page", page):
            r = spansh.systems_with(["inside_rings"], "Ref", 100)
        self.assertEqual(set(r.systems), {"Alpha"})
        self.assertEqual(r.found("Alpha", ["inside_rings"]),
                         [("Moon orbiting inside its planet's rings (WIP)", ["1 a"])])


class MatchAnyTest(unittest.TestCase):
    def test_every_pick_becomes_a_body_search(self):
        self.assertEqual(features.split_picks(["icy", "elw"], match_any=True),
                         ([], ["icy", "elw"]))
        self.assertEqual(features.system_filters(["elw", "carbon"], match_any=True), [])
        units = features.body_searches(["elw", "pink_ww"], match_any=True)
        self.assertEqual([u for u, *_ in units], ["elw", "pink_ww", "pink_ww#1"])
        self.assertEqual(units[0][2], {"subtype": {"value": ["Earth-like world"]}})

    def test_joined(self):
        self.assertEqual(features.joined(["icy", "metallic"]), "icy rings + metallic rings")
        self.assertEqual(features.joined(["icy", "metallic"], True),
                         "icy rings or metallic rings")

    def test_union(self):
        table = {"metallic": [("Alpha", "1"), ("Beta", "2")],
                 "icy": [("Alpha", "3"), ("Gamma", "1")],
                 "elw": [("Delta", "4")]}
        page, _calls = fake_bodies(table, match_any=True)
        with mock.patch.object(spansh, "_body_page", page):
            r = spansh.systems_with(["icy", "metallic", "elw"], "Ref", 100, match_any=True)
        self.assertEqual(set(r.systems), {"Alpha", "Beta", "Gamma", "Delta"})
        self.assertEqual(r.found_by()["Alpha"], ["icy", "metallic"])
        self.assertEqual(r.found_by()["Delta"], ["elw"])

    def test_union_progress_counts_up(self):
        table = {"metallic": [("Alpha", "1")], "icy": [("Beta", "3")]}
        page, _calls = fake_bodies(table, match_any=True)
        seen = []
        with mock.patch.object(spansh, "_body_page", page):
            spansh.systems_with(["icy", "metallic"], "Ref", 100, match_any=True,
                                progress=lambda d, t: seen.append((d, t)))
        self.assertEqual(seen, [(1, 2), (2, 2)])

    def test_keep_confirmed_any(self):
        hits = [{"name": "Alpha", "id64": 1}, {"name": "Beta", "id64": 2},
                {"name": "Gamma", "id64": 3}]
        dumps = {2: {"bodies": [body("2 a", sub="Rocky body")]},
                 3: {"bodies": []}}
        found_by = {"Alpha": ["elw", "touching_stars"], "Beta": ["touching_stars"],
                    "Gamma": ["touching_stars"]}
        kept, unchecked, lacking = features.keep_confirmed(
            ["elw", "touching_stars"], hits, dumps, found_by)
        # Alpha is settled by its Earth-like; Beta and Gamma's records lack
        # the touching stars.
        self.assertEqual([h["name"] for h in kept], ["Alpha"])
        self.assertEqual((unchecked, lacking), (0, 2))


class SystemsSearchPickTest(unittest.TestCase):
    def test_split(self):
        self.assertEqual(features.split_picks(["icy", "elw", "binary", "atmo", "elw"]),
                         (["elw", "binary"], ["icy", "atmo"]))

    def test_payload_bodies_filter(self):
        plain = spansh._claimable_payload("Ref", 40, 1, 99, (0.0, 15.0))
        self.assertNotIn("bodies", plain["filters"])
        filters = features.system_filters(["elw", "binary", "icy", "pink_ww"])
        self.assertEqual(len(filters), 3)   # icy is a body search only
        payload = spansh._claimable_payload("Ref", 40, 1, 99, (0.0, 15.0), filters)
        self.assertEqual(payload["filters"]["bodies"], filters)
        # Only fields Spansh's systems search honours in its bodies filter.
        for pick in features.PICKS.values():
            for entry in pick.systems:
                self.assertLessEqual(set(entry), {"subtype", "type", "distance_to_arrival"})

    def test_found_in_search_hit_bodies(self):
        bodies = [  # the short body entries of a systems-search hit
            {"name": "Sys A", "type": "Star", "subtype": "M (Red dwarf) Star",
             "distance_to_arrival": 0},
            {"name": "Sys B", "type": "Star", "subtype": "Neutron Star",
             "distance_to_arrival": 120.5},
            {"name": "Sys 3", "type": "Planet", "subtype": "Earth-like world",
             "distance_to_arrival": 900}]
        found = dict(features.found_in(["elw", "anomalous", "binary"], "Sys", bodies))
        self.assertEqual(found["Earth-like world"], ["3"])
        self.assertEqual(len(found[features.PICKS["anomalous"].label]), 1)
        self.assertEqual(len(found[features.PICKS["binary"].label]), 1)


if __name__ == "__main__":
    unittest.main()
