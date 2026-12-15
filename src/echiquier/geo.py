"""Geodesy and small math helpers, ported 1:1 from the game's ``util.js``.

All distances are in nautical miles, angles in degrees, heights in feet.
"""
from __future__ import annotations

import math

D2R = math.pi / 180.0
R2D = 180.0 / math.pi
R_NM = 3440.065  # Earth radius in nautical miles
FT_PER_M = 3.28084
NM_PER_KM = 1 / 1.852


def clamp(v: float, a: float, b: float) -> float:
    return a if v < a else b if v > b else v


def js_round(x: float) -> int:
    """JavaScript ``Math.round`` (halves round up), unlike Python's banker's rounding."""
    return math.floor(x + 0.5)


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def smooth(e0: float, e1: float, x: float) -> float:
    t = clamp((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def norm_deg(d: float) -> float:
    """Normalize an angle to [0, 360)."""
    d = math.fmod(d, 360.0)
    return d + 360.0 if d < 0 else d


def ang_diff(frm: float, to: float) -> float:
    """Signed smallest angle from ``frm`` to ``to``, in (-180, 180]."""
    d = norm_deg(to - frm)
    return d - 360.0 if d > 180 else d


def dist_nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle (haversine) distance in nautical miles."""
    p1, p2 = lat1 * D2R, lat2 * D2R
    dp, dl = p2 - p1, (lon2 - lon1) * D2R
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R_NM * math.asin(min(1.0, math.sqrt(a)))


def fdist(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Fast local-plane distance used everywhere by the simulation (good below ~300 nm)."""
    dy = (lat2 - lat1) * 60
    dx = (lon2 - lon1) * 60 * math.cos((lat1 + lat2) * 0.5 * D2R)
    return math.sqrt(dx * dx + dy * dy)


def bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Initial true bearing from point 1 to point 2, degrees [0, 360)."""
    p1, p2, dl = lat1 * D2R, lat2 * D2R, (lon2 - lon1) * D2R
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return norm_deg(math.atan2(y, x) * R2D)


def dest_point(lat: float, lon: float, brg: float, d: float) -> tuple[float, float]:
    """Point reached from (lat, lon) after ``d`` nm on initial bearing ``brg``."""
    dr, b, p1, l1 = d / R_NM, brg * D2R, lat * D2R, lon * D2R
    p2 = math.asin(math.sin(p1) * math.cos(dr) + math.cos(p1) * math.sin(dr) * math.cos(b))
    l2 = l1 + math.atan2(math.sin(b) * math.sin(dr) * math.cos(p1), math.cos(dr) - math.sin(p1) * math.sin(p2))
    return p2 * R2D, l2 * R2D


def horizon_nm(h1_ft: float, h2_ft: float) -> float:
    """Radar horizon between two antennas/targets (4/3 Earth model): 1.23 (sqrt h1 + sqrt h2)."""
    return 1.23 * (math.sqrt(max(0.0, h1_ft)) + math.sqrt(max(0.0, h2_ft)))


def is_night(t_utc: float, lon: float) -> bool:
    """The game's day/night test: local solar hour from UTC seconds and longitude."""
    h = (((t_utc / 3600.0) % 24) + lon / 15.0 + 48) % 24
    return h < 6.2 or h > 18.8


# ---------------------------------------------------------------- local tangent plane
# The Monte-Carlo engines work in a flat x (east) / y (north) frame in nautical miles,
# which is exactly what ``fdist`` assumes.

def xy_bearing(x1: float, y1: float, x2: float, y2: float) -> float:
    return norm_deg(math.atan2(x2 - x1, y2 - y1) * R2D)


def xy_dist(x1: float, y1: float, x2: float, y2: float) -> float:
    return math.hypot(x2 - x1, y2 - y1)


def xy_move(x: float, y: float, brg: float, d: float) -> tuple[float, float]:
    b = brg * D2R
    return x + math.sin(b) * d, y + math.cos(b) * d


__all__ = [
    "D2R", "R2D", "R_NM", "FT_PER_M", "NM_PER_KM", "clamp", "js_round", "lerp", "smooth", "norm_deg", "ang_diff",
    "dist_nm", "fdist", "bearing", "dest_point", "horizon_nm", "is_night", "xy_bearing", "xy_dist", "xy_move",
]
