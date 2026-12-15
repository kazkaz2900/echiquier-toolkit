"""Unit state and per-unit physics (heights, acoustic noise, speed limits).

A :class:`UnitState` is the minimal snapshot the detection and engagement models need:
what the unit is (a platform, or a weapon in flight), where it is and how it moves.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Any

from .db import Platform, Weapon, get_db
from .environment import Environment, sea_state_speed_factor
from .geo import FT_PER_M, clamp, js_round

_ids = itertools.count(1)


@dataclass
class UnitState:
    platform: Platform | None = None
    weapon: Weapon | None = None  # set for a missile / torpedo in flight
    lat: float = 0.0
    lon: float = 0.0
    alt: float = 0.0  # ft; negative = depth below the surface
    spd: float = 0.0  # kts
    hdg: float = 0.0  # degrees true
    gnd: float = 0.0  # terrain elevation under a land unit (ft)
    thr: str = "cruise"  # throttle: loiter cruise mil ab / creep cruise full flank
    evading: bool = False  # defensive maneuver in progress (afterburner, decoys)
    snorkel: bool = False  # diesel submarine snorkeling
    emitting: bool | None = None  # radar emitting; None = derived from its radars
    emit_range: float | None = None  # range of its most powerful emitter (for ESM); None = derived
    emit_mil: bool | None = None  # military emitter (identifiable by ESM); None = derived
    sonar_ping: float = 0.0  # active sonar range while pinging (counter-detectable)
    cover: str = "grass"  # land cover under a ground unit
    dug_in: bool = False  # ground unit stationary > 15 min
    rcs_mul: float = 1.0  # loadout signature multiplier (external stores)
    in_water: bool = False  # torpedo running in the water
    seabed_ft: float | None = None  # depth of the sea floor under a submarine (ft)
    water_depth_m: float | None = None  # override the environment's water depth
    dmg: float = 0.0  # damage points taken
    disabled_sensors: set[int] = field(default_factory=set)  # indices of destroyed sensors
    id: str = field(default_factory=lambda: f"U{next(_ids)}")

    # ------------------------------------------------------------ construction
    @classmethod
    def of(cls, key: str, **kw: Any) -> "UnitState":
        """A unit of a platform type with the game's default altitude/speed for its kind."""
        db = get_db()
        p = db.platform(key)
        loadout = kw.pop("loadout", None)
        u = cls(platform=p, **kw)
        if p.type == "air":
            if "alt" not in kw:
                u.alt = 1000.0 if p.is_helo else 25000.0
            if "spd" not in kw:
                u.spd = p.spd.get(u.thr, p.spd.get("cruise", 0))
            lo = p.loadout(loadout)
            if lo and "rcs_mul" not in kw:
                u.rcs_mul = lo.rcs_mul
        elif p.type == "sub":
            if "thr" not in kw:
                u.thr = "creep"
            if "alt" not in kw:
                u.alt = -300.0
            if "spd" not in kw:
                u.spd = speed_for(p, u.thr)
        elif p.type == "ship":
            if "spd" not in kw:
                u.spd = speed_for(p, u.thr)
        return u

    @classmethod
    def missile(cls, key: str, **kw: Any) -> "UnitState":
        w = get_db().weapon(key)
        kw.setdefault("spd", w.spd)
        return cls(weapon=w, **kw)

    # ------------------------------------------------------------ identity
    @property
    def is_weapon(self) -> bool:
        return self.weapon is not None

    @property
    def type(self) -> str:
        if self.weapon is not None:
            return "weapon"
        return self.platform.type if self.platform else "fac"

    @property
    def name(self) -> str:
        if self.weapon is not None:
            return self.weapon.name
        return self.platform.name if self.platform else self.id

    # ------------------------------------------------------------ emissions
    def radar_emission(self, radar_active: bool = True) -> tuple[bool, float, bool]:
        """(emitting, strongest emitter range, military) — the game's ``_emit``/``_emitR``/``_emitMil``."""
        if self.platform is None:
            return False, 0.0, False
        if self.type == "sub" and self.alt < -70:
            return False, 0.0, False
        db = get_db()
        em, rng, mil = False, 0.0, False
        for k in self.platform.sensors:
            s = db.sensor(k)
            if s.type != "radar":
                continue
            if not s.civ and not radar_active:
                continue
            em = True
            rng = max(rng, s.range or 30)
            if not s.civ:
                mil = True
        return em, rng, mil

    def emission(self) -> tuple[bool, float, bool]:
        e, r, m = self.radar_emission(True)
        return (
            e if self.emitting is None else self.emitting,
            r if self.emit_range is None else self.emit_range,
            m if self.emit_mil is None else self.emit_mil,
        )


# ------------------------------------------------------------------ geometry
def domain_of(u: UnitState) -> str:
    """air, msl, torp, surf, sub, buoy or land — the game's ``domainOf``."""
    if u.is_weapon:
        return "torp" if u.in_water else "msl"
    t = u.type
    if t == "air":
        return "air"
    if t == "ship":
        return "surf"
    if t == "sub":
        return "surf" if u.alt > -8 else "sub"
    if t == "buoy":
        return "buoy"
    return "land"


def sensor_height(u: UnitState) -> float:
    """Antenna height above the sea (ft) — ``sensH``; -1 means submerged (no radar/visual)."""
    t = u.type
    p = u.platform
    if t == "air":
        return max(u.alt, 10)
    if t == "ship":
        return (p.mast_ft if p and p.mast_ft else 0) or 80
    if t == "sub":
        return 12 if u.alt > -70 else -1
    if t == "buoy":
        return 3
    return u.gnd + ((p.mast_ft if p else None) or 30)


def target_height(t: UnitState) -> float:
    """Height of the target's radar/visual signature (ft) — ``tgtH``."""
    if t.is_weapon:
        return max(5, t.alt)
    ty = t.type
    p = t.platform
    if ty == "air":
        return max(5, t.alt)
    if ty == "ship":
        return ((p.mast_ft if p else None) or 60) * 0.7
    if ty == "sub":
        return 8 if t.alt > -70 else -1
    return t.gnd + ((p.mast_ft if p else None) or 20) * 0.5


# ------------------------------------------------------------------ acoustics
def cavitation_speed(u: UnitState) -> float:
    """Speed (kts) above which a submarine's propeller cavitates; deeper = later. 99 for non-subs."""
    if u.type != "sub":
        return 99.0
    base = 9 if (u.platform.noise if u.platform else 1) <= 0.25 else 6
    return base + max(0.0, -u.alt) / 90


def radiated_noise(t: UnitState) -> float:
    """Relative radiated noise — ``noiseOf``: grows with speed², ×(2+…) when cavitating."""
    if t.is_weapon:
        return 3.0
    n = (t.platform.noise if t.platform else 1) or 1
    if t.type == "ship":
        return n * (1 + (t.spd / 20) ** 2)
    if t.type == "sub":
        f = n * (1 + (t.spd / 10) ** 2)
        cs = cavitation_speed(t)
        if t.spd > cs:
            f *= 2 + (t.spd - cs) / 5
        if t.alt > -8:
            f *= 2
        if t.snorkel and t.alt >= -70:
            f *= 4
        return f
    return 0.0


def water_depth_m(u: UnitState, env: Environment) -> float:
    if u.type == "sub" and u.seabed_ft is not None and u.seabed_ft < 9000:
        return u.seabed_ft / FT_PER_M
    if u.water_depth_m is not None:
        return u.water_depth_m
    return env.water_depth_m


@dataclass(frozen=True)
class SonarEnv:
    wd: float  # water depth (m)
    shallow: bool  # < 200 m
    vshallow: bool  # < 60 m
    deep: bool  # > 1800 m: convergence zones
    layer: bool  # water deep enough for a thermocline


def sonar_env(o: UnitState, t: UnitState, env: Environment) -> SonarEnv:
    wd = min(water_depth_m(o, env), 1e4 if t.is_weapon else water_depth_m(t, env))
    return SonarEnv(wd=wd, shallow=wd < 200, vshallow=wd < 60, deep=wd > 1800,
                    layer=wd * FT_PER_M > env.thermocline_ft + 150)


# ------------------------------------------------------------------ speeds
def speed_for(p: Platform, thr: str) -> float:
    s = p.spd
    if not s:
        return 0.0
    if p.type == "air":
        return s.get(thr, s.get("cruise", 0))
    if thr == "stop":
        return 0.0
    if thr == "creep":
        return s.get("creep") or 5
    if thr == "cruise":
        return s.get("cruise", 0)
    if thr == "full":
        return float(js_round(s["max"] * 0.85)) if s.get("max") else 0.0
    if thr == "flank":
        return s.get("max", 0)
    return s.get("cruise", 0)


def sea_cap(u: UnitState, env: Environment) -> float:
    """Max speed allowed by the sea state for a ship (or a sub near the surface)."""
    p = u.platform
    if p is None or u.type not in ("ship", "sub") or not p.length_m or not p.spd:
        return float("inf")
    if u.type == "sub" and u.alt < -100:
        return float("inf")
    f = sea_state_speed_factor(env.sea, p.length_m)
    if f >= 1.0:
        return float("inf")
    return max(4.0, p.spd["max"] * f)


def damage_max_speed(u: UnitState) -> float:
    """Max speed allowed by hull/propulsion damage (above 30 % damage, down to −65 %)."""
    p = u.platform
    if p is None or not p.spd:
        return 0.0
    base = p.spd.get("ab") if u.type == "air" else p.spd.get("max")
    base = base or 0
    f = u.dmg / (p.dp or 1)
    return base * (1 - 0.65 * (f - 0.3) / 0.7 if f > 0.3 else 1)


def max_speed(u: UnitState, env: Environment) -> float:
    return min(damage_max_speed(u), sea_cap(u, env))


def hide_factor(t: UnitState, radar: bool) -> float:
    """Concealment of a ground unit (cover, movement, dug-in) — ``hideF``."""
    if t.type != "gnd":
        return 1.0
    moving = t.spd > 1
    cv = t.cover or "grass"
    if radar:
        f = {"forest": 0.55, "urban": 0.6, "rock": 0.8}.get(cv, 1.0) * (1.2 if moving else 0.55)
    else:
        f = COVER_HIDE.get(cv, 1.0) * (1.3 if moving else 0.85)
    if t.dug_in and not moving:
        f *= 0.7
    return f


COVER_HIDE = {"forest": 0.45, "urban": 0.55, "rock": 0.75, "crop": 0.85, "grass": 0.95, "arid": 0.95,
              "beach": 1.0, "sand": 1.0, "tundra": 1.0, "snow": 1.1}

__all__ = [
    "UnitState", "domain_of", "sensor_height", "target_height", "cavitation_speed", "radiated_noise", "water_depth_m",
    "SonarEnv", "sonar_env", "speed_for", "sea_cap", "damage_max_speed", "max_speed", "hide_factor", "COVER_HIDE",
]
