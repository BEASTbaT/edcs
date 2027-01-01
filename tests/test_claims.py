# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
import bz2
import datetime
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import blocklist  # noqa: E402
import claims  # noqa: E402
import spansh  # noqa: E402

COLONIA_ID = 3238296097059
COLONIA_POS = [-9530.5, -910.28125, 19808.125]
BEACON = {"SignalName": "$EXT_PANEL_ColonisationBeacon_Site:#index=1;", "SignalType": "NavBeacon"}


class ClaimsTest(unittest.TestCase):
    def test_in_boxel(self):
        self.assertTrue(claims.in_boxel(COLONIA_ID, COLONIA_POS))
        self.assertFalse(claims.in_boxel(COLONIA_ID, [0, 0, 0]))
        self.assertFalse(claims.in_boxel(COLONIA_ID, None))

    def test_read_day(self):
        def msg(address, pos, signals):
            return {"message": {"SystemAddress": address, "StarSystem": f"S{address}",
                                "StarPos": pos, "signals": signals}}
        lines = [msg(COLONIA_ID, COLONIA_POS, [BEACON]),
                 msg(COLONIA_ID + 8, [0, 0, 0], [BEACON]),        # position of another system
                 msg(42, [1, 2, 3], [{"SignalName": "Tourist Trap"}])]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "FSSSignalDiscovered-2026-12-24.jsonl.bz2")
            with bz2.open(path, "wt", encoding="utf-8") as fh:
                fh.write("\n".join(json.dumps(x) for x in lines) + "\nnot json\n")
            day, beacons, seen = claims.read_day(path)
        self.assertEqual(day, "2026-12-24")
        self.assertEqual(beacons, {str(COLONIA_ID): f"S{COLONIA_ID}"})
        self.assertEqual(seen, {str(COLONIA_ID), str(COLONIA_ID + 8), "42"})

    def test_claim_goes_after_two_days_without_its_beacon(self):
        c = claims.merge({}, "2026-12-01", {"1": "A"}, {"1"})
        c = claims.merge(c, "2026-12-02", {}, {"1"})
        self.assertIn("1", c)
        c = claims.merge(c, "2026-12-03", {}, set())            # nobody visited
        self.assertIn("1", c)
        back = claims.merge(c, "2026-12-04", {"1": "A"}, {"1"})
        self.assertEqual(back["1"], {"name": "A", "first": "2026-12-01", "last": "2026-12-04"})
        self.assertEqual(claims.merge(c, "2026-12-04", {}, {"1"}), {})

    def test_claims_expire_four_weeks_after_first_seen(self):
        c = {"1": {"name": "A", "first": "2026-11-27", "last": "2026-12-20"},
             "2": {"name": "B", "first": "2026-11-28", "last": "2026-11-28"}}
        self.assertEqual(list(claims.update(c, [], "2026-12-25")), ["2"])
        self.assertEqual(claims.CLAIM_DAYS, blocklist.CLAIM_DAYS)
        again = claims.merge(c, "2026-12-25", {"1": "A"}, {"1"})     # claimed again
        self.assertEqual(again["1"]["first"], "2026-12-25")


class ClaimedSystemTest(unittest.TestCase):
    def setUp(self):
        self.saved = (blocklist._systems, blocklist._generated, blocklist._claims)
        blocklist._systems, blocklist._generated, blocklist._claims = {}, "", {}
        self.today = datetime.datetime.now(datetime.timezone.utc).date()
        def seen(first, last):
            return {"first": (self.today - datetime.timedelta(days=first)).isoformat(),
                    "last": (self.today - datetime.timedelta(days=last)).isoformat()}
        blocklist._use({"format": 1, "generated": "2026-12-26T00:00:00Z", "eddn": {"x": "y"},
                        "claims": {"7": seen(9, 1), "8": seen(28, 20), "12": seen(27, 4),
                                   "bad": {}, "9": "junk", "10": {"first": "x", "last": "soon"}}})

    def tearDown(self):
        blocklist._systems, blocklist._generated, blocklist._claims = self.saved

    def test_parse_skips_junk(self):
        self.assertEqual(sorted(blocklist._claims), [7, 8, 12])
        self.assertEqual(blocklist.parse_claims({"claims": []}), {})
        self.assertEqual(blocklist.parse_claims({}), {})

    def test_claim_blocks_a_system_spansh_shows_as_free(self):
        hit = {"id64": 7, "name": "A", "stations": []}
        self.assertFalse(spansh.is_truly_unclaimed(hit))
        self.assertIn("colonisation beacon seen", spansh.claim_problem(hit))
        for id64 in (8, 11, 12, None):  # lapsed, never claimed, maybe, unknown
            free = {**hit, "id64": id64}
            self.assertTrue(spansh.is_truly_unclaimed(free))
            self.assertEqual(spansh.claim_problem(free), "")

    def test_maybe_claimed(self):
        self.assertTrue(blocklist.maybe_claimed(12))
        for id64 in (7, 8, 11, None):
            self.assertEqual(blocklist.maybe_claimed(id64), "")

    def test_spansh_wins_once_it_knows(self):
        self.assertEqual(spansh.claim_problem({"id64": 7, "is_colonised": True}), "it has been colonised")
        self.assertEqual(spansh.beacon_claim({"id64": 7, "population": 5}), "")


if __name__ == "__main__":
    unittest.main()
