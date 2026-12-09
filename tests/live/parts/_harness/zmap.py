"""Z-map (height field) material removal from posted NC, compared with the finished part's analytic heights.

Independent of Mastercam: the program is swept tool by tool through a grid of stock heights. Each tool has a
profile (flat, ball, vee/drill point), so a chamfer mill or a drill tip is not mistaken for a gouge.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .nc import Program, arc_points


@dataclass
class ToolShape:
    radius: float
    kind: str = "flat"        # flat, ball, vee
    tip_radius: float = 0.0   # vee: flat at the tip (0 = sharp)
    half_angle: float = 45.0  # vee: degrees from the axis (drill 118 deg point -> 59)

    def lift(self, d: np.ndarray) -> np.ndarray:
        """Height of the tool's surface above its tip at radial distance d (inf outside the tool)."""
        out = np.full(d.shape, np.inf)
        inside = d <= self.radius
        if self.kind == "flat":
            out[inside] = 0.0
        elif self.kind == "ball":
            out[inside] = self.radius - np.sqrt(np.maximum(self.radius ** 2 - d[inside] ** 2, 0))
        else:
            out[inside] = np.maximum(d[inside] - self.tip_radius, 0) / math.tan(math.radians(self.half_angle))
        return out


class ZMap:
    def __init__(self, xmin: float, xmax: float, ymin: float, ymax: float, top: float, res: float):
        self.res = res
        self.x = np.arange(xmin + res / 2, xmax, res)
        self.y = np.arange(ymin + res / 2, ymax, res)
        self.z = np.full((len(self.y), len(self.x)), float(top))
        self.top = top
        self.rapid_hits: list[dict] = []

    def _window(self, cx: float, cy: float, r: float):
        i0 = max(int((cx - r - self.x[0]) / self.res) - 1, 0)
        i1 = min(int((cx + r - self.x[0]) / self.res) + 2, len(self.x))
        j0 = max(int((cy - r - self.y[0]) / self.res) - 1, 0)
        j1 = min(int((cy + r - self.y[0]) / self.res) + 2, len(self.y))
        return j0, j1, i0, i1

    def stamp(self, cx: float, cy: float, cz: float, tool: ToolShape, rapid: bool = False, line: int = 0) -> None:
        j0, j1, i0, i1 = self._window(cx, cy, tool.radius)
        if j0 >= j1 or i0 >= i1:
            return
        xs = self.x[i0:i1][None, :]
        ys = self.y[j0:j1][:, None]
        surf = cz + tool.lift(np.hypot(xs - cx, ys - cy))
        win = self.z[j0:j1, i0:i1]
        if rapid:
            depth = float(np.max(win - surf))
            if depth > 0.002 and len(self.rapid_hits) < 50:
                self.rapid_hits.append({"line": line, "at": [round(cx, 4), round(cy, 4), round(cz, 4)], "into_stock": round(depth, 4)})
        np.minimum(win, surf, out=win)

    def run(self, prog: Program, tools: dict[int, ToolShape], only_tools: set[int] | None = None, recorder=None) -> None:
        step = self.res / 2
        last_tool = None
        for m in prog.moves:
            if only_tools is not None and m.tool not in only_tools:
                continue
            shape = tools.get(m.tool)
            if shape is None:
                continue
            if m.kind == "arc":
                pts = list(arc_points(m, step))
            else:
                (sx, sy, sz), (ex, ey, ez) = m.start, m.end
                n = max(1, int(math.dist((sx, sy), (ex, ey)) / step) + 1)
                pts = [(sx + (ex - sx) * t / n, sy + (ey - sy) * t / n, sz + (ez - sz) * t / n) for t in range(n + 1)]
            if recorder is not None and m.tool != last_tool:
                if last_tool is not None:
                    recorder.grab(self, f"T{last_tool} done")
                last_tool = m.tool
            for p in pts:
                self.stamp(p[0], p[1], p[2], shape, rapid=m.kind == "rapid", line=m.line)
                if recorder is not None and m.kind != "rapid":
                    recorder.stamp(self, f"T{m.tool}  line {m.line}  Z{p[2]:.4f}")
        if recorder is not None and last_tool is not None:
            recorder.grab(self, f"T{last_tool} done: program complete")

    def compare(self, expected, band: float, tol: float) -> dict:
        """expected(X, Y) -> (finished Z array, distance-to-nearest-feature-edge array). Cells within `band` of an edge
        are skipped (grid aliasing). Gouge: cut below finished Z. Left: material above finished Z."""
        X, Y = np.meshgrid(self.x, self.y)
        zexp, edge = expected(X, Y)
        mask = edge > band
        diff = self.z - zexp
        gouge = (diff < -tol) & mask
        left = (diff > tol) & mask

        def worst(sel, sign):
            if not sel.any():
                return None
            d = np.where(sel, diff * sign, -np.inf)
            j, i = np.unravel_index(np.argmax(d), d.shape)
            return {"at": [round(float(self.x[i]), 4), round(float(self.y[j]), 4)], "by": round(float(abs(diff[j, i])), 4),
                    "cut_z": round(float(self.z[j, i]), 4), "finished_z": round(float(zexp[j, i]), 4)}

        return {"cells_checked": int(mask.sum()), "gouge_cells": int(gouge.sum()), "left_cells": int(left.sum()),
                "worst_gouge": worst(gouge, -1), "worst_left": worst(left, 1), "rapid_hits": self.rapid_hits[:5]}


# ---------------------------------------------------------------- analytic shapes (signed distance, inside < 0)

def sd_circle(X, Y, cx, cy, r):
    return np.hypot(X - cx, Y - cy) - r


def sd_rounded_rect(X, Y, cx, cy, w, h, r):
    qx = np.abs(X - cx) - (w / 2 - r)
    qy = np.abs(Y - cy) - (h / 2 - r)
    outside = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0))
    inside = np.minimum(np.maximum(qx, qy), 0)
    return outside + inside - r
