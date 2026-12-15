"""Small table renderer: aligned text, GitHub Markdown, CSV or JSON."""
from __future__ import annotations

import csv
import io
import json
import math
from typing import Any, Iterable, Sequence

FORMATS = ("text", "md", "csv", "json")


def _cell(v: Any, digits: int = 2) -> str:
    if v is None:
        return "—"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        if math.isinf(v):
            return "∞"
        if v == int(v) and abs(v) < 1e9:
            return str(int(v))
        return f"{v:.{digits}f}"
    if isinstance(v, (list, tuple)):
        return ", ".join(_cell(x, digits) for x in v)
    if isinstance(v, dict):
        return ", ".join(f"{k}×{_cell(x, digits)}" for k, x in v.items())
    return str(v)


def render(rows: Sequence[dict[str, Any]], columns: Sequence[str] | None = None, fmt: str = "text",
           headers: dict[str, str] | None = None, digits: int = 2, title: str | None = None) -> str:
    rows = list(rows)
    if columns is None:
        columns = list(rows[0].keys()) if rows else []
    headers = headers or {}
    if fmt == "json":
        return json.dumps([{c: r.get(c) for c in columns} for r in rows], indent=2, ensure_ascii=False, default=str)
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow([headers.get(c, c) for c in columns])
        for r in rows:
            w.writerow(["" if r.get(c) is None else r.get(c) for c in columns])
        return buf.getvalue()
    head = [headers.get(c, c) for c in columns]
    body = [[_cell(r.get(c), digits) for c in columns] for r in rows]
    numeric = [all(_is_num(r.get(c)) for r in rows if r.get(c) is not None) and any(r.get(c) is not None for r in rows) for c in columns]
    if fmt == "md":
        out = [f"**{title}**", ""] if title else []
        out.append("| " + " | ".join(head) + " |")
        out.append("|" + "|".join("---:" if n else "---" for n in numeric) + "|")
        out += ["| " + " | ".join(x.replace("|", "\\|") for x in row) + " |" for row in body]
        return "\n".join(out)
    widths = [max([len(h)] + [len(row[i]) for row in body]) for i, h in enumerate(head)]
    def line(cells: Iterable[str]) -> str:
        return "  ".join(c.rjust(w) if n else c.ljust(w) for c, w, n in zip(cells, widths, numeric)).rstrip()
    out = [title, ""] if title else []
    out.append(line(head))
    out.append("  ".join("─" * w for w in widths))
    out += [line(row) for row in body]
    return "\n".join(out)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def bar(frac: float, width: int = 24) -> str:
    frac = max(0.0, min(1.0, frac))
    full = int(frac * width)
    rest = frac * width - full
    part = " ▏▎▍▌▋▊▉"[int(rest * 8)] if full < width else ""
    return ("█" * full + part).ljust(width)


def histogram(counts: dict[Any, int], width: int = 30) -> str:
    total = sum(counts.values()) or 1
    m = max(counts.values()) if counts else 1
    lines = []
    for k, v in counts.items():
        lines.append(f"{str(k).rjust(4)}  {bar(v / m, width)} {100 * v / total:5.1f} %")
    return "\n".join(lines)


__all__ = ["render", "bar", "histogram", "FORMATS"]
