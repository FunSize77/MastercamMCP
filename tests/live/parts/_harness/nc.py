"""Independent reader for Fanuc-style posted NC (does not use the server's own nc_check).

Turns a program into motion segments per tool, plus the facts tests assert on: canned cycles, work offsets,
B positions, spindle speeds, feeds, H/D numbers and the depth of every hole.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

WORD = re.compile(r"([A-Z])\s*([-+]?\d*\.?\d+)")
CYCLES = {73, 74, 76, 81, 82, 83, 84, 85, 86, 87, 88, 89}


@dataclass
class Move:
    kind: str            # rapid, feed, arc, cycle
    tool: int
    start: tuple         # (x, y, z)
    end: tuple
    feed: float | None = None
    center: tuple | None = None
    cw: bool = False
    line: int = 0
    offset: str = ""
    b: float | None = None


@dataclass
class Hole:
    tool: int
    cycle: int
    x: float
    y: float
    z: float             # cycle bottom
    r: float | None
    q: float | None
    p: float | None
    f: float | None
    offset: str
    b: float | None
    line: int


@dataclass
class Program:
    path: str
    lines: list[str]
    moves: list[Move] = field(default_factory=list)
    holes: list[Hole] = field(default_factory=list)
    tools: list[int] = field(default_factory=list)             # in tool-change order
    spindle: dict[int, list[float]] = field(default_factory=dict)
    feeds: dict[int, list[float]] = field(default_factory=dict)
    h_numbers: dict[int, set] = field(default_factory=dict)
    d_numbers: dict[int, set] = field(default_factory=dict)
    offsets: dict[int, set] = field(default_factory=dict)       # tool -> {"G54", ...}
    b_positions: dict[int, set] = field(default_factory=dict)  # tool -> {0.0, 90.0}
    gcodes: set = field(default_factory=set)
    mcodes: set = field(default_factory=set)
    comments: list[str] = field(default_factory=list)
    arcs_in_plane: dict[int, int] = field(default_factory=dict)  # G17/G18/G19 -> arc count

    def min_z(self, tool: int | None = None) -> float | None:
        zs = [m.end[2] for m in self.moves if (tool is None or m.tool == tool) and m.kind != "rapid"]
        zs += [h.z for h in self.holes if tool is None or h.tool == tool]
        return min(zs) if zs else None

    def holes_of(self, tool: int) -> list[Hole]:
        return [h for h in self.holes if h.tool == tool]

    def cycles_of(self, tool: int) -> set[int]:
        return {h.cycle for h in self.holes if h.tool == tool}

    def xy_extents(self, tool: int | None = None, cutting_only: bool = True):
        pts = [m.end for m in self.moves if (tool is None or m.tool == tool) and (not cutting_only or m.kind != "rapid")]
        pts += [(h.x, h.y, h.z) for h in self.holes if tool is None or h.tool == tool]
        if not pts:
            return None
        return [min(p[0] for p in pts), min(p[1] for p in pts)], [max(p[0] for p in pts), max(p[1] for p in pts)]


def read(path: str | Path) -> Program:
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    prog = Program(str(path), text.splitlines())
    x = y = z = 0.0
    have_xyz = [False, False, False]
    mode = 0            # 0/1/2/3 or a cycle number
    absolute = True
    plane = 17
    tool = 0
    pending_tool = 0
    feed = None
    offset = ""
    b = None
    r_plane = None
    q = p = None
    cyc_z = None
    for n, raw in enumerate(prog.lines, 1):
        line = raw.strip()
        for c in re.findall(r"\(([^)]*)\)", line):
            prog.comments.append(c)
        line = re.sub(r"\([^)]*\)", "", line).upper()
        if not line or line.startswith("%") or line.startswith("O") and not re.search(r"[GXYZM]", line[1:]):
            continue
        words = [(k, float(v)) for k, v in WORD.findall(line)]
        gs = [int(round(v)) if abs(v - round(v)) < 1e-6 else v for k, v in words if k == "G"]
        ms = [int(v) for k, v in words if k == "M"]
        vals = {k: v for k, v in words if k not in "GMN"}
        prog.gcodes.update(gs)
        prog.mcodes.update(ms)
        for g in gs:
            if g in (90, 91):
                absolute = g == 90
            elif g in (17, 18, 19):
                plane = g
            elif g in (0, 1, 2, 3):
                mode = g
            elif g in CYCLES:
                mode = g
                cyc_z = None
            elif g == 80:
                mode = 0 if mode in CYCLES else mode
            elif isinstance(g, (int, float)) and 54 <= g <= 59 or g == 54.1:
                offset = f"G{g}"
        if "P" in vals and 54.1 in gs:
            offset = f"G54.1 P{int(vals['P'])}"
        if "T" in vals:
            pending_tool = int(vals["T"])
        if 6 in ms:
            tool = pending_tool
            prog.tools.append(tool)
        if "S" in vals and tool:
            prog.spindle.setdefault(tool, []).append(vals["S"])
        if "F" in vals:
            feed = vals["F"]
            prog.feeds.setdefault(tool, []).append(feed)
        if "H" in vals and 43 in gs or "H" in vals and 44 in gs:
            prog.h_numbers.setdefault(tool, set()).add(int(vals["H"]))
        if "D" in vals and (41 in gs or 42 in gs):
            prog.d_numbers.setdefault(tool, set()).add(int(vals["D"]))
        if "B" in vals:
            b = vals["B"]
        if offset:
            prog.offsets.setdefault(tool, set()).add(offset)
        if b is not None:
            prog.b_positions.setdefault(tool, set()).add(round(b, 3))
        if 28 in gs or 30 in gs or 53 in gs or 65 in gs or 10 in gs or 4 in gs:
            continue  # machine-coordinate / macro / dwell blocks: no part motion
        has_xyz = any(k in vals for k in "XYZ")
        if mode in CYCLES:
            if "R" in vals:
                r_plane = vals["R"]
            if "Q" in vals:
                q = vals["Q"]
            if "P" in vals and 54.1 not in gs:
                p = vals["P"]
            if "Z" in vals:
                cyc_z = vals["Z"] if absolute else z + vals["Z"]
            hx = vals.get("X", x) if absolute else x + vals.get("X", 0)
            hy = vals.get("Y", y) if absolute else y + vals.get("Y", 0)
            if has_xyz and cyc_z is not None:
                prog.holes.append(Hole(tool, mode, hx, hy, cyc_z, r_plane, q, p, feed, offset, b, n))
                prog.moves.append(Move("cycle", tool, (hx, hy, r_plane if r_plane is not None else z), (hx, hy, cyc_z), feed, line=n, offset=offset, b=b))
            x, y = hx, hy
            continue
        if not has_xyz:
            continue
        nx = vals.get("X", x) if absolute else x + vals.get("X", 0)
        ny = vals.get("Y", y) if absolute else y + vals.get("Y", 0)
        nz = vals.get("Z", z) if absolute else z + vals.get("Z", 0)
        if not all(have_xyz):
            # first positioning after a tool change: unknown start, treat as a jump
            for i, k in enumerate("XYZ"):
                if k in vals:
                    have_xyz[i] = True
            x, y, z = nx, ny, nz
            continue
        start = (x, y, z)
        end = (nx, ny, nz)
        if mode in (2, 3):
            prog.arcs_in_plane[plane] = prog.arcs_in_plane.get(plane, 0) + 1
            center = None
            if plane == 17:
                if "I" in vals or "J" in vals:
                    center = (x + vals.get("I", 0), y + vals.get("J", 0))
                elif "R" in vals:
                    center = _center_from_r(start, end, vals["R"], mode == 2)
            prog.moves.append(Move("arc" if center else "feed", tool, start, end, feed, center, mode == 2, n, offset, b))
        else:
            prog.moves.append(Move("rapid" if mode == 0 else "feed", tool, start, end, feed, line=n, offset=offset, b=b))
        x, y, z = nx, ny, nz
    return prog


def _center_from_r(s, e, r, cw):
    dx, dy = e[0] - s[0], e[1] - s[1]
    d = math.hypot(dx, dy)
    if d == 0 or abs(r) < d / 2:
        return None
    h = math.sqrt(max(r * r - d * d / 4, 0))
    mx, my = (s[0] + e[0]) / 2, (s[1] + e[1]) / 2
    ux, uy = -dy / d, dx / d
    sign = (1 if cw else -1) * (1 if r > 0 else -1)
    return (mx - sign * h * ux, my - sign * h * uy)


def arc_points(m: Move, step: float):
    """Points along an XY arc (G17), z interpolated (helix)."""
    cx, cy = m.center
    sx, sy, sz = m.start
    ex, ey, ez = m.end
    r = math.hypot(sx - cx, sy - cy)
    a0 = math.atan2(sy - cy, sx - cx)
    a1 = math.atan2(ey - cy, ex - cx)
    sweep = a1 - a0
    if m.cw:
        if sweep >= -1e-9:
            sweep -= 2 * math.pi
    else:
        if sweep <= 1e-9:
            sweep += 2 * math.pi
    n = max(2, int(abs(sweep) * r / step) + 1)
    for i in range(n + 1):
        t = i / n
        a = a0 + sweep * t
        yield (cx + r * math.cos(a), cy + r * math.sin(a), sz + (ez - sz) * t)
