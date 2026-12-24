"""Échiquier Toolkit — analysis and simulation tools for *Échiquier: Theaters of Operations*.

Modules
-------
db           the equipment database (sensors, weapons, platforms) extracted from the game
geo          geodesy (great circle, bearings, radar horizon)
rng          bit-exact port of the game's mulberry32 generator
environment  weather, sea state, ocean layer, theaters
units        unit state and per-unit physics (heights, acoustic noise, speed limits)
sensors      radar / ESM / IRST / visual / sonar / MAD detection and jamming
engagement   launch envelopes, guidance, Pk, countermeasures, salvos, damage
salvo        Monte-Carlo anti-ship raids vs layered naval air defense
bvr          Monte-Carlo beyond-visual-range air combat
tma          bearings-only target motion analysis (passive tracking)
subs         diesel-electric submarine battery / snorkel endurance
savefile     reading .echiquier saved games, after-action reports
"""
from __future__ import annotations

__version__ = "1.1.0"
GAME_VERSION = "1.2"

from .db import Database, UnknownKeyError, get_db  # noqa: E402
from .environment import THEATERS, Environment  # noqa: E402
from .rng import Rng  # noqa: E402
from .units import UnitState  # noqa: E402

__all__ = ["Database", "UnknownKeyError", "get_db", "Environment", "THEATERS", "Rng", "UnitState",
           "__version__", "GAME_VERSION"]
