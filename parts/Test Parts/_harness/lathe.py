"""Lathe NC (Fanuc style, X as diameter, Z along the spindle) read independently of Mastercam, and a turned profile
simulated from it.

The profile is a radius-per-Z map of the bar: each cutting move of an OD tool lowers the radius left at the Z values
its cutting point passes. Grooving and cutoff blades cut their full width (toward +Z from the programmed point, the
reference corner). Turning inserts are modeled by their cutting point only, so the map is only compared away from
shoulders and corners, where the nose radius and the insert's angles matter. Canned cycles (G76 threading, drilling at
X0) are read but not simulated: check their words instead.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

WORD = re.compile(r"([A-Z])\s*([-+]?\d*\.?\d+)")


@dataclass
class Move:
    line: int
    tool: int
    kind: str                      # rapid, line, arc
    start: tuple[float, float]     # (radius, z); radius is X/2, negative past the centreline
    end: tuple[float, float]
    center: tuple[float, float] | None = None
    feed: float | None = None
    op: str = ""


@dataclass
class Program:
    path: str
    lines: list[str]
    moves: list[Move] = field(default_factory=list)
    tools: list[int] = field(default_factory=list)              # in the order they are called
    offsets: dict[int, set[int]] = field(default_factory=dict)  # tool -> wear/geometry offset numbers (T0101 -> 1)
    ops: list[tuple[int, str]] = field(default_factory=list)    # (line, op comment)
    mcodes: set[int] = field(default_factory=set)
    blocks: list[tuple[int, str, dict]] = field(default_factory=list)  # (line, op, words) of every block, for G76/G50/G96

    def section(self, op: str) -> list[Move]:
        return [m for m in self.moves if m.op == op]

    def words(self, op: str | None = None, letter: str | None = None) -> list[dict]:
        return [w for _, o, w in self.blocks if (op is None or o == op) and (letter is None or letter in w)]


def read(path: str | Path, op_names: list[str] | None = None) -> Program:
    """op_names: the comment lines that start each operation, e.g. ["FACE", "ROUGH OD"]."""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    prog = Program(str(path), text.splitlines())
    names = {n.upper() for n in (op_names or [])}
    r = z = None
    mode = 0
    tool = 0
    feed = None
    op = ""
    for n, raw in enumerate(prog.lines, 1):
        comments = re.findall(r"\(([^)]*)\)", raw)
        for c in comments:
            if c.strip().upper() in names:
                op = c.strip().upper()
                prog.ops.append((n, op))
        line = re.sub(r"\([^)]*\)", "", raw).strip().upper()
        if not line or line.startswith("%") or (line.startswith("O") and not re.search(r"[GXZM]", line[1:])):
            continue
        words: dict[str, list[float]] = {}
        for k, v in WORD.findall(line):
            words.setdefault(k, []).append(float(v))
        flat = {k: v[0] for k, v in words.items()}
        prog.blocks.append((n, op, {**flat, "G": words.get("G", [])}))
        prog.mcodes |= {int(m) for m in words.get("M", [])}
        if "T" in words:
            t = int(round(words["T"][0]))
            num, off = (t // 100, t % 100) if t >= 100 else (t, 0)
            if off:  # T0100 cancels the offset
                tool = num
                prog.tools.append(num)
                prog.offsets.setdefault(num, set()).add(off)
        gs = [int(round(g)) for g in words.get("G", [])]
        if 28 in gs:
            r = z = None  # at the machine's reference position: the next tool starts from an unknown point
            continue
        if any(g in (76, 50, 74, 75) for g in gs):
            continue  # canned cycles, spindle clamp: positions here are not cutting moves
        for g in gs:
            if g in (0, 1, 2, 3):
                mode = g
        if "F" in words:
            feed = words["F"][0]
        nr = words["X"][0] / 2 if "X" in words else r   # signed: past the centreline is negative
        nz = words["Z"][0] if "Z" in words else z
        if ("X" in words or "Z" in words) and r is not None and z is not None:
            kind = {0: "rapid", 1: "line", 2: "arc", 3: "arc"}[mode]
            center = None
            if kind == "arc":
                # I is the radius-valued X offset to the centre, K the Z offset (Fanuc lathe).
                if "I" in words or "K" in words:
                    center = (r + words.get("I", [0.0])[0], z + words.get("K", [0.0])[0])
                elif "R" in words:
                    center = _center_from_r((r, z), (nr, nz), words["R"][0])
                else:
                    kind = "line"
            prog.moves.append(Move(n, tool, kind, (r, z), (nr, nz), center, feed, op))
        r, z = nr, nz
    return prog


def _center_from_r(s, e, rad):
    mx, mz = (s[0] + e[0]) / 2, (s[1] + e[1]) / 2
    d = math.dist(s, e)
    h = math.sqrt(max(rad * rad - (d / 2) ** 2, 0))
    ux, uz = (e[0] - s[0]) / d, (e[1] - s[1]) / d
    return (mx - uz * h, mz + ux * h)


def points(m: Move, step: float):
    """Points (radius, z) along a move. Arcs take the shorter way round (lathe finishing arcs are under 180 degrees)."""
    (sr, sz), (er, ez) = m.start, m.end
    if m.kind == "arc" and m.center:
        cr, cz = m.center
        rad = math.hypot(sr - cr, sz - cz)
        a0, a1 = math.atan2(sz - cz, sr - cr), math.atan2(ez - cz, er - cr)
        da = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi
        n = max(1, int(abs(da) * rad / step) + 1)
        return [(cr + rad * math.cos(a0 + da * i / n), cz + rad * math.sin(a0 + da * i / n)) for i in range(n + 1)]
    n = max(1, int(math.dist((sr, sz), (er, ez)) / step) + 1)
    return [(sr + (er - sr) * i / n, sz + (ez - sz) * i / n) for i in range(n + 1)]


class Profile:
    """Radius of the bar left at each Z."""

    def __init__(self, radius: float, z_min: float, z_max: float, res: float = 0.001):
        self.res = res
        self.z = np.arange(z_min + res / 2, z_max, res)
        self.r = np.full(len(self.z), float(radius))
        self.rapid_hits: list[dict] = []

    def _span(self, z0: float, z1: float) -> slice:
        lo, hi = min(z0, z1), max(z0, z1)
        i0 = int(math.floor((lo - self.z[0]) / self.res + 0.5))
        i1 = int(math.floor((hi - self.z[0]) / self.res + 0.5)) + 1
        return slice(max(i0, 0), max(min(i1, len(self.z)), 0))

    def run(self, prog: Program, widths: dict[int, float], facing_ops: set[str] = frozenset()) -> None:
        """widths: the OD tools to simulate, tool -> blade width toward +Z (0 for a turning insert).
        facing_ops: in these operations a feed move across the face (constant Z, toward the centre) removes all the
        stock in front of it, so the bar's end is cut back to that Z."""
        for m in prog.moves:
            if m.tool not in widths:
                continue
            w = widths[m.tool]
            facing = (m.op in facing_ops and m.kind == "line" and abs(m.end[1] - m.start[1]) < 1e-6 and m.end[0] < m.start[0])
            for pr, pz in points(m, self.res / 2):
                sl = self._span(pz, self.z[-1] + self.res if facing else pz + w)
                if sl.start >= sl.stop:
                    continue
                if m.kind == "rapid":
                    depth = float(np.max(self.r[sl] - max(pr, 0)))
                    if depth > 0.002 and len(self.rapid_hits) < 20:
                        self.rapid_hits.append({"line": m.line, "tool": m.tool, "at": [round(pr * 2, 4), round(pz, 4)], "into_stock": round(depth, 4)})
                    continue  # a rapid that hits stock is reported, not counted as cutting
                np.minimum(self.r[sl], max(pr, 0.0), out=self.r[sl])

    def diameter_at(self, z: float) -> float:
        return round(float(self.r[min(max(int((z - self.z[0]) / self.res), 0), len(self.z) - 1)] * 2), 4)

    def compare(self, cylinders: list[tuple[float, float, float]], band: float, tol: float) -> dict:
        """cylinders: the straight diameters of the design as (z_from, z_to, diameter). Each is checked from `band`
        inside its ends. Only straight diameters are compared: on chamfers and fillets the programmed point (the
        insert's imaginary tip) is not on the surface."""
        rows = []
        gouge = left = checked = 0
        worst_g = worst_l = None
        for z0, z1, dia in cylinders:
            lo, hi = min(z0, z1) + band, max(z0, z1) - band
            sel = (self.z >= lo) & (self.z <= hi)
            if not sel.any():
                continue
            diff = self.r[sel] - dia / 2
            checked += int(sel.sum())
            g, l_ = int((diff < -tol).sum()), int((diff > tol).sum())
            gouge, left = gouge + g, left + l_
            row = {"z": [z0, z1], "design_diameter": dia, "min_cut_diameter": round(float(self.r[sel].min() * 2), 4),
                   "max_cut_diameter": round(float(self.r[sel].max() * 2), 4)}
            rows.append(row)
            if g and (worst_g is None or -diff.min() > worst_g["by_radius"]):
                worst_g = {**row, "by_radius": round(float(-diff.min()), 4)}
            if l_ and (worst_l is None or diff.max() > worst_l["by_radius"]):
                worst_l = {**row, "by_radius": round(float(diff.max()), 4)}
        return {"z_checked": checked, "gouge_z": gouge, "left_z": left, "worst_gouge": worst_g, "worst_left": worst_l,
                "diameters": rows, "rapid_hits": self.rapid_hits[:5]}
