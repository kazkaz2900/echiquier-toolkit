"""Monte-Carlo engines: anti-ship raids and BVR air combat (small run counts, fixed seeds)."""
import unittest

from echiquier.bvr import BVRScenario, FlightSpec, SupportSpec, run_bvr
from echiquier.salvo import RaidSpec, SalvoEngine, SalvoScenario, ShipSpec, formation, run_salvo


class TestSalvo(unittest.TestCase):
    def test_deterministic_for_a_seed(self):
        sc = SalvoScenario(ships=[ShipSpec("FREMM")], raids=[RaidSpec("P800", 6)])
        a, b = run_salvo(sc, runs=8, seed=5).summary(), run_salvo(sc, runs=8, seed=5).summary()
        self.assertEqual(a, b)

    def test_bookkeeping(self):
        rep = run_salvo(SalvoScenario(ships=[ShipSpec("STEREG")], raids=[RaidSpec("HARPOON", 8)]), runs=20, seed=1)
        for r in rep.runs:
            self.assertEqual(r.launched, 8)
            self.assertEqual(r.launched, r.intercepted + r.hits + r.spoofed + r.ran_out)
            self.assertEqual(r.hits, sum(r.ship_hits))
        s = rep.summary()
        lo, hi = s["ships"][0]["p_kill_ci95"]
        self.assertTrue(0 <= lo <= s["ships"][0]["p_kill"] <= hi <= 1)
        self.assertEqual(sum(s["hits_distribution"].values()), s["runs"])

    def test_hypersonic_beats_corvette(self):
        weak = run_salvo(SalvoScenario(ships=[ShipSpec("STEREG")], raids=[RaidSpec("ZIRCON", 4)]), runs=20, seed=2)
        strong = run_salvo(SalvoScenario(ships=[ShipSpec("DDG51")], raids=[RaidSpec("HARPOON", 4)]), runs=20, seed=2)
        self.assertGreater(weak.mean("hits"), strong.mean("hits"))

    def test_emcon_delays_detection(self):
        raid = [RaidSpec("P800", 4)]
        on = run_salvo(SalvoScenario(ships=[ShipSpec("DDG51")], raids=raid), runs=4, seed=1).summary()
        off = run_salvo(SalvoScenario(ships=[ShipSpec("DDG51")], raids=raid, radar_active=False), runs=4, seed=1).summary()
        self.assertGreater(on["first_detection_nm"] or 0, off["first_detection_nm"] or 0)

    def test_formations(self):
        self.assertEqual(len(formation("circle", ["DDG51", "FREMM", "FREMM", "FDI"])), 4)
        line = formation("line", ["FREMM", "FREMM"], spacing=5)
        self.assertAlmostEqual(abs(line[0].x - line[1].x), 5)


class TestHullDamage(unittest.TestCase):
    def test_above_water_hits_spare_the_hull(self):
        sc = SalvoScenario(ships=[ShipSpec("FREMM"), ShipSpec("FREMM")], raids=[RaidSpec("P800", 1)])
        e = SalvoEngine(sc, seed=1)
        a, b = e.ships
        e._apply_damage(a, 100, "ASCM")
        e._apply_damage(b, 100, "TORP")
        self.assertAlmostEqual(a.hull.dmg, 65)
        self.assertAlmostEqual(b.hull.dmg, 100)


class TestBVR(unittest.TestCase):
    def test_runs_and_probabilities(self):
        sc = BVRScenario(FlightSpec("RAFALE-M", 2), FlightSpec("SU-35S", 2))
        s = run_bvr(sc, runs=12, seed=1).summary()
        self.assertAlmostEqual(s["p_blue_win"] + s["p_red_win"] + s["p_draw"], 1.0)
        self.assertGreater(s["sides"]["blue"]["first_shot_range_nm"], s["sides"]["red"]["first_shot_range_nm"])
        self.assertIn("METEOR", s["sides"]["blue"]["missiles_per_run"])

    def test_deterministic_and_trace(self):
        sc = BVRScenario(FlightSpec("F-16C", 2), FlightSpec("SU-30SM", 2), blue_support=[SupportSpec("E-2D")])
        a = run_bvr(sc, runs=3, seed=9, trace_first=True)
        b = run_bvr(sc, runs=3, seed=9)
        self.assertEqual(a.summary(), b.summary())
        self.assertTrue(a.runs[0].trace)


if __name__ == "__main__":
    unittest.main()
