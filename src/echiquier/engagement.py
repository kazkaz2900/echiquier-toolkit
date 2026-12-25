"""Engagement model: launch envelopes, guidance, probability of kill, countermeasures, salvos, damage.

Every function is a port of the game's fire-control code (``inEnvelope``, ``guidanceOK``,
``pickWeapon``, ``salvoFor``, ``resolveImpact``, ``countermeasures``, ``applyDamage``, ``slowTick``).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Mapping

from .db import Platform, Weapon, get_db
from .geo import ang_diff, clamp
from .rng import Rng


@dataclass(frozen=True)
class Proficiency:
    key: str
    pk: float  # multiplier on the Pk of the weapons this crew fires
    react: float  # seconds between first detection and the first shot (not for missile defense)
    dc: float  # damage-control effectiveness
    label: str


PROF: dict[str, Proficiency] = {
    "novice": Proficiency("novice", 0.85, 60, 0.6, "Novice"),
    "regular": Proficiency("regular", 1.0, 25, 1.0, "Regular"),
    "veteran": Proficiency("veteran", 1.07, 12, 1.25, "Veteran"),
    "elite": Proficiency("elite", 1.12, 5, 1.5, "Elite"),
}
PROF_ORDER = ["novice", "regular", "veteran", "elite"]

RADAR_GUIDANCE = ("ARH", "SARH", "CMD", "RH")
DOM_LETTER = {"air": "a", "msl": "m", "surf": "s", "sub": "u", "land": "l"}


def prof(key: str | Proficiency | None) -> Proficiency:
    if isinstance(key, Proficiency):
        return key
    return PROF.get(key or "regular", PROF["regular"])


# ------------------------------------------------------------------ envelope
def max_launch_range(w: Weapon, *, dom: str, shooter_type: str = "ship", shooter_alt: float = 0.0,
                     aspect: float | None = 0.0, eng_range: str = "normal", target_agile: bool = True) -> float:
    """Range at which the game's AI is allowed to fire (``inEnvelope``).

    ``aspect``: target heading relative to the line target→shooter, 0 = flying straight at the
    shooter (hot), 180 = flying away (cold); None = target motion unknown.
    ``eng_range``: doctrine 'max', 'normal' (default) or 'nez' (no-escape zone).
    ``target_agile``: an agile or unidentified aircraft is engaged closer (normal: ×0.7 instead of ×0.85).
    """
    R = w.rng
    if dom == "air":
        f = (0.55 + 0.45 * math.cos(math.radians(aspect))) if aspect is not None else 0.75
        R *= clamp(f, 0.25, 1)
        if shooter_type == "air":
            R *= clamp(0.55 + shooter_alt / 50000, 0.55, 1.15)
    if w.cls == "BOMB" and shooter_type == "air":
        R = w.rng * clamp(shooter_alt / 30000, 0.15, 1.2)
    if dom != "msl":
        R *= 1.0 if eng_range == "max" else 0.6 if eng_range == "nez" else 0.7 if (dom == "air" and target_agile) else 0.85
    return R


def aspect_angle(target_hdg: float, brg_target_to_shooter: float) -> float:
    return abs(ang_diff(target_hdg, brg_target_to_shooter))


def in_envelope(w: Weapon, d: float, **kw: object) -> bool:
    return w.min <= d <= max_launch_range(w, **kw)  # type: ignore[arg-type]


# ------------------------------------------------------------------ guidance
@dataclass
class TrackQuality:
    """What the shooter's side knows about the target (a contact)."""

    unc: float = 0.1  # position uncertainty (nm)
    age: float = 0.0  # seconds since last update
    motion: bool = True  # course/speed known
    fc_track: bool = False  # the shooter's own fire-control radar holds it
    emitting: bool = False  # target radiating (anti-radiation missiles)


def guidance_ok(w: Weapon, dom: str, q: TrackQuality, *, sarh_in_use: int = 0, fc_channels: int = 0) -> bool:
    """Can this weapon be fired on this track? (``guidanceOK``)."""
    g = w.guid
    if g in ("SARH", "CMD"):
        return q.fc_track and sarh_in_use < fc_channels
    if g == "ARH":
        return q.unc <= 2 and q.age < 30 and (q.motion or dom in ("surf", "land"))
    if g == "IR":
        return q.unc <= 1.5
    if g in ("RH", "IIR"):
        return q.unc <= (w.seek or 8) and q.age < 420
    if g == "GPS":
        return dom == "land" and q.unc <= 0.6
    if g == "ARM":
        return q.emitting
    if g == "LASER":
        return q.unc <= 0.6
    if g == "ACOU":
        return q.unc <= (4 if w.rng > 10 else 2)
    if g == "GUN":
        return q.unc <= 0.6 and q.age < 15
    return False


def weapon_score(w: Weapon, dom: str, d: float) -> float:
    """The AI's preference among weapons that can fire (``pickWeapon``)."""
    if dom == "msl":
        return (w.pkm or 0.3) * 100 - w.rng * 0.3 - (15 if w.cls == "CIWS" else 0)
    if dom == "air":
        return w.pk * 100 - (80 if w.cls == "CIWS" else 0) - w.rng * 0.05
    if dom == "surf":
        return w.dmg * w.pk + (40 if w.cls == "ASCM" else 0) - (60 if (w.cls == "GUN" and d > 4) else 0)
    return w.dmg * w.pk


def weapon_allowed(w: Weapon, dom: str, *, ordered: bool = False) -> bool:
    letter = DOM_LETTER.get(dom)
    if not letter or letter not in w.tgt:
        return False
    if dom == "msl" and w.cls not in ("SAM", "CIWS"):
        return False
    if w.cls == "LACM" and not ordered:
        return False
    return True


# ------------------------------------------------------------------ salvos
def best_damage_vs(weapons: Mapping[str, int], letter: str) -> float:
    db = get_db()
    b = 0.0
    for k, n in weapons.items():
        w = db.weapon(k)
        if n > 0 and letter in w.tgt and w.cls != "GUN":
            b = max(b, w.dmg * w.pk)
    return b


def has_air_defense(p: Platform) -> bool:
    db = get_db()
    return any(db.weapon(w).cls in ("SAM", "CIWS") for w, n in p.mounts if n > 0)


def salvo_size(dom: str, *, shooter_weapons: Mapping[str, int] | None = None, target: Platform | None = None,
               classified: bool = True, threat_distance: float = 1e9, doctrine_air: int = 2,
               doctrine_surf: str | int = "auto") -> int:
    """How many rounds the AI commits against one target (``salvoFor``)."""
    if dom == "msl":
        return 2 if threat_distance < 8 else 1
    if dom == "air":
        return int(doctrine_air) or 2
    if dom == "sub":
        return 1
    if dom == "surf":
        if doctrine_surf != "auto":
            return int(doctrine_surf) or 2
        dp = target.dp if (classified and target) else 900
        wd = best_damage_vs(shooter_weapons or {}, "s") or 150
        n = math.ceil(dp * 1.05 / wd)
        if classified and target and has_air_defense(target):
            n += 2
        return int(clamp(n, 1, 12))
    if dom == "land":
        wd = best_damage_vs(shooter_weapons or {}, "l") or 200
        return int(clamp(math.ceil((target.dp if target else 500) * 0.45 / wd), 1, 8))
    return 1


# ------------------------------------------------------------------ kinematics
def missile_speed(w: Weapon, flown: float, vs_aircraft: bool = True) -> float:
    """Speed of an AAM/SAM after flying ``flown`` nm: full speed up to ``sus``·range, then decays to 30 %."""
    if w.cls not in ("AAM", "SAM") or not vs_aircraft:
        return w.spd
    fr = flown / w.rng
    sus = w.sustain
    return w.spd * (1 if fr <= sus else max(0.3, 1 - 0.6 * (fr - sus) / (1 - sus)))


def time_of_flight(w: Weapon, d: float, vs_aircraft: bool = True, step: float = 0.05) -> float:
    """Seconds to cover ``d`` nm with the energy model (closing target not included)."""
    t, x = 0.0, 0.0
    while x < d:
        v = missile_speed(w, x, vs_aircraft)
        dx = min(step, d - x)
        t += dx / v * 3600
        x += dx
    return t


# ------------------------------------------------------------------ probability of kill
def countermeasure_factor(w: Weapon, target_type: str, *, decoys: float = 0.85) -> float | None:
    """Pk multiplier from the target's flares / chaff / decoy rockets, None if they do not apply."""
    g = w.guid
    if target_type == "air":
        if w.cls in ("GUN", "CIWS"):
            return None
        ir = g in ("IR", "IIR")
        radar = g in RADAR_GUIDANCE
        if not ir and not radar:
            return None
        if ir:
            return 0.85 if g == "IIR" else 0.7
        return 0.7 if g == "SARH" else 0.85 if g == "CMD" else 0.75
    if target_type == "ship":
        if w.cls not in ("ASCM", "ARM") or g == "GPS":
            return None
        return min(1.0, decoys + 0.1) if g == "IIR" else decoys
    return None


def low_observable_factor(rcs: float | None) -> float:
    """Pk factor of a radar-guided interceptor against a stealthy missile (``loPk``, game 1.3).

    Seeker acquisition range follows the fourth root of the cross-section; the reference is 0.1 m².
    """
    return 1 - 0.6 * (1 - min(1.0, ((0.1 if rcs is None else rcs) / 0.1) ** 0.25))


def kill_probability(w: Weapon, target_dom: str, *, shooter_prof: str | Proficiency = "regular",
                     target: Platform | None = None, target_speed: float = 0.0, target_alt: float = 0.0,
                     missile_speed_now: float | None = None, evading: bool = False, cm: float | None = None,
                     lost: bool = False, sub_decoy: bool = False, target_rcs: float | None = None) -> float:
    """Single-shot Pk at impact (``resolveImpact``). ``target_rcs`` is the cross-section of a missile target (m²)."""
    pk = (w.pkm if w.pkm is not None else w.pk * 0.4) if target_dom == "msl" else w.pk
    pk *= prof(shooter_prof).pk
    if target_dom == "air":
        agility = target.agility if target else 0.3
        pk *= 1 - agility * 0.3
        if w.guid in RADAR_GUIDANCE and target is not None and target.spj:
            pk *= target.spj
        e = (missile_speed_now if missile_speed_now is not None else w.spd) / (w.spd or 1)
        if e < 1:
            pk *= 1 - (1 - e) * (0.35 + agility * 0.75)
        if evading:
            pk *= 0.8
    elif target_dom == "msl":
        if target_speed > 3000:
            pk *= 0.3
        elif target_speed > 1200:
            pk *= 0.65
        if w.guid in ("ARH", "SARH", "CMD"):
            pk *= low_observable_factor(target_rcs)
        if target_alt < 100:
            pk *= 0.9
    elif target_dom == "sub":
        if sub_decoy:
            pk *= 0.85
    if cm:
        pk *= cm
    if lost:
        pk *= 0.05
    return pk


# ------------------------------------------------------------------ damage
GND_VEH = {"mech": 44, "inf": 40, "recon": 12, "shorad": 4, "cp": 10}


def ground_vehicles(p: Platform) -> int:
    """Main vehicles in an aggregated ground unit (battalion, squadron, battery...)."""
    if p.get("veh"):
        return p.get("veh")
    if p.cat == "armor":
        return 31 if p.get("ech") == "II" else 14
    if p.cat == "arty":
        return 6 if p.get("glyph") == "LRM" else 7
    return GND_VEH.get(p.cat, 10)


def kill_fraction(unit_type: str) -> float:
    """Damage fraction at which a unit is lost: ground units are combat-ineffective at 70 %."""
    return 0.7 if unit_type == "gnd" else 1.0


def ground_damage(p: Platform, amount: float, weapon_cls: str | None, *, dug_in: bool = False, cover: str = "grass") -> float:
    """Convert a weapon's damage into damage points on a dispersed ground unit."""
    k = amount / 25 if (weapon_cls in ("GUN", "ATGM", "ARTY", "CIWS") or not weapon_cls) else clamp(0.6 + amount / 150, 0.6, 3.5)
    return k * p.dp / ground_vehicles(p) * (0.7 if dug_in else 1) * (0.8 if cover == "urban" else 0.88 if cover == "forest" else 1)


def big_ship_factor(dp: float) -> float:
    """Large hulls absorb fire/flooding better (compartments, bigger damage-control parties)."""
    return clamp(math.sqrt(1500 / dp), 0.35, 1.2)


@dataclass
class HullState:
    dp: float
    dmg: float = 0.0
    fires: int = 0
    flood: int = 0

    @property
    def frac(self) -> float:
        return self.dmg / (self.dp or 1)


def damage_control_minute(h: HullState, rng: Rng, dc: float = 1.0) -> bool:
    """One minute of fire / flooding progression (``slowTick``). Returns True if the ship is lost."""
    big = big_ship_factor(h.dp) if (h.fires or h.flood) else 1
    if h.fires > 0:
        h.dmg += h.dp * 0.006 * h.fires * big
        if rng() < 0.15 * dc * (1.6 - big * 0.5):
            h.fires -= 1
    if h.flood > 0:
        h.dmg += h.dp * 0.008 * h.flood * big
        if rng() < 0.1 * dc * (1.6 - big * 0.5):
            h.flood -= 1
    return bool((h.fires or h.flood) and h.frac >= 1)


__all__ = [
    "Proficiency", "PROF", "PROF_ORDER", "prof", "max_launch_range", "aspect_angle", "in_envelope", "TrackQuality",
    "guidance_ok", "weapon_score", "weapon_allowed", "best_damage_vs", "has_air_defense", "salvo_size",
    "missile_speed", "time_of_flight", "countermeasure_factor", "kill_probability", "low_observable_factor", "GND_VEH", "ground_vehicles",
    "kill_fraction", "ground_damage", "big_ship_factor", "HullState", "damage_control_minute", "DOM_LETTER",
]
