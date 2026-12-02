"""Offline tests for the body-economy engine and system purposes.

Run from the project root:  python3 -m unittest discover tests
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import economy  # noqa: E402
import purposes  # noqa: E402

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


class TidalTest(unittest.TestCase):
    def test_locked_to_star(self):
        m = model(planet(1, "Water world", ON_STAR, tidal=True))
        self.assertTrue(economy.tidal(m, m.bynum[1]))

    def test_binary_partner_is_not_star_lock(self):
        # Water world locked to its gas-giant partner, pair orbiting the star:
        # Raven calls this star-locked; the game applied no penalty.
        bary = {"bodyId": 5, "name": "Test barycentre", "type": "Barycentre",
                "parents": ON_STAR}
        pair = [{"Null": 5}, {"Star": 0}]
        m = economy.build_model({"name": SYS, "bodies": [
            star(0), bary, planet(6, "Class I gas giant", pair, tidal=True),
            planet(7, "Water world", pair, tidal=True)]})
        self.assertFalse(economy.tidal(m, m.bynum[7]))

    def test_not_locked(self):
        m = model(planet(1, "Water world", ON_STAR, tidal=False))
        self.assertFalse(economy.tidal(m, m.bynum[1]))


class PortEconomyTest(unittest.TestCase):
    def test_elw(self):
        m = model(planet(1, "Earth-like world", ON_STAR))
        v = economy.port_economy(m, m.bynum[1]).values
        self.assertEqual((v["agriculture"], v["hightech"], v["military"], v["tourism"]),
                         (1.4, 1.4, 1.0, 1.4))

    def test_rocky_pristine(self):
        m = model(planet(1, "Rocky body", ON_STAR, reserve="Pristine"))
        self.assertEqual(economy.port_economy(m, m.bynum[1]).values["refinery"], 1.4)

    def test_tidal_water_world_loses_agriculture_buff(self):
        m = model(planet(1, "Water world", ON_STAR, tidal=True))
        self.assertEqual(economy.port_economy(m, m.bynum[1]).values["agriculture"], 1.0)

    def test_top_two_includes_ties(self):
        pe = economy.PortEconomy({"a": 1.8, "b": 1.4, "c": 1.4, "d": 1.0}, [])
        self.assertEqual(pe.top_two(), {"a", "b", "c"})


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

    def test_refinery_prefers_vanilla_rocky_ice(self):
        f = self.fit("refinery",
                     planet(1, "Rocky body", ON_STAR, landable=True, bio=1, geo=1),
                     planet(2, "Rocky Ice world", ON_STAR, landable=True))
        self.assertTrue(f.fits)
        self.assertIn("2", f.roles[0][0])

    def test_refinery_needs_landable(self):
        f = self.fit("refinery", planet(1, "Rocky body", ON_STAR, landable=False))
        self.assertFalse(f.fits)

    def test_agriculture_tidal_lock_cripples(self):
        free = self.fit("agriculture", planet(1, "Water world", ON_STAR))
        locked = self.fit("agriculture", planet(1, "Water world", ON_STAR, tidal=True))
        self.assertTrue(free.fits)
        self.assertFalse(locked.fits)
        self.assertGreater(free.score, locked.score)

    def test_supply_needs_separate_bodies(self):
        # One rocky-ice world gives refinery + industrial, but a single port
        # can't be both markets in the assignment.
        one = self.fit("supply", planet(1, "Rocky Ice world", ON_STAR, landable=True))
        self.assertFalse(one.fits)
        two = self.fit("supply", planet(1, "Rocky body", ON_STAR, landable=True),
                       planet(2, "Icy body", ON_STAR, landable=True))
        self.assertTrue(two.fits)

    def test_highpop_needs_elw_or_ww(self):
        self.assertFalse(self.fit("highpop", planet(1, "Class I gas giant", ON_STAR)).fits)
        self.assertTrue(self.fit("highpop", planet(1, "Earth-like world", ON_STAR)).fits)

    def test_exobio_threshold(self):
        few = self.fit("exobio", planet(1, "Rocky body", ON_STAR, landable=True, bio=2))
        many = self.fit("exobio", planet(1, "Rocky body", ON_STAR, landable=True, bio=4))
        self.assertFalse(few.fits)
        self.assertTrue(many.fits)

    def test_extraction_rejects_depleted(self):
        f = self.fit("extraction", planet(1, "High metal content world", ON_STAR,
                                          rings=True, reserve="Depleted"))
        self.assertFalse(f.fits)

    def test_none_and_scores_bounded(self):
        dump = {"name": SYS, "bodies": [star(0), planet(1, "Earth-like world", ON_STAR)]}
        self.assertIsNone(purposes.evaluate(purposes.NONE_KEY, dump))
        for key in purposes.PURPOSES:
            f = purposes.evaluate(key, dump)
            self.assertTrue(0 <= f.score <= 100, key)


if __name__ == "__main__":
    unittest.main()
