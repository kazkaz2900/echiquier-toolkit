"""Sensors, engagement rules, submarines and TMA."""
import math
import unittest

from echiquier import Environment, Rng, UnitState, get_db
from echiquier import subs, tma
from echiquier.engagement import (PROF, countermeasure_factor, kill_probability, max_launch_range, missile_speed,
                                  time_of_flight)
from echiquier.sensors import combine_jam, jam_factor, radar_range, rcs_factor, sonar_ranges, sweep
from echiquier.units import cavitation_speed, radiated_noise


class TestRadar(unittest.TestCase):
    def test_rcs_factor(self):
        self.assertEqual(rcs_factor(5), 1)
        self.assertAlmostEqual(rcs_factor(0.05), 0.1 ** 0.5)
        self.assertEqual(rcs_factor(1e-6), 0.1)
        self.assertEqual(rcs_factor(0.001, low_band=True), 0.5)

    def test_sea_skimmer_limited_by_horizon(self):
        r = radar_range("SPY1D", UnitState.missile("HARPOON", alt=25), UnitState.of("DDG51"))
        self.assertAlmostEqual(r.effective, r.horizon)
        self.assertLess(r.effective, 25)

    def test_stealth_and_awacs(self):
        f35 = radar_range("SPY1D", UnitState.of("F-35A", alt=30000))
        su35 = radar_range("SPY1D", UnitState.of("SU-35S", alt=30000))
        self.assertLess(f35.effective, su35.effective / 3)

    def test_jamming(self):
        self.assertAlmostEqual(jam_factor(0, 90), 0.35)
        self.assertAlmostEqual(jam_factor(45, 90), 0.6)
        self.assertGreaterEqual(combine_jam([0.35, 0.35, 0.35]), 0.25)
        t = UnitState.of("SU-35S", alt=30000)
        clear = radar_range("SPY1D", t)
        jammed = radar_range("SPY1D", t, jam_factors=[jam_factor(30, 90)])
        spj = radar_range("SPY1D", t, self_protect_jam=True)
        self.assertLess(jammed.effective, clear.effective)
        self.assertAlmostEqual(spj.burn_through, 0.3 * clear.nominal)

    def test_domain_and_periscope_depth(self):
        self.assertEqual(radar_range("SPS67", UnitState.of("SU-35S")).effective, 0)
        self.assertEqual(radar_range("SPY1D", UnitState.of("KILO", alt=-300)).effective, 0)
        self.assertGreater(radar_range("SPY1D", UnitState.of("KILO", alt=-40, snorkel=True)).effective, 0)


class TestSonar(unittest.TestCase):
    def test_noise_grows_with_speed_and_cavitation(self):
        k = UnitState.of("KILO", spd=4)
        quiet = radiated_noise(k)
        k.spd = cavitation_speed(k) + 2
        self.assertGreater(radiated_noise(k), quiet * 5)

    def test_towed_array_outranges_hull_sonar(self):
        o, t = UnitState.of("FREMM", spd=8), UnitState.of("KILO", spd=6)
        self.assertGreater(sonar_ranges("CAPTAS", o, t).direct_path, sonar_ranges("UMS4110", o, t).direct_path)

    def test_convergence_zones_only_in_deep_water(self):
        o, t = UnitState.of("FREMM", spd=8), UnitState.of("VIRGINIA", spd=25)
        self.assertTrue(sonar_ranges("CAPTAS", o, t, Environment()).convergence_zones)
        self.assertFalse(sonar_ranges("CAPTAS", o, t, Environment(water_depth_m=100)).convergence_zones)

    def test_rough_sea_and_counter_detection(self):
        o, t = UnitState.of("FREMM", spd=8), UnitState.of("KILO", spd=6)
        calm = sonar_ranges("UMS4110", o, t, Environment(sea=1))
        rough = sonar_ranges("UMS4110", o, t, Environment(sea=6))
        self.assertLess(rough.direct_path, calm.direct_path)
        self.assertGreater(calm.counter_detection, calm.active)


class TestSweep(unittest.TestCase):
    def test_sweep_detects_and_respects_destroyed_sensors(self):
        db = get_db()
        ddg = UnitState.of("DDG51", lat=38, lon=24)
        su = UnitState.of("SU-35S", lat=38.8, lon=24, alt=30000)
        res = sweep([ddg], [su], Environment(), Rng(1))
        self.assertIn(su.id, res)
        ddg.disabled_sensors = {i for i, k in enumerate(ddg.platform.sensors) if db.sensor(k).type in ("radar", "esm", "visual")}
        res = sweep([ddg], [su], Environment(), Rng(1))
        self.assertNotIn(su.id, res)


class TestEngagement(unittest.TestCase):
    db = get_db()

    def test_envelope_aspect_and_altitude(self):
        m = self.db.weapon("METEOR")
        hot = max_launch_range(m, dom="air", shooter_type="air", shooter_alt=30000, aspect=0, eng_range="max")
        cold = max_launch_range(m, dom="air", shooter_type="air", shooter_alt=30000, aspect=180, eng_range="max")
        low = max_launch_range(m, dom="air", shooter_type="air", shooter_alt=5000, aspect=0, eng_range="max")
        self.assertAlmostEqual(hot, 85 * 1.15 * 1.0)
        self.assertLess(cold, hot / 3)
        self.assertLess(low, hot)

    def test_missile_energy(self):
        m = self.db.weapon("METEOR")
        self.assertEqual(missile_speed(m, 10), m.spd)
        self.assertLess(missile_speed(m, m.rng), m.spd)
        self.assertGreater(time_of_flight(m, m.rng), m.rng / m.spd * 3600)

    def test_pk_modifiers(self):
        w, t = self.db.weapon("AIM-120D"), self.db.platform("SU-35S")
        base = kill_probability(w, "air", target=t)
        self.assertLess(kill_probability(w, "air", target=t, evading=True), base)
        self.assertLess(kill_probability(w, "air", target=t, missile_speed_now=1000), base)
        self.assertGreater(kill_probability(w, "air", target=t, shooter_prof="elite"), base)
        self.assertAlmostEqual(kill_probability(w, "air", target=t, lost=True), base * 0.05)
        self.assertEqual(PROF["veteran"].pk, 1.07)

    def test_countermeasures(self):
        self.assertEqual(countermeasure_factor(self.db.weapon("MICA-IR"), "air"), 0.7)
        self.assertIsNone(countermeasure_factor(self.db.weapon("PHALANX"), "air"))
        self.assertEqual(countermeasure_factor(self.db.weapon("HARPOON"), "ship", decoys=0.8), 0.8)


class TestSubs(unittest.TestCase):
    def test_battery(self):
        self.assertAlmostEqual(subs.drain(0), 0.005)
        self.assertGreater(subs.endurance_h(3), 100)
        self.assertLess(subs.endurance_h(20), 2)
        v, r = subs.best_range_speed()
        self.assertTrue(2.9 < v < 3.1)
        self.assertGreaterEqual(r, subs.submerged_range_nm(5))

    def test_indiscretion_rises_with_speed(self):
        self.assertLess(subs.Patrol(4).indiscretion_ratio, subs.Patrol(10).indiscretion_ratio)
        self.assertLessEqual(subs.Patrol(15).sustained_speed, 15)


class TestTMA(unittest.TestCase):
    target = (12 * math.sin(math.radians(40)), 12 * math.cos(math.radians(40)))

    def test_noise_free_solution_is_exact(self):
        legs = [tma.Leg(0, 6, 900), tma.Leg(70, 6, 900)]
        obs = tma.simulate(self.target, 200, 8, legs, sigma=1e-6, seed=1)
        s = tma.solve(obs)
        self.assertTrue(s.observable)
        self.assertAlmostEqual(s.course, 200, places=3)
        self.assertAlmostEqual(s.speed, 8, places=3)
        self.assertAlmostEqual(s.x0, self.target[0], places=3)

    def test_error_consistent_with_covariance(self):
        legs = [tma.Leg(0, 6, 900), tma.Leg(70, 6, 900)]
        inside = 0
        for seed in range(1, 21):
            s = tma.solve(tma.simulate(self.target, 200, 8, legs, sigma=1.0, seed=seed))
            s1, _, _ = s.position_sigma()
            if math.hypot(s.x0 - self.target[0], s.y0 - self.target[1]) <= 3 * s1:
                inside += 1
        self.assertGreaterEqual(inside, 17)

    def test_straight_leg_is_not_observable(self):
        legs = [tma.Leg(0, 6, 1800)]
        s = tma.solve(tma.simulate(self.target, 200, 8, legs, sigma=1.0, seed=1))
        self.assertFalse(s.observable)

    def test_cross_fix_and_ekelund(self):
        x, y, cep = tma.cross_fix((0, 0), 45, (10, 0), 315)
        self.assertAlmostEqual(x, 5)
        self.assertAlmostEqual(y, 5)
        self.assertGreater(cep, 0)
        with self.assertRaises(ValueError):
            tma.cross_fix((0, 0), 10, (1, 0), 11)
        self.assertAlmostEqual(tma.ekelund_range(6, -6, -1, 1), 12 / (2 * math.pi / 180 * 60))

    def test_game_model(self):
        q, unc = tma.game_tma_uncertainty(20, 480, "ship", 10)
        self.assertEqual(q, 1)
        self.assertAlmostEqual(unc, 20 * 0.08 + 0.3)


if __name__ == "__main__":
    unittest.main()
