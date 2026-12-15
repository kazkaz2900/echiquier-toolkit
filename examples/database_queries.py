"""A few things you can ask the equipment database."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from echiquier import get_db

db = get_db()
print(f"{len(db.platforms)} platforms, {len(db.weapons)} weapons, {len(db.sensors)} sensors\n")

print("Longest-range surface-to-air missiles:")
for w in sorted(db.filter_weapons(cls="SAM"), key=lambda w: -w.rng)[:5]:
    print(f"  {w.name:<30} {w.rng:>5g} nm  Pk {w.pk:g}  ({', '.join(p.key for p in db.carriers_of(w.key))})")

print("\nSmallest radar cross-section, fighters:")
for p in sorted(db.filter_platforms(type="air", cat="fighter"), key=lambda p: p.rcs)[:5]:
    print(f"  {p.name:<26} {p.rcs:g} m²")

print("\nShips by fire-control channels (simultaneous SARH/command-guided engagements):")
for p in sorted(db.filter_platforms(type="ship"), key=lambda p: -p.fc_channels):
    if p.fc_channels:
        print(f"  {p.name:<45} {p.fc_channels}")
