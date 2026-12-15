"""Environment: weather, sea state, ocean layer, day/night, terrain masking, theaters."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Callable

from .geo import is_night as _is_night, js_round

# Significant wave height (m) per sea state 0..9, used by the sea-keeping speed cap.
SEA_HS = [0, 0.05, 0.3, 0.9, 1.9, 3.25, 5, 7.5, 11.5, 16]
# (wave height / hull length) → fraction of max speed a ship can keep.
SEA_SLOW = [(0.025, 1.0), (0.04, 0.78), (0.055, 0.55), (0.08, 0.35), (0.12, 0.22)]


@dataclass(frozen=True)
class Theater:
    id: str
    name: str
    thermocline_ft: float
    opponent: str
    note: str = ""


THEATERS: dict[str, Theater] = {t.id: t for t in [
    Theater("altheia", "Altheia — Varkonia (fictional)", 330, "Varkonia", "Fictional Mediterranean-like theater"),
    Theater("baltique", "Baltic", 150, "Eastern Federation", "Shallow, cluttered sea"),
    Theater("ormuz", "Gulf and Strait of Hormuz", 100, "Zagros Republic", "Very shallow gulf, hot surface layer"),
    Theater("capnord", "North Cape — Barents", 260, "Eastern Federation", "Arctic, deep water off the shelf"),
    Theater("taiwan", "Taiwan Strait", 400, "Continental Republic", "Shallow strait, deep Pacific to the east"),
    Theater("mernoire", "Black Sea", 150, "Eastern Federation", "Enclosed sea"),
    Theater("coree", "Korea — Sea of Japan", 150, "Northern Republic", ""),
    Theater("giuk", "North Atlantic — GIUK gap", 200, "Boreal Federation", "Deep water: convergence zones"),
    Theater("merrouge", "Red Sea — Bab-el-Mandeb", 80, "Strait Alliance", "Warm, shallow surface layer"),
]}


LosFn = Callable[[Any, float, Any, float], bool]


@dataclass
class Environment:
    """Conditions shared by every detection and engagement calculation.

    ``los`` lets you plug a terrain model: ``los(observer, h_obs_ft, target, d_nm) -> bool``.
    Without one, the line of sight is open (blue water), which is what the game computes
    when the path does not cross land.
    """

    sea: float = 3  # sea state 0-9
    clouds: float = 0.3  # cloud cover 0-1
    thermocline_ft: float = 330  # layer depth (ft)
    water_depth_m: float = 3000.0  # default water depth under units (m)
    night: bool | None = None  # force day/night; None = computed from time_utc and longitude
    time_utc: float = 12 * 3600.0  # simulation clock (s) used for day/night
    los: LosFn | None = field(default=None, repr=False)

    @classmethod
    def for_theater(cls, theater: str, **kw: Any) -> "Environment":
        t = THEATERS[theater]
        return cls(thermocline_ft=t.thermocline_ft, **kw)

    def is_night(self, lon: float) -> bool:
        if self.night is not None:
            return self.night
        return _is_night(self.time_utc, lon)

    def with_(self, **kw: Any) -> "Environment":
        return replace(self, **kw)

    @property
    def wave_height_m(self) -> float:
        return SEA_HS[max(0, min(9, js_round(self.sea)))]


def sea_state_speed_factor(sea: float, length_m: float) -> float:
    """Fraction of max speed a hull of ``length_m`` keeps at a sea state (1.0 = unrestricted)."""
    r = SEA_HS[max(0, min(9, js_round(sea)))] / length_m
    if r <= SEA_SLOW[0][0]:
        return 1.0
    f = SEA_SLOW[-1][1]
    for i in range(1, len(SEA_SLOW)):
        if r <= SEA_SLOW[i][0]:
            a, fa = SEA_SLOW[i - 1]
            b, fb = SEA_SLOW[i]
            f = fa + (fb - fa) * (r - a) / (b - a)
            break
    return f


__all__ = ["Environment", "Theater", "THEATERS", "SEA_HS", "SEA_SLOW", "sea_state_speed_factor"]
