"""Rafale M (Meteor) vs Su-35S (R-77-1): effect of crew proficiency and of an AEW aircraft."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from echiquier.bvr import BVRScenario, FlightSpec, SupportSpec, run_bvr

for label, blue_prof, support in (("regular crews", "regular", []),
                                  ("veteran Rafale crews", "veteran", []),
                                  ("regular + E-2D", "regular", [SupportSpec("E-2D")]),
                                  ("Rafales in EMCON + E-2D", "regular", [SupportSpec("E-2D")])):
    blue = FlightSpec("RAFALE-M", 2, prof=blue_prof, radar="EMCON" not in label)
    sc = BVRScenario(blue, FlightSpec("SU-35S", 2), blue_support=support)
    s = run_bvr(sc, runs=150, seed=7).summary()
    print(f"{label:<26} P(blue wins) {s['p_blue_win']:.2f} · P(red wins) {s['p_red_win']:.2f} · "
          f"exchange ratio {s['exchange_ratio']:.2f}")
