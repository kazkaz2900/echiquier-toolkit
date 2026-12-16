# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [semantic versioning](https://semver.org/).

## [Unreleased]

### Changed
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

[Unreleased]: https://github.com/kazkaz2900/echiquier-toolkit/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/kazkaz2900/echiquier-toolkit/releases/tag/v1.0.0
