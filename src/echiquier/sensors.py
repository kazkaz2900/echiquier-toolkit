"""Sensor models: radar, ESM, IRST, visual, sonar and MAD — a faithful port of the game's ``detectOne``.

Two layers are provided:

* :func:`detect` — one stochastic detection attempt, exactly as one sensor sweep of the game
  (same random draws in the same order, so it is bit-exact when seeded like the game);
* :func:`radar_range` / :func:`sonar_ranges` — the deterministic quantities behind it
  (effective detection range, horizon, burn-through, convergence zones...), for tables and planning.

Ranges are in nautical miles, heights in feet.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Iterable, Sequence

from .db import Sensor, get_db
from .environment import Environment
from .geo import ang_diff, bearing, clamp, fdist, horizon_nm
from .rng import Rng
from .units import (UnitState, domain_of, hide_factor, radiated_noise, sensor_height, sonar_env, target_height)

# Maximum direct-path passive range per sonar kind (shadow zone beyond).
PASSIVE_CAP = {"towed": 35.0, "vds": 30.0, "dip": 12.0, "buoy": 10.0}
CONVERGENCE_ZONES = ((32.0, 3.0), (64.0, 4.0))  # (range, half-width) in nm, deep water only


@dataclass
class Detection:
    """What one sensor learned about one target during one sweep."""

    unc: float  # position uncertainty radius (nm)
    cls: int  # classification level: 1 detected, 2 classified (type of unit), 3 identified
    motion: bool  # course and speed measured
    q: str  # source: Radar, ESM, Visual, IRST, Passive sonar, ...
    bo: bool = False  # bearing-only (no range)
    brg: float | None = None
    b_err: float | None = None  # bearing error (deg)
    r_err: float | None = None  # range error for a convergence-zone fix
    fc: bool = False  # by a fire-control radar (can guide semi-active missiles)
    emit: bool = False  # the target was emitting


def _los(o: UnitState, h_o: float, t: UnitState, d: float, env: Environment) -> bool:
    if d < 3 or env.los is None:
        return True
    return env.los(o, h_o, t, d)


def target_rcs(t: UnitState, dom: str) -> float:
    """Radar cross-section the radar equation uses for a target in a domain (m²)."""
    if dom in ("air", "msl"):
        if t.is_weapon:
            return t.weapon.rcs if t.weapon.rcs is not None else 0.1
        return (t.platform.rcs if t.platform else 1) * (t.rcs_mul or 1)
    if dom == "surf":
        return (t.platform.rcs if t.platform else 0) or 1000
    if dom == "sub":
        return 3.0 if t.snorkel else 0.3
    return ((t.platform.rcs if t.platform else 0) or 100) * (0.1 if t.type == "gnd" else 1)


def rcs_factor(rcs: float, low_band: bool = False) -> float:
    """Range multiplier vs the 5 m² reference: (σ/5)^¼, clamped to [0.1, 2]; VHF radars never below 0.5."""
    f = clamp(math.pow(max(rcs, 1e-4) / 5, 0.25), 0.1, 2)
    return max(f, 0.5) if low_band else f


def combine_jam(factors: Iterable[float]) -> float:
    """Several jammers: the worst factor, then ×0.9 per extra jammer, floor 0.25 (game rule)."""
    g = 1.0
    for f in factors:
        g = max(0.25, min(g, f) * 0.9) if g < 1 else f
    return g


def jam_factor(d_jammer: float, jam_range: float) -> float:
    """Main-lobe jamming factor applied to a radar ``d_jammer`` nm from a jammer of range ``jam_range``."""
    if d_jammer >= jam_range:
        return 1.0
    return 0.35 + 0.5 * d_jammer / jam_range


@dataclass(frozen=True)
class JamSource:
    bearing: float  # bearing from the radar to the jammer
    factor: float  # jam_factor at that distance


# ---------------------------------------------------------------------------- detect
def detect(
    o: UnitState,
    sd: Sensor,
    t: UnitState,
    env: Environment,
    rng: Rng,
    *,
    d: float | None = None,
    h_o: float | None = None,
    jam: Sequence[JamSource] | None = None,
    target_is_jammer: bool = False,
    active_sonar: bool = False,
    held: bool = False,
) -> Detection | None:
    """One detection attempt of target ``t`` by sensor ``sd`` of observer ``o`` (game: ``detectOne``).

    ``jam``: jammers degrading this radar (bearing + factor); ``target_is_jammer``: the target itself
    jams this radar (seen as a strobe beyond burn-through); ``held``: the side already holds a fresh
    track (passive sonar keeps it a little further); ``active_sonar``: the observer is pinging.
    """
    if d is None:
        d = fdist(o.lat, o.lon, t.lat, t.lon)
    if h_o is None:
        h_o = sensor_height(o)
    dom = domain_of(t)
    t_h = target_height(t)
    W = env
    typ = sd.type

    if typ == "radar":
        if h_o < 0 or dom in ("torp", "buoy"):
            return None
        if dom in ("air", "msl"):
            if not sd.air:
                return None
        elif dom == "surf":
            if not sd.surf:
                return None
        elif dom == "sub":
            # periscope / ESM mast raised intermittently; snorkel: bigger mast and exhaust plume
            if not sd.surf or t.alt < -70:
                return None
            if not t.snorkel and rng() > 0.45:
                return None
        else:
            if not sd.land:
                return None
        rcs = target_rcs(t, dom)
        R = sd.range * rcs_factor(rcs, sd.low)
        if t.type == "gnd":
            R *= hide_factor(t, True)
        if target_is_jammer:
            if d > R * 0.3:
                if d > horizon_nm(h_o, t_h) or not _los(o, h_o, t, d, env):
                    return None
                return Detection(unc=d * 0.35 + 0.3, bo=True, brg=bearing(o.lat, o.lon, t.lat, t.lon), b_err=1.5,
                                 cls=1, motion=False, q="Jamming strobe", emit=True)
        elif jam:
            bt = bearing(o.lat, o.lon, t.lat, t.lon)
            g = combine_jam(j.factor if abs(ang_diff(bt, j.bearing)) <= 12 else 1 - (1 - j.factor) * 0.4 for j in jam)
            if g < 1 and d > R * 0.3:
                R *= g
        if o.type == "air" and dom in ("air", "msl") and t_h < 3000:
            R *= sd.ld if sd.ld is not None else 0.8
        if dom == "surf" and rcs < 3000:
            R *= 1 - W.sea * 0.05
        if dom == "sub":
            R *= max(0.25, 1 - W.sea * 0.13)
        if dom == "msl" and t_h < 100:
            R *= 1 - W.sea * 0.04
        if d > R or d > horizon_nm(h_o, t_h):
            return None
        if d > R * 0.85 and rng() < 0.5:
            return None
        if not _los(o, h_o, t, d, env):
            return None
        cls = 1
        if dom == "air" and sd.fc and d < 40:
            cls = 2
        if dom == "surf" and d < 25:
            cls = 2
        if dom == "land" or (dom == "msl" and d < 30):
            cls = 2
        return Detection(unc=0.05 + d * 0.004, cls=cls, motion=True, q="Radar", fc=bool(sd.fc))

    if typ == "esm":
        emit, emit_r, emit_mil = t.emission() if not t.is_weapon else (False, 0.0, False)
        if target_is_jammer:
            emit, emit_mil = True, True
        if h_o < 0 or not emit:
            return None
        if d > min(sd.range, (emit_r or 30) * 1.5 + 15):
            return None
        if d > horizon_nm(h_o, t_h):
            return None
        if not _los(o, h_o, t, d, env):
            return None
        b_err = 10.0 if sd.range <= 70 else 4.0 if o.type == "sub" else 1.5 if o.type in ("gnd", "fac") else 2.0
        return Detection(unc=d * 0.35 + 0.3, bo=True, brg=bearing(o.lat, o.lon, t.lat, t.lon), b_err=b_err,
                         cls=3 if emit_mil else 2, motion=False, q="ESM", emit=True)

    if typ == "visual":
        if h_o < 0 or dom in ("sub", "torp", "buoy"):
            return None
        R = sd.range * (1 - 0.5 * W.clouds if o.type == "air" else 1)
        if env.is_night(o.lon):
            R *= 0.85 if sd.ir else 0.3
        if dom == "surf":
            R *= 1.6 if (t.platform and t.platform.rcs > 10000) else 1.2
        elif dom == "msl":
            R *= 0.35
        elif dom == "land":
            R *= 0.6 * hide_factor(t, False)
        if d > R or d > horizon_nm(h_o, t_h):
            return None
        if not _los(o, h_o, t, d, env):
            return None
        return Detection(unc=0.05 + d * 0.01, cls=3 if d <= R * 0.5 else 2, motion=True, q="Visual")

    if typ == "irst":
        if dom not in ("air", "msl"):
            return None
        hot = (t.thr == "ab" and not t.is_weapon) or t.evading
        R = sd.range * (1 - 0.5 * W.clouds) * (1.7 if hot else 1) * (0.6 if dom == "msl" else 1)
        if d > R or d > horizon_nm(h_o, t_h):
            return None
        if not _los(o, h_o, t, d, env):
            return None
        return Detection(unc=0.3 + d * 0.05, cls=2 if d < R * 0.4 else 1, motion=True, q="IRST")

    if typ == "sonar":
        return _sonar(o, sd, t, env, rng, d, dom, active_sonar, held)

    if typ == "mad":
        if dom != "sub" or o.type != "air" or o.alt > 1000:
            return None
        if math.hypot(d * 6076, o.alt - (t.alt or 0)) > sd.range * 6076:
            return None
        return Detection(unc=0.08, cls=2, motion=False, q="MAD")

    return None  # jammers do not detect


def _sonar_deep(o: UnitState, sd: Sensor, env: Environment) -> bool:
    """Is the sonar below the layer? Towed/VDS/dipping bodies are placed on the right side."""
    if sd.kind in ("towed", "vds", "dip"):
        return True
    if o.type == "sub":
        return o.alt < -env.thermocline_ft
    return False


@dataclass(frozen=True)
class SonarFactors:
    target_noise: float
    own_noise: float  # self-noise multiplier (own speed)
    layer: float  # 1, or 0.5 when listening across the thermocline
    ambient: float  # sea noise × shallow-water losses
    shallow: float
    r_raw: float  # direct-path figure before the cap
    r_passive: float  # capped direct-path range
    deep: bool


def sonar_factors(o: UnitState, sd: Sensor, t: UnitState, env: Environment) -> SonarFactors:
    se = sonar_env(o, t, env)
    tn = radiated_noise(t)
    own = 1.0
    if o.type == "ship":
        own = 0.55 if o.spd > 18 else 0.8 if o.spd > 12 else 1.0
    elif o.type == "sub":
        own = 0.35 if o.spd > 15 else 0.7 if o.spd > 8 else 1.0
    if not se.layer or sd.kind == "vds":
        layer = 1.0
    else:
        layer = 1.0 if _sonar_deep(o, sd, env) == ((t.alt or 0) < -env.thermocline_ft) else 0.5
    shal = 0.5 if se.vshallow else 0.7 if se.shallow else 1.0
    amb = max(0.4, 1 - env.sea / 12) * shal
    r_raw = sd.pas * math.pow(tn, 0.8) * own * layer * amb
    cap = (30.0 if o.type == "sub" else 20.0) if sd.kind == "hull" else PASSIVE_CAP.get(sd.kind or "", 20.0)
    return SonarFactors(tn, own, layer, amb, shal, r_raw, min(r_raw, cap), se.deep)


def _sonar(o: UnitState, sd: Sensor, t: UnitState, env: Environment, rng: Rng, d: float, dom: str,
           active: bool, held: bool) -> Detection | None:
    if dom not in ("surf", "sub", "torp"):
        return None
    if t.type == "air":
        return None
    if o.type == "air" and (sd.kind != "dip" or o.alt > 600 or o.spd > 12):
        return None
    if sd.kind in ("towed", "vds") and o.spd > (sd.max_spd or 15):
        return None
    if sd.kind == "hull" and o.type == "ship" and o.spd > 24:
        return None
    brg = bearing(o.lat, o.lon, t.lat, t.lon)
    # hull sonars are deaf astern ("baffles")
    if sd.kind == "hull" and o.type in ("ship", "sub") and abs(ang_diff(brg, o.hdg)) > 150:
        return None
    f = sonar_factors(o, sd, t, env)
    det: Detection | None = None
    if dom == "torp":
        if d <= f.r_passive:
            det = Detection(unc=max(0.4, d * 0.08), cls=2, motion=True, q="Passive sonar")
    else:
        x = d / max(f.r_passive, 0.05)
        if x <= 0.75 or (x <= 1 and rng() < (0.9 if held else 1.6 * (1 - x))) or (held and x <= 1.2 and rng() < 2.5 * (1.2 - x)):
            b_err = 6.0 if sd.kind == "buoy" else 4.0 if sd.kind == "dip" else 3.0 if (sd.kind == "hull" and o.type == "ship") else 1.5
            det = Detection(unc=d * 0.35 + 0.3, bo=True, brg=brg, b_err=b_err, cls=3 if x < 0.5 else 2, motion=False, q="Passive sonar")
        elif f.deep and (sd.kind in ("towed", "vds") or o.type == "sub"):
            for cz, w in CONVERGENCE_ZONES:
                if abs(d - cz) <= w and f.r_raw / f.layer >= cz * 0.6 and rng() < 0.6:
                    det = Detection(unc=w + 1, bo=True, brg=brg, b_err=3, r_err=w + 1, cls=2 if f.target_noise > 1 else 1,
                                    motion=False, q="Passive sonar (CZ)")
                    break
        if det is None and t.sonar_ping and d <= t.sonar_ping * 2.2 * f.layer * (1 - env.sea * 0.05) * f.shallow:
            det = Detection(unc=d * 0.35 + 0.3, bo=True, brg=brg, b_err=3, cls=2, motion=False, q="Sonar intercept")
    if active and sd.act and dom != "torp":
        ra = active_sonar_range(o, sd, t, env, f)
        if d <= ra and (d <= ra * 0.8 or rng() < 0.6):
            det = Detection(unc=0.25, cls=max(det.cls if det else 0, 2), motion=True, q="Active sonar")
    return det


def active_sonar_range(o: UnitState, sd: Sensor, t: UnitState, env: Environment, f: SonarFactors | None = None) -> float:
    """Active sonar detection range (reverberation in shallow water, layer, sea state)."""
    if not sd.act:
        return 0.0
    f = f or sonar_factors(o, sd, t, env)
    se = sonar_env(o, t, env)
    rev = 0.5 if se.vshallow else 0.65 if se.shallow else 1.0
    return sd.act * (1.0 if sd.kind == "vds" else f.layer) * rev * (1 - env.sea * 0.03)


# ---------------------------------------------------------------------------- analytic ranges
def radar_sees(sd: Sensor, dom: str) -> bool:
    """Whether a radar searches a target domain at all (air/msl, surf/sub, land)."""
    if dom in ("air", "msl"):
        return sd.air
    if dom in ("surf", "sub"):
        return sd.surf
    if dom in ("torp", "buoy"):
        return False
    return sd.land


@dataclass
class RadarRange:
    sensor: str
    rcs: float
    rcs_factor: float
    nominal: float  # range vs this RCS, before environment and jamming
    jammed: float  # nominal x jamming factor (beyond burn-through)
    look_down: float  # nominal x environment (look-down, clutter)
    horizon: float  # radar horizon
    effective: float  # min(range, horizon): beyond it, never detected
    certain: float  # below it, detected on every sweep (0.85 R)
    burn_through: float | None = None  # self-protection jamming: the radar ranges the jammer inside this
    notes: list[str] = field(default_factory=list)


def radar_range(sd: Sensor | str, t: UnitState, o: UnitState | None = None, env: Environment | None = None,
                *, jam_factors: Sequence[float] = (), self_protect_jam: bool = False) -> RadarRange:
    """Deterministic detection range of a radar against a target (and why).

    ``jam_factors``: main-lobe factors of stand-off jammers on the target's bearing
    (see :func:`jam_factor`); targets closer than 0.3 × the nominal range are not affected.
    ``self_protect_jam``: the target jams the radar itself and is only a bearing strobe
    beyond burn-through.
    """
    if isinstance(sd, str):
        sd = get_db().sensor(sd)
    env = env or Environment()
    o = o or UnitState.of("DDG51")
    dom = domain_of(t)
    t_h = target_height(t)
    notes: list[str] = []
    rcs = target_rcs(t, dom)
    f = rcs_factor(rcs, sd.low)
    blind = None
    if not radar_sees(sd, dom):
        blind = f"this radar does not search the '{dom}' domain"
    elif dom == "sub" and t.alt < -70:
        blind = "submarine below periscope depth (70 ft): no mast to detect"
    if blind:
        hz0 = horizon_nm(sensor_height(o), t_h)
        return RadarRange(sensor=sd.key, rcs=rcs, rcs_factor=f, nominal=0.0, jammed=0.0, look_down=0.0, horizon=hz0,
                          effective=0.0, certain=0.0, notes=[blind])
    if sd.low and f == 0.5 and math.pow(max(rcs, 1e-4) / 5, 0.25) < 0.5:
        notes.append("VHF/UHF band: stealth shaping less effective (floor 0.5)")
    nominal = sd.range * f
    if t.type == "gnd":
        nominal *= hide_factor(t, True)
    m = 1.0  # environment multiplier
    if o.type == "air" and dom in ("air", "msl") and t_h < 3000:
        k = sd.ld if sd.ld is not None else 0.8
        m *= k
        notes.append(f"look-down x{k:g}")
    if dom == "surf" and rcs < 3000:
        m *= 1 - env.sea * 0.05
        notes.append(f"sea clutter (sea state {env.sea:g}) x{1 - env.sea * 0.05:.2f}")
    if dom == "sub":
        m *= max(0.25, 1 - env.sea * 0.13)
        notes.append("periscope / snorkel mast in sea clutter")
    if dom == "msl" and t_h < 100:
        m *= 1 - env.sea * 0.04
        notes.append(f"sea-skimmer in clutter x{1 - env.sea * 0.04:.2f}")
    g = combine_jam(jam_factors) if jam_factors else 1.0
    if g < 1:
        eff_r = nominal * max(min(0.3, m), g * m)
        notes.append(f"stand-off jamming x{g:.2f} beyond {nominal * 0.3:.1f} nm")
    else:
        eff_r = nominal * m
    burn = None
    if self_protect_jam:
        burn = min(0.3 * nominal, nominal * m)
        eff_r = burn
        notes.append(f"self-protection jamming: bearing strobe only beyond {burn:.1f} nm (burn-through)")
    hz = horizon_nm(sensor_height(o), t_h)
    if hz < eff_r:
        notes.append(f"limited by the radar horizon ({hz:.1f} nm)")
    return RadarRange(sensor=sd.key, rcs=rcs, rcs_factor=f, nominal=nominal, jammed=nominal * g, look_down=nominal * m,
                      horizon=hz, effective=min(eff_r, hz), certain=min(eff_r * 0.85, hz), burn_through=burn, notes=notes)


@dataclass
class SonarRanges:
    sensor: str
    target_noise: float
    direct_path: float  # passive range: certain below 0.75 of it, fading to 0 at 1.0
    raw: float  # figure of merit before the shadow-zone cap
    layer_penalty: bool
    convergence_zones: list[tuple[float, float]]  # (inner, outer) annuli, deep water only
    active: float  # active range (if the sonar has an active mode)
    counter_detection: float  # range at which an active ping is heard by the target's sonar


def sonar_ranges(sd: Sensor | str, o: UnitState, t: UnitState, env: Environment | None = None) -> SonarRanges:
    """Deterministic passive/active ranges of one sonar against one target."""
    if isinstance(sd, str):
        sd = get_db().sensor(sd)
    env = env or Environment()
    f = sonar_factors(o, sd, t, env)
    czs: list[tuple[float, float]] = []
    if f.deep and (sd.kind in ("towed", "vds") or o.type == "sub"):
        for cz, w in CONVERGENCE_ZONES:
            if f.r_raw / f.layer >= cz * 0.6:
                czs.append((cz - w, cz + w))
    act = active_sonar_range(o, sd, t, env, f) if sd.act else 0.0
    # a ping is heard ~2.2x its own range (approximation: listener on the same side of the layer)
    counter = sd.act * 2.2 * f.layer * (1 - env.sea * 0.05) * f.shallow if sd.act else 0.0
    return SonarRanges(sensor=sd.key, target_noise=f.target_noise, direct_path=f.r_passive, raw=f.r_raw,
                       layer_penalty=f.layer < 1, convergence_zones=czs, active=act, counter_detection=counter)


def passive_pd(x: float, held: bool = False) -> float:
    """Single-sweep passive detection probability at ``x = d / direct_path``."""
    if x <= 0.75:
        return 1.0
    p = 0.0
    if x <= 1:
        p = 0.9 if held else 1.6 * (1 - x)
    if held and x <= 1.2:
        p = p + (1 - p) * 2.5 * (1.2 - x)
    return clamp(p, 0.0, 1.0)


# ---------------------------------------------------------------------------- sweeps
@dataclass
class SweepResult:
    """Merged detections of one target by a whole side during one sweep."""

    target: UnitState
    best: Detection
    bearings: list[tuple[str, float, float, float]] = field(default_factory=list)  # (observer id, brg, err, d)
    sources: set[str] = field(default_factory=set)
    fix: bool = False  # at least one sensor gave a position (not just a bearing)
    fc_by: set[str] = field(default_factory=set)  # observers with a fire-control radar on it


def active_jammers(units: Sequence[UnitState], enemies_emitting: Sequence[UnitState]) -> dict[str, float]:
    """Jammers that switch on (an enemy military radar is within their range) → {id: jam range}."""
    db = get_db()
    out: dict[str, float] = {}
    for j in units:
        if j.platform is None or j.type == "sub":
            continue
        jr = max((db.sensor(k).range for k in j.platform.sensors if db.sensor(k).type == "jammer"), default=0)
        if not jr:
            continue
        for v in enemies_emitting:
            em, _, mil = v.emission()
            if em and mil and fdist(j.lat, j.lon, v.lat, v.lon) < jr:
                out[j.id] = jr
                break
    return out


def sweep(observers: Sequence[UnitState], targets: Sequence[UnitState], env: Environment, rng: Rng, *,
          radar_active: bool = True, jammers: dict[str, float] | None = None, held: set[str] | None = None,
          active_sonar: bool = False) -> dict[str, SweepResult]:
    """One sensor sweep of a side (game: inner loop of ``sensorSweep``) → merged result per target id.

    ``jammers``: enemy jammers that are on ({unit id: range}), among ``targets``.
    """
    db = get_db()
    jammers = jammers or {}
    held = held or set()
    best: dict[str, SweepResult] = {}
    jam_units = [t for t in targets if t.id in jammers]
    for o in observers:
        if o.platform is None:
            continue
        h_o = sensor_height(o)
        jl: list[JamSource] | None = None
        jset: set[str] = set()
        if jam_units and radar_active and h_o >= 0:
            for j in jam_units:
                dj = fdist(o.lat, o.lon, j.lat, j.lon)
                jr = jammers[j.id]
                if dj >= jr or dj > horizon_nm(h_o, target_height(j)):
                    continue
                jset.add(j.id)
                (jl := jl or []).append(JamSource(bearing(o.lat, o.lon, j.lat, j.lon), jam_factor(dj, jr)))
        for si, sk in enumerate(o.platform.sensors):
            if si in o.disabled_sensors:
                continue
            sd = db.sensor(sk)
            if sd.civ or sd.type == "jammer":
                continue
            if sd.type == "radar" and not radar_active:
                continue
            max_r = sd.max_range
            for t in targets:
                d = fdist(o.lat, o.lon, t.lat, t.lon)
                if d > max_r:
                    continue
                det = detect(o, sd, t, env, rng, d=d, h_o=h_o, jam=jl, target_is_jammer=(sd.type == "radar" and t.id in jset),
                             active_sonar=active_sonar, held=t.id in held)
                if det is None:
                    continue
                r = best.get(t.id)
                if r is None:
                    r = best[t.id] = SweepResult(target=t, best=det, fix=not det.bo)
                    if det.bo:
                        r.bearings.append((o.id, det.brg, det.b_err, d))
                else:
                    if det.bo:
                        r.bearings.append((o.id, det.brg, det.b_err, d))
                    elif not r.fix or det.unc < r.best.unc:
                        cls, motion, emit = max(r.best.cls, det.cls), r.best.motion or det.motion, r.best.emit or det.emit
                        r.best = Detection(unc=det.unc, cls=cls, motion=motion, q=det.q, fc=det.fc, emit=emit)
                        r.fix = True
                    if det.cls > r.best.cls:
                        r.best.cls = det.cls
                    r.best.motion = r.best.motion or det.motion
                    r.best.emit = r.best.emit or det.emit
                r.sources.add(det.q)
                if det.fc:
                    r.fc_by.add(o.id)
    return best


__all__ = [
    "Detection", "detect", "target_rcs", "rcs_factor", "jam_factor", "combine_jam", "JamSource", "SonarFactors",
    "sonar_factors", "active_sonar_range", "RadarRange", "radar_range", "SonarRanges", "sonar_ranges", "passive_pd",
    "SweepResult", "sweep", "active_jammers", "PASSIVE_CAP", "CONVERGENCE_ZONES",
]
