"""Diesel-electric submarine (SSK) endurance: battery drain, snorkeling, the indiscretion ratio.

Port of the game's ``Depth`` battery model: the battery fraction used per hour is the hotel
load plus propulsion power, which grows with the cube of speed::

    drain(v) = 0.005 + 9.3e-5 · v³        (≈ 130 h at 3 kts, ≈ 19 h at 8 kts, ≈ 80 min at 20 kts)

Snorkeling recharges 13 % per hour (15 % surfaced), limits speed to 8 kts and makes the
boat four times noisier with a mast visible on radar. The AI snorkels below 35 % charge;
below 3 % the boat cannot exceed 3 kts.
"""
from __future__ import annotations

from dataclasses import dataclass

SNORKEL_RATE = 0.13  # battery fraction per hour while snorkeling
SURFACE_RATE = 0.15  # battery fraction per hour on the surface
SNORKEL_MAX_SPEED = 8.0
FLAT_BATTERY = 0.03
FLAT_SPEED = 3.0
AI_SNORKEL_BELOW = 0.35


def drain(speed_kts: float) -> float:
    """Battery fraction consumed per hour submerged at ``speed_kts``."""
    return 0.005 + 9.3e-5 * speed_kts ** 3


def endurance_h(speed_kts: float, charge: float = 1.0, reserve: float = 0.0) -> float:
    """Hours submerged at constant speed from ``charge`` down to ``reserve``."""
    return max(0.0, charge - reserve) / drain(speed_kts)


def submerged_range_nm(speed_kts: float, charge: float = 1.0, reserve: float = 0.0) -> float:
    return endurance_h(speed_kts, charge, reserve) * speed_kts


def best_range_speed(charge: float = 1.0, reserve: float = 0.0) -> tuple[float, float]:
    """Speed maximizing the submerged distance: d/dv [v / drain(v)] = 0 → v = (0.005 / (2·9.3e-5))^(1/3)."""
    v = (0.005 / (2 * 9.3e-5)) ** (1 / 3)
    return v, submerged_range_nm(v, charge, reserve)


def snorkel_time_h(from_charge: float, to_charge: float = 0.98) -> float:
    return max(0.0, to_charge - from_charge) / SNORKEL_RATE


@dataclass
class Patrol:
    """Steady-state transit cycle: run submerged from ``high`` to ``low`` charge, then snorkel back."""

    speed_kts: float
    low: float = AI_SNORKEL_BELOW
    high: float = 0.98

    @property
    def submerged_h(self) -> float:
        return endurance_h(self.speed_kts, self.high, self.low)

    @property
    def snorkel_h(self) -> float:
        return snorkel_time_h(self.low, self.high)

    @property
    def indiscretion_ratio(self) -> float:
        """Fraction of time spent snorkeling (noisy, mast exposed)."""
        return self.snorkel_h / (self.snorkel_h + self.submerged_h)

    @property
    def sustained_speed(self) -> float:
        """Average speed of advance over a full cycle (snorkeling at up to 8 kts)."""
        s_snork = min(self.speed_kts, SNORKEL_MAX_SPEED)
        total = self.submerged_h + self.snorkel_h
        return (self.speed_kts * self.submerged_h + s_snork * self.snorkel_h) / total


def endurance_table(speeds: list[float] | None = None) -> list[dict]:
    speeds = speeds or [2, 3, 4, 5, 6, 8, 10, 12, 15, 20]
    rows = []
    for v in speeds:
        p = Patrol(v)
        rows.append({"speed_kts": v, "drain_pct_h": drain(v) * 100, "endurance_h": endurance_h(v),
                     "range_nm": submerged_range_nm(v), "indiscretion_pct": p.indiscretion_ratio * 100,
                     "sustained_kts": p.sustained_speed})
    return rows


__all__ = ["drain", "endurance_h", "submerged_range_nm", "best_range_speed", "snorkel_time_h", "Patrol",
           "endurance_table", "SNORKEL_RATE", "SURFACE_RATE", "SNORKEL_MAX_SPEED", "AI_SNORKEL_BELOW"]
