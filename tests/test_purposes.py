# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Offline tests for the body-economy engine and system purposes.

Run from the project root:  python3 -m unittest discover tests
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import economy  # noqa: E402
import purposes  # noqa: E402
import sky  # noqa: E402

SYS = "Test"


def star(num, sub="M (Red dwarf) Star", parents=None, dist=0.0):
    return {"bodyId": num, "name": f"{SYS} {'ABC'[num] if num < 3 else num}",
            "type": "Star", "subType": sub, "distanceToArrival": dist,
            "parents": parents or []}


def planet(num, sub, parents, *, dist=100.0, landable=False, tidal=False, bio=0,
           geo=0, rings=False, volcanism=None, terraform=None, radius=4000.0,
           gravity=0.5, temp=200.0, reserve=None, atmosphere=None):
    sigs = {}
    if bio:
        sigs["$SAA_SignalType_Biological;"] = bio
    if geo:
        sigs["$SAA_SignalType_Geological;"] = geo
    b = {"bodyId": num, "name": f"{SYS} {num}", "type": "Planet", "subType": sub,
         "parents": parents, "distanceToArrival": dist, "isLandable": landable,
         "rotationalPeriodTidallyLocked": tidal, "radius": radius, "gravity": gravity,
         "surfaceTemperature": temp, "volcanismType": volcanism or "No volcanism",
         "terraformingState": terraform or "Not terraformable",
         "atmosphereType": atmosphere or "No atmosphere"}
    if sigs:
        b["signals"] = {"signals": sigs}
    if rings:
        b["rings"] = [{"type": "Metal Rich"}]
    if reserve:
        b["reserveLevel"] = reserve
    return b


ON_STAR = [{"Star": 0}]


def model(*bodies, name=SYS):
    return economy.build_model({"name": name, "bodies": [star(0)] + list(bodies)})


class ClassifyTest(unittest.TestCase):
    def test_types(self):
        c = economy.classify
        self.assertEqual(c("Star", "Neutron Star"), "ns")
        self.assertEqual(c("Star", "White Dwarf (DA) Star"), "wd")
        self.assertEqual(c("Star", "K (Yellow-Orange) Star"), "st")
        self.assertEqual(c("Planet", "Rocky Ice world"), "ri")
        self.assertEqual(c("Planet", "Class III gas giant"), "gg")
        self.assertEqual(c("Planet", "Helium-rich gas giant"), "gg")
        self.assertEqual(c("Planet", "Metal-rich body"), "mrb")
        self.assertEqual(c("Barycentre", ""), "bc")

    def test_features_and_reserve(self):
        m = model(planet(1, "Rocky body", ON_STAR, landable=True, bio=2, geo=1,
                         volcanism="Minor Silicate Magma", reserve="Pristine",
                         terraform="Candidate for terraforming"))
        b = m.bynum[1]
        self.assertEqual(b.features, {"landable", "bio", "geo", "volcanism", "terraformable"})
        self.assertEqual(m.reserve, "pristine")


def pair(gg_tidal, ww_tidal=True):
    """A gas giant and a water world in a binary pair orbiting the star."""
    bary = {"bodyId": 5, "name": "Test barycentre", "type": "Barycentre",
            "parents": ON_STAR}
    p = [{"Null": 5}, {"Star": 0}]
    return economy.build_model({"name": SYS, "bodies": [
        star(0), bary, planet(6, "Class III gas giant", p, tidal=gg_tidal),
        planet(7, "Water world", p, tidal=ww_tidal)]})


class TidalTest(unittest.TestCase):
    def test_locked_to_star(self):
        m = model(planet(1, "Water world", ON_STAR, tidal=True))
        self.assertTrue(economy.tidal(m, m.bynum[1]))

    def test_partner_not_locked_back(self):
        # Synuefe OU-M d8-19: water world locked, gas-giant partner not.
        # The game applied no penalty; Raven does.
        m = pair(gg_tidal=False)
        self.assertFalse(economy.tidal(m, m.bynum[7]))
        self.assertTrue(economy.raven_tidal(m, m.bynum[7]))

    def test_mutually_locked_pair_around_star(self):
        m = pair(gg_tidal=True)
        self.assertTrue(economy.tidal(m, m.bynum[7]))

    def test_moon_of_locked_planet(self):
        # Locked to a locked parent: no penalty per the guide, Raven applies it.
        m = model(planet(1, "Class I gas giant", ON_STAR, tidal=True),
                  planet(2, "Rocky body", [{"Planet": 1}, {"Star": 0}], tidal=True, bio=1))
        self.assertFalse(economy.tidal(m, m.bynum[2]))
        self.assertTrue(economy.raven_tidal(m, m.bynum[2]))

    def test_not_locked(self):
        m = model(planet(1, "Water world", ON_STAR, tidal=False))
        self.assertFalse(economy.tidal(m, m.bynum[1]))


class PortEconomyTest(unittest.TestCase):
    """Values from the worked examples in CMDR Dubior's guide."""

    def econ(self, *bodies, num=1):
        m = model(*bodies)
        return m, m.bynum[num], economy.port_economy(m, m.bynum[num]).values

    def test_elw(self):
        _m, _b, v = self.econ(planet(1, "Earth-like world", ON_STAR))
        self.assertEqual((v["agriculture"], v["hightech"], v["military"], v["tourism"]),
                         (1.8, 1.4, 1.0, 1.4))

    def test_terraformable_water_world(self):
        _m, _b, v = self.econ(planet(1, "Water world", ON_STAR, terraform="Terraformable"))
        self.assertEqual(v["agriculture"], 1.8)

    def test_modifiers_stack_on_links(self):
        # "1.8 (base) + 7 * 1.6 = 13.0 agriculture" on a terraformable body with bio.
        m, b, v = self.econ(planet(1, "Rocky body", ON_STAR, landable=True, bio=1,
                                   terraform="Terraformable", radius=7000,
                                   atmosphere="Thin Carbon dioxide"))
        self.assertEqual(v["agriculture"], 1.8)
        self.assertEqual(economy.ground_slots(b), 7)
        self.assertAlmostEqual(economy.link_value(m, b, "agriculture", 0.8), 1.6)
        self.assertEqual(purposes.potential(m, b, "agriculture"), 9.99)  # capped

    def test_refinery_example(self):
        # "1.4 (base+pristine) + 7*1.2 (refinery hub+pristine)" on a 7-slot rocky.
        m, b, v = self.econ(planet(1, "Rocky body", ON_STAR, landable=True, radius=7000,
                                   terraform="Terraformable", atmosphere="Thin Argon"))
        self.assertEqual(v["refinery"], 1.4)
        self.assertAlmostEqual(purposes.potential(m, b, "refinery"), 9.8)

    def test_icy_penalties(self):
        _m, _b, v = self.econ(planet(1, "Icy body", ON_STAR, bio=1, tidal=True))
        self.assertEqual(v["agriculture"], 0.6)   # 1 + 0.4 bio - 0.4 icy - 0.4 tidal
        _m, _b, v = self.econ(planet(1, "Rocky Ice world", ON_STAR, bio=1))
        self.assertEqual(v["agriculture"], 1.0)   # rocky ice takes the icy penalty

    def test_bio_and_geo_each_add_high_tech(self):
        m, b, _v = self.econ(planet(1, "Icy body", ON_STAR, landable=True, bio=1, geo=1))
        self.assertAlmostEqual(economy.link_value(m, b, "hightech", 0.8), 1.6)

    def test_stellar_remnants_add_tourism(self):
        m = economy.build_model({"name": SYS, "bodies": [
            star(0, "Neutron Star"), star(1, "Black Hole"),
            planet(3, "Water world", ON_STAR)]})
        self.assertEqual(economy.port_economy(m, m.bynum[3]).values["tourism"], 2.2)

    def test_belt_gives_extraction(self):
        s = star(0, "K (Yellow-Orange) Star")
        s["belts"] = [{"type": "Rocky"}]
        m = economy.build_model({"name": SYS, "bodies": [s]})
        self.assertEqual(economy.port_economy(m, m.bynum[0]).values["extraction"], 1.4)

    def test_unknown_reserve_counts_as_pristine(self):
        _m, _b, v = self.econ(planet(1, "Rocky body", ON_STAR))
        self.assertEqual(v["refinery"], 1.4)

    def test_rocky_low_reserves(self):
        _m, _b, v = self.econ(planet(1, "Rocky body", ON_STAR, reserve="Low",
                                     rings=True))
        self.assertEqual(v["refinery"], 0.6)

    def test_top_two_includes_ties(self):
        pe = economy.PortEconomy({"a": 1.8, "b": 1.4, "c": 1.4, "d": 1.0}, [])
        self.assertEqual(pe.top_two(), {"a", "b", "c"})


class RavenTest(unittest.TestCase):
    def test_agrees_on_common_bodies(self):
        for sub, kw in (("Earth-like world", {}), ("Water world", {"terraform": "Terraformable"}),
                        ("Ammonia world", {}), ("High metal content world", {"landable": True}),
                        ("Rocky body", {"landable": True, "bio": 2}),
                        ("Icy body", {"landable": True, "bio": 1})):
            m = model(planet(1, sub, ON_STAR, **kw))
            self.assertEqual(economy.raven_note(m, m.bynum[1]), "", sub)

    def test_explains_differences(self):
        m = pair(gg_tidal=False)
        note = economy.raven_note(m, m.bynum[7])
        self.assertIn("agriculture 1.0 there, 1.4 here", note)
        self.assertIn("isn't locked back", note)
        m = model(planet(1, "Rocky Ice world", ON_STAR, bio=1))
        self.assertIn("rocky ice", economy.raven_note(m, m.bynum[1]))

    def test_note_lands_on_purpose_fit(self):
        dump = {"name": SYS, "bodies": [star(0), planet(1, "Rocky Ice world", ON_STAR,
                                                         landable=True, bio=1)]}
        fit = purposes.evaluate("refinery", dump)
        self.assertTrue(any("Raven Colonial shows" in n for n in fit.notes))


class GroundSlotsTest(unittest.TestCase):
    def slots(self, **kw):
        m = model(planet(1, kw.pop("sub", "Rocky body"), ON_STAR, **kw))
        return economy.ground_slots(m.bynum[1])

    def test_estimates(self):
        self.assertEqual(self.slots(landable=False), 0)
        self.assertEqual(self.slots(landable=True, radius=1000), 1)
        self.assertEqual(self.slots(landable=True, radius=7000), 4)
        self.assertEqual(self.slots(landable=True, radius=7000,
                                    sub="High metal content world", geo=1,
                                    atmosphere="Thin Argon"), 7)  # capped
        self.assertEqual(self.slots(landable=True, gravity=3.0), 0)
        self.assertEqual(self.slots(landable=True, temp=800), 0)


class PurposeTest(unittest.TestCase):
    def fit(self, key, *bodies):
        return purposes.PURPOSES[key].evaluate(model(*bodies))

    def test_refinery_prefers_big_hmc_over_small_rocky(self):
        f = self.fit("refinery",
                     planet(1, "Rocky body", ON_STAR, landable=True, radius=1000),
                     planet(2, "High metal content world", ON_STAR, landable=True,
                            radius=7000, atmosphere="Thin Argon"))
        self.assertTrue(f.fits)
        self.assertTrue(f.roles[0][0].startswith("2 "))

    def test_refinery_bio_is_fine_geo_is_not(self):
        bio = self.fit("refinery", planet(1, "Rocky body", ON_STAR, landable=True, bio=2,
                                          atmosphere="Thin Carbon dioxide"))
        geo = self.fit("refinery", planet(1, "Rocky body", ON_STAR, landable=True, geo=2,
                                          volcanism="Minor Silicate Magma"))
        self.assertTrue(bio.fits)
        self.assertFalse(geo.fits)
        self.assertGreater(bio.score, geo.score)

    def test_refinery_needs_landable(self):
        f = self.fit("refinery", planet(1, "Rocky body", ON_STAR, landable=False))
        self.assertFalse(f.fits)

    def test_agriculture_prefers_terraformable_with_life(self):
        f = self.fit("agriculture",
                     planet(1, "Water world", ON_STAR),
                     planet(2, "High metal content world", ON_STAR, landable=True, bio=1,
                            terraform="Terraformable", atmosphere="Thin Carbon dioxide"))
        self.assertTrue(f.fits)
        self.assertTrue(f.roles[0][0].startswith("2 "))

    def test_agriculture_tidal_lock_fails(self):
        free = self.fit("agriculture", planet(1, "Water world", ON_STAR))
        locked = self.fit("agriculture", planet(1, "Water world", ON_STAR, tidal=True))
        self.assertTrue(free.fits)
        self.assertFalse(locked.fits)
        self.assertGreater(free.score, locked.score)

    def setup_name(self, fit):
        return next(t for ok, t in fit.checks if "setup" in t)

    def test_supply_single_large_rocky_with_bio(self):
        f = self.fit("supply", planet(1, "Rocky body", ON_STAR, landable=True, bio=1,
                                      radius=5000, atmosphere="Thin Carbon dioxide"))
        self.assertTrue(f.fits)
        self.assertEqual(f.summary, "all on 1")
        self.assertIn("Single large rocky with bio", self.setup_name(f))
        roles = " ".join(r for _b, r in f.roles)
        self.assertIn("Refinery + agriculture", roles)
        self.assertIn("scientific ground ports", roles)

    def test_supply_rocky_and_elw(self):
        f = self.fit("supply", planet(1, "Rocky body", ON_STAR, landable=True),
                     planet(2, "Earth-like world", ON_STAR))
        self.assertTrue(f.fits)
        self.assertEqual(f.summary, "1 + 2")
        self.assertIn("Earth-like world + refinery body", self.setup_name(f))

    def test_supply_lists_alternative_setups(self):
        f = self.fit("supply", planet(1, "Rocky body", ON_STAR, landable=True, bio=1,
                                      radius=5000, atmosphere="Thin Carbon dioxide"),
                     planet(2, "Earth-like world", ON_STAR, dist=300))
        notes = " ".join(f.notes)
        self.assertIn("Also possible:", notes)
        self.assertIn("Earth-like world + refinery body", notes + self.setup_name(f))

    def test_supply_hmc_pair(self):
        f = self.fit("supply",
                     planet(1, "High metal content world", ON_STAR, landable=True),
                     planet(2, "High metal content world", ON_STAR, landable=True,
                            radius=7000))
        self.assertTrue(f.fits)
        self.assertIn("HMC + HMC or icy body", self.setup_name(f))

    def test_supply_gas_giant_setup_names_what_is_missing(self):
        moon = [{"Planet": 2}, {"Star": 0}]
        f = self.fit("supply", planet(1, "Rocky body", moon, landable=True),
                     planet(2, "Class I gas giant", ON_STAR))
        self.assertIn("Rocky body + ringless gas giant", self.setup_name(f))
        self.assertTrue(any("muon imagers" in n for n in f.notes))

    def test_supply_fewer_stations_rank_higher(self):
        one = self.fit("supply", planet(1, "Rocky body", ON_STAR, landable=True, bio=1,
                                        radius=5000, atmosphere="Thin Carbon dioxide"))
        two = self.fit("supply", planet(1, "Rocky body", ON_STAR, landable=True,
                                        radius=5000, atmosphere="Thin Carbon dioxide"),
                       planet(2, "Rocky body", ON_STAR, landable=True, bio=1,
                              dist=40000))
        self.assertGreater(one.score, two.score)

    def test_supply_close_bodies_beat_distant_ones(self):
        near = self.fit("supply", planet(1, "Rocky body", ON_STAR, landable=True),
                        planet(2, "Earth-like world", ON_STAR, dist=900))
        far = self.fit("supply", planet(1, "Rocky body", ON_STAR, landable=True),
                       planet(2, "Earth-like world", ON_STAR, dist=8000))
        self.assertGreater(near.score, far.score)

    def test_supply_without_high_tech_or_food_fails(self):
        f = self.fit("supply", planet(1, "Rocky Ice world", ON_STAR, landable=True))
        self.assertFalse(f.fits)
        self.assertIn("Lone refinery body", self.setup_name(f))

    def test_supply_geo_body_cannot_anchor(self):
        f = self.fit("supply", planet(1, "Rocky body", ON_STAR, landable=True, geo=1,
                                      volcanism="Minor Silicate Magma"),
                     planet(2, "Earth-like world", ON_STAR))
        self.assertFalse(f.fits)

    def test_hightech_prefers_bio_geo_slots_over_elw(self):
        f = self.fit("hightech",
                     planet(1, "Earth-like world", ON_STAR),
                     planet(2, "Icy body", ON_STAR, landable=True, bio=1, geo=1,
                            volcanism="Water Geysers", radius=7000))
        self.assertTrue(f.fits)
        self.assertTrue(f.roles[0][0].startswith("2 "))

    def test_highpop_needs_elw_or_ww(self):
        self.assertFalse(self.fit("highpop", planet(1, "Class I gas giant", ON_STAR)).fits)
        self.assertTrue(self.fit("highpop", planet(1, "Earth-like world", ON_STAR)).fits)

    def test_extraction_clean_hmc(self):
        self.assertTrue(self.fit("extraction", planet(1, "High metal content world",
                                                      ON_STAR, landable=True,
                                                      radius=7000)).fits)
        self.assertFalse(self.fit("extraction", planet(1, "High metal content world",
                                                       ON_STAR, landable=True,
                                                       radius=1000)).fits)
        self.assertFalse(self.fit("extraction", planet(1, "Rocky body", ON_STAR,
                                                       landable=True)).fits)

    def test_mining_needs_somewhere_to_sell(self):
        gg = planet(1, "Class I gas giant", ON_STAR, rings=True)
        gg["rings"] = [{"type": "Metallic", "signals": {"signals": {"Platinum": 2}}}]
        moon = [{"Planet": 1}, {"Star": 0}]
        with_elw = self.fit("mining", gg, planet(2, "Earth-like world", ON_STAR))
        rocky_only = self.fit("mining", gg, planet(2, "Rocky body", moon, landable=True))
        self.assertTrue(with_elw.fits)
        self.assertIn("Platinum", with_elw.roles[0][1])
        self.assertFalse(rocky_only.fits)

    def test_exobio_threshold(self):
        few = self.fit("exobio", planet(1, "Rocky body", ON_STAR, landable=True, bio=2))
        many = self.fit("exobio", planet(1, "Rocky body", ON_STAR, landable=True, bio=4))
        self.assertFalse(few.fits)
        self.assertTrue(many.fits)

    def test_none_and_scores_bounded(self):
        dump = {"name": SYS, "bodies": [star(0), planet(1, "Earth-like world", ON_STAR)]}
        self.assertIsNone(purposes.evaluate(purposes.NONE_KEY, dump))
        for key in purposes.PURPOSES:
            f = purposes.evaluate(key, dump)
            self.assertTrue(0 <= f.score <= 100, key)


AU = 149_597_870.7


def moon_of(num, parent, parent_radius, deg, *, tidal=True, radius=1000.0, **kw):
    """A landable moon at the distance where its planet fills ``deg``."""
    import math
    gap = parent_radius / math.sin(math.radians(deg / 2))
    b = planet(num, kw.pop("sub", "Icy body"), [{"Planet": parent}, {"Star": 0}],
               landable=True, tidal=tidal, radius=radius, **kw)
    b["semiMajorAxis"] = (gap + radius) / AU
    return b


class ScenicTest(unittest.TestCase):
    def fit(self, *bodies):
        return purposes.PURPOSES["scenic"].evaluate(model(*bodies))

    def test_planet_fixed_in_the_sky_fits(self):
        gg = planet(1, "Class I gas giant", ON_STAR, radius=70000)
        f = self.fit(gg, moon_of(2, 1, 70000, 50))
        self.assertTrue(f.fits)
        self.assertIn("fills 50°, fixed in the sky", f.roles[0][1])
        self.assertTrue(f.roles[0][0].startswith("2 "))
        self.assertFalse(f.notes)

    def test_earth_like_world_counts_more(self):
        elw = planet(1, "Earth-like world", ON_STAR, radius=6371)
        rocky = planet(1, "Rocky body", ON_STAR, radius=6371)
        self.assertTrue(self.fit(elw, moon_of(2, 1, 6371, 10)).fits)
        self.assertFalse(self.fit(rocky, moon_of(2, 1, 6371, 10)).fits)

    def test_small_planet_is_not_called_fixed(self):
        gg = planet(1, "Class I gas giant", ON_STAR, radius=70000)
        f = self.fit(gg, moon_of(2, 1, 70000, 2))
        self.assertNotIn("fixed", f.roles[0][1])
        self.assertFalse(f.fits)

    def test_unlocked_moon_gets_a_note(self):
        gg = planet(1, "Class I gas giant", ON_STAR, radius=70000)
        f = self.fit(gg, moon_of(2, 1, 70000, 40, tidal=False))
        self.assertTrue(f.fits)
        self.assertTrue(any("rises and sets" in n for n in f.notes))

    def test_needs_a_port_site_with_a_view(self):
        self.assertFalse(self.fit(planet(1, "Rocky body", ON_STAR, landable=True)).fits)
        gg = planet(1, "Class I gas giant", ON_STAR, radius=70000)
        heavy = moon_of(2, 1, 70000, 50, gravity=3.0)     # no ground slots
        self.assertFalse(self.fit(gg, heavy).fits)


class SkyTest(unittest.TestCase):
    def kinds(self, x, y, z):
        return [b.kind for b in sky.backdrop({"coords": {"x": x, "y": y, "z": z}})]

    def test_nebulae_count_only_close_in(self):
        self.assertEqual(self.kinds(0, 0, 0), [])                   # Sol: Pleiades is far
        self.assertEqual(self.kinds(-78.6, -149.6, -340.5), ["inside"])   # Merope
        self.assertEqual(self.kinds(-81, -147, -500), ["nebula"])  # just outside
        helix = next(n for n in sky.NEBULAE if n.name == "Helix")
        self.assertEqual(self.kinds(helix.x, helix.y, helix.z), ["planetary"])
        self.assertEqual(self.kinds(helix.x + 80, helix.y, helix.z), [])
        self.assertEqual(sky.backdrop({}), [])

    def test_galaxy_views(self):
        self.assertIn("core", self.kinds(*sky.CORE[:2], sky.CORE[2] - 3000))
        self.assertIn("above_plane", self.kinds(0, 2000, 10000))

    def test_scenic_passes_inside_a_nebula(self):
        rocky = planet(1, "Rocky body", ON_STAR, landable=True, atmosphere="Thin Argon")
        dump = {"name": SYS, "bodies": [star(0), rocky]}
        self.assertFalse(purposes.evaluate("scenic", {**dump, "coords": {"x": 0, "y": 0, "z": 0}}).fits)
        inside = purposes.evaluate("scenic", {**dump, "coords": {"x": -78.6, "y": -149.6,
                                                                 "z": -340.5}})
        self.assertTrue(inside.fits)
        self.assertIn("Pleiades", inside.summary)
        hit = {"bodies": [], "x": -78.6, "y": -149.6, "z": -340.5}
        self.assertGreater(purposes.prelim_rank("scenic", hit),
                           purposes.prelim_rank("scenic", {**hit, "x": 0, "y": 0, "z": 0}))


if __name__ == "__main__":
    unittest.main()
