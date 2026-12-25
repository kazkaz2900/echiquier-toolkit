"""The equipment database: sensors, weapons and platforms extracted from the game.

>>> from echiquier.db import get_db
>>> db = get_db()
>>> db.weapon("METEOR").rng
85
>>> db.platform("DDG51").fc_channels
3
"""
from __future__ import annotations

import difflib
import json
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any, Iterable, Iterator

# Target letters used by the game: a=aircraft, m=missile, s=surface, u=submarine, l=land
TARGET_LETTERS = {"a": "aircraft", "m": "missiles", "s": "surface ships", "u": "submarines", "l": "land targets"}
GUIDANCE = {
    "ARH": "active radar homing", "SARH": "semi-active radar homing", "CMD": "command guidance",
    "IR": "infrared homing", "IIR": "imaging infrared", "RH": "radar homing (anti-ship seeker)",
    "GPS": "GPS/INS", "ARM": "anti-radiation", "LASER": "laser guidance", "ACOU": "acoustic homing", "GUN": "unguided / gun",
}
NATIONS = {"US": "United States", "FR": "France", "AL": "Allied", "VK": "Varkonia (OPFOR)", "CIV": "Civilian", "—": "Any side"}


class UnknownKeyError(KeyError):
    """Raised for an unknown database key; the message suggests close matches."""


@dataclass(frozen=True)
class Sensor:
    key: str
    name: str
    type: str  # radar, esm, visual, irst, sonar, mad, jammer
    range: float = 0.0
    kind: str | None = None  # sonar: hull, towed, vds, dip, buoy
    pas: float = 0.0  # passive sonar figure of merit (nm)
    act: float = 0.0  # active sonar range (nm)
    max_spd: float | None = None  # towed arrays: max own speed (kts)
    air: bool = False
    surf: bool = False
    land: bool = False
    low: bool = False  # VHF/UHF radars: stealth shaping helps less
    fc: int = 0  # fire-control channels
    ld: float | None = None  # look-down factor
    civ: bool = False
    ir: bool = False
    mast_only: bool = False
    cb: bool = False  # counter-battery radar
    name_fr: str | None = None

    @classmethod
    def from_json(cls, key: str, d: dict[str, Any]) -> "Sensor":
        return cls(
            key=key, name=d["name"], type=d["type"], range=d.get("range", 0), kind=d.get("kind"), pas=d.get("pas", 0),
            act=d.get("act", 0), max_spd=d.get("maxSpd"), air=bool(d.get("air")), surf=bool(d.get("surf")),
            land=bool(d.get("land")), low=bool(d.get("low")), fc=d.get("fc", 0), ld=d.get("ld"), civ=bool(d.get("civ")),
            ir=bool(d.get("ir")), mast_only=bool(d.get("mastOnly")), cb=bool(d.get("cb")), name_fr=d.get("name_fr"),
        )

    @property
    def max_range(self) -> float:
        """The game's ``sMax``: the distance beyond which the sensor is not even evaluated."""
        t = self.type
        if t == "radar":
            return self.range * 2
        if t == "esm":
            return self.range
        if t == "visual":
            return 26.0
        if t == "irst":
            return self.range * 1.7
        if t == "sonar":
            return max(self.pas * 2.5, (self.act or 0) * 2.3, 30.0 if self.kind in ("buoy", "dip") else 70.0)
        if t == "mad":
            return 1.0
        return 0.0

    @property
    def nominal_range(self) -> float:
        return self.range or max(self.pas, self.act)


@dataclass(frozen=True)
class Weapon:
    key: str
    name: str
    cls: str  # AAM SAM ASCM LACM ARM BOMB TORP ASW GUN CIWS ATGM ARTY
    tgt: str  # target letters
    rng: float
    min: float
    spd: float
    pk: float
    dmg: float
    guid: str
    prof: str  # flight profile: high skim hilo dive torp bal gun
    pkm: float | None = None  # Pk against missiles
    seek: float | None = None  # seeker acquisition range (nm)
    rof: float = 2.0  # seconds between launches from one mount
    rcs: float | None = None  # radar cross-section in flight (m²)
    sus: float | None = None  # fraction of max range flown at full speed (sustainer)
    mem: float | None = None  # anti-radiation missiles: share of Pk kept when the emitter shuts down
    name_fr: str | None = None

    @classmethod
    def from_json(cls, key: str, d: dict[str, Any]) -> "Weapon":
        return cls(
            key=key, name=d["name"], cls=d["cls"], tgt=d["tgt"], rng=d["rng"], min=d.get("min", 0), spd=d["spd"], pk=d["pk"],
            dmg=d["dmg"], guid=d["guid"], prof=d["prof"], pkm=d.get("pkm"), seek=d.get("seek"), rof=d.get("rof", 2),
            rcs=d.get("rcs"), sus=d.get("sus"), mem=d.get("mem"), name_fr=d.get("name_fr"),
        )

    def can_target(self, letter: str) -> bool:
        return letter in self.tgt

    @property
    def sustain(self) -> float:
        """Full-speed fraction of the range against aircraft (``sus``; game defaults SAM 0.5, others 0.35)."""
        if self.sus is not None:
            return self.sus
        return 0.5 if self.cls == "SAM" else 0.35

    @property
    def flight_time_s(self) -> float:
        """Time to fly the full nominal range at constant top speed (seconds)."""
        return self.rng / self.spd * 3600 if self.spd else float("inf")


@dataclass(frozen=True)
class Loadout:
    id: str
    name: str
    role: str
    weapons: dict[str, int]
    ready: float = 0  # minutes to rearm
    rcs_mul: float = 1.0
    name_fr: str | None = None


@dataclass(frozen=True)
class Platform:
    key: str
    name: str
    nat: str
    type: str  # air ship sub gnd fac buoy
    cat: str
    raw: dict[str, Any] = field(repr=False, compare=False, hash=False)

    @classmethod
    def from_json(cls, key: str, d: dict[str, Any]) -> "Platform":
        return cls(key=key, name=d["name"], nat=d.get("nat", "—"), type=d["type"], cat=d.get("cat", ""), raw=d)

    # ---- generic accessors
    def get(self, k: str, default: Any = None) -> Any:
        return self.raw.get(k, default)

    @property
    def name_fr(self) -> str | None:
        return self.raw.get("name_fr")

    @property
    def spd(self) -> dict[str, float]:
        return self.raw.get("spd") or {}

    @property
    def max_speed(self) -> float:
        s = self.spd
        return s.get("ab") or s.get("max") or s.get("mil") or s.get("cruise") or 0

    @property
    def rcs(self) -> float:
        return self.raw.get("rcs", 0)

    @property
    def dp(self) -> float:
        return self.raw.get("dp", 1)

    @property
    def pts(self) -> int:
        return self.raw.get("pts", 0)

    @property
    def noise(self) -> float:
        return self.raw.get("noise", 1)

    @property
    def agility(self) -> float:
        return self.raw.get("agility", 0.3)

    @property
    def spj(self) -> float | None:
        return self.raw.get("spj")

    @property
    def decoys(self) -> float:
        return self.raw.get("decoys") or 0.85

    @property
    def length_m(self) -> float | None:
        return self.raw.get("len")

    @property
    def mast_ft(self) -> float | None:
        return self.raw.get("mast")

    @property
    def is_helo(self) -> bool:
        return bool(self.raw.get("helo"))

    @property
    def sensors(self) -> list[str]:
        return list(self.raw.get("sensors", []))

    @property
    def mounts(self) -> list[tuple[str, int]]:
        return [(w, n) for w, n in self.raw.get("mounts", [])]

    @property
    def loadouts(self) -> list[Loadout]:
        return [
            Loadout(id=lo["id"], name=lo["name"], role=lo.get("role", "NONE"), weapons=dict(lo.get("w", {})),
                    ready=lo.get("ready", 0), rcs_mul=lo.get("rcsMul", 1), name_fr=lo.get("name_fr"))
            for lo in self.raw.get("loadouts", [])
        ]

    def loadout(self, lid: str | None = None) -> Loadout | None:
        los = self.loadouts
        if not los:
            return None
        if lid is None:
            return los[0]
        for lo in los:
            if lo.id == lid:
                return lo
        raise UnknownKeyError(f"{self.key} has no loadout {lid!r} (available: {', '.join(lo.id for lo in los)})")

    def weapons(self, loadout: str | None = None) -> dict[str, int]:
        """Weapons carried: the mounts of a ship/site, or one loadout of an aircraft."""
        if self.type == "air":
            lo = self.loadout(loadout)
            return dict(lo.weapons) if lo else {}
        out: dict[str, int] = {}
        for w, n in self.mounts:
            out[w] = out.get(w, 0) + n
        return out

    @property
    def fc_channels(self) -> int:
        """Simultaneous semi-active/command guidance channels (sum of fire-control radars)."""
        db = get_db()
        return sum(db.sensor(k).fc for k in self.sensors if db.sensor(k).type == "radar")

    @property
    def combat_radius(self) -> float:
        """The game's ``combatRadius``: 80 % of internal fuel at cruise burn, out and back (nm)."""
        fuel, burn = self.raw.get("fuel"), self.raw.get("burn")
        if not fuel or not burn:
            return 0.0
        hours = (fuel * 0.8) / burn["cruise"]
        return hours * self.spd["cruise"] / 2

    def endurance_h(self, throttle: str = "cruise", low_level: bool = False) -> float:
        """Hours of flight on internal fuel at a throttle setting (×1.35 burn below 10 000 ft)."""
        fuel, burn = self.raw.get("fuel"), self.raw.get("burn")
        if not fuel or not burn:
            return 0.0
        b = burn.get(throttle, burn["cruise"])
        if low_level and not self.is_helo and self.cat not in ("airliner", "tanker"):
            b *= 1.35
        return fuel / b


class Database:
    """Read-only access to the extracted game database."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.meta: dict[str, Any] = data.get("meta", {})
        self.labels: dict[str, Any] = data.get("labels", {})
        self.sensors = {k: Sensor.from_json(k, v) for k, v in data["sensors"].items()}
        self.weapons = {k: Weapon.from_json(k, v) for k, v in data["weapons"].items()}
        self.platforms = {k: Platform.from_json(k, v) for k, v in data["platforms"].items()}

    # ---- loading
    @classmethod
    def load(cls, path: str | Path | None = None) -> "Database":
        if path is None:
            text = resources.files("echiquier").joinpath("data/database.json").read_text(encoding="utf-8")
        else:
            text = Path(path).read_text(encoding="utf-8")
        return cls(json.loads(text))

    # ---- lookups
    @staticmethod
    def _find(table: dict[str, Any], key: str, what: str) -> Any:
        if key in table:
            return table[key]
        up = key.upper()
        for k in table:
            if k.upper() == up:
                return table[k]
        # match on the display name too
        for k, v in table.items():
            if getattr(v, "name", "").lower() == key.lower():
                return v
        close = difflib.get_close_matches(up, list(table), n=4, cutoff=0.5)
        hint = f" — did you mean {', '.join(close)}?" if close else ""
        raise UnknownKeyError(f"unknown {what} {key!r}{hint}")

    def sensor(self, key: str) -> Sensor:
        return self._find(self.sensors, key, "sensor")

    def weapon(self, key: str) -> Weapon:
        return self._find(self.weapons, key, "weapon")

    def platform(self, key: str) -> Platform:
        return self._find(self.platforms, key, "platform")

    def any(self, key: str) -> Sensor | Weapon | Platform:
        for table, what in ((self.platforms, "platform"), (self.weapons, "weapon"), (self.sensors, "sensor")):
            try:
                return self._find(table, key, what)
            except UnknownKeyError:
                continue
        keys = list(self.platforms) + list(self.weapons) + list(self.sensors)
        close = difflib.get_close_matches(key.upper(), keys, n=5, cutoff=0.5)
        raise UnknownKeyError(f"nothing named {key!r}" + (f" — did you mean {', '.join(close)}?" if close else ""))

    # ---- queries
    def search(self, text: str) -> list[Sensor | Weapon | Platform]:
        """Case-insensitive search in keys and English/French names."""
        t = text.lower()
        out: list[Any] = []
        for table in (self.platforms, self.weapons, self.sensors):
            for k, v in table.items():
                hay = f"{k} {v.name} {v.name_fr or ''}".lower()
                if t in hay:
                    out.append(v)
        return out

    def filter_platforms(self, *, type: str | None = None, nat: str | None = None, cat: str | None = None) -> list[Platform]:
        res = []
        for p in self.platforms.values():
            if type and p.type != type:
                continue
            if nat and p.nat.upper() != nat.upper():
                continue
            if cat and p.cat != cat:
                continue
            res.append(p)
        return res

    def filter_weapons(self, *, cls: str | None = None, target: str | None = None, guid: str | None = None) -> list[Weapon]:
        res = []
        for w in self.weapons.values():
            if cls and w.cls != cls.upper():
                continue
            if target and not all(ch in w.tgt for ch in target):
                continue
            if guid and w.guid != guid.upper():
                continue
            res.append(w)
        return res

    def carriers_of(self, weapon_key: str) -> list[Platform]:
        """Platforms that can carry a weapon (mounts or any aircraft loadout)."""
        wk = self.weapon(weapon_key).key
        out = []
        for p in self.platforms.values():
            if any(w == wk for w, _ in p.mounts) or any(wk in lo.weapons for lo in p.loadouts):
                out.append(p)
        return out

    def users_of_sensor(self, sensor_key: str) -> list[Platform]:
        sk = self.sensor(sensor_key).key
        return [p for p in self.platforms.values() if sk in p.sensors]

    def category_label(self, cat: str, lang: str = "en") -> str:
        return ((self.labels.get("categories") or {}).get(lang) or {}).get(cat, cat)

    def weapon_class_label(self, cls: str, lang: str = "en") -> str:
        return ((self.labels.get("weapon_classes") or {}).get(lang) or {}).get(cls, cls)

    def __iter__(self) -> Iterator[Platform]:
        return iter(self.platforms.values())

    def __len__(self) -> int:
        return len(self.platforms)

    def validate(self) -> list[str]:
        """Referential-integrity check: every sensor/weapon a platform names must exist."""
        problems: list[str] = []
        for p in self.platforms.values():
            for s in p.sensors:
                if s not in self.sensors:
                    problems.append(f"{p.key}: unknown sensor {s}")
            for w, n in p.mounts:
                if w not in self.weapons:
                    problems.append(f"{p.key}: unknown weapon {w}")
                if n <= 0:
                    problems.append(f"{p.key}: mount {w} has {n} rounds")
            for lo in p.loadouts:
                for w in lo.weapons:
                    if w not in self.weapons:
                        problems.append(f"{p.key}/{lo.id}: unknown weapon {w}")
        for w in self.weapons.values():
            if not 0 <= w.pk <= 1:
                problems.append(f"{w.key}: pk {w.pk} out of [0, 1]")
            if w.pkm is not None and not 0 <= w.pkm <= 1:
                problems.append(f"{w.key}: pkm {w.pkm} out of [0, 1]")
            if w.min > w.rng:
                problems.append(f"{w.key}: minimum range above maximum range")
        return problems


@lru_cache(maxsize=1)
def get_db() -> Database:
    """The bundled database (cached)."""
    return Database.load()


def iter_all(db: Database | None = None) -> Iterable[Sensor | Weapon | Platform]:
    db = db or get_db()
    yield from db.platforms.values()
    yield from db.weapons.values()
    yield from db.sensors.values()


__all__ = [
    "Sensor", "Weapon", "Loadout", "Platform", "Database", "UnknownKeyError", "get_db", "iter_all",
    "TARGET_LETTERS", "GUIDANCE", "NATIONS",
]
