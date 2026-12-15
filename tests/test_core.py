"""Geodesy, random generator, environment and database."""
import math
import unittest

from echiquier import THEATERS, Environment, UnknownKeyError, get_db
from echiquier.environment import sea_state_speed_factor
from echiquier.geo import (ang_diff, bearing, clamp, dest_point, dist_nm, horizon_nm, is_night, js_round, norm_deg)
from echiquier.rng import Mulberry32, Rng


class TestGeo(unittest.TestCase):
    def test_js_round_half_up(self):
        self.assertEqual([js_round(x) for x in (0.5, 1.5, 2.5, -0.5, -1.5)], [1, 2, 3, 0, -1])

    def test_angles(self):
        self.assertEqual(norm_deg(-30), 330)
        self.assertEqual(ang_diff(350, 10), 20)
        self.assertEqual(ang_diff(10, 350), -20)
        self.assertEqual(clamp(5, 0, 1), 1)

    def test_great_circle_round_trip(self):
        lat, lon = dest_point(45.0, -3.0, 77.0, 250.0)
        self.assertAlmostEqual(dist_nm(45.0, -3.0, lat, lon), 250.0, places=6)
        self.assertAlmostEqual(bearing(45.0, -3.0, lat, lon), 77.0, places=6)

    def test_one_degree_of_latitude_is_60_nm(self):
        self.assertAlmostEqual(dist_nm(0, 0, 1, 0), 60.04, places=1)

    def test_radar_horizon(self):
        self.assertAlmostEqual(horizon_nm(100, 0), 12.3)
        self.assertEqual(horizon_nm(-5, -5), 0)

    def test_night(self):
        self.assertTrue(is_night(0, 0))
        self.assertFalse(is_night(12 * 3600, 0))
        self.assertTrue(is_night(12 * 3600, 180))  # midnight on the antimeridian


class TestRng(unittest.TestCase):
    def test_reproducible_and_counted(self):
        a, b = Rng(7), Rng(7)
        self.assertEqual([a() for _ in range(5)], [b() for _ in range(5)])
        self.assertEqual(a.draws, 5)

    def test_known_first_value(self):
        # first output of mulberry32(1), as computed by the game's JavaScript
        self.assertAlmostEqual(Mulberry32(1)(), 0.6270739405881613, places=15)

    def test_helpers_in_range(self):
        r = Rng(3)
        for _ in range(500):
            self.assertTrue(2 <= r.rndi(2, 5) <= 5)
            self.assertTrue(1.5 <= r.rndr(1.5, 2) < 2)
        self.assertIn(r.pick("abc"), "abc")


class TestEnvironment(unittest.TestCase):
    def test_theaters(self):
        self.assertEqual(Environment.for_theater("merrouge").thermocline_ft, 80)
        self.assertEqual(len(THEATERS), 9)

    def test_sea_state_slows_short_hulls_first(self):
        self.assertEqual(sea_state_speed_factor(2, 150), 1.0)
        self.assertLess(sea_state_speed_factor(6, 60), sea_state_speed_factor(6, 150))

    def test_with(self):
        e = Environment(sea=2).with_(sea=6)
        self.assertEqual(e.sea, 6)


class TestDatabase(unittest.TestCase):
    db = get_db()

    def test_counts_and_integrity(self):
        self.assertGreaterEqual(len(self.db.platforms), 70)
        self.assertGreaterEqual(len(self.db.weapons), 80)
        self.assertGreaterEqual(len(self.db.sensors), 90)
        self.assertEqual(self.db.validate(), [])

    def test_lookup_and_suggestions(self):
        self.assertEqual(self.db.weapon("METEOR").rng, 85)
        with self.assertRaises(UnknownKeyError) as cm:
            self.db.weapon("METEORR")
        self.assertIn("METEOR", str(cm.exception))
        self.assertIsNotNone(self.db.any("FREMM"))

    def test_french_names(self):
        self.assertTrue(any(p.name_fr for p in self.db.platforms.values()))

    def test_derived_values(self):
        ddg = self.db.platform("DDG51")
        self.assertEqual(ddg.fc_channels, 3)
        self.assertIn("SM-6", ddg.weapons())
        raf = self.db.platform("RAFALE-M")
        self.assertGreater(raf.combat_radius, 400)
        self.assertGreater(raf.endurance_h("cruise"), raf.endurance_h("ab"))
        self.assertEqual({w for w in raf.weapons("AAW")}, {"METEOR", "MICA-IR"})

    def test_filters_and_relations(self):
        sams = self.db.filter_weapons(cls="SAM")
        self.assertTrue(sams and all(w.cls == "SAM" for w in sams))
        self.assertIn("RAFALE-M", [p.key for p in self.db.carriers_of("METEOR")])
        self.assertTrue(all(p.type == "sub" for p in self.db.filter_platforms(type="sub")))
        self.assertTrue(self.db.search("aster"))

    def test_flight_time(self):
        w = self.db.weapon("HARPOON")
        self.assertAlmostEqual(w.flight_time_s, w.rng / w.spd * 3600, delta=1)


if __name__ == "__main__":
    unittest.main()
