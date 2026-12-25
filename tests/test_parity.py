"""Parity with the game: compare the Python port with results recorded from the game's own JavaScript.

The fixture tests/fixtures/parity.json is produced by tools/gen_parity.sh, which runs the game's
util.js, db.js and sim.js (JavaScriptCore or Node.js). Detection tests replay the exact same
pseudo-random draws, so a single difference in the order or the conditions of a draw shows up.
"""
from __future__ import annotations

import json
import math
import unittest
from pathlib import Path

from echiquier import geo
from echiquier.db import get_db
from echiquier.engagement import kill_probability, max_launch_range
from echiquier.environment import Environment
from echiquier.rng import Mulberry32, Rng
from echiquier.sensors import detect
from echiquier.units import (UnitState, cavitation_speed, damage_max_speed, radiated_noise, sea_cap, sensor_height,
                             speed_for, target_height)

FIXTURE = Path(__file__).parent / "fixtures" / "parity.json"


def _load() -> dict | None:
    return json.loads(FIXTURE.read_text(encoding="utf-8")) if FIXTURE.exists() else None


F = _load()


@unittest.skipIf(F is None, "no parity fixture (run tools/gen_parity.sh with the game installed)")
class TestParity(unittest.TestCase):
    def assertClose(self, a, b, tol=1e-9, msg=None):  # noqa: N802
        if a is None or b is None or (isinstance(b, float) and math.isinf(b)):
            self.assertEqual(a if a is not None and not (isinstance(a, float) and math.isinf(a)) else None,
                             b if b is not None and not (isinstance(b, float) and math.isinf(b)) else None, msg)
            return
        self.assertLessEqual(abs(a - b), tol * max(1.0, abs(b)), msg or f"{a} != {b}")

    def test_fixture_matches_database(self):
        self.assertEqual(F["meta"]["game_version"], get_db().meta.get("game_version"))

    def test_geodesy(self):
        for c in F["geo"]:
            a, b, cc, d = c["args"]
            self.assertClose(geo.dist_nm(a, b, cc, d), c["dist"])
            self.assertClose(geo.fdist(a, b, cc, d), c["fdist"])
            self.assertClose(geo.bearing(a, b, cc, d), c["brg"])
            lat, lon = geo.dest_point(a, b, 63.5, 120)
            self.assertClose(lat, c["dest"][0])
            self.assertClose(lon, c["dest"][1])
            self.assertClose(geo.horizon_nm(abs(a) * 300, abs(cc) * 10), c["hz"])

    def test_rng_bit_exact(self):
        for c in F["rng"]:
            g = Mulberry32(c["seed"])
            self.assertEqual([g() for _ in c["xs"]], c["xs"], f"seed {c['seed']}")

    def test_platform_physics(self):
        db = get_db()
        for r in F["units"]:
            p = db.platform(r["key"])
            with self.subTest(platform=r["key"]):
                u = UnitState.of(r["key"])
                if p.type == "sub":
                    u.alt = -300.0
                self.assertClose(sensor_height(u), r["sensH"])
                self.assertClose(target_height(u), r["tgtH"])
                for thr, v in r["speedFor"].items():
                    self.assertClose(speed_for(p, thr), v, msg=f"speed {thr}")
                for k, v in r["noise"].items():
                    parts = k.split("/")
                    u.alt, u.spd, u.snorkel = float(parts[0]), float(parts[1]), len(parts) > 2
                    self.assertClose(radiated_noise(u), v, msg=f"noise {k}")
                u.snorkel = False
                for alt, v in (r.get("cav") or {}).items():
                    u.alt = float(alt)
                    self.assertClose(cavitation_speed(u), v)
                u.alt = -300.0 if p.type == "sub" else u.alt
                for s, v in r["seaCap"].items():
                    self.assertClose(sea_cap(u, Environment(sea=int(s))), v, msg=f"sea cap {s}")
                for f, v in r["dmgMax"].items():
                    u.dmg = (p.dp or 1) * float(f)
                    self.assertClose(damage_max_speed(u), v, msg=f"damage {f}")

    def test_sensor_max_range(self):
        db = get_db()
        for k, v in F["smax"].items():
            self.assertClose(db.sensor(k).max_range, v, msg=k)

    def test_launch_envelope(self):
        db = get_db()
        for c in F["envelope"]:
            w = db.weapon(c["weapon"])
            R = max_launch_range(w, dom="air", shooter_type="air" if c["shooter"] != "DDG51" else "ship",
                                 shooter_alt=c["alt"], aspect=c["aspect"], eng_range=c["eng"], target_agile=c["agile"])
            if c["R"] is None:  # the game never fires: max range below the minimum range
                self.assertLess(R, w.min or 0, str(c))
                continue
            self.assertClose(R, c["R"], tol=1e-9, msg=str(c))

    def test_kill_probability(self):
        db = get_db()
        for c in F["pk"]:
            w = db.weapon(c["weapon"])
            if c.get("msl"):
                pk = kill_probability(w, "msl", shooter_prof=c["prof"], target_speed=c["tspd"], target_alt=c["talt"],
                                      target_rcs=get_db().weapon(c["target"]).rcs)
            else:
                t = db.platform(c["target"])
                dom = {"air": "air", "ship": "surf", "sub": "sub"}[t.type]
                pk = kill_probability(w, dom, shooter_prof=c["prof"], target=t, missile_speed_now=c.get("mspd"),
                                      evading=bool(c.get("evading")), cm=c.get("cm"), lost=bool(c.get("lost")),
                                      sub_decoy=bool(c.get("decoy")))
            self.assertClose(pk, c["pk"], tol=1e-12, msg=str(c))

    def test_detection_sequences(self):
        db = get_db()
        for c in F["detect"]:
            with self.subTest(sensor=c["sensor"], target=c["tgt"]["key"], d=c["d"]):
                env = Environment(sea=c.get("sea", 3), clouds=c.get("clouds", 0.3), thermocline_ft=c.get("thermo", 330),
                                  water_depth_m=c.get("depth", 3000), time_utc=c.get("t", 43200))
                ob = c["obs"]
                o = UnitState.of(ob["key"], lat=c["olat"], lon=c["olon"], alt=c["oalt"], spd=c["ospd"], hdg=c["ohdg"])
                tg = c["tgt"]
                if tg.get("msl"):
                    t = UnitState.missile(tg["key"], lat=c["tlat"], lon=c["tlon"], alt=c["talt"], spd=c["tspd"], hdg=c["thdg"])
                else:
                    t = UnitState.of(tg["key"], lat=c["tlat"], lon=c["tlon"], alt=c["talt"], spd=c["tspd"], hdg=c["thdg"],
                                     thr=tg.get("thr", "creep" if db.platform(tg["key"]).type == "sub" else "cruise"),
                                     snorkel=bool(tg.get("snork")), evading=bool(tg.get("evading")))
                self.assertClose(sensor_height(o), c["hO"])
                rng = Rng(c["seed"])
                got = []
                for _ in range(c["n"]):
                    r = detect(o, db.sensor(c["sensor"]), t, env, rng, active_sonar=bool(c.get("sAct")), held=bool(c.get("held")))
                    got.append(None if r is None else {"q": r.q, "unc": round(r.unc * 1e9) / 1e9, "cls": r.cls, "bo": r.bo,
                                                       "motion": r.motion, "fc": r.fc, "emit": r.emit,
                                                       "bErr": None if r.b_err is None else round(r.b_err * 1e9) / 1e9})
                self.assertEqual(len(got), len(c["seq"]))
                for i, (g, e) in enumerate(zip(got, c["seq"])):
                    if e is None or g is None:
                        self.assertEqual(g, e, f"draw {i}")
                        continue
                    for k in ("q", "cls", "bo", "motion", "fc", "emit"):
                        self.assertEqual(g[k], e[k], f"draw {i}: {k}")
                    self.assertClose(g["unc"], e["unc"], tol=1e-6)
                    if e["bErr"] is not None:
                        self.assertClose(g["bErr"], e["bErr"])


if __name__ == "__main__":
    unittest.main()
