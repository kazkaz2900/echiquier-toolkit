"""Bearings-only TMA: why the observer has to turn.

Same target, same noise; the observer either holds course or turns 70° after 15 minutes.
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from echiquier import tma

target = (12 * math.sin(math.radians(40)), 12 * math.cos(math.radians(40)))  # 12 nm, bearing 040
for turn in (0, 30, 70, 120):
    legs = [tma.Leg(0, 6, 900), tma.Leg(turn, 6, 900)]
    obs = tma.simulate(target, target_course=200, target_speed=8, observer_legs=legs, sigma=1.0, seed=3)
    sol = tma.solve(obs)
    if not sol.observable or sol.speed > 200:
        print(f"turn {turn:>3}°: not observable (range unknown)")
        continue
    err = math.hypot(sol.x0 - target[0], sol.y0 - target[1])
    print(f"turn {turn:>3}°: course {sol.course:5.1f}° speed {sol.speed:4.1f} kts · "
          f"position error {err:4.2f} nm · CEP {sol.cep():4.2f} nm")
print("truth:    course 200.0° speed  8.0 kts")
