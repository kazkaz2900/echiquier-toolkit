# The `.echiquier` saved-game format

A saved game is the JSON document the game writes with `serializeState()`. Manual saves go to
`~/Documents/Échiquier — Saved games/`; the autosave lives in the app's local storage.
`echiquier.savefile.SaveGame` reads version 1 of the format.

Transient fields are removed before saving:

* movement trails (`trail`);
* threat caches (`_thr`, `_thrD`);
* the satellite detection buffer (`_satDet`);
* water-depth caches (`_wd`, `_wdK`);
* a few other caches (`_pass`, `_shotR`).

Times are UNIX seconds (UTC). Positions are decimal degrees. Altitudes are in feet, negative for depth.

## Top level

| Field | Type | Meaning |
|---|---|---|
| `v` | int | format version (1) |
| `app` | `"echiquier"` | signature; anything else is rejected |
| `t`, `t0`, `tEnd` | number | current time, scenario start, scenario end |
| `uid` | int | next unit id counter |
| `player` | string | side id of the human player |
| `weather` | object | `sea` (sea state 0–9), `clouds` (0–1) |
| `scen` | object | scenario: `id`, `name`, `theatre` {`id`, `name`}, optional result `levels` [[score, label], …] |
| `units` | array | live units, see below |
| `weapons` | array | weapons in flight (missiles, torpedoes, shells) |
| `sides` | array | sides, see below |
| `missions` | array | `id`, `name`, `side`, `type`, `sub`, `active`, `units` [ids], optional `doctrine` |
| `events` | array | scripted scenario events |
| `sats`, `satC` | object | satellite passes and coverage |
| `logi` | object | logistics state |
| `msgs` | array | the last 200 messages: `t`, `cat`, `text`, `id`, `lat`, `lon` |
| `dead` | array | destroyed units: `name`, `key`, `side`, `dT` |
| `marks` | array | map marks |
| `scen.theatre.seed` | int | map seed; since 1.3, bit 30 marks a map made by the second-generation terrain generator. Older saves keep their original map |
| `real` | object | since 1.2: simulation level `lvl` (always `pro` in new games, `std` only in older saves), local weather `wx` |
| `mines` | array | since 1.2: minefields |
| `zones` | array | since 1.2: maneuver areas (no-go, hold fire, free fire) |
| `rec` | object | since 1.2, manual saves only: game recorder used by the replay, the debrief and the exports; `t0` start, `ev` events (launches, impacts, losses), tracks |

Message categories (`cat`) used by the after-action report: `alert`, `loss`, `kill`, `msn` (missions),
`sys`, `dmg`. Other categories (`cbt`, `det`, …) are kept but not listed in the key events.

## Unit

| Field | Meaning |
|---|---|
| `id`, `key`, `side`, `name`, `type` | identity; `key` is a platform key of the database, `type` air/ship/sub/gnd/fac/buoy |
| `lat`, `lon`, `alt`, `hdg`, `spd` | kinematics (ft, degrees, knots) |
| `thr`, `dspd`, `desAlt`, `route` | throttle (`loiter cruise mil ab` / `stop creep cruise full flank`), ordered speed and altitude, waypoints [[lat, lon], …] |
| `status` | `active`, `parked` (on deck or on the ground), `queued`, … |
| `dmg`, `fires`, `flood` | damage points taken, fires and floodings in progress |
| `fuel`, `buoys` | fuel (kg), sonobuoys left |
| `sensors` | [{`k` sensor key, `on`, `dead`}] |
| `mounts` | [{`w` weapon key, `n` rounds left, `max`, `next` (reload time), `dead`}] |
| `loadout`, `readyAt` | aircraft configuration and rearm time |
| `host`, `hosted`, `queue` | carrier / airbase relations and launch queue |
| `mission`, `task`, `doctrine` | orders; `doctrine` overrides the side's |
| `cm`, `decoyUsed` | countermeasures left ({`flare`, `chaff`} or {`dcy`}), torpedo decoy launched |
| `_emOff` | since 1.3: time until which the site keeps its radars off after an anti-radiation missile |
| `_isoA` | since 1.3: mission area known by a unit whose datalink is jammed |
| `seabed`, `sonarAct`, `snork`, `bat` | submarine: sea floor depth (ft), active sonar ordered, snorkeling, battery |

## Side

| Field | Meaning |
|---|---|
| `id`, `name`, `color`, `ai`, `playable`, `passive` | identity; passive sides (civilians) are not scored |
| `rel` | relations to other sides: `H` hostile, `N` neutral, `F` friendly |
| `doctrine` | defaults for its units: `wcsAir`, `radar`, `engRange`, `salvoAir`, `evade`, `jam`, `blink` (since 1.3: shut radars down against anti-radiation missiles), … |
| `prof` | crew proficiency: `novice`, `regular`, `veteran`, `elite` |
| `score` | current score (destroyed enemy points − own losses ± objectives) |
| `losses` | [{`t`, `name`, `key`, `why`}] |
| `kills` | [{`t`, `name`, `key`}] |
| `expended` | {weapon key: rounds fired} |
| `contacts` | the side's picture: [{`id`, `num`, `dom`, `first`, `last`, `cls`, `ident`, `post`, `unc`, `lat`, `lon`, `alt`, `hdg`, `spd`, `motion`, `lost`, `emit`, `isWpn`, …}] |
| `cnum` | contact counters by domain |
| `brief`, `keyUnits` | briefing text and units that must survive |

A contact's fields:

* `dom`: domain — `air`, `msl`, `surf`, `sub`, `land`, `torp`;
* `cls`: classification — 0 unknown, 1 detected, 2 classified, 3 identified;
* `post`: posture — `H` hostile, `U` unknown, `N` neutral, `F` friendly;
* `unc`: position uncertainty (nm).

## Example

`tools/make_sample_save.py` writes two small synthetic saves to `examples/`, one hour and three hours into
an invented engagement:

```bash
echiquier aar examples/sample.echiquier
echiquier aar examples/sample.echiquier --compare examples/sample_early.echiquier
echiquier aar examples/sample.echiquier --units -f csv
```
