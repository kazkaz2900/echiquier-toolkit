"""Monte-Carlo beyond-visual-range (BVR) air combat between two flights.

Same loop and rules as the game's air war: radar/IRST/ESM detection with jamming and passive
(bearing-only) tracking, identification before firing under tight ROE, crew reaction time,
launch envelopes that shrink with target aspect and launcher altitude, missile energy decay
(ramjet ``sus``), active / semi-active / IR guidance, the "crank" after firing, defensive
"drag" or "beam" maneuvers, flares and chaff, self-protection jammers and agility.

>>> from echiquier.bvr import BVRScenario, FlightSpec, run_bvr
>>> rep = run_bvr(BVRScenario(FlightSpec("RAFALE-M", 2), FlightSpec("SU-35S", 2)), runs=100, seed=3)
>>> 0 <= rep.p_win("blue") <= 1
True
"""
from __future__ import annotations

import math
import statistics
from collections import Counter
from dataclasses import dataclass, field

from .db import Platform, Sensor, Weapon, get_db
from .engagement import (countermeasure_factor, kill_probability, max_launch_range, missile_speed, prof, weapon_score)
from .environment import Environment
from .geo import D2R, ang_diff, clamp, norm_deg
from .rng import Rng
from .salvo import _brg, _dist, _move
from .sensors import active_jammers, sweep
from .units import UnitState

CM_DEF = {"fighter": (32, 32), "interceptor": (24, 32), "attack": (32, 32), "bomber": (48, 48), "aew": (30, 30),
          "mpa": (30, 30), "ew": (30, 60), "tanker": (20, 0), "helo": (24, 12), "airliner": (0, 0)}
AGILE = ("fighter", "interceptor", "attack")


@dataclass
class FlightSpec:
    """A flight of identical aircraft flying abreast (``spacing`` nm apart)."""

    key: str
    count: int = 2
    loadout: str | None = None
    alt: float = 30000.0
    prof: str = "regular"
    radar: bool = True  # False = EMCON: radar silent, passive sensors only
    spacing: float = 2.0


@dataclass
class SupportSpec:
    """An aircraft orbiting behind its side's fighters: AEW (E-2D, E-3F, A-50U) or jammer (EA-18G)."""

    key: str
    behind: float = 60.0  # nm behind the fighters' start line
    alt: float = 28000.0


@dataclass
class BVRScenario:
    blue: FlightSpec
    red: FlightSpec
    range_nm: float = 120.0  # initial separation
    env: Environment = field(default_factory=Environment)
    roe: str = "tight"  # tight: fire only at identified hostiles (game default); free: also at unknowns
    eng_range: str = "normal"  # max, normal, nez
    salvo: int = 2  # missiles per target
    blue_support: list[SupportSpec] = field(default_factory=list)
    red_support: list[SupportSpec] = field(default_factory=list)
    max_time: float = 1200.0
    dt: float = 1.0


class _Ac:
    def __init__(self, idx: int, side: str, p: Platform, spec: FlightSpec | SupportSpec, lat: float, lon: float,
                 hdg: float, prof_key: str, loadout: str | None, radar: bool, support: bool) -> None:
        db = get_db()
        self.side = side
        self.p = p
        self.support = support
        lo = p.loadout(loadout) if p.loadouts else None
        self.mounts: list[list] = [[db.weapon(w), n, 0.0] for w, n in (lo.weapons.items() if lo else [])] if not support else []
        self.u = UnitState(platform=p, lat=lat, lon=lon, alt=spec.alt, hdg=hdg, thr="cruise",
                           spd=p.spd.get("cruise", 400), rcs_mul=lo.rcs_mul if lo else 1.0, id=f"{side[0].upper()}{idx}")
        self.name = f"{p.name} {self.u.id}"
        self.prof = prof(prof_key)
        self.radar = radar
        self.des_alt = spec.alt
        fl, ch = (p.get("cm") or {}).get("flare"), (p.get("cm") or {}).get("chaff")
        d = CM_DEF.get(p.cat, (24, 24))
        self.flare, self.chaff = (fl if fl is not None else d[0]), (ch if ch is not None else d[1])
        self.evade_until = -1e9
        self.evade_hdg: float | None = None
        self.target: str | None = None
        self.route: tuple[float, float] | None = None
        self.dead = False
        self.out = False  # damaged, returning to base
        self.dmg = 0.0
        self.fc: set[str] = set()
        self.home_hdg = hdg
        self.orbit = (lat, lon)

    @property
    def active(self) -> bool:
        return not self.dead and not self.out

    def has_aa(self) -> bool:
        return any(n > 0 and "a" in w.tgt for w, n, _ in self.mounts)

    def max_range(self) -> float:
        return max((w.rng for w, n, _ in self.mounts if n > 0), default=0.0)

    def fc_channels(self) -> int:
        if not self.radar:
            return 0
        db = get_db()
        return sum(db.sensor(k).fc for k in self.p.sensors if db.sensor(k).type == "radar")


class _Msl:
    __slots__ = ("w", "side", "launcher", "target", "lat", "lon", "alt", "hdg", "spd", "flown", "max_r", "aim",
                 "homing", "lost", "cm", "cm_done", "dead", "id", "d_launch")

    def __init__(self, mid: str, w: Weapon, launcher: _Ac, target: _Ac, aim: tuple[float, float], d: float) -> None:
        self.id, self.w, self.side, self.launcher, self.target = mid, w, launcher.side, launcher, target
        self.lat, self.lon, self.alt = launcher.u.lat, launcher.u.lon, launcher.u.alt
        self.hdg = _brg(self.lat, self.lon, aim[0], aim[1])
        self.spd, self.flown, self.max_r, self.aim = w.spd, 0.0, w.rng * 1.15, aim
        self.homing = self.lost = self.cm_done = self.dead = False
        self.cm: float | None = None
        self.d_launch = d


class _Track:
    __slots__ = ("id", "first", "last", "unc", "motion", "lat", "lon", "hdg", "spd", "alt", "cls", "post", "lost",
                 "ex", "ey", "tma", "ea", "ec", "last_motion")

    def __init__(self, tid: str, t: float) -> None:
        self.id, self.first, self.last = tid, t, t
        self.unc, self.motion, self.lost, self.cls, self.post = 1.0, False, False, 0, "U"
        self.lat = self.lon = self.hdg = self.spd = self.alt = 0.0
        self.ex = self.ey = 0.0
        self.tma: float | None = None
        self.ea = self.ec = 0.0
        self.last_motion = -1e9


@dataclass
class BVRRun:
    seed: int
    losses: dict[str, int]
    damaged: dict[str, int]
    shots: dict[str, Counter]
    hits: dict[str, int]
    first_shot: dict[str, tuple[float, float] | None]  # (time s, range nm)
    winner: str  # blue, red, draw
    duration: float
    trace: list[str] = field(default_factory=list)


@dataclass
class BVRReport:
    scenario: BVRScenario
    runs: list[BVRRun]

    @property
    def n(self) -> int:
        return len(self.runs)

    def p_win(self, side: str) -> float:
        return sum(r.winner == side for r in self.runs) / self.n

    def mean_losses(self, side: str) -> float:
        return statistics.fmean(r.losses[side] for r in self.runs)

    def exchange_ratio(self) -> float:
        """Red aircraft lost per blue aircraft lost (∞ if blue never loses one)."""
        b = sum(r.losses["blue"] for r in self.runs)
        rr = sum(r.losses["red"] for r in self.runs)
        return rr / b if b else float("inf")

    def summary(self) -> dict:
        out: dict = {"runs": self.n, "p_blue_win": self.p_win("blue"), "p_red_win": self.p_win("red"),
                     "p_draw": self.p_win("draw"), "exchange_ratio": self.exchange_ratio(), "sides": {}}
        for s in ("blue", "red"):
            shots: Counter = Counter()
            for r in self.runs:
                shots.update(r.shots[s])
            fired = sum(shots.values())
            hits = sum(r.hits[s] for r in self.runs)
            fs = [r.first_shot[s] for r in self.runs if r.first_shot[s]]
            out["sides"][s] = {
                "aircraft": getattr(self.scenario, s).key,
                "mean_losses": self.mean_losses(s),
                "mean_damaged": statistics.fmean(r.damaged[s] for r in self.runs),
                "missiles_per_run": {k: v / self.n for k, v in sorted(shots.items())},
                "pk_realized": hits / fired if fired else 0.0,
                "first_shot_range_nm": statistics.fmean(x[1] for x in fs) if fs else None,
                "first_shot_time_s": statistics.fmean(x[0] for x in fs) if fs else None,
                "p_fired_first": sum(1 for r in self.runs if r.first_shot[s] and (
                    not r.first_shot[_other(s)] or r.first_shot[s][0] < r.first_shot[_other(s)][0])) / self.n,
            }
        return out


def _other(s: str) -> str:
    return "red" if s == "blue" else "blue"


class BVREngine:
    def __init__(self, sc: BVRScenario, seed: int, trace: bool = False) -> None:
        self.sc, self.rng, self.seed, self.env = sc, Rng(seed), seed, sc.env
        self.t = 0.0
        self.trace_on = trace
        self.trace: list[str] = []
        self.ac: list[_Ac] = []
        self.msl: list[_Msl] = []
        self.tracks: dict[str, dict[str, _Track]] = {"blue": {}, "red": {}}
        self.nid = 0
        db = get_db()
        half = sc.range_nm / 2
        for side, spec, y0, hdg, sup in (("blue", sc.blue, -half, 0.0, sc.blue_support), ("red", sc.red, half, 180.0, sc.red_support)):
            p = db.platform(spec.key)
            if p.type != "air":
                raise ValueError(f"{spec.key} is not an aircraft")
            for i in range(spec.count):
                x = (i - (spec.count - 1) / 2) * spec.spacing
                lat, lon = y0 / 60.0, x / 60.0
                self.ac.append(_Ac(len(self.ac), side, p, spec, lat, lon, hdg, spec.prof, spec.loadout, spec.radar, False))
            for s in sup:
                ps = db.platform(s.key)
                y = y0 - s.behind if side == "blue" else y0 + s.behind
                a = _Ac(len(self.ac), side, ps, s, y / 60.0, 0.0, hdg, spec.prof, None, True, True)
                a.u.alt = s.alt
                self.ac.append(a)
        self.res = BVRRun(seed=seed, losses={"blue": 0, "red": 0}, damaged={"blue": 0, "red": 0},
                          shots={"blue": Counter(), "red": Counter()}, hits={"blue": 0, "red": 0},
                          first_shot={"blue": None, "red": None}, winner="draw", duration=0.0)
        self.acc = {"sens": 0.0, "fire": 0.0, "ai": 0.0, "msn": 0.0}

    def log(self, s: str) -> None:
        if self.trace_on:
            self.trace.append(f"T+{self.t:6.0f}s  {s}")

    # ------------------------------------------------------------ loop
    def run(self) -> BVRRun:
        sc = self.sc
        dt = sc.dt
        while self.t < sc.max_time:
            self.t += dt
            for a in self.ac:
                if a.active:
                    self._move(a, dt)
            for m in list(self.msl):
                if not m.dead:
                    self._step_missile(m, dt)
            self.msl = [m for m in self.msl if not m.dead]
            A = self.acc
            A["sens"] += dt
            if A["sens"] >= max(4.0, dt * 1.5):
                A["sens"] = 0.0
                self._sweep()
            A["fire"] += dt
            if A["fire"] >= 2:
                A["fire"] = 0.0
                self._fire_tick()
            A["ai"] += dt
            if A["ai"] >= 5:
                A["ai"] = 0.0
                for a in self.ac:
                    if a.active:
                        self._air_ai(a)
            A["msn"] += dt
            if A["msn"] >= 15:
                A["msn"] = 0.0
                for a in self.ac:
                    if a.active and not a.support:
                        self._pick_target(a)
            if self._finished():
                break
        self.res.duration = self.t
        fighters = {s: [a for a in self.ac if a.side == s and not a.support] for s in ("blue", "red")}
        alive = {s: sum(1 for a in fighters[s] if a.active) for s in fighters}
        lost = {s: self.res.losses[s] for s in fighters}
        if alive["red"] == 0 and alive["blue"] > 0:
            self.res.winner = "blue"
        elif alive["blue"] == 0 and alive["red"] > 0:
            self.res.winner = "red"
        elif lost["red"] > lost["blue"]:
            self.res.winner = "blue"
        elif lost["blue"] > lost["red"]:
            self.res.winner = "red"
        self.res.trace = self.trace
        return self.res

    def _finished(self) -> bool:
        if self.msl:
            return False
        for s in ("blue", "red"):
            f = [a for a in self.ac if a.side == s and not a.support and a.active]
            if not f:
                return True
        armed = [a for a in self.ac if a.active and a.has_aa()]
        return not armed

    # ------------------------------------------------------------ movement (moveUnit)
    def _move(self, a: _Ac, dt: float) -> None:
        u, db = a.u, a.p
        if self.t < a.evade_until and a.evade_hdg is not None:
            des_h = a.evade_hdg
        elif a.route is not None:
            d = _dist(u.lat, u.lon, a.route[0], a.route[1])
            if d < max(0.8, u.spd * dt / 3600 * 1.5):
                a.route = None
                des_h = u.hdg
            else:
                des_h = _brg(u.lat, u.lon, a.route[0], a.route[1])
        elif a.support:
            # racetrack orbit around its station
            R = 4.0
            d, b = _dist(u.lat, u.lon, *a.orbit), _brg(u.lat, u.lon, *a.orbit)
            des_h = b if d > R * 2 else norm_deg(b + 90 + clamp((R - d) / R, -1, 1) * 60)
        else:
            des_h = a.home_hdg
        turn = (db.get("turn") or 3) * dt * (1.5 if u.spd < 250 else 1)
        u.hdg = norm_deg(u.hdg + clamp(ang_diff(u.hdg, des_h), -turn, turn))
        thr = "ab" if self.t < a.evade_until else ("mil" if a.target else "cruise")
        u.thr = thr
        sp = db.spd
        des = sp.get(thr, sp.get("cruise", 400))
        if self.t < a.evade_until:
            des = sp.get("ab", des)
        des = max(des, sp.get("loiter", 0) * 0.85)
        acc = (db.get("acc") or 1) * dt
        u.spd += clamp(des - u.spd, -acc * 1.5, acc)
        rate = (db.get("climb") or 2000) / 60 * dt
        u.alt += clamp(clamp(a.des_alt, 150, db.get("ceil") or 40000) - u.alt, -rate * 2, rate)
        u.lat, u.lon = _move(u.lat, u.lon, u.hdg, u.spd * dt / 3600)
        u.evading = self.t < a.evade_until

    # ------------------------------------------------------------ AI (airAI + airEngage + patrolTick)
    def _pick_target(self, a: _Ac) -> None:
        if self.t < a.evade_until or not a.has_aa():
            a.target = None
            return
        best, bd = None, 1e9
        for c in self.tracks[a.side].values():
            if c.lost:
                continue
            if not self._roe_ok(c):
                continue
            d = _dist(a.u.lat, a.u.lon, c.lat, c.lon)
            if d < bd:
                bd, best = d, c
        a.target = best.id if best else None

    def _roe_ok(self, c: _Track) -> bool:
        if c.post in ("F", "N"):
            return False
        if self.sc.roe == "hold":
            return False
        if self.sc.roe == "tight":
            return c.post == "H"
        return True

    def _air_ai(self, a: _Ac) -> None:
        T = self.t
        u = a.u
        if T >= a.evade_until:
            for m in self.msl:
                if m.dead or m.target is not a:
                    continue
                d = _dist(m.lat, m.lon, u.lat, u.lon)
                g = m.w.guid
                warn = (m.homing or d < (m.w.seek or 8) + 3) if g == "ARH" else (d < 25 if g in ("SARH", "CMD") else d < 4)
                if warn:
                    b = _brg(u.lat, u.lon, m.lat, m.lon)
                    drag = d > (7 if a.p.cat in AGILE else 12)
                    a.evade_hdg = norm_deg(b + 180) if drag else norm_deg(b + (90 if ang_diff(b, u.hdg) > 0 else -90))
                    a.evade_until = T + (20 if drag else 25)
                    self.log(f"{a.name}: defensive {'drag' if drag else 'beam'} (missile at {d:.1f} nm)")
                    break
        if a.support or T < a.evade_until:
            return
        c = self.tracks[a.side].get(a.target) if a.target else None
        if c is None or not a.has_aa():
            a.target = None
            a.route = None
            return
        d = _dist(u.lat, u.lon, c.lat, c.lon)
        mine = any(not m.dead and m.launcher is a and m.target.u.id == c.id for m in self.msl)
        if mine and d < 45:
            a.route = _move(u.lat, u.lon, norm_deg(_brg(u.lat, u.lon, c.lat, c.lon) + 50), 8)  # crank
        else:
            p = (c.lat, c.lon)
            if c.motion and c.spd > 5:
                ttg = d / max(200.0, u.spd)
                p = _move(c.lat, c.lon, c.hdg, c.spd * min(ttg, 0.25) * 0.7)
            a.route = p
            if c.alt > 0:
                a.des_alt = max(a.des_alt, min(38000.0, c.alt + 3000))

    # ------------------------------------------------------------ sensors
    def _sweep(self) -> None:
        T = self.t
        for a in self.ac:
            a.fc.clear()
        for side in ("blue", "red"):
            mine = [a for a in self.ac if a.side == side and a.active]
            enemy = [a for a in self.ac if a.side != side and a.active]
            radar_on = any(a.radar for a in mine)
            for a in self.ac:
                a.u.emitting = a.active and a.radar and any(get_db().sensor(k).type == "radar" for k in a.p.sensors)
            jam = active_jammers([e.u for e in enemy], [m.u for m in mine if m.u.emitting])
            for e in enemy:
                if e.u.id in jam:
                    e.u.emitting, e.u.emit_mil = True, True
                    e.u.emit_range = max(e.u.radar_emission()[1], jam[e.u.id] * 2)
            tracks = self.tracks[side]
            held = {tid for tid, c in tracks.items() if T - c.last < 60}
            obs_on = [a.u for a in mine if a.radar]
            obs_off = [a.u for a in mine if not a.radar]
            res = {}
            if obs_on:
                res.update(sweep(obs_on, [e.u for e in enemy], self.env, self.rng, radar_active=radar_on, jammers=jam, held=held))
            if obs_off:
                r2 = sweep(obs_off, [e.u for e in enemy], self.env, self.rng, radar_active=False, jammers=jam, held=held)
                for k, v in r2.items():
                    if k not in res:
                        res[k] = v
                    else:
                        res[k].bearings += v.bearings
                        res[k].sources |= v.sources
                        if v.fix and (not res[k].fix or v.best.unc < res[k].best.unc):
                            res[k].best, res[k].fix = v.best, True
            byid = {a.u.id: a for a in self.ac}
            for tid, r in res.items():
                self._update_track(side, tid, r, byid)
                for oid in r.fc_by:
                    byid[oid].fc.add(tid)
            # dead reckoning / ageing of tracks not refreshed this sweep
            dts = max(4.0, self.sc.dt * 1.5)
            for tid, c in list(tracks.items()):
                if c.last == T:
                    continue
                t = byid.get(tid)
                if t is None or not t.active:
                    del tracks[tid]
                    continue
                age = T - c.last
                if age > 720:
                    del tracks[tid]
                    continue
                c.lost = age > 25
                if c.motion and c.spd > 1:
                    c.lat, c.lon = _move(c.lat, c.lon, c.hdg, c.spd * dts / 3600)
                    c.unc += c.spd * dts / 3600 * 0.5
                else:
                    c.unc += 450 * dts / 3600 * 0.5

    def _update_track(self, side: str, tid: str, r, byid: dict) -> None:
        T = self.t
        t = r.target
        tracks = self.tracks[side]
        c = tracks.get(tid)
        is_new = c is None
        if is_new:
            c = tracks[tid] = _Track(tid, T)
        prev_last = T if is_new else c.last
        c.last, c.lost = T, False
        det = r.best
        motion = det.motion
        if not r.fix and r.bearings:
            # bearing-only: range from the evolution of the bearing (TMA) or a cross-fix
            if is_new or T - prev_last > 180 or c.tma is None:
                c.tma, c.ea, c.ec = 0.0, self.rng() * 2 - 1, self.rng() * 2 - 1
            p = min(r.bearings, key=lambda q: q[2] * q[3])
            cross = False
            for i in range(len(r.bearings)):
                for j in range(i + 1, len(r.bearings)):
                    A, B = r.bearings[i], r.bearings[j]
                    if A[0] == B[0]:
                        continue
                    da = abs(ang_diff(A[1], B[1]))
                    if 20 <= da <= 160:
                        cross = True
                        break
                if cross:
                    break
            rate = 1 / 150 * clamp(8 / max(p[3], 0.5), 1, 4)  # airborne observer
            c.tma = min(1.0, c.tma + min(T - prev_last, 60) * rate)
            unc = p[3] * 0.03 + 0.25 if cross else p[3] * (0.35 - 0.27 * c.tma) + 0.3
            c.unc = unc
            if cross:
                if self.rng() < 0.2 or math.hypot(c.ex, c.ey) > unc:
                    a_, rr = self.rng() * math.pi * 2, math.sqrt(self.rng()) * unc * 0.8
                    c.ex, c.ey = math.cos(a_) * rr, math.sin(a_) * rr
            else:
                along, cr, a_ = c.ea * unc * 0.8, c.ec * p[3] * math.tan(p[2] * D2R) * 0.7, p[1] * D2R
                c.ex, c.ey = math.sin(a_) * along + math.cos(a_) * cr, math.cos(a_) * along - math.sin(a_) * cr
            if cross or c.tma >= 0.6:
                motion = True
        else:
            c.unc, c.tma = det.unc, 1.0
            off = math.hypot(c.ex, c.ey)
            if is_new or self.rng() < 0.2 or off > det.unc:
                a_, rr = self.rng() * math.pi * 2, math.sqrt(self.rng()) * det.unc * 0.8
                c.ex, c.ey = math.cos(a_) * rr, math.sin(a_) * rr
        tu = t
        c.lat = tu.lat + c.ey / 60
        c.lon = tu.lon + c.ex / (60 * math.cos(tu.lat * D2R))
        if motion:
            c.hdg, c.spd, c.alt, c.motion, c.last_motion = tu.hdg, tu.spd, tu.alt, True, T
        elif T - c.last_motion > 60:
            c.motion = False
        c.cls = max(c.cls, det.cls)
        c.post = "H" if c.cls >= 2 else "U"

    # ------------------------------------------------------------ fire control
    def _fire_tick(self) -> None:
        T = self.t
        eng: Counter = Counter()
        sarh: Counter = Counter()
        for m in self.msl:
            if m.dead:
                continue
            eng[(m.side, m.target.u.id)] += 1
            if m.w.guid in ("SARH", "CMD"):
                sarh[m.launcher.u.id] += 1
        byid = {a.u.id: a for a in self.ac}
        for a in self.ac:
            if not a.active or a.support:
                continue
            avail = [m for m in a.mounts if m[1] > 0 and m[2] <= T]
            if not avail:
                continue
            max_r = a.max_range() * 1.05
            cands = []
            for c in self.tracks[a.side].values():
                if c.lost:
                    continue
                t = byid.get(c.id)
                if t is None or not t.active:
                    continue
                d = _dist(a.u.lat, a.u.lon, c.lat, c.lon)
                if d > max_r:
                    continue
                if not self._roe_ok(c):
                    continue
                if T - c.first < a.prof.react:
                    continue
                cands.append((1 + d / 1000, d, c, t))
            cands.sort(key=lambda x: x[0])
            for _, d, c, t in cands:
                need = self.sc.salvo - eng[(a.side, t.u.id)]
                while need > 0:
                    m = self._pick(a, c, t, d, avail, sarh[a.u.id])
                    if m is None:
                        break
                    self._launch(a, m, t, c, d)
                    eng[(a.side, t.u.id)] += 1
                    need -= 1
                    if m[0].guid in ("SARH", "CMD"):
                        sarh[a.u.id] += 1
                    if m[1] <= 0 or m[2] > T:
                        avail.remove(m)
                if not avail:
                    break

    def _pick(self, a: _Ac, c: _Track, t: _Ac, d: float, avail: list, sarh_used: int):
        T = self.t
        best, bs = None, -1e9
        for m in avail:
            w, n, nxt = m
            if n <= 0 or nxt > T or "a" not in w.tgt:
                continue
            asp = abs(ang_diff(c.hdg or 0, _brg(c.lat, c.lon, a.u.lat, a.u.lon))) if c.motion else None
            agile_t = not (c.cls >= 2 and t.p.agility < 0.4)
            R = max_launch_range(w, dom="air", shooter_type="air", shooter_alt=a.u.alt, aspect=asp,
                                 eng_range=self.sc.eng_range, target_agile=agile_t)
            if not (w.min <= d <= R):
                continue
            g = w.guid
            if g in ("SARH", "CMD"):
                ok = c.id in a.fc and sarh_used < a.fc_channels()
            elif g == "ARH":
                ok = c.unc <= 2 and T - c.last < 30 and c.motion
            elif g == "IR":
                ok = c.unc <= 1.5
            elif g == "GUN":
                ok = c.unc <= 0.6 and T - c.last < 15
            else:
                ok = False
            if not ok:
                continue
            s = weapon_score(w, "air", d)
            if s > bs:
                bs, best = s, m
        return best

    def _launch(self, a: _Ac, m: list, t: _Ac, c: _Track, d: float) -> None:
        w = m[0]
        m[1] -= 1
        m[2] = self.t + (w.rof or 2)
        self.nid += 1
        ms = _Msl(f"W{self.nid}", w, a, t, (c.lat, c.lon), d)
        self.msl.append(ms)
        self.res.shots[a.side][w.key] += 1
        if self.res.first_shot[a.side] is None:
            self.res.first_shot[a.side] = (self.t, d)
        self.log(f"{a.name}: fires {w.name} at {t.name} ({d:.1f} nm)")

    # ------------------------------------------------------------ missiles (stepWeapon)
    def _step_missile(self, m: _Msl, dt: float) -> None:
        t = m.target
        if not t.active:
            m.dead = True
            return
        tu = t.u
        d_true = _dist(m.lat, m.lon, tu.lat, tu.lon)
        g = m.w.guid
        if g in ("SARH", "CMD"):
            L = m.launcher
            m.lost = (not L.active) or (tu.id not in L.fc)
            homing = not m.lost
        elif g == "GUN":
            homing = True
        else:
            homing = m.homing or d_true <= (m.w.seek or 5)
            m.homing = homing
        if not m.cm_done:
            self._countermeasures(m, t, d_true)
        if homing:
            ttg = d_true / max(30.0, m.spd) * 3600
            lead = min(ttg, 90.0)
            aim = _move(tu.lat, tu.lon, tu.hdg, tu.spd * lead / 3600 * 0.9) if tu.spd > 1 else (tu.lat, tu.lon)
        else:
            c = self.tracks[m.side].get(tu.id)
            if c is not None and not c.lost:
                aim = (c.lat, c.lon)
                m.aim = aim
            else:
                aim = m.aim
        m.spd = missile_speed(m.w, m.flown, True)
        step = m.spd * dt / 3600
        d_aim = _dist(m.lat, m.lon, aim[0], aim[1])
        m.hdg = _brg(m.lat, m.lon, aim[0], aim[1])
        m.alt = m.alt + (tu.alt - m.alt) * min(1.0, step / max(d_true, 0.01) * 1.5)
        if homing and d_true <= step + 0.08:
            self._impact(m, t)
            return
        m.lat, m.lon = _move(m.lat, m.lon, m.hdg, step)
        if not homing and d_aim <= step:
            m.aim = _move(m.lat, m.lon, m.hdg, 40)
        m.flown += step
        if m.flown > m.max_r:
            m.dead = True
            self.log(f"{m.w.name} {m.id}: out of energy")

    def _countermeasures(self, m: _Msl, t: _Ac, d: float) -> None:
        if d > 2.6 or m.w.cls in ("GUN", "CIWS"):
            return
        m.cm_done = True
        f = countermeasure_factor(m.w, "air")
        if f is None:
            return
        ir = m.w.guid in ("IR", "IIR")
        if ir:
            if t.flare <= 0:
                return
            t.flare -= min(4, t.flare)
        else:
            if t.chaff <= 0:
                return
            t.chaff -= min(2, t.chaff)
        m.cm = f

    def _impact(self, m: _Msl, t: _Ac) -> None:
        pk = kill_probability(m.w, "air", shooter_prof=m.launcher.prof, target=t.p, missile_speed_now=m.spd,
                              evading=self.t < t.evade_until, cm=m.cm, lost=m.lost)
        m.dead = True
        if self.rng() < pk:
            dmg = m.w.dmg * self.rng.rndr(0.75, 1.25)
            t.dmg += dmg
            self.res.hits[m.side] += 1
            if t.dmg >= t.p.dp:
                t.dead = True
                self.res.losses[t.side] += 1
                self.log(f"*** {t.name} SHOT DOWN by {m.w.name} ({m.launcher.name})")
            else:
                t.out = True
                self.res.damaged[t.side] += 1
                self.log(f"{t.name} damaged by {m.w.name}, returning to base")
        else:
            self.log(f"{m.w.name} {m.id} misses {t.name}")


def run_bvr(sc: BVRScenario, runs: int = 500, seed: int = 1, trace_first: bool = False) -> BVRReport:
    return BVRReport(sc, [BVREngine(sc, seed + i, trace=trace_first and i == 0).run() for i in range(runs)])


__all__ = ["FlightSpec", "SupportSpec", "BVRScenario", "BVREngine", "BVRRun", "BVRReport", "run_bvr"]
