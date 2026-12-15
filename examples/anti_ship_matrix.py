"""Subsonic, supersonic, hypersonic: which raid gets through which air defense?

P(at least one hit) for single ships against an 8-missile raid (4 for Tsirkon), 100 runs each.
Run from the repository root:  python examples/anti_ship_matrix.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))  # run without installing

from echiquier import get_db
from echiquier.salvo import RaidSpec, SalvoScenario, ShipSpec, run_salvo

SHIPS = ["DDG51", "FREMM", "STEREG"]
RAIDS = [("HARPOON", 8), ("NSM", 8), ("P800", 8), ("ZIRCON", 4)]
db = get_db()

print(f"{'':<10}" + "".join(f"{f'{n}× {w}':>24}" for w, n in RAIDS))
for ship in SHIPS:
    cells = []
    for w, n in RAIDS:
        rep = run_salvo(SalvoScenario(ships=[ShipSpec(ship)], raids=[RaidSpec(w, n, spread=30)]), runs=100, seed=3)
        p_hit = sum(1 for r in rep.runs if r.ship_hits[0] > 0) / rep.n
        cells.append(f"hit {p_hit:.2f} / sunk {rep.p_kill(0):.2f}")
    print(f"{ship:<10}" + "".join(f"{c:>24}" for c in cells))
