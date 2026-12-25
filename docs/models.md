# The models

This page writes down the rules of *Échiquier: Theaters of Operations* as the toolkit implements them.
Each rule is a port of the game's JavaScript (`sim.js`, `util.js`). Section titles give the original
function names. The parity tests (`tests/test_parity.py`) check the port against the game's own code.

Units: nautical miles (nm), knots (kts), feet (ft) for altitudes and depths, m² for radar cross-sections (RCS),
damage points (dp) for damage, seconds for time.

## Contents

1. [Geometry](#1-geometry)
2. [Random numbers](#2-random-numbers)
3. [Radar (`detectOne`)](#3-radar)
4. [Jamming](#4-jamming)
5. [ESM, visual, IRST, MAD](#5-esm-visual-irst-mad)
6. [Underwater acoustics](#6-underwater-acoustics)
7. [Track fusion and TMA](#7-track-fusion-and-tma)
8. [Weapon release](#8-weapon-release)
9. [Missile flight](#9-missile-flight)
10. [Probability of kill (`resolveImpact`)](#10-probability-of-kill)
11. [Damage](#11-damage)
12. [Sea state and speed](#12-sea-state-and-speed)
13. [Diesel submarines](#13-diesel-submarines)
14. [Crew proficiency](#14-crew-proficiency)
15. [What the Monte-Carlo engines simplify](#15-what-the-monte-carlo-engines-simplify)

---

## 1. Geometry

* Earth radius: 3440.065 nm. Distances are great-circle distances (haversine). The fast `fdist` used
  in the sensor loop is an equirectangular approximation.
* Radar and visual horizon, with heights in feet:

  $$d_h = 1.23\,(\sqrt{h_1} + \sqrt{h_2})$$

* Sensor height (`sensH`):
  * aircraft: their altitude;
  * ships: mast height (80 ft by default);
  * submarines: 12 ft at periscope depth (above −70 ft), otherwise no line of sight at all;
  * ground units: terrain elevation plus mast height.
* Target height (`tgtH`):
  * aircraft and missiles: their altitude, at least 5 ft;
  * ships: 0.7 × mast height;
  * submarines at periscope depth: 8 ft.
* Night is from 18:48 to 06:12 local solar time, where local hour = UTC hour + longitude/15.

## 2. Random numbers

The game draws every random number from **mulberry32**. The toolkit's `Rng` is a bit-exact port, so a
seeded Python run reproduces a seeded game computation draw for draw. JavaScript's `Math.round` rounds
halves up, so the port uses `js_round` = ⌊x + ½⌋ rather than Python's banker's rounding.

## 3. Radar

Range against a target of cross-section σ:

$$R = R_{5\,m^2} \cdot \mathrm{clamp}\left((\sigma/5)^{1/4},\; 0.1,\; 2\right)$$

* VHF/UHF radars (`low`) have a floor factor of 0.5: stealth shaping helps less against them.
* σ comes from the database. Missiles default to 0.1 m². Ships default to 1000 m².
* An aircraft's σ is multiplied by its loadout's `rcs` (external stores).
* A periscope is 0.3 m²; a snorkel is 3 m².
* Ground units count for 10 % of their σ and are multiplied by a concealment factor (§5).

Environmental multipliers:

| Case | Factor |
|---|---|
| Airborne radar, air target below 3000 ft (look-down) | `ld` of the radar (0.8 by default) |
| Surface target below 3000 m² | 1 − 0.05 · sea state |
| Periscope / snorkel | max(0.25, 1 − 0.13 · sea state) |
| Sea-skimming missile (below 100 ft) | 1 − 0.04 · sea state |

When a radar can be detected:

* It sees nothing beyond R or beyond the horizon.
* Between 0.85 R and R, each sweep detects with probability ½.
* A periscope is raised intermittently: each sweep sees it with probability 0.45, or always when snorkeling.
* The radar must search the target's domain (air, surface or land); a surface-search radar does not see aircraft.

Classification:

* An aircraft is classified by a fire-control radar (`fc`) under 40 nm.
* A ship is classified under 25 nm.
* A missile is classified under 30 nm.
* Position uncertainty is 0.05 + 0.004 d.

## 4. Jamming

A jammer of range J at distance $d_j$ from a radar degrades it by:

$$f = 0.35 + 0.5\,\frac{d_j}{J}$$

The jamming only applies when the radar is inside J and within the horizon. Several jammers combine
as $g = \max(0.25,\; 0.9\min(g, f))$.

**Main lobe.** The full factor applies only within ±12° of the jammer's bearing. Elsewhere only side
lobes get through:

$$f_{side} = 1 - 0.4\,(1 - f)$$

**Burn-through.** Within 0.3 R of the radar, the target is no longer jammed.

**Self-protection jammer.** A target that jams the radar itself shows, beyond 0.3 R, only as a strobe:

* bearing only, with a ±1.5° error;
* range uncertainty of 0.35 d + 0.3.

**When jammers emit.** Jammers only switch on when an enemy military radar is within their range. They
then become emitters themselves, and ESM can hear them at up to twice that range.

## 5. ESM, visual, IRST, MAD

**ESM (`esm`).** ESM hears an emitter out to:

$$\min\left(R_{ESM},\; 1.5\,R_{emitter} + 15\right)$$

The emitter must also be within the horizon. ESM gives a bearing only:

| Receiver | Bearing error |
|---|---|
| Radar warning receivers (range ≤ 70 nm) | ±10° |
| Submarines | ±4° |
| Shore sites | ±1.5° |
| Others | ±2° |

A military emitter is identified (class 3).

**Visual.** Visual range is the sensor range, adjusted by these multipliers:

* aircraft: × (1 − 0.5 · clouds);
* at night: × 0.3, or × 0.85 for electro-optical/IR systems;
* ships: × 1.2, or × 1.6 above 10 000 m²;
* missiles: × 0.35;
* land: × 0.6 × concealment.

Identification happens within half the range.

**IRST.** IRST range is range × (1 − 0.5 · clouds), with these multipliers:

* × 1.7 if the target uses afterburner or is maneuvering defensively;
* × 0.6 against missiles.

**MAD.** MAD only works from an aircraft below 1000 ft. The slant distance to the submarine must be
within the sensor range (0.5 nm).

**Concealment of ground units (`hideF`).**

* Against radar: forest 0.55, urban 0.6, rock 0.8. Then × 1.2 if moving, × 0.55 if stationary.
* Against the eye: forest 0.45, urban 0.55, rock 0.75, crops 0.85, grass 0.95. Then × 1.3 if moving, × 0.85 if stationary.
* × 0.7 when dug in (stationary more than 15 min).

## 6. Underwater acoustics

**Radiated noise (`noiseOf`).** A ship's noise is $n\,(1 + (v/20)^2)$. A submarine's is
$n\,(1 + (v/10)^2)$, adjusted as follows:

* Cavitation begins at 6 kts + depth/90. The quietest boats (n ≤ 0.25) start 3 kts later.
* Above that speed, noise × (2 + (v − v_cav)/5).
* At the surface: noise × 2.
* Snorkeling: noise × 4.

**Passive range.**

$$R_{raw} = P \cdot N^{0.8} \cdot own \cdot layer \cdot amb$$

| Term | Value |
|---|---|
| P | sonar figure of merit (`pas`) |
| own (own-ship noise) | ship: 0.8 above 12 kts, 0.55 above 18 kts. Submarine: 0.7 above 8 kts, 0.35 above 15 kts |
| layer | ×0.5 when listening across the thermocline. Variable-depth sonars always pick the right side. Ignored when the water is not deep enough for a layer |
| amb (ambient) | max(0.4, 1 − sea/12) × (0.7 in water under 200 m, 0.5 under 60 m) |

**Shadow-zone cap.** The direct-path range is $R_{raw}$ capped by sonar kind:

* hull sonar: 20 nm (30 nm on a submarine);
* towed array: 35 nm;
* variable-depth sonar (VDS): 30 nm;
* dipping sonar: 12 nm;
* sonobuoy: 10 nm.

**Detection probability.** Let x = d / R. Detection is:

* certain for x ≤ 0.75;
* drawn with probability 1.6 (1 − x) up to x = 1.

A track already held is kept with probability 0.9 up to x = 1, then 2.5 (1.2 − x) up to x = 1.2.

**Convergence zones.** In deep water (over 1800 m), towed arrays, VDS and submarines can re-acquire a
noisy target at 32 ± 3 nm and 64 ± 4 nm. This requires $R_{raw}$ ≥ 0.6 × zone distance, and succeeds with
probability 0.6 per sweep. Range is then only known to within the zone's width.

**Active sonar.** Active range is:

$$R_a = A \cdot layer \cdot (0.5\ \text{very shallow},\ 0.65\ \text{shallow}) \cdot (1 - 0.03\,sea)$$

Detection is certain inside 0.8 $R_a$ and has probability 0.6 beyond.

**Counter-detection.** A pinging sonar is heard at up to:

$$2.2\,A \cdot layer \cdot (1 - 0.05\,sea) \cdot shallow$$

**Blind spots.**

* Hull sonars have a 60° blind arc astern (baffles).
* Towed arrays are useless above their maximum tow speed (15 kts by default).
* A ship's hull sonar is useless above 24 kts.

## 7. Track fusion and TMA

**Fusion.** Each side merges all its sensors' detections of a target into one contact:

* the best position fix wins;
* bearing-only lines are kept for analysis.

**Cross-fix.** Two bearing lines at least 20° apart give a cross-fix with uncertainty 0.03 d + 0.25.

**The game's TMA.** A bearings-only solution converges at a rate:

| Observer | Convergence time |
|---|---|
| aircraft | 150 s |
| moving ship or submarine | 8 min |
| slow ship or submarine | 25 min |
| fixed site | 30 min |

Convergence is up to 4× faster under 8 nm. With q the solution quality, the uncertainty is
$d\,(0.35 - 0.27\,q) + 0.3$.

**The toolkit's TMA** (`echiquier.tma`) also includes a real estimator. It is not in the game.

## 8. Weapon release

**Envelope (`inEnvelope`).** For air targets, the maximum range is scaled by target aspect and launcher
altitude:

$$R = R_{max} \cdot \mathrm{clamp}(0.55 + 0.45\cos\alpha,\ 0.25,\ 1) \cdot \mathrm{clamp}(0.55 + h/50000,\ 0.55,\ 1.15)$$

* α is the target's heading relative to the line from target to shooter: 0 when it flies at the shooter.
* The altitude term only applies to aircraft launchers.
* With unknown target motion, the aspect factor is 0.75.

The doctrine `engRange` then multiplies R:

| Doctrine | Factor |
|---|---|
| `max` | 1 |
| `nez` | 0.6 |
| `normal`, agile or unidentified aircraft | 0.7 |
| `normal`, otherwise | 0.85 |

The doctrine factor does not apply against missiles.

**Bombs.** The range is $R_{max} \cdot \mathrm{clamp}(h/30000,\ 0.15,\ 1.2)$.

**Guidance (`guidanceOK`).** Each guidance type needs a certain quality of track:

| Guidance | Needs |
|---|---|
| SARH, command | the shooter's own fire-control track, and a free fire-control channel |
| ARH | uncertainty ≤ 2 nm, age < 30 s, known motion (air targets) |
| IR | uncertainty ≤ 1.5 nm |
| RH, IIR (anti-ship) | uncertainty ≤ seeker range, age < 7 min |
| GPS | land target, uncertainty ≤ 0.6 nm |
| ARM | the target is emitting |

**Choice and salvo size (`pickWeapon`, `salvoFor`).**

The AI scores each weapon that may fire:

| Target | Score |
|---|---|
| missiles | Pk_msl·100 − 0.3·range (−15 for CIWS) |
| aircraft | Pk·100 − 0.05·range (−80 for CIWS) |
| ships | dmg·Pk (+40 for anti-ship missiles) |

Salvo size depends on the target:

* air targets: 2 rounds;
* missiles: 1 round, or 2 under 8 nm;
* ships: ⌈1.05 dp / (best dmg·Pk)⌉, +2 if the target has air defenses, capped at 12.

**Threat priority (`threatAssess`).** A missile is a threat to a ship when its heading is within ±30° of
the bearing to that ship. Escorts defend ships within 40 nm, and engage missiles passing within 25 nm.

## 9. Missile flight

**Energy.** AAMs and SAMs fly at full speed up to a fraction `sus` of their range: 0.5 for SAMs, 0.35
otherwise, and per weapon when the database says so. Beyond that they decelerate linearly to 30 % of
their speed at maximum range:

$$v = v_0 \cdot \max\left(0.3,\ 1 - 0.6\,\frac{f - sus}{1 - sus}\right),\qquad f = \text{distance flown} / R_{max}$$

**Guidance.** Missiles aim at the target's predicted position (lead).

**Flight profiles.**

* `skim`: 25 ft;
* `hilo`: high cruise, dropping to sea-skimming for the terminal leg;
* `dive`: terminal dive;
* `high`: high altitude.

**Countermeasures.**

* An aircraft releases flares or chaff when a missile closes within 2.6 nm.
* A ship fires decoys at a missile within 6 nm. The cloud lasts 25 s.

## 10. Probability of kill

$$P_k = P_{k,0} \cdot prof \cdot \prod m_i$$

$P_{k,0}$ is the weapon's `pk`, or `pkm` against missiles (0.4 · pk if missing).

Against **aircraft**:

| Modifier | Factor |
|---|---|
| target agility a (0.3 by default) | 1 − 0.3 a |
| self-protection jammer vs radar-guided missile | the jammer's factor (e.g. 0.8) |
| missile energy e = v/v₀ < 1 | 1 − (1 − e)(0.35 + 0.75 a) |
| target maneuvering defensively | 0.8 |

Against **missiles**:

| Modifier | Factor |
|---|---|
| target faster than 1200 kts | 0.65 |
| target faster than 3000 kts | 0.3 |
| target below 100 ft | 0.9 |
| stealthy target (σ < 0.1 m²), radar-guided interceptor (game 1.3) | 1 − 0.6 (1 − (σ/0.1)^¼) |

Against **submarines**: × 0.85 if the submarine launched a torpedo decoy.

**Countermeasures** multiply Pk:

| Target | Missile | Factor |
|---|---|---|
| aircraft | IR missile | 0.7 |
| aircraft | imaging IR missile | 0.85 |
| aircraft | SARH missile | 0.7 |
| aircraft | command-guided missile | 0.85 |
| aircraft | ARH missile | 0.75 |
| ship | missile | the ship's `decoys` factor (0.85 by default) |
| ship | imaging IR missile | `decoys` + 0.1 |

**Lost track.** A missile that has lost its track keeps 5 % of its Pk.

**Emitter shutdown (game 1.3).** An anti-radiation missile whose target stops transmitting flies on to the last
measured position. Its Pk is multiplied by the weapon's `mem` (0.75 for the AGM-88E, 0.4 for the Kh-31P).

A site shuts down when a detected and classified anti-radiation missile is less than 25 s away, with this probability:

| Crew | novice | regular | veteran | elite |
|---|---|---|---|---|
| Probability | 0.4 | 0.65 | 0.85 | 0.95 |

It is halved while the site is guiding an interception. The site stays silent for 20 to 60 s after the
predicted impact.

**GPS jamming.** A GPS-guided weapon striking at distance d from a jammer of range G misses with probability
0.15 + 0.4 (1 − d/G).

**Hits.** A hit inflicts dmg × U(0.75, 1.25).

## 11. Damage

**Component kills.** Hits can destroy sensors and weapon mounts, start fires and flooding.

**Above-water hits (game 1.2).** A missile or a bomb that hits a ship takes only 65 % of its damage points
from the hull, while component kills and fires still use the full damage: ships are put out of action more
often than sunk outright. Torpedoes keep their full effect.

**Damage control (`slowTick`)** runs every minute. Each fire adds 0.6 % of the hull's damage points, and
each flooding 0.8 %, both scaled by:

$$big = \mathrm{clamp}\left(\sqrt{1500/dp},\ 0.35,\ 1.2\right)$$

Each minute, one fire is put out with probability 0.15 · dc · (1.6 − big/2), and one flooding is contained
with probability 0.1 · dc · (1.6 − big/2). A ship is lost when damage reaches 100 % while it still burns
or floods.

**Speed loss.** Above 30 % damage, maximum speed falls linearly to −65 % at 100 %.

**Ground units** are aggregated: a battalion counts its main vehicles. A unit is combat-ineffective at
70 % damage.

## 12. Sea state and speed

Significant wave height by sea state 0–9:

0, 0.05, 0.3, 0.9, 1.9, 3.25, 5, 7.5, 11.5, 16 m

A ship is slowed according to the ratio wave height / hull length, at these breakpoints:

| Ratio | ≤ 0.025 | 0.04 | 0.055 | 0.08 | ≥ 0.12 |
|---|---|---|---|---|---|
| Speed factor | 1 | 0.78 | 0.55 | 0.35 | 0.22 |

Speed is never limited below 4 kts. A submarine deeper than 100 ft does not feel the sea.

"Full" throttle is round(0.85 · maximum speed).

## 13. Diesel submarines

Battery drain, in fraction of the full charge per hour:

$$drain(v) = 0.005 + 9.3\times10^{-5}\,v^3$$

* That is about 130 h at 3 kts, 19 h at 8 kts and 80 min at 20 kts.
* The best submerged range is at $v = (0.005 / 1.86\times10^{-4})^{1/3} ≈ 3.0$ kts.

Snorkeling:

* recharges 13 %/h (15 %/h on the surface);
* caps speed at 8 kts;
* makes the boat 4× noisier and exposes a mast to radar.

The AI snorkels below 35 % charge. Below 3 %, the boat crawls at 3 kts.

## 14. Crew proficiency

| | Pk | Reaction (s) | Damage control |
|---|---|---|---|
| novice | 0.85 | 60 | 0.6 |
| regular | 1.00 | 25 | 1.0 |
| veteran | 1.07 | 12 | 1.25 |
| elite | 1.12 | 5 | 1.5 |

## 15. What the Monte-Carlo engines simplify

`salvo` and `bvr` run the rules above in a reduced world:

* flat sea, no terrain;
* one engagement at a time;
* no logistics, no rearming, no orders from the player.

Each engine runs a step every 1 s. Sensor sweeps run every 4 s and the fire-control logic every 2 s, as
in the game. They are meant for **comparisons**: one ship against another, one missile against another,
EMCON or not. They are not a prediction of any real-world engagement. The database values are the game's
own, tuned for gameplay from open sources.
