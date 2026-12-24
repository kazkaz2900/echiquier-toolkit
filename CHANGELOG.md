# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [semantic versioning](https://semver.org/).

## [Unreleased]

## [1.1.0] — 2026-12-24

### Added
- Equipment of game version 1.2: 13 platforms (USS Nimitz, minehunters, A-10C, Typhoon, Gripen E, Reaper, NASAMS, …) and 6 weapons, 91 and 97 in total.
- Save-format documentation for the new fields: simulation level, minefields, maneuver areas, game recorder.

### Changed
- Matches game version 1.2. `tools/extract_db.js` and `tools/gen_parity.js` also read the game's new `db2.js`, and still work with 1.1.
- `salvo`: missiles and bombs take 65 % of their damage points from a ship's hull, as in the game. Ships sink less often and are put out of action more often than sunk.
- Kh-32 kill probability: 0.62 instead of 0.75.
- Packaging: the license is declared as an SPDX expression (`license = "MIT"`), as setuptools now requires.
- Python 3.14 is tested and supported.

## [1.0.0] — 2026-12-15

First public release, matching *Échiquier: Theaters of Operations* 1.1.

### Added
- Equipment database extracted from the game: 78 platforms, 91 weapons, 101 sensors, with English and French names.
- Port of the game's sensor model (radar, jamming, ESM, visual, IRST, sonar, MAD) and engagement rules
  (envelopes, guidance, weapon choice, salvo size, missile energy, Pk, countermeasures, damage control).
- Monte-Carlo engines: anti-ship raids against naval groups (`salvo`) and BVR air combat (`bvr`).
- Bearings-only TMA solver, cross-fix, Ekelund range.
- Diesel submarine battery model.
- After-action reports, diffs and unit tables from `.echiquier` saved games.
- `echiquier` command-line interface with text, Markdown, CSV and JSON output.
- Parity tests against the game's own JavaScript (JavaScriptCore or Node.js).
- Documentation: models, CLI reference, save format, generated database pages.

[Unreleased]: https://github.com/kazkaz2900/echiquier-toolkit/compare/v1.1.0...HEAD
[1.1.0]: https://github.com/kazkaz2900/echiquier-toolkit/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/kazkaz2900/echiquier-toolkit/releases/tag/v1.0.0
