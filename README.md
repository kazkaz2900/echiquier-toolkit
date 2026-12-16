# Échiquier Toolkit

**Analysis and simulation toolkit for *Échiquier: Theaters of Operations*, a modern naval, air and land wargame.**

[![CI](https://github.com/kazkaz2900/echiquier-toolkit/actions/workflows/ci.yml/badge.svg)](https://github.com/kazkaz2900/echiquier-toolkit/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.9%E2%80%933.14-blue)
![Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**Get the game:** [Échiquier: Theaters of Operations on itch.io](https://kazkaz2900.itch.io/echiquier-theaters-of-operations)

*[Version française](README.fr.md)*

The toolkit brings the game's combat model to Python. It covers:

* sensors: radar, ESM, IRST and sonar;
* jamming, launch envelopes, missile energy and Pk;
* damage control;
* submarine batteries.

It also adds tools the game does not have:

* a searchable equipment database;
* range calculators;
* Monte-Carlo simulators for missile raids and beyond-visual-range air combat;
* a real bearings-only TMA solver;
* after-action reports built from your saved games.

Parity tests run the game's own JavaScript and check that the port gives the same results, down to the
same sequence of random draws.

```
$ echiquier salvo --ships FREMM --raid P800:8 --runs 500
8× P-800 Oniks (SS-N-26) from 000°  →  FREMM  ·  500 runs, seed 1

ship                       P(sunk)  95% CI       P(out of action)  mean damage  mean hits
─────────────────────────  ───────  ───────────  ────────────────  ───────────  ─────────
FREMM frigate (Aquitaine)    0.068  0.049–0.094             0.232        0.283      0.806

per run: 8.0 launched · 6.88 intercepted · 1.10 leakers · 0.81 hits · 0.30 decoyed/missed · 0.02 lost · 1.0 decoy salvos · first detection at 73.9 nm

interceptor  fired/run  kills/run  realized Pk
───────────  ─────────  ─────────  ───────────
Aster 15          7.12       3.19         0.45
Aster 30 B1          8       3.69         0.46

Hits per run:
   0  ██████████████████████████████  49.8 %
   1  ████████████████▉               28.2 %
   2  ████████▍                       14.0 %
   3  ████▌                            7.6 %
   4  ▏                                0.4 %
```

## Contents

- [Features](#features)
- [Install](#install)
- [Command-line tour](#command-line-tour)
- [Python API](#python-api)
- [Faithful to the game](#faithful-to-the-game)
- [Project layout](#project-layout)
- [Limits](#limits)
- [Contributing](#contributing) · [License](#license)

## Features

| Module | What it does |
|---|---|
| `echiquier.db` | Database of 78 platforms, 91 weapons and 101 sensors, with English and French names. Lookup suggests close matches for typos. It also gives derived values: combat radius, endurance, fire-control channels, loadouts. |
| `echiquier.sensors` | Ports `detectOne` from the game: radar with horizon, look-down, sea clutter and stealth; stand-off and self-protection jamming with burn-through; ESM, visual, IRST, MAD; passive and active sonar with thermocline, ambient noise, cavitation, convergence zones and counter-detection. Also deterministic range calculators. |
| `echiquier.engagement` | Launch envelope (aspect, altitude, doctrine), guidance rules, weapon choice, salvo size, missile energy, Pk breakdown, countermeasures, damage control. |
| `echiquier.salvo` | Monte-Carlo anti-ship raids against a naval group with layered air defense: multi-axis waves, formations, EMCON, fire-control channel saturation, decoys, damage control. Results come with Wilson 95 % intervals. |
| `echiquier.bvr` | Monte-Carlo beyond-visual-range combat between two flights. AEW and jammer support, EMCON with ESM-only cueing, ROE, crank, drag and beam maneuvers, missile energy. |
| `echiquier.tma` | Bearings-only target motion analysis: Levenberg-Marquardt maximum likelihood with covariance, cross-fix, Ekelund range, and the game's own simplified model for comparison. |
| `echiquier.subs` | Diesel submarine battery: endurance, best-range speed, snorkel time, indiscretion ratio. |
| `echiquier.savefile` | Reads `.echiquier` saved games: after-action report in Markdown or JSON, scoreboard, losses, munitions expended, diff between two saves, unit table as CSV. |
| `echiquier.rng` | Bit-exact port of the game's mulberry32 generator. |

The equations are written out in [docs/models.md](docs/models.md). The database is browsable in
[docs/database/](docs/database/README.md).

## Install

You need Python 3.9 or later. There are no dependencies.

```bash
pip install git+https://github.com/kazkaz2900/echiquier-toolkit
```

To work on the code from a clone instead:

```bash
git clone https://github.com/kazkaz2900/echiquier-toolkit && cd echiquier-toolkit
pip install -e .
python -m unittest discover -s tests -t .
```

Without installing anything, `PYTHONPATH=src python -m echiquier ...` also works from the clone.

## Command-line tour

```bash
echiquier info                                   # database summary
echiquier db list platforms --type ship --sort=-pts
echiquier db list weapons --cls SAM -f csv > sams.csv
echiquier db show RAFALE-M
echiquier db compare METEOR AIM-120D R-77-1
echiquier db search aster                        # English and French names
echiquier db export out/ -f json                 # platforms / weapons / sensors tables
```

**A platform's sheet:**

```
$ echiquier db show RAFALE-M
Rafale M F4  [RAFALE-M]
Fighter · air · nation FR · 110 pts
speeds: loiter 340 kts, cruise 480 kts, mil 600 kts, ab 1030 kts
RCS m² 1 · damage points 22 · ceiling ft 50000 · climb ft/min 32000 · turn °/s 11 · agility 0.8 · self-protection jammer 0.78 · fuel kg 6700
combat radius ≈ 585 nm · endurance 3.0 h cruise / 4.5 h loiter / 29 min afterburner

Sensors:
  - RBE2-AA AESA (radar, 75 nm, 8 FC channels)
  - SPECTRA (electronic warfare) (esm, 150 nm)
  - OSF (IRST/TV) (irst, 40 nm)
  - Visual observation (visual, 14 nm)
Loadouts:
  - AAW     Air superiority — 4× Meteor + 2× MICA IR  [AAW, 45 min to rearm]
  ...
```

**Radar against a jammed fighter:**

```
$ echiquier radar --target SU-35S --jam-distance 40
Arleigh Burke Flt IIA destroyer (sensor height 110 ft) vs Su-35S Flanker-E @ 25000 ft (air)

radar  name                rcs_m2  f_rcs  nominal_nm  after_env_nm  horizon_nm  detect_nm  certain_nm  burn_through_nm
─────  ──────────────────  ──────  ─────  ──────────  ────────────  ──────────  ─────────  ──────────  ───────────────
SPY1D  AN/SPY-1D(V) Aegis  3         0.9       154.0         154.0       207.4       88.1        74.9  —

SPY1D: stand-off jamming x0.57 beyond 46.2 nm
```

Other targets: `--target HARPOON` (sea-skimmer, horizon-limited), `--rcs 0.005` (any stealth aircraft),
`--target KILO --alt -50 --sea 5` (periscope in clutter). Add `--spj` for self-protection jamming.

**Sonar against a submarine:**

```
$ echiquier sonar --observer FREMM --target KILO --speed 6
FREMM frigate (Aquitaine) (15 kts) vs Improved Kilo submarine (636.3) (6 kts, 300 ft deep) · sea 3 · water 3000 m · layer 330 ft

sonar    kind  target_noise  direct_path_nm  figure_of_merit_nm  across_layer  convergence_zones  active_nm  ping_heard_at_nm
───────  ────  ────────────  ──────────────  ──────────────────  ────────────  ─────────────────  ─────────  ────────────────
UMS4110  hull           0.3             2.5                 2.5  no            —                       18.2              37.4
CAPTAS   vds            0.3             5.9                 5.9  no            —                       31.9              65.5
```

Try `--target VIRGINIA --speed 25` (cavitating: convergence zones appear), `--theater baltique --water-depth 60`
or `--snorkel`.

**Launch envelopes and Pk:**

```
$ echiquier envelope R-77-1 --alts 15000 35000
R-77-1 (AA-12B) — max launch range vs aircraft (doctrine 'normal', agile target)
energy: full speed 2200 kts up to 35 % of range, then decays to 30 % · end speed at max range 880 kts · time to 55 nm 121 s

aspect_deg  R@15k ft  R@35k ft
──────────  ────────  ────────
         0      32.7      44.3
        30      30.8      41.6
        60      25.4      34.3
        90      18.0      24.4
...
$ echiquier pk AIM-120D --target SU-35S          # by crew, shot range and evasion
```

**Monte-Carlo simulations:**

```bash
# a two-axis raid on a three-ship group
echiquier salvo --ships DDG51,FREMM,FREMM --formation circle --raid P800:8 --raid 3M54:8::90 --runs 500
# the event log of one run
echiquier salvo --ships STEREG --raid HARPOON:8 --runs 1 --trace
```

```
$ echiquier bvr --blue RAFALE-M:2 --red SU-35S:2 --runs 300
2× Rafale M F4 vs 2× Su-35S Flanker-E · 120 nm · ROE tight · 300 runs, seed 1

P(blue wins) 0.727 · P(red wins) 0.187 · P(draw) 0.087 · exchange ratio 1.70 red lost per blue lost

side  aircraft  lost/run  damaged/run  missiles/run                              realized Pk  first shot nm  P(shoots first)
────  ────────  ────────  ───────────  ────────────────────────────────────────  ───────────  ─────────────  ───────────────
blue  RAFALE-M      0.74         0.02  MBDA Meteor 6.69, MICA IR 0.61                   0.24          60.75                1
red   SU-35S        1.26         0.51  R-73M (AA-11) 0.21, R-77-1 (AA-12B) 4.48         0.16          40.47                0
```

Options include `--blue-support E-2D EA-18G`, `--blue-emcon` (radar silent, ESM cueing),
`--blue-prof elite`, `--roe free` and `--eng-range nez`. Add `--json` to get machine-readable results.

**Target motion analysis:**

```
$ echiquier tma
61 bearings over 30 min, σ = 1° · bearing rate +0.54°/min
solution: course 207.8° · speed 9.5 kts · range now 4.5 nm
position error (1σ at start): 1.68 × 0.07 nm, major axis 040° · CEP 1.03 nm
residual RMS 0.91° · 7 iterations
truth:    course 200.0° · speed 8.0 kts · range now 6.0 nm · start position error 0.62 nm
in-game model for comparison: solution quality 1.00, uncertainty 0.7 nm
```

`echiquier tma --turn 0` shows why the observer has to maneuver. `echiquier tma --csv bearings.csv` solves
your own bearings: a CSV with columns `t,ox,oy,brg[,sigma]`, in seconds, nm and degrees.

**After-action reports from your saved games:**

```bash
echiquier aar "$HOME/Documents/Échiquier — Saved games/my game.echiquier" > report.md
echiquier aar later.echiquier --compare earlier.echiquier     # what happened in between
echiquier aar my.echiquier --units -f csv > units.csv           # every live unit, for a spreadsheet
```

The repository includes a synthetic example: `echiquier aar examples/sample.echiquier`.

The full reference is in [docs/cli.md](docs/cli.md).

## Python API

```python
from echiquier import Environment, UnitState, get_db
from echiquier.sensors import radar_range, sonar_ranges
from echiquier.salvo import RaidSpec, SalvoScenario, ShipSpec, run_salvo

db = get_db()
print(db.weapon("ASTER30").rng, [p.key for p in db.carriers_of("ASTER30")])

r = radar_range("SPY1D", UnitState.missile("HARPOON", alt=25), UnitState.of("DDG51"))
print(f"Harpoon detected at {r.effective:.1f} nm ({r.notes})")

env = Environment.for_theater("giuk", sea=5)
s = sonar_ranges("CAPTAS", UnitState.of("FREMM", spd=8), UnitState.of("VIRGINIA", spd=20), env)
print(s.direct_path, s.convergence_zones)

rep = run_salvo(SalvoScenario(ships=[ShipSpec("FDI")], raids=[RaidSpec("ZIRCON", 4)]), runs=500, seed=1)
print(rep.p_kill(0), rep.ci95(rep.p_kill(0)))
```

The [`examples/`](examples) folder has longer scripts:

* `anti_ship_matrix.py`: ships × missiles;
* `sonar_barrier.py`: detection range against Kilo speed and sea state;
* `tma_demo.py`: why the observer must turn;
* `bvr_duel.py`: crews, AEW and EMCON;
* `database_queries.py`.

## Faithful to the game

The game is a JavaScript simulation. `tools/gen_parity.sh` loads the game's own `util.js`, `db.js` and
`sim.js` into JavaScriptCore (built into macOS) or Node.js, with stubs for the map and the UI. It records
reference results in [`tests/fixtures/parity.json`](tests/fixtures/parity.json).

[`tests/test_parity.py`](tests/test_parity.py) checks the Python port against those results:

* geodesy;
* the random generator, bit for bit;
* the physics of 46 platforms (speeds, acoustic noise, cavitation, sea-state limits, damage);
* 1 590 launch envelopes;
* 32 kill probabilities;
* 53 detection sequences of 40 sweeps each, with the same seeds. These cover radar, ESM, visual, IRST,
  passive and active sonar, convergence zones and MAD.

A single random draw made in a different order fails the test.

```bash
tools/extract_db.sh  "/Applications/Echiquier Theaters of Operations.app"   # refresh the database
tools/gen_parity.sh  "/Applications/Echiquier Theaters of Operations.app"   # refresh the fixtures
python tools/gen_docs.py                                                     # refresh docs/database
```

## Project layout

```
src/echiquier/        the package (pure Python, no dependencies)
  data/database.json  equipment database extracted from the game
tests/                unittest suite (also runs under pytest)
  fixtures/           reference results recorded from the game's code
tools/                database extraction, parity fixtures, docs and sample generators
examples/             example scripts and synthetic saved games
docs/                 models, CLI reference, save format, database pages
```

## Limits

* The toolkit contains neither the game nor any of its assets (map, 3D models, scenarios, campaign,
  interface). You need [the game itself](https://kazkaz2900.itch.io/echiquier-theaters-of-operations) to play.
* The database values and rules are those of the game. They are tuned for gameplay, drawn from open
  sources, and simplified. They are **not** real-world performance data.
* The Monte-Carlo engines run the game's rules in a reduced world: flat sea, no terrain, one
  engagement. They are good at comparing options, not at predicting real engagements.

## Contributing

Bug reports and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md). Rule changes must keep
the parity tests passing.

## License

[MIT](LICENSE). *Échiquier: Theaters of Operations* itself is not covered by this license.
