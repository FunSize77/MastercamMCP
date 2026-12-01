"""Independent checks of posted G-code (Fanuc-style mills) before it goes to a machine.

This reads the NC file as the control would, line by line with modal state, and reports what a careful programmer
looks for: zero feeds, cutting with the spindle off, H/D numbers that do not match the tool, rapids into the stock
zone, moves outside the machine's travel, a missing program end. It is a review aid, not a simulation: it does not
know the part or the fixture.
"""

from __future__ import annotations

import math
import re
from typing import Any

_WORD = re.compile(r"([A-Z])\s*([-+]?\d*\.?\d+)")
_COMMENT = re.compile(r"\(.*?\)|;.*$")


def _arc_bounds(a: list[float], b: list[float], i: float, j: float, cw: bool) -> tuple[list[float], list[float]]:
    """XY bounding box of a G17 arc from a to b around a + (i, j)."""
    cx, cy = a[0] + i, a[1] + j
    r = math.hypot(i, j)
    s = math.atan2(a[1] - cy, a[0] - cx)
    e = math.atan2(b[1] - cy, b[0] - cx)
    sweep = e - s
    if cw and sweep >= -1e-12:
        sweep -= 2 * math.pi
    if not cw and sweep <= 1e-12:
        sweep += 2 * math.pi
    xs, ys = [a[0], b[0]], [a[1], b[1]]
    for k in range(-4, 5):
        q = k * math.pi / 2
        t = (q - s) / sweep if sweep else 2
        if 0 < t < 1:
            xs.append(cx + r * math.cos(q))
            ys.append(cy + r * math.sin(q))
    return [min(xs), min(ys)], [max(xs), max(ys)]


def check_nc(
    text: str,
    travel_limits: dict[str, list[float]] | None = None,
    stock_top_z: float | None = None,
    max_lines: int = 2_000_000,
) -> dict[str, Any]:
    """Check G-code. travel_limits: {"x": [min, max], "y": [...], "z": [...]} in program coordinates.
    stock_top_z: rapids below this Z (other than straight up/down onto a cycle's R plane) are flagged."""
    issues: list[dict[str, Any]] = []

    def issue(line: int, severity: str, message: str) -> None:
        if len(issues) < 500:
            issues.append({"line": line, "severity": severity, "message": message})

    pos: list[float | None] = [None, None, None]
    absolute = True
    motion = 0  # 0 rapid, 1 feed, 2 cw, 3 ccw
    cycle: int | None = None
    feed = 0.0
    spindle_on = False
    rpm = 0.0
    tool_ready: int | None = None
    tool: int | None = None
    h_active: int | None = None
    plane = 17
    ended = False
    program = None
    lo = [math.inf] * 3
    hi = [-math.inf] * 3
    tools: dict[int, dict[str, Any]] = {}
    lines = text.splitlines()[:max_lines]
    feed_moves = rapid_moves = 0

    def stat(t: int | None) -> dict[str, Any] | None:
        if t is None:
            return None
        return tools.setdefault(t, {"tool": t, "h": set(), "d": set(), "min_z": math.inf, "max_z": -math.inf, "feeds": set(), "rpm": set(), "first_line": None})

    def reach(p: list[float], line: int) -> None:
        for k in range(3):
            lo[k] = min(lo[k], p[k])
            hi[k] = max(hi[k], p[k])
        if travel_limits:
            for k, ax in enumerate("xyz"):
                lim = travel_limits.get(ax) or travel_limits.get(ax.upper())
                if lim and not (lim[0] - 1e-9 <= p[k] <= lim[1] + 1e-9):
                    issue(line, "error", f"{ax.upper()}{p[k]:.4f} is outside the travel {lim[0]} .. {lim[1]}")

    for n, raw in enumerate(lines, 1):
        stripped = raw.strip()
        if n <= 3 and program is None and (m := re.match(r"^[O:](\d+)", stripped)):
            program = m.group(1)
        code = _COMMENT.sub("", raw.upper())
        words = _WORD.findall(code)
        if not words:
            continue
        g = [float(v) for k, v in words if k == "G"]
        m_codes = [int(float(v)) for k, v in words if k == "M"]
        val = {k: float(v) for k, v in words if k not in "GMN"}

        if "T" in val:
            tool_ready = int(val["T"])
        if 6 in m_codes:
            if tool_ready is None:
                issue(n, "error", "M6 tool change without a T number")
            tool = tool_ready
            spindle_on = False
            h_active = None
            s = stat(tool)
            if s is not None and s["first_line"] is None:
                s["first_line"] = n
            pos[2] = None  # tool change position is machine-specific
        if "S" in val:
            rpm = val["S"]
        # M29 S..: rigid-tap mode; the control runs the spindle in sync with Z in the following G84/G74.
        if 3 in m_codes or 4 in m_codes or 29 in m_codes:
            spindle_on = True
            if rpm <= 0:
                issue(n, "error", "Spindle started with S0")
            if (s := stat(tool)) is not None:
                s["rpm"].add(rpm)
        if 5 in m_codes:
            spindle_on = False
        if any(c in m_codes for c in (30, 2)):
            ended = True
        if "F" in val:
            feed = val["F"]
        for q in g:
            if q in (0, 1, 2, 3):
                motion = int(q)
                cycle = None
            elif q == 80:
                cycle = None
            elif q in (73, 74, 76, 81, 82, 83, 84, 85, 86, 89) or q == 84.2 or q == 84.3:
                cycle = int(q)
            elif q == 90:
                absolute = True
            elif q == 91:
                absolute = False
            elif q in (17, 18, 19):
                plane = int(q)
            elif q in (43, 44):
                h = int(val.get("H", -1))
                h_active = h
                if (s := stat(tool)) is not None:
                    s["h"].add(h)
                if tool is not None and h != tool:
                    issue(n, "warning", f"Tool T{tool} uses length offset H{h}")
            elif q in (41, 42) and "D" in val:
                if (s := stat(tool)) is not None:
                    s["d"].add(int(val["D"]))
                if tool is not None and int(val["D"]) != tool:
                    issue(n, "warning", f"Tool T{tool} uses diameter offset D{int(val['D'])}")
        if 28 in g or 53 in g or 30 in g:
            continue  # machine-coordinate moves (home, tool change) are not program coordinates
        if not absolute:
            if any(k in val for k in "XYZ"):
                issue(n, "info", "Incremental (G91) move not followed; check it by hand")
            continue
        if not any(k in val for k in "XYZ"):
            continue

        new = [val.get("X", pos[0]), val.get("Y", pos[1]), val.get("Z", pos[2])]
        s = stat(tool)
        if cycle is not None:
            # A canned cycle hole: rapid to XY at the initial plane, to R, feed to Z.
            z_bottom = val.get("Z")
            r_plane = val.get("R")
            if feed <= 0:
                issue(n, "error", "Canned cycle with F0")
            if not spindle_on:
                issue(n, "error", "Canned cycle with the spindle off")
            if h_active is None and tool is not None:
                issue(n, "warning", f"Cutting with T{tool} before G43 H")
            xyz = [c if c is not None else 0.0 for c in new[:2]] + [z_bottom if z_bottom is not None else (new[2] or 0.0)]
            reach(xyz, n)
            if s is not None:
                if z_bottom is not None:
                    s["min_z"] = min(s["min_z"], z_bottom)
                if r_plane is not None:
                    s["max_z"] = max(s["max_z"], r_plane)
                s["feeds"].add(feed)
            if z_bottom is not None and r_plane is not None and z_bottom > r_plane:
                issue(n, "error", f"Cycle bottom Z{z_bottom} is above its R plane R{r_plane}")
            feed_moves += 1
            pos = [xyz[0], xyz[1], pos[2]]
            continue

        if any(c is None for c in new):
            pos = new  # position not known yet (first move after a tool change sets it)
            continue
        p: list[float] = [float(c) for c in new]  # type: ignore[arg-type]
        if motion == 0:
            rapid_moves += 1
            if stock_top_z is not None and pos[2] is not None and None not in pos:
                below = min(p[2], pos[2]) < stock_top_z - 1e-9  # type: ignore[type-var]
                moves_xy = math.hypot(p[0] - pos[0], p[1] - pos[1]) > 1e-6  # type: ignore[operator]
                if below and moves_xy:
                    issue(n, "error", f"Rapid move in XY below the stock top (Z{min(p[2], pos[2]):.4f} < {stock_top_z})")  # type: ignore[type-var]
                elif p[2] < stock_top_z - 1e-9 and p[2] < pos[2]:  # type: ignore[operator]
                    issue(n, "error", f"Rapid plunge to Z{p[2]:.4f}, below the stock top {stock_top_z}")
            reach(p, n)
        else:
            feed_moves += 1
            if feed <= 0:
                issue(n, "error", f"G{motion} move with F0")
            if not spindle_on:
                issue(n, "error", f"G{motion} move with the spindle off")
            if h_active is None and tool is not None:
                issue(n, "warning", f"Cutting with T{tool} before G43 H")
            if motion in (2, 3) and plane == 17 and None not in pos and ("I" in val or "J" in val):
                bmin, bmax = _arc_bounds(pos, p, val.get("I", 0.0), val.get("J", 0.0), motion == 2)  # type: ignore[arg-type]
                reach([bmin[0], bmin[1], p[2]], n)
                reach([bmax[0], bmax[1], p[2]], n)
            else:
                reach(p, n)
            if s is not None:
                s["min_z"] = min(s["min_z"], p[2])
                s["max_z"] = max(s["max_z"], p[2])
                s["feeds"].add(feed)
        pos = p

    if not ended:
        issue(len(lines), "error", "No program end (M30 or M2)")
    if feed_moves == 0:
        issue(len(lines), "warning", "No cutting moves found")

    def clean(s: dict[str, Any]) -> dict[str, Any]:
        out = dict(s)
        for k in ("h", "d", "feeds", "rpm"):
            out[k] = sorted(x for x in s[k] if x is not None)
        for k in ("min_z", "max_z"):
            out[k] = None if math.isinf(s[k]) else round(s[k], 4)
        return out

    errors = sum(i["severity"] == "error" for i in issues)
    warnings = sum(i["severity"] == "warning" for i in issues)
    return {
        "ok": errors == 0,
        "errors": errors,
        "warnings": warnings,
        "issues": issues,
        "program_number": program,
        "lines": len(lines),
        "feed_moves": feed_moves,
        "rapid_moves": rapid_moves,
        "extents": None if math.isinf(lo[0]) else {"min": [round(v, 4) for v in lo], "max": [round(v, 4) for v in hi]},
        "tools": [clean(tools[t]) for t in sorted(tools)],
        "note": "A review aid, not a simulation: it does not know the part, the stock shape or the fixture. Verify in simulation.",
    }
