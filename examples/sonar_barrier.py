"""Where should a frigate stand to catch a Kilo crossing a barrier?

Passive detection range of FREMM sonars against a Kilo-class submarine as a function of the
submarine's speed and of the sea state, in deep water and in the shallow Baltic.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from echiquier import Environment
from echiquier.sensors import sonar_ranges
from echiquier.units import UnitState

frigate = UnitState.of("FREMM", spd=8)
for label, env in (("deep water, sea 2", Environment(sea=2)),
                   ("deep water, sea 5", Environment(sea=5)),
                   ("Baltic, 60 m, sea 3", Environment.for_theater("baltique", sea=3, water_depth_m=60))):
    print(f"\n{label}")
    print(f"  {'Kilo speed':>10}  {'hull (nm)':>9}  {'CAPTAS-4 (nm)':>13}")
    for v in (2, 4, 6, 8, 12):
        kilo = UnitState.of("KILO", spd=v)
        hull = sonar_ranges("UMS4110", frigate, kilo, env).direct_path
        vds = sonar_ranges("CAPTAS", frigate, kilo, env).direct_path
        print(f"  {v:>7} kts  {hull:>9.1f}  {vds:>13.1f}")
