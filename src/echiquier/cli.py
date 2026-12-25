"""Command-line interface: ``echiquier <command> ...`` (or ``python -m echiquier``)."""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path
from typing import Any, Sequence

from . import __version__
from .db import GUIDANCE, TARGET_LETTERS, Platform, Sensor, UnknownKeyError, Weapon, get_db
from .environment import THEATERS, Environment
from .report import FORMATS, histogram, render


def _env(a: argparse.Namespace) -> Environment:
    kw: dict[str, Any] = {}
    if getattr(a, "sea", None) is not None:
        kw["sea"] = a.sea
    if getattr(a, "clouds", None) is not None:
        kw["clouds"] = a.clouds
    if getattr(a, "night", False):
        kw["night"] = True
    if getattr(a, "water_depth", None) is not None:
        kw["water_depth_m"] = a.water_depth
    th = getattr(a, "theater", None)
    return Environment.for_theater(th, **kw) if th else Environment(**kw)


def _out(text: str, a: argparse.Namespace) -> None:
    path = getattr(a, "out", None)
    if path:
        Path(path).write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
        print(f"written to {path}")
    else:
        print(text)


def _name(x: Platform | Weapon | Sensor, lang: str) -> str:
    return (x.name_fr or x.name) if lang == "fr" else x.name


# ===================================================================== db
def cmd_info(a: argparse.Namespace) -> int:
    db = get_db()
    print(f"echiquier-toolkit {__version__}")
    print(f"database: {db.meta.get('source')} v{db.meta.get('game_version')} — "
          f"{len(db.platforms)} platforms, {len(db.weapons)} weapons, {len(db.sensors)} sensors")
    print("units: " + ", ".join(f"{k} = {v}" for k, v in db.meta.get("units", {}).items()))
    print("theaters: " + ", ".join(f"{t.id} ({t.name})" for t in THEATERS.values()))
    return 0


def _platform_row(p: Platform, lang: str) -> dict[str, Any]:
    db = get_db()
    wpn = p.weapons() if p.type != "air" else {}
    if p.type == "air":
        allw: set[str] = set()
        for lo in p.loadouts:
            allw |= set(lo.weapons)
        wpn = {k: 0 for k in allw}
    max_r = max((db.weapon(w).rng for w in wpn), default=0)
    return {"key": p.key, "name": _name(p, lang), "nat": p.nat, "type": p.type, "cat": p.cat,
            "max_speed": p.max_speed or None, "rcs": p.rcs, "dp": p.dp, "pts": p.pts,
            "noise": p.raw.get("noise"), "sensors": len(p.sensors), "max_weapon_nm": max_r or None,
            "radius_nm": round(p.combat_radius) if p.type == "air" and p.combat_radius else None}


def _weapon_row(w: Weapon, lang: str) -> dict[str, Any]:
    return {"key": w.key, "name": _name(w, lang), "cls": w.cls, "targets": w.tgt, "guid": w.guid, "rng": w.rng,
            "min": w.min, "spd": w.spd, "pk": w.pk, "pkm": w.pkm, "dmg": w.dmg, "prof": w.prof, "seek": w.seek,
            "rof": w.rof, "rcs": w.rcs, "tof_s": round(w.flight_time_s)}


def _sensor_row(s: Sensor, lang: str) -> dict[str, Any]:
    dom = "".join(x for x, f in (("A", s.air), ("S", s.surf), ("L", s.land)) if f)
    return {"key": s.key, "name": _name(s, lang), "type": s.type, "kind": s.kind, "range": s.range or None,
            "passive": s.pas or None, "active": s.act or None, "domains": dom or None, "fc": s.fc or None,
            "look_down": s.ld, "max_eval_nm": s.max_range}


def cmd_db_list(a: argparse.Namespace) -> int:
    db = get_db()
    lang = a.lang
    if a.table == "platforms":
        rows = [_platform_row(p, lang) for p in db.filter_platforms(type=a.type, nat=a.nat, cat=a.cat)]
    elif a.table == "weapons":
        rows = [_weapon_row(w, lang) for w in db.filter_weapons(cls=a.cls, target=a.target, guid=a.guid)]
    else:
        rows = [_sensor_row(s, lang) for s in db.sensors.values() if not a.type or s.type == a.type]
    if a.sort:
        key = a.sort.lstrip("-")
        rows.sort(key=lambda r: (r.get(key) is None, r.get(key) if r.get(key) is not None else 0), reverse=a.sort.startswith("-"))
    _out(render(rows, fmt=a.format), a)
    return 0


def _show_platform(p: Platform, lang: str) -> str:
    db = get_db()
    L = [f"{_name(p, lang)}  [{p.key}]", f"{db.category_label(p.cat, lang)} · {p.type} · nation {p.nat} · {p.pts} pts"]
    s = p.spd
    if s:
        L.append("speeds: " + ", ".join(f"{k} {v} kts" for k, v in s.items()))
    facts = []
    for k, label in (("rcs", "RCS m²"), ("dp", "damage points"), ("noise", "noise"), ("len", "length m"),
                     ("mast", "mast ft"), ("ceil", "ceiling ft"), ("climb", "climb ft/min"), ("turn", "turn °/s"),
                     ("agility", "agility"), ("spj", "self-protection jammer"), ("decoys", "decoy factor"),
                     ("depthMax", "max depth ft"), ("fuel", "fuel kg"), ("buoys", "sonobuoys")):
        if p.raw.get(k) is not None:
            facts.append(f"{label} {p.raw[k]}")
    L.append(" · ".join(facts))
    if p.type == "air" and p.combat_radius:
        L.append(f"combat radius ≈ {p.combat_radius:.0f} nm · endurance {p.endurance_h('cruise'):.1f} h cruise / "
                 f"{p.endurance_h('loiter'):.1f} h loiter / {p.endurance_h('ab') * 60:.0f} min afterburner")
    if p.raw.get("hangar"):
        h = p.raw["hangar"]
        L.append(f"hangar: {h.get('cap')} aircraft ({h.get('kind')}), one launch every {h.get('launch')} s")
    L.append("")
    L.append("Sensors:")
    for k in p.sensors:
        sd = db.sensor(k)
        rng = f"{sd.range:g} nm" if sd.range else f"passive {sd.pas:g} / active {sd.act:g} nm"
        L.append(f"  - {_name(sd, lang)} ({sd.type}{', ' + sd.kind if sd.kind else ''}, {rng}{', ' + str(sd.fc) + ' FC channels' if sd.fc else ''})")
    if p.mounts:
        L.append("Weapons:")
        for w, n in p.mounts:
            wd = db.weapon(w)
            L.append(f"  - {n:>4} × {_name(wd, lang)} ({wd.cls}, {wd.rng:g} nm, Pk {wd.pk:g})")
    if p.loadouts:
        L.append("Loadouts:")
        for lo in p.loadouts:
            nm = (lo.name_fr or lo.name) if lang == "fr" else lo.name
            L.append(f"  - {lo.id:<7} {nm}  [{lo.role}, {lo.ready:g} min to rearm{', RCS ×' + format(lo.rcs_mul, 'g') if lo.rcs_mul != 1 else ''}]")
    return "\n".join(L)


def _show_weapon(w: Weapon, lang: str) -> str:
    db = get_db()
    L = [f"{_name(w, lang)}  [{w.key}]", f"{db.weapon_class_label(w.cls, lang)} · {GUIDANCE.get(w.guid, w.guid)} · profile {w.prof}",
         f"range {w.min:g}–{w.rng:g} nm · speed {w.spd:g} kts · time of flight (full range) {w.flight_time_s:.0f} s",
         f"Pk {w.pk:g}" + (f" · Pk vs missiles {w.pkm:g}" if w.pkm is not None else "") + f" · damage {w.dmg:g} dp"
         + (f" · seeker {w.seek:g} nm" if w.seek else "") + f" · {w.rof:g} s between launches"
         + (f" · RCS {w.rcs:g} m²" if w.rcs is not None else "") + (f" · sustain {w.sus:g}" if w.sus is not None else ""),
         "targets: " + ", ".join(TARGET_LETTERS[c] for c in w.tgt), "", "Carried by:"]
    for p in db.carriers_of(w.key):
        L.append(f"  - {_name(p, lang)} [{p.key}]")
    return "\n".join(L)


def _show_sensor(s: Sensor, lang: str) -> str:
    db = get_db()
    L = [f"{_name(s, lang)}  [{s.key}]", f"type {s.type}" + (f" · {s.kind}" if s.kind else "")]
    if s.range:
        L.append(f"range {s.range:g} nm (radar: vs 5 m²)" + (f" · {s.fc} fire-control channels" if s.fc else "")
                 + (f" · look-down ×{s.ld:g}" if s.ld is not None else ""))
    if s.pas or s.act:
        L.append(f"passive figure of merit {s.pas:g} nm · active {s.act:g} nm" + (f" · max own speed {s.max_spd:g} kts" if s.max_spd else ""))
    L += ["", "Fitted to:"] + [f"  - {_name(p, lang)} [{p.key}]" for p in db.users_of_sensor(s.key)]
    return "\n".join(L)


def cmd_db_show(a: argparse.Namespace) -> int:
    x = get_db().any(a.key)
    if a.format == "json":
        raw = x.raw if isinstance(x, Platform) else x.__dict__
        _out(json.dumps(raw, indent=2, ensure_ascii=False, default=str), a)
        return 0
    if isinstance(x, Platform):
        _out(_show_platform(x, a.lang), a)
    elif isinstance(x, Weapon):
        _out(_show_weapon(x, a.lang), a)
    else:
        _out(_show_sensor(x, a.lang), a)
    return 0


def cmd_db_search(a: argparse.Namespace) -> int:
    rows = [{"key": x.key, "kind": type(x).__name__.lower(), "name": _name(x, a.lang)} for x in get_db().search(a.text)]
    print(render(rows, fmt=a.format) if rows else "no match")
    return 0 if rows else 1


def cmd_db_compare(a: argparse.Namespace) -> int:
    db = get_db()
    items = [db.any(k) for k in a.keys]
    kinds = {type(x) for x in items}
    if len(kinds) != 1:
        print("error: compare items of the same kind (platforms, weapons or sensors)", file=sys.stderr)
        return 2
    rowf = {Platform: _platform_row, Weapon: _weapon_row, Sensor: _sensor_row}[kinds.pop()]
    rows = [rowf(x, a.lang) for x in items]
    cols = list(rows[0].keys())
    table = [{"field": c, **{r["key"]: r.get(c) for r in rows}} for c in cols if c != "key"]
    _out(render(table, fmt=a.format), a)
    return 0


def cmd_db_export(a: argparse.Namespace) -> int:
    db = get_db()
    out = Path(a.dir)
    out.mkdir(parents=True, exist_ok=True)
    tables = {"platforms": [_platform_row(p, a.lang) for p in db.platforms.values()],
              "weapons": [_weapon_row(w, a.lang) for w in db.weapons.values()],
              "sensors": [_sensor_row(s, a.lang) for s in db.sensors.values()]}
    for name, rows in tables.items():
        ext = "json" if a.format == "json" else a.format
        (out / f"{name}.{ext}").write_text(render(rows, fmt=a.format) + "\n", encoding="utf-8")
        print(f"{out / f'{name}.{ext}'}  ({len(rows)} rows)")
    return 0


def cmd_db_validate(a: argparse.Namespace) -> int:
    probs = get_db().validate()
    for p in probs:
        print(p)
    print("database OK" if not probs else f"{len(probs)} problem(s)")
    return 1 if probs else 0


# ===================================================================== calculators
def _target_state(a: argparse.Namespace):
    from .units import UnitState
    db = get_db()
    if getattr(a, "rcs", None) is not None:
        # synthetic target: an aircraft of this RCS (or a missile with --missile)
        u = UnitState.of("F-16C", alt=a.alt if a.alt is not None else 25000)
        u.rcs_mul = a.rcs / db.platform("F-16C").rcs
        return u
    x = db.any(a.target)
    if isinstance(x, Weapon):
        prof_alt = {"skim": 25, "hilo": 40000, "dive": 60000}.get(x.prof, 30000)
        return UnitState.missile(x.key, alt=a.alt if a.alt is not None else prof_alt)
    kw: dict[str, Any] = {}
    if a.alt is not None:
        kw["alt"] = a.alt
    if getattr(a, "speed", None) is not None:
        kw["spd"] = a.speed
    if getattr(a, "loadout", None):
        kw["loadout"] = a.loadout
    return UnitState.of(x.key, **kw)


def cmd_radar(a: argparse.Namespace) -> int:
    from .sensors import jam_factor, radar_range
    from .units import UnitState
    db = get_db()
    env = _env(a)
    obs_kw = {"alt": a.obs_alt} if a.obs_alt is not None else {}
    o = UnitState.of(a.observer, **obs_kw)
    radars = [db.sensor(a.sensor)] if a.sensor else [db.sensor(k) for k in o.platform.sensors if db.sensor(k).type == "radar"]
    if not radars:
        print("error: no radar given and the observer has none", file=sys.stderr)
        return 2
    t = _target_state(a)
    from .sensors import radar_sees
    from .units import domain_of, sensor_height
    dom = domain_of(t)
    if not a.sensor:
        radars = [sd for sd in radars if radar_sees(sd, dom)] or radars
    jf = [jam_factor(a.jam_distance, a.jam_range)] if a.jam_distance is not None else []
    rows, notes = [], []
    for sd in radars:
        r = radar_range(sd, t, o, env, jam_factors=jf, self_protect_jam=a.spj)
        rows.append({"radar": sd.key, "name": _name(sd, a.lang), "rcs_m2": f"{r.rcs:.3g}", "f_rcs": round(r.rcs_factor, 3),
                     "nominal_nm": r.nominal, "after_env_nm": r.look_down, "horizon_nm": r.horizon,
                     "detect_nm": r.effective, "certain_nm": r.certain, "burn_through_nm": r.burn_through})
        notes += [f"{sd.key}: {n}" for n in r.notes]
    tname = f"a {a.rcs:g} m² aircraft" if a.rcs is not None else t.name
    title = f"{o.name} (sensor height {sensor_height(o):g} ft) vs {tname} @ {t.alt:g} ft ({dom})"
    _out(render(rows, fmt=a.format, title=title if a.format in ("text", "md") else None, digits=1)
         + ("\n\n" + "\n".join(notes) if notes and a.format in ("text", "md") else ""), a)
    return 0


def cmd_sonar(a: argparse.Namespace) -> int:
    from .sensors import sonar_ranges
    from .units import UnitState
    db = get_db()
    env = _env(a)
    okw: dict[str, Any] = {}
    if a.obs_speed is not None:
        okw["spd"] = a.obs_speed
    if a.obs_depth is not None:
        okw["alt"] = -abs(a.obs_depth)
    o = UnitState.of(a.observer, **okw)
    tkw: dict[str, Any] = {}
    if a.speed is not None:
        tkw["spd"] = a.speed
    if a.depth is not None:
        tkw["alt"] = -abs(a.depth)
    if a.snorkel:
        tkw["snorkel"] = True
        tkw["alt"] = -40
    t = UnitState.of(a.target, **tkw)
    sonars = [db.sensor(a.sensor)] if a.sensor else [db.sensor(k) for k in o.platform.sensors if db.sensor(k).type == "sonar"]
    if not sonars:
        print("error: the observer has no sonar", file=sys.stderr)
        return 2
    from .units import cavitation_speed
    rows = []
    for sd in sonars:
        r = sonar_ranges(sd, o, t, env)
        rows.append({"sonar": sd.key, "kind": sd.kind, "target_noise": r.target_noise, "direct_path_nm": r.direct_path,
                     "figure_of_merit_nm": r.raw, "across_layer": r.layer_penalty,
                     "convergence_zones": "; ".join(f"{x:g}–{y:g}" for x, y in r.convergence_zones) or None,
                     "active_nm": r.active or None, "ping_heard_at_nm": r.counter_detection or None})
    cav = cavitation_speed(t)
    title = (f"{o.name} ({o.spd:g} kts) vs {t.name} ({t.spd:g} kts, {abs(t.alt):g} ft deep"
             f"{', CAVITATING' if t.spd > cav else ''}) · sea {env.sea:g} · water {env.water_depth_m:g} m · layer {env.thermocline_ft:g} ft")
    _out(render(rows, fmt=a.format, title=title if a.format in ("text", "md") else None, digits=1), a)
    return 0


def cmd_envelope(a: argparse.Namespace) -> int:
    from .engagement import max_launch_range, missile_speed, time_of_flight
    w = get_db().weapon(a.weapon)
    rows = []
    alts = a.alts or ([10000, 20000, 30000, 40000] if w.cls == "AAM" else [0])
    for asp in (0, 30, 60, 90, 120, 150, 180):
        row: dict[str, Any] = {"aspect_deg": asp}
        for alt in alts:
            R = max_launch_range(w, dom="air", shooter_type="air" if w.cls == "AAM" else "ship", shooter_alt=alt,
                                 aspect=asp, eng_range=a.eng_range, target_agile=not a.non_agile)
            row[f"R@{alt // 1000}k ft" if w.cls == "AAM" else "R_nm"] = R
        rows.append(row)
    pre = (f"{w.name} — max launch range vs aircraft (doctrine '{a.eng_range}', {'non-' if a.non_agile else ''}agile target)\n"
           f"energy: full speed {w.spd:g} kts up to {w.sustain * 100:.0f} % of range, then decays to 30 % · "
           f"end speed at max range {missile_speed(w, w.rng):.0f} kts · time to {w.rng:g} nm {time_of_flight(w, w.rng):.0f} s")
    _out(pre + "\n\n" + render(rows, fmt=a.format, digits=1), a)
    return 0


def cmd_pk(a: argparse.Namespace) -> int:
    from .engagement import PROF, countermeasure_factor, kill_probability, missile_speed
    db = get_db()
    w = db.weapon(a.weapon)
    x = db.any(a.target)
    rows = []
    if isinstance(x, Weapon):
        for pr in PROF:
            rows.append({"crew": pr, "pk": kill_probability(w, "msl", shooter_prof=pr, target_speed=x.spd,
                                                            target_alt=25 if x.prof == "skim" else 30000,
                                                            target_rcs=x.rcs)})
        title = f"{w.name} vs {x.name} ({x.spd:g} kts, {x.prof})"
    else:
        dom = {"air": "air", "ship": "surf", "sub": "sub"}.get(x.type, "land")
        cm = countermeasure_factor(w, x.type, decoys=x.decoys) if not a.no_cm else None
        for pr in PROF:
            for frac in ((0.0, 0.5, 0.8, 1.0) if dom == "air" else (0.0,)):
                spd = missile_speed(w, w.rng * frac, True)
                row = {"crew": pr}
                if dom == "air":
                    row["shot_at_%range"] = int(frac * 100)
                    row["missile_kts"] = round(spd)
                row["pk"] = kill_probability(w, dom, shooter_prof=pr, target=x, missile_speed_now=spd, cm=cm)
                if dom == "air":
                    row["pk_target_evading"] = kill_probability(w, dom, shooter_prof=pr, target=x, missile_speed_now=spd, evading=True, cm=cm)
                rows.append(row)
        title = (f"{w.name} vs {x.name} — agility {x.agility:g}, jammer {x.spj or '—'}, countermeasures ×{cm if cm else 1:g}")
    _out(render(rows, fmt=a.format, title=title if a.format in ("text", "md") else None, digits=3), a)
    return 0


def cmd_ssk(a: argparse.Namespace) -> int:
    from .subs import best_range_speed, endurance_table
    rows = endurance_table(a.speeds)
    v, r = best_range_speed()
    _out(render(rows, fmt=a.format, digits=1, title="Diesel-electric submarine battery (game model)")
         + (f"\n\nBest submerged range: {r:.0f} nm at {v:.1f} kts." if a.format in ("text", "md") else ""), a)
    return 0


def cmd_aircraft(a: argparse.Namespace) -> int:
    db = get_db()
    rows = []
    for p in db.filter_platforms(type="air"):
        if not p.raw.get("fuel"):
            continue
        rows.append({"key": p.key, "name": _name(p, a.lang), "nat": p.nat, "cat": p.cat, "radius_nm": p.combat_radius,
                     "cruise_h": p.endurance_h("cruise"), "loiter_h": p.endurance_h("loiter"),
                     "afterburner_min": p.endurance_h("ab") * 60 if p.spd.get("ab") else None,
                     "max_kts": p.max_speed, "rcs": f"{p.rcs:g}", "agility": p.raw.get("agility"), "spj": p.spj})
    rows.sort(key=lambda r: -r["radius_nm"])
    _out(render(rows, fmt=a.format, digits=1), a)
    return 0


# ===================================================================== Monte-Carlo
def _parse_flight(s: str):
    from .bvr import FlightSpec
    parts = s.split(":")
    return FlightSpec(parts[0], int(parts[1]) if len(parts) > 1 and parts[1] else 2, parts[2] if len(parts) > 2 and parts[2] else None)


def cmd_salvo(a: argparse.Namespace) -> int:
    from .salvo import RaidSpec, SalvoScenario, formation, run_salvo
    keys = [k.strip() for k in a.ships.split(",") if k.strip()]
    ships = formation(a.formation, keys, a.spacing)
    for s in ships:
        s.spd = a.ship_speed
    raids = []
    for spec in a.raid:
        p = spec.split(":")
        raids.append(RaidSpec(p[0], int(p[1]) if len(p) > 1 else 8, target=int(p[2]) if len(p) > 2 and p[2] else 0,
                              bearing=float(p[3]) if len(p) > 3 and p[3] else a.bearing, distance=a.distance,
                              spread=a.spread, prof=a.attacker_prof, interval=a.interval))
    sc = SalvoScenario(ships=ships, raids=raids, env=_env(a), defender_prof=a.defender_prof, radar_active=not a.emcon)
    rep = run_salvo(sc, runs=a.runs, seed=a.seed, trace_first=a.trace)
    s = rep.summary()
    if a.json:
        _out(json.dumps(s, indent=2, default=str), a)
        return 0
    L = []
    if a.trace:
        L += ["Trace of run #1:", *rep.runs[0].trace, ""]
    raid_txt = " + ".join(f"{r.count}× {get_db().weapon(r.weapon).name} from {r.bearing:03.0f}°" for r in raids)
    L.append(f"{raid_txt}  →  {', '.join(keys)}" + (f" ({a.formation})" if len(keys) > 1 else "") + f"  ·  {s['runs']} runs, seed {a.seed}")
    L.append("")
    L.append(render([{"ship": x["ship"], "P(sunk)": x["p_kill"], "95% CI": f"{x['p_kill_ci95'][0]:.3f}–{x['p_kill_ci95'][1]:.3f}",
                      "P(out of action)": x["p_mission_kill"], "mean damage": x["mean_damage"], "mean hits": x["mean_hits"]}
                     for x in s["ships"]], digits=3))
    L.append("")
    det = s["first_detection_nm"]
    L.append(f"per run: {s['launched']:.1f} launched · {s['intercepted']:.2f} intercepted · {s['leakers']:.2f} leakers · "
             f"{s['hits']:.2f} hits · {s['spoofed_or_missed']:.2f} decoyed/missed · {s['ran_out']:.2f} lost · "
             f"{s['decoy_salvos']:.1f} decoy salvos · first detection at {det:.1f} nm" if det else "no detection")
    if s["interceptors"]:
        L.append("")
        L.append(render([{"interceptor": get_db().weapon(k).name, "fired/run": v["fired_per_run"], "kills/run": v["kills_per_run"],
                          "realized Pk": v["pk_realized"]} for k, v in s["interceptors"].items()], digits=2))
    L.append("")
    L.append("Hits per run:")
    L.append(histogram(s["hits_distribution"]))
    _out("\n".join(L), a)
    return 0


def cmd_bvr(a: argparse.Namespace) -> int:
    from .bvr import BVRScenario, SupportSpec, run_bvr
    blue, red = _parse_flight(a.blue), _parse_flight(a.red)
    blue.alt = red.alt = a.alt
    blue.prof, red.prof = a.blue_prof, a.red_prof
    blue.radar, red.radar = not a.blue_emcon, not a.red_emcon
    sc = BVRScenario(blue, red, range_nm=a.range, env=_env(a), roe=a.roe, eng_range=a.eng_range, salvo=a.salvo,
                     blue_support=[SupportSpec(k) for k in a.blue_support], red_support=[SupportSpec(k) for k in a.red_support],
                     max_time=a.max_time)
    rep = run_bvr(sc, runs=a.runs, seed=a.seed, trace_first=a.trace)
    s = rep.summary()
    if a.json:
        _out(json.dumps(s, indent=2, default=str), a)
        return 0
    db = get_db()
    L = []
    if a.trace:
        L += ["Trace of run #1:", *rep.runs[0].trace, ""]
    L.append(f"{blue.count}× {db.platform(blue.key).name} vs {red.count}× {db.platform(red.key).name} · "
             f"{a.range:g} nm · ROE {a.roe} · {s['runs']} runs, seed {a.seed}")
    L.append("")
    L.append(f"P(blue wins) {s['p_blue_win']:.3f} · P(red wins) {s['p_red_win']:.3f} · P(draw) {s['p_draw']:.3f} · "
             f"exchange ratio {s['exchange_ratio']:.2f} red lost per blue lost")
    L.append("")
    rows = []
    for side in ("blue", "red"):
        x = s["sides"][side]
        rows.append({"side": side, "aircraft": x["aircraft"], "lost/run": x["mean_losses"], "damaged/run": x["mean_damaged"],
                     "missiles/run": ", ".join(f"{db.weapon(k).name} {v:.2f}" for k, v in x["missiles_per_run"].items()) or "—",
                     "realized Pk": x["pk_realized"],
                     "first shot nm": x["first_shot_range_nm"], "P(shoots first)": x["p_fired_first"]})
    L.append(render(rows, digits=2))
    _out("\n".join(L), a)
    return 0


# ===================================================================== TMA
def cmd_tma(a: argparse.Namespace) -> int:
    from . import tma
    if a.csv:
        obs = []
        with open(a.csv, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                obs.append(tma.Bearing(float(r["t"]), float(r["ox"]), float(r["oy"]), float(r["brg"]), float(r.get("sigma") or a.sigma)))
        truth = None
    else:
        legs = [tma.Leg(a.own_course, a.own_speed, a.leg_minutes * 60), tma.Leg(a.own_course + a.turn, a.own_speed, a.leg_minutes * 60)]
        tx, ty = math.sin(math.radians(a.target_bearing)) * a.target_range, math.cos(math.radians(a.target_bearing)) * a.target_range
        obs = tma.simulate((tx, ty), a.target_course, a.target_speed, legs, dt=a.interval, sigma=a.sigma, seed=a.seed)
        truth = (tx, ty, a.target_course, a.target_speed)
    sol = tma.solve(obs)
    last = obs[-1]
    L = [f"{len(obs)} bearings over {(obs[-1].t - obs[0].t) / 60:.0f} min, σ = {obs[0].sigma:g}° · "
         f"bearing rate {tma.bearing_rate(obs):+.2f}°/min"]
    if not sol.observable or sol.speed > 200:
        L.append("NOT observable: the observer must change course or speed (a straight leg gives no range).")
        _out("\n".join(L), a)
        return 1
    s1, s2, ori = sol.position_sigma()
    rng_now = sol.range_from(last.ox, last.oy, last.t)
    L += [f"solution: course {sol.course:05.1f}° · speed {sol.speed:.1f} kts · range now {rng_now:.1f} nm",
          f"position error (1σ at start): {s1:.2f} × {s2:.2f} nm, major axis {ori:03.0f}° · CEP {sol.cep():.2f} nm",
          f"residual RMS {sol.rms_deg:.2f}° · {sol.iterations} iterations"]
    if truth:
        tx, ty, tc, ts = truth
        h = (last.t - obs[0].t) / 3600
        vx, vy = math.sin(math.radians(tc)) * ts, math.cos(math.radians(tc)) * ts
        true_now = math.hypot(tx + vx * h - last.ox, ty + vy * h - last.oy)
        L.append(f"truth:    course {tc:05.1f}° · speed {ts:.1f} kts · range now {true_now:.1f} nm · "
                 f"start position error {math.hypot(sol.x0 - tx, sol.y0 - ty):.2f} nm")
    q, unc = tma.game_tma_uncertainty(rng_now, last.t - obs[0].t, "sub", a.own_speed)
    L.append(f"in-game model for comparison: solution quality {q:.2f}, uncertainty {unc:.1f} nm")
    _out("\n".join(L), a)
    return 0


# ===================================================================== saves
def cmd_aar(a: argparse.Namespace) -> int:
    from .savefile import SaveGame, diff, unit_table
    sg = SaveGame.load(a.save)
    if a.compare:
        d = diff(SaveGame.load(a.compare), sg)
        _out(json.dumps(d, indent=2, ensure_ascii=False), a)
        return 0
    if a.units:
        _out(render(unit_table(sg, a.side), fmt=a.format if a.format != "md" else "md"), a)
        return 0
    if a.format == "json":
        _out(json.dumps(sg.aar(), indent=2, ensure_ascii=False, default=str), a)
    else:
        _out(sg.aar_markdown(), a)
    return 0


# ===================================================================== parser
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="echiquier", description="Analysis and simulation toolkit for Échiquier: Theaters of Operations.")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="command")

    def common(p: argparse.ArgumentParser, fmt: bool = True) -> None:
        if fmt:
            p.add_argument("--format", "-f", choices=FORMATS, default="text")
        p.add_argument("--out", "-o", help="write to a file instead of the terminal")
        p.add_argument("--lang", choices=("en", "fr"), default="en", help="names in English or French")

    def env(p: argparse.ArgumentParser) -> None:
        p.add_argument("--sea", type=float, help="sea state 0-9 (default 3)")
        p.add_argument("--clouds", type=float, help="cloud cover 0-1 (default 0.3)")
        p.add_argument("--night", action="store_true")
        p.add_argument("--water-depth", type=float, help="water depth in meters (default 3000)")
        p.add_argument("--theater", choices=sorted(THEATERS), help="use the theater's thermocline depth")

    p = sub.add_parser("info", help="toolkit and database summary")
    p.set_defaults(func=cmd_info)

    db = sub.add_parser("db", help="query the equipment database").add_subparsers(dest="dbcmd", required=True, metavar="action")
    p = db.add_parser("list", help="list platforms, weapons or sensors")
    p.add_argument("table", choices=("platforms", "weapons", "sensors"))
    p.add_argument("--type", help="platforms: air ship sub gnd fac · sensors: radar esm sonar ...")
    p.add_argument("--nat", help="nation code: US FR AL VK CIV")
    p.add_argument("--cat", help="category: fighter ddg ssk sam ...")
    p.add_argument("--cls", help="weapon class: AAM SAM ASCM LACM ARM BOMB TORP ...")
    p.add_argument("--target", help="weapon targets (letters a m s u l)")
    p.add_argument("--guid", help="guidance: ARH SARH IR RH GPS ...")
    p.add_argument("--sort", help="column to sort by; descending: --sort=-pts")
    common(p)
    p.set_defaults(func=cmd_db_list)
    p = db.add_parser("show", help="details of one platform, weapon or sensor")
    p.add_argument("key")
    common(p)
    p.set_defaults(func=cmd_db_show)
    p = db.add_parser("search", help="search keys and names (EN + FR)")
    p.add_argument("text")
    common(p)
    p.set_defaults(func=cmd_db_search)
    p = db.add_parser("compare", help="side-by-side comparison")
    p.add_argument("keys", nargs="+")
    common(p)
    p.set_defaults(func=cmd_db_compare)
    p = db.add_parser("export", help="export the three tables (csv, json, md)")
    p.add_argument("dir")
    p.add_argument("--format", "-f", choices=("csv", "json", "md"), default="csv")
    p.add_argument("--lang", choices=("en", "fr"), default="en")
    p.set_defaults(func=cmd_db_export)
    p = db.add_parser("validate", help="check the database's referential integrity")
    p.set_defaults(func=cmd_db_validate)

    p = sub.add_parser("radar", help="radar detection range against a target (horizon, clutter, jamming)")
    p.add_argument("sensor", nargs="?", help="radar key (default: every radar of the observer)")
    p.add_argument("--observer", default="DDG51", help="observing platform (default DDG51)")
    p.add_argument("--obs-alt", type=float, help="observer altitude (aircraft)")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--target", help="target platform or weapon key")
    g.add_argument("--rcs", type=float, help="synthetic aircraft target of this RCS (m²)")
    p.add_argument("--alt", type=float, help="target altitude (ft)")
    p.add_argument("--loadout", help="aircraft loadout (external stores change the RCS)")
    p.add_argument("--jam-distance", type=float, help="stand-off jammer distance from the radar (nm)")
    p.add_argument("--jam-range", type=float, default=90, help="jammer range (default 90: AN/ALQ-99)")
    p.add_argument("--spj", action="store_true", help="the target uses a self-protection jammer")
    env(p)
    common(p)
    p.set_defaults(func=cmd_radar)

    p = sub.add_parser("sonar", help="passive / active sonar ranges, convergence zones, counter-detection")
    p.add_argument("sensor", nargs="?", help="sonar key (default: every sonar of the observer)")
    p.add_argument("--observer", default="FREMM")
    p.add_argument("--obs-speed", type=float)
    p.add_argument("--obs-depth", type=float, help="observer depth (ft, submarines)")
    p.add_argument("--target", default="KILO")
    p.add_argument("--speed", type=float, help="target speed (kts)")
    p.add_argument("--depth", type=float, help="target depth (ft)")
    p.add_argument("--snorkel", action="store_true", help="target snorkeling")
    env(p)
    common(p)
    p.set_defaults(func=cmd_sonar)

    p = sub.add_parser("envelope", help="launch range vs target aspect and launcher altitude")
    p.add_argument("weapon")
    p.add_argument("--alts", type=int, nargs="+", help="launcher altitudes (ft)")
    p.add_argument("--eng-range", choices=("max", "normal", "nez"), default="normal")
    p.add_argument("--non-agile", action="store_true", help="identified non-agile target (bomber, AEW...)")
    common(p)
    p.set_defaults(func=cmd_envelope)

    p = sub.add_parser("pk", help="probability of kill breakdown")
    p.add_argument("weapon")
    p.add_argument("--target", required=True, help="platform or missile key")
    p.add_argument("--no-cm", action="store_true", help="ignore countermeasures")
    common(p)
    p.set_defaults(func=cmd_pk)

    p = sub.add_parser("ssk", help="diesel submarine battery endurance and indiscretion ratio")
    p.add_argument("--speeds", type=float, nargs="+")
    common(p)
    p.set_defaults(func=cmd_ssk)

    p = sub.add_parser("aircraft", help="combat radius and endurance of every aircraft")
    common(p)
    p.set_defaults(func=cmd_aircraft)

    p = sub.add_parser("salvo", help="Monte-Carlo: anti-ship missile raid vs a naval group")
    p.add_argument("--ships", required=True, help="comma-separated platform keys, first = center / main target")
    p.add_argument("--formation", choices=("line", "column", "circle", "screen"), default="circle")
    p.add_argument("--spacing", type=float, default=4.0, help="nm between ships")
    p.add_argument("--ship-speed", type=float, default=0.0)
    p.add_argument("--raid", action="append", required=True, metavar="WEAPON:COUNT[:TARGET][:BEARING]",
                   help="a wave of missiles; repeat for multi-axis raids")
    p.add_argument("--bearing", type=float, default=0.0)
    p.add_argument("--distance", type=float, help="launch distance (default 90 %% of max range)")
    p.add_argument("--spread", type=float, default=0.0, help="bearing spread of each wave (deg)")
    p.add_argument("--interval", type=float, help="seconds between launches")
    p.add_argument("--attacker-prof", default="regular", choices=("novice", "regular", "veteran", "elite"))
    p.add_argument("--defender-prof", default="regular", choices=("novice", "regular", "veteran", "elite"))
    p.add_argument("--emcon", action="store_true", help="defenders keep their radars silent")
    p.add_argument("--runs", type=int, default=500)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--trace", action="store_true", help="print the event log of the first run")
    p.add_argument("--json", action="store_true")
    p.add_argument("--out", "-o")
    env(p)
    p.set_defaults(func=cmd_salvo)

    p = sub.add_parser("bvr", help="Monte-Carlo: beyond-visual-range air combat between two flights")
    p.add_argument("--blue", required=True, metavar="KEY[:COUNT[:LOADOUT]]")
    p.add_argument("--red", required=True, metavar="KEY[:COUNT[:LOADOUT]]")
    p.add_argument("--range", type=float, default=120.0, help="initial separation (nm)")
    p.add_argument("--alt", type=float, default=30000.0)
    p.add_argument("--roe", choices=("tight", "free"), default="tight")
    p.add_argument("--eng-range", choices=("max", "normal", "nez"), default="normal")
    p.add_argument("--salvo", type=int, default=2)
    p.add_argument("--blue-prof", default="regular", choices=("novice", "regular", "veteran", "elite"))
    p.add_argument("--red-prof", default="regular", choices=("novice", "regular", "veteran", "elite"))
    p.add_argument("--blue-emcon", action="store_true", help="blue radars silent (passive sensors only)")
    p.add_argument("--red-emcon", action="store_true")
    p.add_argument("--blue-support", nargs="*", default=[], help="e.g. E-2D EA-18G")
    p.add_argument("--red-support", nargs="*", default=[], help="e.g. A-50U")
    p.add_argument("--max-time", type=float, default=1200.0)
    p.add_argument("--runs", type=int, default=500)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--trace", action="store_true")
    p.add_argument("--json", action="store_true")
    p.add_argument("--out", "-o")
    env(p)
    p.set_defaults(func=cmd_bvr)

    p = sub.add_parser("tma", help="bearings-only target motion analysis (demo or your CSV)")
    p.add_argument("--csv", help="CSV with columns t,ox,oy,brg[,sigma] (s, nm, nm, deg)")
    p.add_argument("--target-range", type=float, default=12.0)
    p.add_argument("--target-bearing", type=float, default=40.0)
    p.add_argument("--target-course", type=float, default=200.0)
    p.add_argument("--target-speed", type=float, default=8.0)
    p.add_argument("--own-course", type=float, default=0.0)
    p.add_argument("--own-speed", type=float, default=6.0)
    p.add_argument("--turn", type=float, default=70.0, help="own-ship course change between the two legs")
    p.add_argument("--leg-minutes", type=float, default=15.0)
    p.add_argument("--interval", type=float, default=30.0, help="seconds between bearings")
    p.add_argument("--sigma", type=float, default=1.0, help="bearing noise (deg)")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--out", "-o")
    p.set_defaults(func=cmd_tma)

    p = sub.add_parser("aar", help="after-action report from a .echiquier saved game")
    p.add_argument("save")
    p.add_argument("--compare", metavar="EARLIER_SAVE", help="what changed since an earlier save")
    p.add_argument("--units", action="store_true", help="table of live units instead of the report")
    p.add_argument("--side", help="with --units: only this side")
    p.add_argument("--format", "-f", choices=FORMATS, default="md")
    p.add_argument("--out", "-o")
    p.set_defaults(func=cmd_aar)
    return ap


def _utf8_output() -> None:
    """Tables use box-drawing characters: make sure a Windows pipe (cp1252) does not choke on them."""
    for s in (sys.stdout, sys.stderr):
        enc = (getattr(s, "encoding", None) or "").lower().replace("-", "")
        if enc != "utf8" and hasattr(s, "reconfigure"):
            try:
                s.reconfigure(encoding="utf-8")
            except (ValueError, OSError):  # pragma: no cover
                pass


def main(argv: Sequence[str] | None = None) -> int:
    _utf8_output()
    ap = build_parser()
    a = ap.parse_args(argv)
    try:
        return a.func(a) or 0
    except UnknownKeyError as e:
        print(f"error: {e.args[0]}", file=sys.stderr)
        return 2
    except (ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except BrokenPipeError:  # pragma: no cover
        return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
