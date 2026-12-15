"""Write two synthetic saved games, examples/sample_early.echiquier and examples/sample.echiquier.

They follow the game's ``serializeState`` format (v1) for a small invented engagement in the
fictional Altheia theater, so the AAR tools can be tried without the game:

    python tools/make_sample_save.py
    echiquier aar examples/sample.echiquier
    echiquier aar examples/sample.echiquier --compare examples/sample_early.echiquier
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from echiquier import get_db  # noqa: E402

T0 = 1_788_249_600  # 2026-09-01 08:00Z
db = get_db()
_uid = [1000]


def unit(key: str, side: str, name: str, lat: float, lon: float, **kw) -> dict:
    p = db.platform(key)
    _uid[0] += 1
    u = {"id": f"U{_uid[0]}", "key": key, "side": side, "name": name, "type": p.type, "lat": lat, "lon": lon,
         "alt": 0, "hdg": 0, "spd": 0, "thr": "cruise", "dspd": None, "desAlt": 0, "route": [], "status": "active",
         "dmg": 0, "fuel": p.get("fuel") or 0, "buoys": p.get("buoys") or 0,
         "sensors": [{"k": k, "on": True, "dead": False} for k in p.sensors],
         "mounts": [{"w": w, "n": n, "max": n, "next": 0, "dead": False} for w, n in p.mounts],
         "host": None, "hosted": [], "queue": [], "loadout": None, "mission": None, "task": None, "doctrine": {},
         "fires": 0, "flood": 0, "gnd": 0, "seabed": 9999, "sonarAct": False}
    if p.type == "air":
        lo = p.loadout(kw.pop("loadout", None))
        u["loadout"] = lo.id
        u["mounts"] = [{"w": w, "n": n, "max": n, "next": 0, "dead": False} for w, n in lo.weapons.items()]
        u["alt"], u["thr"], u["spd"] = 25000, "cruise", p.spd.get("cruise", 450)
    elif p.type == "ship":
        u["spd"] = p.spd.get("cruise", 15)
    elif p.type == "sub":
        u["alt"], u["thr"], u["spd"] = -300, "creep", p.spd.get("creep", 4)
    u.update(kw)
    return u


def side(sid: str, name: str, color: str, prof: str, ai: bool) -> dict:
    return {"id": sid, "name": name, "color": color, "ai": ai, "rel": {"red" if sid == "blue" else "blue": "H"},
            "doctrine": {}, "contacts": [], "score": 0, "prof": prof, "losses": [], "kills": [], "expended": {},
            "cnum": {}, "brief": "", "passive": False, "keyUnits": [], "playable": True}


def contact(tid: str, num: int, dom: str, post: str, t: float, u: dict) -> dict:
    return {"id": tid, "num": num, "dom": dom, "first": t - 1800, "last": t, "cls": 2, "ident": u["key"], "post": post,
            "manual": None, "unc": 0.5, "lat": u["lat"], "lon": u["lon"], "alt": u["alt"], "hdg": u["hdg"], "spd": u["spd"],
            "motion": True, "ex": 0, "ey": 0, "lost": False, "qs": "", "emit": False, "isWpn": False}


def spend(s: dict, u: dict, w: str, n: int) -> None:
    s["expended"][w] = s["expended"].get(w, 0) + n
    for m in u["mounts"]:
        if m["w"] == w:
            m["n"] -= n


def kill(t: float, victim: dict, why: str, sides: dict, killer: str) -> None:
    victim["dead"] = True
    sides[victim["side"]]["losses"].append({"t": t, "name": victim["name"], "key": victim["key"], "why": why})
    pts = db.platform(victim["key"]).pts
    sides[victim["side"]]["score"] -= pts
    sides[killer]["kills"].append({"t": t, "name": victim["name"], "key": victim["key"]})
    sides[killer]["score"] += pts


def build() -> tuple[dict, dict]:
    blue = side("blue", "Allied task group", "#3d8bfd", "veteran", False)
    red = side("red", "Varkonian navy", "#e5484d", "regular", True)
    sides = {"blue": blue, "red": red}
    U = [
        unit("FREMM", "blue", "Vigie (F801)", 38.10, 24.40, hdg=45),
        unit("DDG51", "blue", "Sentinel (DDG-200)", 38.02, 24.47, hdg=45),
        unit("NH90", "blue", "Caïman 21", 38.30, 24.75, loadout="ASW", alt=500, spd=110),
        unit("RAFALE-M", "blue", "Marlin 1", 38.60, 24.90, loadout="AAW", hdg=60),
        unit("RAFALE-M", "blue", "Marlin 2", 38.62, 24.86, loadout="AAW", hdg=60),
        unit("STEREG", "red", "Groza", 38.95, 25.55, hdg=230),
        unit("KILO", "red", "B-500", 38.40, 25.05, hdg=250),
        unit("SU-30SM", "red", "Falcon 11", 39.30, 25.90, loadout="ASUW", hdg=225),
        unit("SU-30SM", "red", "Falcon 12", 39.32, 25.95, loadout="ASUW", hdg=225),
    ]
    by = {u["name"]: u for u in U}
    msgs: list[dict] = []

    def m(dt: float, cat: str, text: str) -> None:
        msgs.append({"t": T0 + dt, "cat": cat, "text": text, "id": None})

    m(0, "sys", "Scenario start. Weather: sea state 3, clouds 40 %.")
    m(900, "alert", "New air contact A1: 2 × Su-30SM Flanker-H, bearing 045, 95 nm, closing.")
    m(1500, "msn", "Marlin 1 and Marlin 2 assigned to the CAP mission 'North screen'.")
    m(2100, "alert", "Vampire! Vampire! 4 × Kh-35U inbound, bearing 040, 38 nm.")
    spend(red, by["Falcon 11"], "KH35", 2)
    spend(red, by["Falcon 12"], "KH35", 2)
    spend(blue, by["Sentinel (DDG-200)"], "ESSM", 6)
    spend(blue, by["Vigie (F801)"], "ASTER15", 2)
    m(2220, "kill", "4 inbound missiles destroyed by the task group's air defense.")
    spend(blue, by["Marlin 1"], "METEOR", 2)
    m(2400, "kill", "Falcon 12 (Su-30SM) shot down by a Meteor from Marlin 1.")
    kill(T0 + 2400, by["Falcon 12"], "shot down (METEOR)", sides, "blue")
    early = snapshot(sides, U, msgs, T0 + 3600)

    spend(red, by["Falcon 11"], "R-77-1", 2)
    spend(blue, by["Marlin 2"], "METEOR", 2)
    m(4300, "loss", "Marlin 2 (Rafale M) lost: shot down by an R-77-1.")
    kill(T0 + 4300, by["Marlin 2"], "shot down (R-77-1)", sides, "red")
    m(4500, "alert", "Submarine contact S1 (passive, towed array): Kilo class, bearing 095, 14 nm.")
    spend(blue, by["Caïman 21"], "MU90", 1)
    m(6100, "kill", "B-500 (Kilo) sunk by an MU90 from Caïman 21.")
    kill(T0 + 6100, by["B-500"], "sunk (MU90)", sides, "blue")
    spend(blue, by["Sentinel (DDG-200)"], "HARPOON", 4)
    spend(red, by["Groza"], "9M100", 3)
    spend(red, by["Groza"], "AK630", 6)
    m(8400, "dmg", "Groza hit by a Harpoon: fire on board, speed reduced.")
    by["Groza"].update(dmg=330, fires=1, spd=12)
    by["Sentinel (DDG-200)"]["dmg"] = 0
    by["Marlin 1"].update(status="parked", alt=0, spd=0, fuel=1800)
    blue["contacts"] = [contact(by["Groza"]["id"], 1, "surf", "H", T0 + 10800, by["Groza"]),
                        contact(by["Falcon 11"]["id"], 1, "air", "H", T0 + 10800, by["Falcon 11"])]
    red["contacts"] = [contact(by["Sentinel (DDG-200)"]["id"], 1, "surf", "H", T0 + 10800, by["Sentinel (DDG-200)"])]
    late = snapshot(sides, U, msgs, T0 + 3 * 3600)
    return early, late


def snapshot(sides: dict, units: list[dict], msgs: list[dict], t: float) -> dict:
    return copy.deepcopy({
        "v": 1, "app": "echiquier", "t": t, "t0": T0, "tEnd": T0 + 6 * 3600, "uid": _uid[0], "player": "blue",
        "weather": {"clouds": 0.4, "sea": 3},
        "scen": {"id": "toolkit-sample", "name": "Toolkit sample — Altheia strait patrol (synthetic)",
                 "theatre": {"id": "altheia", "name": "Altheia — Varkonia (fictional)"}},
        "units": [u for u in units if not u.get("dead")], "weapons": [], "sides": list(sides.values()),
        "missions": [{"id": "M1", "name": "North screen", "side": "blue", "type": "patrol", "sub": "aaw", "active": True,
                      "units": [u["id"] for u in units if u["key"] == "RAFALE-M"]}],
        "events": [], "sats": None, "satC": None, "logi": None, "msgs": [x for x in msgs if x["t"] <= t],
        "dead": [{"name": u["name"], "key": u["key"], "side": u["side"], "dT": t} for u in units if u.get("dead")],
        "marks": [],
    })


def main() -> None:
    early, late = build()
    out = ROOT / "examples"
    out.mkdir(exist_ok=True)
    for name, d in (("sample_early.echiquier", early), ("sample.echiquier", late)):
        (out / name).write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(out / name)


if __name__ == "__main__":
    main()
