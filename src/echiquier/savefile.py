"""Read ``.echiquier`` saved games and produce after-action reports (AAR).

A save is the JSON the game writes with ``serializeState`` (manual saves in
``~/Documents/Échiquier — Saved games``, autosave in the app's local storage).

>>> from echiquier.savefile import SaveGame
>>> sg = SaveGame.load("examples/sample.echiquier")   # doctest: +SKIP
>>> print(sg.aar_markdown())                            # doctest: +SKIP
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .db import UnknownKeyError, get_db

DEFAULT_LEVELS = [(600, "Decisive victory"), (250, "Major victory"), (50, "Minor victory"), (-100, "Draw"),
                  (-400, "Minor defeat"), (-1e9, "Major defeat")]
KEY_MESSAGE_CATS = ("alert", "loss", "kill", "msn", "sys", "dmg")


class SaveFormatError(ValueError):
    pass


def fmt_time(t: float) -> str:
    return datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%d %H:%MZ")


def fmt_dur(s: float) -> str:
    s = max(0, int(round(s)))
    h, m = divmod(s // 60, 60)
    return f"{h}h{m:02d}" if h else f"{m} min"


def _pts(key: str) -> int:
    try:
        return get_db().platform(key).pts
    except UnknownKeyError:
        return 0


def _wname(key: str) -> str:
    try:
        return get_db().weapon(key).name
    except UnknownKeyError:
        return key


def _wcls(key: str) -> str:
    try:
        return get_db().weapon(key).cls
    except UnknownKeyError:
        return "?"


@dataclass
class SaveGame:
    data: dict[str, Any]
    path: str | None = None

    # ------------------------------------------------------------ loading
    @classmethod
    def load(cls, path: str | Path) -> "SaveGame":
        p = Path(path)
        return cls.from_text(p.read_text(encoding="utf-8"), str(p))

    @classmethod
    def from_text(cls, text: str, path: str | None = None) -> "SaveGame":
        try:
            d = json.loads(text)
        except json.JSONDecodeError as e:
            raise SaveFormatError(f"not a JSON file: {e}") from e
        if not isinstance(d, dict) or d.get("app") != "echiquier":
            raise SaveFormatError("not an Échiquier saved game (missing app: 'echiquier')")
        for k in ("t", "t0", "units", "sides"):
            if k not in d:
                raise SaveFormatError(f"saved game is missing '{k}'")
        return cls(d, path)

    # ------------------------------------------------------------ basics
    @property
    def scenario(self) -> dict[str, Any]:
        return self.data.get("scen") or {}

    @property
    def scenario_name(self) -> str:
        return self.scenario.get("name", "?")

    @property
    def theater(self) -> str:
        th = self.scenario.get("theatre") or {}
        return th.get("name") or th.get("id") or "?"

    @property
    def player(self) -> str:
        return self.data.get("player", "blue")

    @property
    def t(self) -> float:
        return self.data["t"]

    @property
    def t0(self) -> float:
        return self.data["t0"]

    @property
    def t_end(self) -> float:
        return self.data.get("tEnd") or 0

    @property
    def elapsed(self) -> float:
        return self.t - self.t0

    @property
    def weather(self) -> dict[str, Any]:
        return self.data.get("weather") or {}

    @property
    def sides(self) -> list[dict[str, Any]]:
        return self.data["sides"]

    def side(self, sid: str) -> dict[str, Any]:
        for s in self.sides:
            if s["id"] == sid:
                return s
        raise KeyError(sid)

    @property
    def units(self) -> list[dict[str, Any]]:
        return self.data["units"]

    @property
    def messages(self) -> list[dict[str, Any]]:
        return self.data.get("msgs") or []

    # ------------------------------------------------------------ analysis
    def result_label(self, score: float | None = None) -> str:
        sc = self.side(self.player).get("score", 0) if score is None else score
        levels = self.scenario.get("levels") or DEFAULT_LEVELS
        for thr, label in levels:
            if sc >= thr:
                return label
        return levels[-1][1]

    def force_state(self, sid: str) -> dict[str, Any]:
        """Surviving force of a side: units by type, points, ammunition and damage."""
        by_type: Counter = Counter()
        pts = 0
        rounds = max_rounds = 0
        dmg: list[float] = []
        airborne = parked = 0
        for u in self.units:
            if u.get("side") != sid or u.get("dead") or u.get("type") == "buoy":
                continue
            by_type[u.get("type", "?")] += 1
            pts += _pts(u.get("key", ""))
            for m in u.get("mounts", []):
                rounds += max(0, m.get("n", 0))
                max_rounds += max(0, m.get("max", 0))
            try:
                dp = get_db().platform(u["key"]).dp
                dmg.append(min(1.0, u.get("dmg", 0) / dp))
            except (UnknownKeyError, KeyError):
                pass
            if u.get("type") == "air":
                if u.get("status") == "active":
                    airborne += 1
                else:
                    parked += 1
        return {
            "units": sum(by_type.values()), "by_type": dict(by_type), "points": pts,
            "ammo_pct": 100 * rounds / max_rounds if max_rounds else None,
            "damaged_units": sum(1 for x in dmg if x > 0.02),
            "mean_damage_pct": 100 * sum(dmg) / len(dmg) if dmg else 0.0,
            "aircraft_airborne": airborne, "aircraft_on_deck": parked,
        }

    def side_report(self, sid: str) -> dict[str, Any]:
        s = self.side(sid)
        losses = s.get("losses", [])
        kills = s.get("kills", [])
        lost_pts = sum(_pts(x.get("key", "")) for x in losses)
        kill_pts = sum(_pts(x.get("key", "")) for x in kills)
        expended = s.get("expended", {})
        by_cls: Counter = Counter()
        for k, n in expended.items():
            by_cls[_wcls(k)] += n
        contacts = s.get("contacts", [])
        cdom = Counter((c.get("dom"), c.get("post")) for c in contacts)
        return {
            "id": sid, "name": s.get("name", sid), "score": s.get("score", 0), "proficiency": s.get("prof"),
            "losses": losses, "kills": kills, "lost_points": lost_pts, "kill_points": kill_pts,
            "exchange_ratio": (kill_pts / lost_pts) if lost_pts else None,
            "expended": dict(sorted(expended.items(), key=lambda kv: -kv[1])), "expended_by_class": dict(by_cls),
            "contacts": {f"{d or '?'}/{p or '?'}": n for (d, p), n in sorted(cdom.items(), key=lambda kv: str(kv[0]))},
            "force": self.force_state(sid), "passive": bool(s.get("passive")),
        }

    def timeline(self, cats: tuple[str, ...] = KEY_MESSAGE_CATS, limit: int = 60) -> list[dict[str, Any]]:
        out = [m for m in self.messages if m.get("cat") in cats]
        return out[-limit:]

    def aar(self) -> dict[str, Any]:
        sides = [self.side_report(s["id"]) for s in self.sides if not s.get("passive")]
        return {
            "file": self.path, "scenario": self.scenario_name, "scenario_id": self.scenario.get("id"),
            "theater": self.theater, "player": self.player, "start": fmt_time(self.t0), "now": fmt_time(self.t),
            "elapsed": fmt_dur(self.elapsed), "remaining": fmt_dur(max(0, self.t_end - self.t)) if self.t_end else None,
            "weather": self.weather, "result_so_far": self.result_label(), "sides": sides,
            "missions": [{"name": m.get("name"), "side": m.get("side"), "type": m.get("type"), "sub": m.get("sub"),
                          "active": m.get("active"), "units": len(m.get("units", []))} for m in self.data.get("missions", [])],
            "timeline": [{"t": fmt_time(m["t"]), "cat": m.get("cat"), "text": m.get("text")} for m in self.timeline()],
        }

    # ------------------------------------------------------------ rendering
    def aar_markdown(self) -> str:
        a = self.aar()
        L: list[str] = []
        L.append(f"# After-action report — {a['scenario']}")
        L.append("")
        L.append(f"- **Theater:** {a['theater']}")
        L.append(f"- **Player side:** {a['player']}")
        L.append(f"- **Start:** {a['start']} · **saved at:** {a['now']} · **elapsed:** {a['elapsed']}"
                 + (f" · **remaining:** {a['remaining']}" if a['remaining'] else ""))
        w = a["weather"]
        if w:
            L.append(f"- **Weather:** sea state {w.get('sea', '?')}, cloud cover {round(100 * (w.get('clouds') or 0))} %")
        L.append(f"- **Result if the scenario ended now:** {a['result_so_far']}")
        L.append("")
        L.append("## Scoreboard")
        L.append("")
        L.append("| Side | Score | Losses | Kills | Points lost | Points destroyed | Exchange ratio |")
        L.append("|---|---:|---:|---:|---:|---:|---:|")
        for s in a["sides"]:
            er = f"{s['exchange_ratio']:.2f}" if s["exchange_ratio"] is not None else "—"
            L.append(f"| {s['name']} | {s['score']} | {len(s['losses'])} | {len(s['kills'])} | {s['lost_points']} | {s['kill_points']} | {er} |")
        for s in a["sides"]:
            L.append("")
            L.append(f"## {s['name']}")
            f = s["force"]
            L.append("")
            ammo = f"{f['ammo_pct']:.0f} %" if f["ammo_pct"] is not None else "—"
            L.append(f"Surviving force: **{f['units']} units** ({', '.join(f'{n} {k}' for k, n in sorted(f['by_type'].items()))}), "
                     f"{f['points']} pts, ammunition {ammo}, {f['damaged_units']} damaged units, "
                     f"aircraft airborne {f['aircraft_airborne']} / on deck {f['aircraft_on_deck']}.")
            if s["losses"]:
                L.append("")
                L.append("**Losses**")
                L.append("")
                L.append("| Time | Unit | Type | Cause |")
                L.append("|---|---|---|---|")
                for x in s["losses"]:
                    L.append(f"| {fmt_time(x['t'])} | {x.get('name')} | {x.get('key')} | {x.get('why', '')} |")
            if s["kills"]:
                L.append("")
                L.append("**Kills**")
                L.append("")
                L.append("| Time | Target | Type |")
                L.append("|---|---|---|")
                for x in s["kills"]:
                    L.append(f"| {fmt_time(x['t'])} | {x.get('name')} | {x.get('key')} |")
            if s["expended"]:
                L.append("")
                L.append("**Munitions expended**")
                L.append("")
                L.append("| Weapon | Class | Rounds |")
                L.append("|---|---|---:|")
                for k, n in s["expended"].items():
                    L.append(f"| {_wname(k)} | {_wcls(k)} | {n} |")
            if s["contacts"]:
                L.append("")
                L.append("Contacts held (domain/posture): " + ", ".join(f"{k}: {n}" for k, n in s["contacts"].items()))
        if a["timeline"]:
            L.append("")
            L.append("## Key events")
            L.append("")
            for m in a["timeline"]:
                L.append(f"- `{m['t']}` **{m['cat']}** — {m['text']}")
        L.append("")
        return "\n".join(L)


def diff(a: SaveGame, b: SaveGame) -> dict[str, Any]:
    """What happened between two saves of the same game (b later than a)."""
    if a.scenario.get("id") != b.scenario.get("id"):
        raise SaveFormatError("the two saves are not from the same scenario")
    out: dict[str, Any] = {"from": fmt_time(a.t), "to": fmt_time(b.t), "elapsed": fmt_dur(b.t - a.t), "sides": {}}
    for s in b.sides:
        if s.get("passive"):
            continue
        try:
            sa = a.side(s["id"])
        except KeyError:
            sa = {}
        def keyset(lst: list) -> Counter:
            return Counter((x.get("name"), x.get("key"), x.get("t")) for x in lst)
        new_losses = list((keyset(s.get("losses", [])) - keyset(sa.get("losses", []))).elements())
        new_kills = list((keyset(s.get("kills", [])) - keyset(sa.get("kills", []))).elements())
        exp = Counter(s.get("expended", {}))
        exp.subtract(Counter(sa.get("expended", {})))
        out["sides"][s["id"]] = {
            "score_change": s.get("score", 0) - sa.get("score", 0),
            "new_losses": [{"name": n, "key": k} for n, k, _ in new_losses],
            "new_kills": [{"name": n, "key": k} for n, k, _ in new_kills],
            "expended": {k: v for k, v in exp.items() if v > 0},
        }
    return out


def unit_table(sg: SaveGame, sid: str | None = None) -> list[dict[str, Any]]:
    """Flat list of live units (for CSV export / spreadsheets)."""
    rows = []
    db = get_db()
    for u in sg.units:
        if u.get("dead") or (sid and u.get("side") != sid) or u.get("type") == "buoy":
            continue
        try:
            p = db.platform(u["key"])
            dp, fuel_max = p.dp, p.get("fuel") or 0
        except (UnknownKeyError, KeyError):
            dp, fuel_max = 1, 0
        ammo = defaultdict(int)
        for m in u.get("mounts", []):
            ammo[m["w"]] += m.get("n", 0)
        rows.append({
            "id": u.get("id"), "side": u.get("side"), "name": u.get("name"), "key": u.get("key"), "type": u.get("type"),
            "status": u.get("status"), "lat": round(u.get("lat", 0), 4), "lon": round(u.get("lon", 0), 4),
            "alt_ft": round(u.get("alt", 0)), "speed_kts": round(u.get("spd", 0), 1), "heading": round(u.get("hdg", 0)),
            "damage_pct": round(100 * u.get("dmg", 0) / dp, 1), "fires": u.get("fires", 0), "flooding": u.get("flood", 0),
            "fuel_pct": round(100 * u.get("fuel", 0) / fuel_max, 1) if fuel_max else None,
            "ammo": " ".join(f"{k}:{v}" for k, v in sorted(ammo.items())),
        })
    return rows


__all__ = ["SaveGame", "SaveFormatError", "diff", "unit_table", "fmt_time", "fmt_dur", "DEFAULT_LEVELS"]
