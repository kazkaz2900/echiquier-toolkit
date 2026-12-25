"""Monte-Carlo anti-ship raid simulator: missile salvos against a layered naval air defense.

The engine re-runs the game's own loop on a small battle space — move ships, fly every weapon,
sensor sweep every 4 s, fire-control tick every 2 s, damage control every minute — with the
game's rules: threat assessment (missiles heading within 30° of a ship), escort cover (40 nm /
25 nm), one or two interceptors per threat, fire-control channels for semi-active and command
guidance, best weapon by Pk-at-range score, CIWS, decoy rockets in the last 6 nm, damage to
sensors and launchers, fires and damage control.

>>> from echiquier.salvo import SalvoScenario, ShipSpec, RaidSpec, run_salvo
>>> sc = SalvoScenario(ships=[ShipSpec("DDG51")], raids=[RaidSpec("HARPOON", 8)])
>>> rep = run_salvo(sc, runs=200, seed=1)
>>> 0 <= rep.p_kill(0) <= 1
True
"""
from __future__ import annotations

import math
import statistics
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable

from .db import Platform, Sensor, Weapon, get_db
from .engagement import (HullState, damage_control_minute, kill_probability, prof, weapon_score)
from .environment import Environment
from .geo import D2R, ang_diff, norm_deg
from .rng import Rng
from .sensors import sweep
from .units import UnitState

ATTACK_CLASSES = ("ASCM", "LACM", "ARM", "BOMB")


# ---------------------------------------------------------------- flat-earth helpers (consistent with fdist)
def _dist(a_lat: float, a_lon: float, b_lat: float, b_lon: float) -> float:
    dy = (b_lat - a_lat) * 60
    dx = (b_lon - a_lon) * 60 * math.cos((a_lat + b_lat) * 0.5 * D2R)
    return math.sqrt(dx * dx + dy * dy)

# Game 1.2: above the waterline, a missile or a bomb wrecks systems and starts fires more than it sinks the ship
ABOVE_WATER_CLASSES = ("ASCM", "ARM", "BOMB", "LACM")
ABOVE_WATER_HULL = 0.65


def _brg(a_lat: float, a_lon: float, b_lat: float, b_lon: float) -> float:
    dy = (b_lat - a_lat) * 60
    dx = (b_lon - a_lon) * 60 * math.cos((a_lat + b_lat) * 0.5 * D2R)
    return norm_deg(math.degrees(math.atan2(dx, dy)))


def _move(lat: float, lon: float, brg: float, d: float) -> tuple[float, float]:
    b = brg * D2R
    nlat = lat + math.cos(b) * d / 60
    return nlat, lon + math.sin(b) * d / (60 * math.cos((lat + nlat) * 0.5 * D2R))


def _xy(x: float, y: float) -> tuple[float, float]:
    """Local (x east, y north) nm → lat/lon around the equator origin."""
    return y / 60.0, x / 60.0


# ---------------------------------------------------------------- scenario description
@dataclass
class ShipSpec:
    """A defending ship. ``x``/``y`` in nm from the formation center; ``hdg``/``spd`` its course."""

    key: str
    x: float = 0.0
    y: float = 0.0
    name: str | None = None
    hdg: float = 0.0
    spd: float = 0.0
    prof: str | None = None  # crew proficiency (defaults to the scenario's defender_prof)


@dataclass
class RaidSpec:
    """A wave of attacking missiles.

    ``bearing``: direction the raid comes from (degrees true, seen from its target);
    ``distance``: launch distance from the target (default 90 % of max range);
    ``interval``: seconds between launches (default: the weapon's rate of fire);
    ``spread``: total bearing spread of the wave (degrees) — multi-axis attacks;
    ``target``: index of the ship it is aimed at; ``delay``: launch time of the first missile (s).
    """

    weapon: str
    count: int
    target: int = 0
    bearing: float = 0.0
    distance: float | None = None
    interval: float | None = None
    spread: float = 0.0
    launch_alt: float | None = None
    prof: str = "regular"
    delay: float = 0.0


@dataclass
class SalvoScenario:
    ships: list[ShipSpec]
    raids: list[RaidSpec]
    env: Environment = field(default_factory=Environment)
    defender_prof: str = "regular"
    radar_active: bool = True  # False = EMCON: the group keeps its radars silent
    dt: float = 1.0  # time step (s); the game uses ≤ 2 s while weapons fly
    dc_minutes: int = 60  # damage control simulated after the raid
    max_time: float = 3600.0


# ---------------------------------------------------------------- runtime objects
class _Mount:
    __slots__ = ("w", "n", "max", "next", "dead")

    def __init__(self, w: Weapon, n: int) -> None:
        self.w, self.n, self.max, self.next, self.dead = w, n, n, 0.0, False


class _Ship:
    def __init__(self, spec: ShipSpec, idx: int, sc: SalvoScenario) -> None:
        db = get_db()
        self.spec = spec
        self.idx = idx
        self.p: Platform = db.platform(spec.key)
        if self.p.type not in ("ship", "fac"):
            raise ValueError(f"{spec.key} is not a ship or a fixed site")
        lat, lon = _xy(spec.x, spec.y)
        self.u = UnitState(platform=self.p, lat=lat, lon=lon, hdg=spec.hdg, spd=spec.spd, id=f"S{idx}")
        self.name = spec.name or f"{self.p.name} #{idx + 1}"
        self.sensors: list[Sensor] = [db.sensor(k) for k in self.p.sensors]
        self.mounts = [_Mount(db.weapon(w), n) for w, n in self.p.mounts]
        self.prof = prof(spec.prof or sc.defender_prof)
        self.hull = HullState(dp=self.p.dp)
        self.dead = False
        self.t_dead: float | None = None
        self.cause: str | None = None
        self.dcy = int(self.p.get("dcy", {"cvn": 16, "cg": 16, "ddg": 16, "ffg": 12, "corvette": 8, "aux": 6}.get(self.p.cat, 0)))
        self.dcy_t = -1e9
        self.fc: set[str] = set()
        self.hits = 0
        self.radar_active = sc.radar_active

    @property
    def lat(self) -> float:
        return self.u.lat

    @property
    def lon(self) -> float:
        return self.u.lon

    def fc_channels(self) -> int:
        if not self.radar_active:
            return 0
        return sum(s.fc for i, s in enumerate(self.sensors) if s.type == "radar" and s.fc and i not in self.u.disabled_sensors)

    def max_range(self) -> float:
        return max((m.w.rng for m in self.mounts if m.n > 0 and not m.dead), default=0.0)

    def emitting(self) -> bool:
        return self.radar_active and any(s.type == "radar" for i, s in enumerate(self.sensors) if i not in self.u.disabled_sensors)


class _Wpn:
    __slots__ = ("id", "w", "side", "launcher", "target", "lat", "lon", "alt", "hdg", "spd", "flown", "max_r",
                 "aim", "homing", "lost", "cm", "cm_done", "dead", "t0", "u", "raid", "fate")

    def __init__(self, wid: str, w: Weapon, side: str, launcher: _Ship | None, target: object,
                 lat: float, lon: float, alt: float, aim: tuple[float, float], t0: float) -> None:
        self.id, self.w, self.side, self.launcher, self.target = wid, w, side, launcher, target
        self.lat, self.lon, self.alt = lat, lon, alt
        self.hdg = _brg(lat, lon, aim[0], aim[1])
        self.spd = w.spd
        self.flown = 0.0
        self.max_r = w.rng * 1.15
        self.aim = aim
        self.homing = False
        self.lost = False
        self.cm: float | None = None
        self.cm_done = False
        self.dead = False
        self.t0 = t0
        self.u = UnitState(weapon=w, lat=lat, lon=lon, alt=alt, spd=w.spd, hdg=self.hdg, id=wid)
        self.raid: int | None = None
        self.fate = "in flight"

    def sync(self) -> None:
        u = self.u
        u.lat, u.lon, u.alt, u.spd, u.hdg = self.lat, self.lon, self.alt, self.spd, self.hdg


class _Contact:
    __slots__ = ("id", "first", "last", "unc", "motion", "lat", "lon", "hdg", "spd", "alt", "lost", "thr", "thr_d", "ex", "ey")

    def __init__(self, wid: str, t: float) -> None:
        self.id, self.first, self.last = wid, t, t
        self.unc, self.motion, self.lost = 1.0, False, False
        self.lat = self.lon = self.hdg = self.spd = self.alt = 0.0
        self.thr: _Ship | None = None
        self.thr_d = 1e9
        self.ex = self.ey = 0.0


# ---------------------------------------------------------------- results
@dataclass
class RunResult:
    seed: int
    ship_killed: list[bool]
    ship_damage: list[float]  # damage fraction after damage control
    ship_hits: list[int]
    ship_fires: list[int]
    ship_time_lost: list[float | None]
    launched: int
    leakers: int  # missiles that reached their terminal attack
    hits: int
    intercepted: int
    spoofed: int  # missed in the terminal phase (decoys / Pk)
    ran_out: int  # exhausted their fuel or found no target
    shots: Counter = field(default_factory=Counter)  # interceptors fired, per weapon key
    kills: Counter = field(default_factory=Counter)  # successful intercepts, per weapon key
    decoy_salvos: int = 0
    first_detect_range: float | None = None
    duration: float = 0.0
    trace: list[str] = field(default_factory=list)


@dataclass
class SalvoReport:
    scenario: SalvoScenario
    runs: list[RunResult]

    @property
    def n(self) -> int:
        return len(self.runs)

    def p_kill(self, ship: int) -> float:
        return sum(r.ship_killed[ship] for r in self.runs) / self.n

    def p_mission_kill(self, ship: int, threshold: float = 0.5) -> float:
        """Probability the ship ends lost or with ≥ ``threshold`` damage (out of the fight)."""
        return sum(r.ship_killed[ship] or r.ship_damage[ship] >= threshold for r in self.runs) / self.n

    def mean(self, attr: str) -> float:
        return statistics.fmean(getattr(r, attr) for r in self.runs)

    def mean_damage(self, ship: int) -> float:
        return statistics.fmean(min(1.0, r.ship_damage[ship]) for r in self.runs)

    def hits_distribution(self) -> Counter:
        return Counter(r.hits for r in self.runs)

    def shots(self) -> Counter:
        c: Counter = Counter()
        for r in self.runs:
            c.update(r.shots)
        return c

    def intercepts(self) -> Counter:
        c: Counter = Counter()
        for r in self.runs:
            c.update(r.kills)
        return c

    def ci95(self, p: float) -> tuple[float, float]:
        """Wilson 95 % interval for a proportion over the runs."""
        n, z = self.n, 1.96
        den = 1 + z * z / n
        c = (p + z * z / (2 * n)) / den
        h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
        return max(0.0, c - h), min(1.0, c + h)

    def summary(self) -> dict:
        ships = []
        for i, s in enumerate(self.scenario.ships):
            p = self.p_kill(i)
            ships.append({
                "ship": s.name or get_db().platform(s.key).name, "key": s.key, "p_kill": p, "p_kill_ci95": self.ci95(p),
                "p_mission_kill": self.p_mission_kill(i), "mean_damage": self.mean_damage(i),
                "mean_hits": statistics.fmean(r.ship_hits[i] for r in self.runs),
            })
        shots, kills = self.shots(), self.intercepts()
        det = [r.first_detect_range for r in self.runs if r.first_detect_range is not None]
        return {
            "runs": self.n,
            "launched": self.mean("launched"),
            "leakers": self.mean("leakers"),
            "hits": self.mean("hits"),
            "intercepted": self.mean("intercepted"),
            "spoofed_or_missed": self.mean("spoofed"),
            "ran_out": self.mean("ran_out"),
            "decoy_salvos": self.mean("decoy_salvos"),
            "first_detection_nm": statistics.fmean(det) if det else None,
            "ships": ships,
            "interceptors": {k: {"fired_per_run": shots[k] / self.n, "kills_per_run": kills[k] / self.n,
                                 "pk_realized": kills[k] / shots[k] if shots[k] else 0.0} for k in sorted(shots)},
            "hits_distribution": dict(sorted(self.hits_distribution().items())),
        }


# ---------------------------------------------------------------- the engine
class SalvoEngine:
    def __init__(self, sc: SalvoScenario, seed: int, trace: bool = False) -> None:
        self.sc = sc
        self.rng = Rng(seed)
        self.seed = seed
        self.env = sc.env
        self.ships = [_Ship(s, i, sc) for i, s in enumerate(sc.ships)]
        self.weapons: list[_Wpn] = []
        self.contacts: dict[str, _Contact] = {}
        self.t = 0.0
        self.nid = 0
        self.trace_on = trace
        self.res = RunResult(seed=seed, ship_killed=[False] * len(self.ships), ship_damage=[0.0] * len(self.ships),
                             ship_hits=[0] * len(self.ships), ship_fires=[0] * len(self.ships),
                             ship_time_lost=[None] * len(self.ships), launched=0, leakers=0, hits=0, intercepted=0,
                             spoofed=0, ran_out=0)
        self.schedule = self._build_schedule()
        self.acc_sens = self.acc_fire = self.acc_slow = 0.0

    # -------------------------------------------------- setup
    def _build_schedule(self) -> list[tuple[float, int, int]]:
        sched = []
        for ri, r in enumerate(self.sc.raids):
            w = get_db().weapon(r.weapon)
            if w.cls not in ATTACK_CLASSES:
                raise ValueError(f"{w.key} ({w.cls}) is not an anti-ship / strike weapon")
            if not 0 <= r.target < len(self.ships):
                raise ValueError(f"raid target {r.target} is not a ship of the scenario")
            iv = r.interval if r.interval is not None else w.rof
            for k in range(r.count):
                sched.append((r.delay + k * iv, ri, k))
        sched.sort()
        return sched

    def log(self, s: str) -> None:
        if self.trace_on:
            self.res.trace.append(f"T+{self.t:6.0f}s  {s}")

    def _launch_raid_missile(self, ri: int, k: int) -> None:
        r = self.sc.raids[ri]
        w = get_db().weapon(r.weapon)
        tgt = self.ships[r.target]
        if tgt.dead:
            alive = [s for s in self.ships if not s.dead]
            if not alive:
                return
            tgt = min(alive, key=lambda s: _dist(s.lat, s.lon, tgt.lat, tgt.lon))
        dist = r.distance if r.distance is not None else w.rng * 0.9
        n = self.sc.raids[ri].count
        b = r.bearing + (0 if n <= 1 or not r.spread else -r.spread / 2 + r.spread * k / (n - 1))
        lat, lon = _move(tgt.lat, tgt.lon, b, dist)
        self.nid += 1
        alt = r.launch_alt if r.launch_alt is not None else 50.0
        m = _Wpn(f"M{self.nid}", w, "red", None, tgt, lat, lon, alt, (tgt.lat, tgt.lon), self.t)
        m.raid = ri
        self.weapons.append(m)
        self.res.launched += 1
        self.log(f"{w.name} launched at {tgt.name} from {dist:.0f} nm, bearing {norm_deg(b):03.0f}")

    # -------------------------------------------------- main loop
    def run(self) -> RunResult:
        sc = self.sc
        dt = sc.dt
        si = 0
        while self.t < sc.max_time:
            self.t += dt
            while si < len(self.schedule) and self.schedule[si][0] <= self.t:
                _, ri, k = self.schedule[si]
                self._launch_raid_missile(ri, k)
                si += 1
            for s in self.ships:
                if not s.dead and s.u.spd > 0:
                    s.u.lat, s.u.lon = _move(s.lat, s.lon, s.u.hdg, s.u.spd * dt / 3600)
            for w in list(self.weapons):
                if not w.dead:
                    self._step_weapon(w, dt)
            self.weapons = [w for w in self.weapons if not w.dead]
            self.acc_sens += dt
            if self.acc_sens >= max(4.0, dt * 1.5):
                self.acc_sens = 0.0
                self._sensor_sweep()
            self.acc_fire += dt
            if self.acc_fire >= 2:
                self.acc_fire = 0.0
                self._fire_tick()
            self.acc_slow += dt
            if self.acc_slow >= 60:
                self.acc_slow = 0.0
                self._slow_tick()
            if si >= len(self.schedule) and not self.weapons:
                break
            if all(s.dead for s in self.ships) and not any(w.side == "red" for w in self.weapons) and si >= len(self.schedule):
                break
        self.res.duration = self.t
        for _ in range(sc.dc_minutes):
            self.t += 60
            self._slow_tick()
        for i, s in enumerate(self.ships):
            self.res.ship_killed[i] = s.dead
            self.res.ship_damage[i] = min(1.0, s.hull.frac)
            self.res.ship_hits[i] = s.hits
            self.res.ship_fires[i] = s.hull.fires
            self.res.ship_time_lost[i] = s.t_dead
        for w in self.weapons:
            if w.side == "red" and not w.dead:
                self.res.ran_out += 1
        return self.res

    # -------------------------------------------------- weapons in flight
    def _alive_targetable_ships(self) -> list[_Ship]:
        return [s for s in self.ships if not s.dead]

    def _remove(self, w: _Wpn, fate: str) -> None:
        if w.dead:
            return
        w.dead = True
        w.fate = fate
        self.contacts.pop(w.id, None)
        if w.side == "red" and fate in ("out of range", "no target"):
            self.res.ran_out += 1

    def _profile_alt(self, w: _Wpn, t: object, d_true: float, step: float) -> float:
        p = w.w.prof
        if p in ("high", "gun"):
            if isinstance(t, _Wpn):
                return w.alt + (t.alt - w.alt) * min(1.0, step / max(d_true, 0.01) * 1.5)
            return max(50.0, w.alt - (w.alt / max(d_true, 0.5)) * step) if d_true < 8 else min(40000.0, w.alt + 800)
        if p == "skim":
            return 25.0
        if p == "hilo":
            return min(45000.0, w.alt + 1500) if d_true > 40 else max(25.0, w.alt - (w.alt / max(d_true, 1)) * step * 1.3)
        if p == "dive":
            return min(70000.0, w.alt + 2500) if d_true > 30 else max(10.0, w.alt - (w.alt / max(d_true, 0.5)) * step)
        if p == "bal":
            return max(0.0, w.alt * (1 - min(1.0, step / max(d_true, 0.01))))
        return w.alt

    def _find_new_ship_target(self, w: _Wpn) -> _Ship | None:
        best, bd = None, (w.w.seek or 8)
        for s in self.ships:
            if s.dead:
                continue
            d = _dist(w.aim[0], w.aim[1], s.lat, s.lon)
            if d < bd:
                bd, best = d, s
        return best

    def _step_weapon(self, w: _Wpn, dt: float) -> None:
        wd = w.w
        t = w.target
        if isinstance(t, _Ship):
            if t.dead:
                nt = self._find_new_ship_target(w) if (wd.cls == "ASCM" and not w.lost) else None
                if nt is None:
                    self._remove(w, "no target")
                    return
                w.target = t = nt
                self.log(f"{wd.name} {w.id}: target lost, re-acquires {nt.name}")
            t_lat, t_lon, t_spd, t_hdg = t.lat, t.lon, t.u.spd, t.u.hdg
        else:
            if t.dead:  # interceptor whose missile is already gone
                self._remove(w, "target gone")
                return
            t_lat, t_lon, t_spd, t_hdg = t.lat, t.lon, t.spd, t.hdg
        d_true = _dist(w.lat, w.lon, t_lat, t_lon)
        g = wd.guid
        if g in ("SARH", "CMD"):
            L = w.launcher
            w.lost = L is None or L.dead or (t.id not in L.fc)
            homing = not w.lost
        elif g == "GPS":
            homing = False
        elif g == "GUN":
            homing = True
        else:
            homing = w.homing or d_true <= (wd.seek or 5)
            if g == "ARM":
                emitting = isinstance(t, _Ship) and t.emitting()
                if homing and not emitting:
                    homing = False
                    w.homing = False
                    w.aim = (t_lat, t_lon)
                else:
                    w.homing = homing
            else:
                w.homing = homing
        if not w.cm_done and isinstance(t, _Ship):
            self._countermeasures(w, t, d_true)
        if homing:
            ttg = d_true / max(30.0, w.spd) * 3600
            lead = min(ttg, 90.0)
            aim = _move(t_lat, t_lon, t_hdg, t_spd * lead / 3600 * 0.9) if t_spd > 1 else (t_lat, t_lon)
        elif g != "GPS":
            if w.side == "red":
                aim = (t_lat, t_lon)  # the raid is assumed to have good targeting data
                w.aim = aim
            else:
                c = self.contacts.get(t.id)
                if c is not None and not c.lost:
                    aim = (c.lat, c.lon)
                    w.aim = aim
                else:
                    aim = w.aim
        else:
            aim = w.aim
        step = w.spd * dt / 3600
        d_aim = _dist(w.lat, w.lon, aim[0], aim[1])
        w.hdg = _brg(w.lat, w.lon, aim[0], aim[1])
        w.alt = self._profile_alt(w, t, d_true, step)
        if homing and d_true <= step + 0.08:
            self._impact(w, t)
            return
        if not homing and d_aim <= step:
            w.lat, w.lon = _move(w.lat, w.lon, w.hdg, step)
            w.aim = _move(w.lat, w.lon, w.hdg, 40)
        else:
            w.lat, w.lon = _move(w.lat, w.lon, w.hdg, step)
        w.flown += step
        w.sync()
        if w.flown > w.max_r:
            self._remove(w, "out of range")

    def _countermeasures(self, w: _Wpn, t: _Ship, d: float) -> None:
        wd = w.w
        if d > 6 or wd.cls not in ("ASCM", "ARM") or wd.guid == "GPS":
            return
        w.cm_done = True
        if self.t - t.dcy_t > 25:
            if t.dcy <= 0:
                return
            t.dcy -= 1
            t.dcy_t = self.t
            self.res.decoy_salvos += 1
            self.log(f"{t.name}: decoy salvo ({t.dcy} left)")
        base = t.p.decoys
        w.cm = min(1.0, base + 0.1) if wd.guid == "IIR" else base

    def _impact(self, w: _Wpn, t: object) -> None:
        wd = w.w
        if isinstance(t, _Wpn):  # interceptor vs missile
            pk = kill_probability(wd, "msl", shooter_prof=w.launcher.prof if w.launcher else "regular",
                                  target_speed=t.spd, target_alt=t.alt, lost=w.lost, target_rcs=t.w.rcs)
            if self.rng() < pk:
                self.res.intercepted += 1
                self.res.kills[wd.key] += 1
                self.log(f"{wd.name} from {w.launcher.name if w.launcher else '?'}: intercepts {t.w.name} {t.id}")
                self._remove(t, "intercepted")
            else:
                self.log(f"{wd.name}: misses {t.w.name} {t.id}")
            self._remove(w, "spent")
            return
        # attack missile vs ship
        ship: _Ship = t  # type: ignore[assignment]
        self.res.leakers += 1
        raid = self.sc.raids[w.raid] if w.raid is not None else None
        pk = kill_probability(wd, "surf", shooter_prof=raid.prof if raid else "regular", cm=w.cm, lost=w.lost)
        if self.rng() < pk:
            amount = wd.dmg * self.rng.rndr(0.75, 1.25)
            self.res.hits += 1
            ship.hits += 1
            self.log(f"{wd.name} {w.id} HITS {ship.name} ({amount:.0f} dp)")
            self._apply_damage(ship, amount, wd.cls)
        else:
            self.res.spoofed += 1
            self.log(f"{wd.name} {w.id} misses {ship.name}{' (decoyed)' if w.cm else ''}")
        self._remove(w, "impact")

    def _apply_damage(self, s: _Ship, amount: float, cls: str = "ASCM") -> None:
        if s.dead:
            return
        s.hull.dmg += amount * (ABOVE_WATER_HULL if cls in ABOVE_WATER_CLASSES else 1)
        if s.hull.frac >= 1:
            self._kill(s, "destroyed by missile hits")
            return
        sev = amount / s.p.dp
        n = math.floor(sev * 6 + self.rng() * 1.5)
        for _ in range(n):
            if self.rng() < 0.45 and s.sensors:
                i = math.floor(self.rng() * len(s.sensors))
                if i not in s.u.disabled_sensors:
                    s.u.disabled_sensors.add(i)
                    self.log(f"{s.name}: {s.sensors[i].name} knocked out")
            elif s.mounts:
                m = s.mounts[math.floor(self.rng() * len(s.mounts))]
                if not m.dead:
                    m.dead = True
                    self.log(f"{s.name}: {m.w.name} launcher knocked out")
        if self.rng() < 0.3 + sev:
            s.hull.fires = min(3, s.hull.fires + 1)

    def _kill(self, s: _Ship, why: str) -> None:
        s.dead = True
        s.t_dead = self.t
        s.cause = why
        s.fc.clear()
        self.log(f"*** {s.name} LOST — {why}")

    # -------------------------------------------------- sensors
    def _sensor_sweep(self) -> None:
        T = self.t
        observers = []
        for s in self.ships:
            s.fc.clear()
            if not s.dead:
                observers.append(s.u)
        red = [w for w in self.weapons if w.side == "red" and not w.dead]
        for w in red:
            w.sync()
        by_id = {s.u.id: s for s in self.ships}
        held = {c.id for c in self.contacts.values() if T - c.last < 60}
        res = sweep(observers, [w.u for w in red], self.env, self.rng, radar_active=self.sc.radar_active, held=held)
        wmap = {w.id: w for w in red}
        for wid, r in res.items():
            w = wmap[wid]
            det = r.best
            c = self.contacts.get(wid)
            is_new = c is None
            if is_new:
                c = self.contacts[wid] = _Contact(wid, T)
                if self.res.first_detect_range is None:
                    tgt = w.target
                    self.res.first_detect_range = _dist(w.lat, w.lon, tgt.lat, tgt.lon) if isinstance(tgt, _Ship) else None
                    self.log(f"first detection: {w.w.name} {wid} by {', '.join(sorted(r.sources))}")
            c.last = T
            c.lost = False
            c.unc = det.unc
            off = math.hypot(c.ex, c.ey)
            if is_new or self.rng() < 0.2 or off > det.unc:
                a = self.rng() * math.pi * 2
                rr = math.sqrt(self.rng()) * det.unc * 0.8
                c.ex, c.ey = math.cos(a) * rr, math.sin(a) * rr
            c.lat = w.lat + c.ey / 60
            c.lon = w.lon + c.ex / (60 * math.cos(w.lat * D2R))
            if det.motion:
                c.hdg, c.spd, c.alt, c.motion = w.hdg, w.spd, w.alt, True
            for oid in r.fc_by:
                by_id[oid].fc.add(wid)
        dts = max(4.0, self.sc.dt * 1.5)
        for wid, c in list(self.contacts.items()):
            if c.last == T:
                continue
            w = wmap.get(wid)
            if w is None or w.dead:
                del self.contacts[wid]
                continue
            age = T - c.last
            if age > 40:
                del self.contacts[wid]
                continue
            c.lost = age > 25
            if c.motion and c.spd > 1:
                c.lat, c.lon = _move(c.lat, c.lon, c.hdg, c.spd * dts / 3600)
                c.unc += c.spd * dts / 3600 * 0.25

    # -------------------------------------------------- fire control
    def _threat_assess(self) -> None:
        mine = [s for s in self.ships if not s.dead]
        for c in self.contacts.values():
            c.thr, c.thr_d = None, 1e9
            if c.lost:
                continue
            for s in mine:
                d = _dist(c.lat, c.lon, s.lat, s.lon)
                if d > 150:
                    continue
                if (abs(ang_diff(c.hdg, _brg(c.lat, c.lon, s.lat, s.lon))) < 30 or d < 3) and d < c.thr_d:
                    c.thr_d, c.thr = d, s

    def _fire_tick(self) -> None:
        T = self.t
        eng: Counter = Counter()
        sarh: Counter = Counter()
        for w in self.weapons:
            if w.dead or w.side != "blue":
                continue
            eng[w.target.id] += 1
            if w.w.guid in ("SARH", "CMD"):
                sarh[w.launcher.idx] += 1
        self._threat_assess()
        wmap = {w.id: w for w in self.weapons if not w.dead and w.side == "red"}
        for s in self.ships:
            if s.dead:
                continue
            avail = [m for m in s.mounts if m.n > 0 and not m.dead and m.next <= T]
            if not avail:
                continue
            max_r = s.max_range() * 1.05
            cands = []
            for c in self.contacts.values():
                if c.lost:
                    continue
                t = wmap.get(c.id)
                if t is None:
                    continue
                d = _dist(s.lat, s.lon, c.lat, c.lon)
                if d > max_r or c.thr is None:
                    continue
                if d > 40 and c.thr is not s and _dist(c.thr.lat, c.thr.lon, s.lat, s.lon) > 25:
                    continue
                cands.append((c.thr_d / 1000, d, c, t))
            cands.sort(key=lambda x: x[0])
            for _, d, c, t in cands:
                need = (2 if c.thr_d < 8 else 1) - eng[t.id]
                while need > 0:
                    m = self._pick_weapon(s, c, d, avail, sarh[s.idx])
                    if m is None:
                        break
                    self._launch_interceptor(s, m, t, c, d)
                    eng[t.id] += 1
                    need -= 1
                    if m.w.guid in ("SARH", "CMD"):
                        sarh[s.idx] += 1
                    avail.remove(m)
                if not avail:
                    break

    def _pick_weapon(self, s: _Ship, c: _Contact, d: float, avail: Iterable[_Mount], sarh_used: int) -> _Mount | None:
        T = self.t
        best, bs = None, -1e9
        for m in avail:
            if m.n <= 0 or m.dead or m.next > T:
                continue
            w = m.w
            if "m" not in w.tgt or w.cls not in ("SAM", "CIWS"):
                continue
            if not (w.min <= d <= w.rng):
                continue
            g = w.guid
            if g in ("SARH", "CMD"):
                ok = c.id in s.fc and sarh_used < s.fc_channels()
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
            sc = weapon_score(w, "msl", d)
            if sc > bs:
                bs, best = sc, m
        return best

    def _launch_interceptor(self, s: _Ship, m: _Mount, t: _Wpn, c: _Contact, d: float) -> None:
        m.n -= 1
        m.next = self.t + (m.w.rof or 2)
        self.nid += 1
        w = _Wpn(f"I{self.nid}", m.w, "blue", s, t, s.lat, s.lon, 50.0, (c.lat, c.lon), self.t)
        self.weapons.append(w)
        self.res.shots[m.w.key] += 1
        if m.w.cls != "CIWS":
            self.log(f"{s.name}: fires {m.w.name} at {t.w.name} {t.id} ({d:.1f} nm)")

    # -------------------------------------------------- damage control
    def _slow_tick(self) -> None:
        for s in self.ships:
            if s.dead:
                continue
            if damage_control_minute(s.hull, self.rng, s.prof.dc):
                self._kill(s, "lost to fire / flooding")


def run_salvo(sc: SalvoScenario, runs: int = 1000, seed: int = 1, trace_first: bool = False) -> SalvoReport:
    """Run ``runs`` independent replications (seeds ``seed``, ``seed+1``...)."""
    out = []
    for i in range(runs):
        out.append(SalvoEngine(sc, seed + i, trace=trace_first and i == 0).run())
    return SalvoReport(sc, out)


def formation(kind: str, keys: list[str], spacing: float = 4.0) -> list[ShipSpec]:
    """Helper: ``line`` (abreast), ``column``, ``circle`` (first ship in the center) or ``screen``."""
    if not keys:
        return []
    if kind == "line":
        n = len(keys)
        return [ShipSpec(k, x=(i - (n - 1) / 2) * spacing) for i, k in enumerate(keys)]
    if kind == "column":
        return [ShipSpec(k, y=-i * spacing) for i, k in enumerate(keys)]
    if kind in ("circle", "screen"):
        rest = keys[1:]
        out = [ShipSpec(keys[0])]
        for i, k in enumerate(rest):
            a = (360 / max(1, len(rest))) * i if kind == "circle" else -60 + 120 * (i / max(1, len(rest) - 1) if len(rest) > 1 else 0.5)
            out.append(ShipSpec(k, x=math.sin(math.radians(a)) * spacing, y=math.cos(math.radians(a)) * spacing))
        return out
    raise ValueError(f"unknown formation {kind!r} (line, column, circle, screen)")


__all__ = ["ShipSpec", "RaidSpec", "SalvoScenario", "SalvoEngine", "RunResult", "SalvoReport", "run_salvo", "formation"]
