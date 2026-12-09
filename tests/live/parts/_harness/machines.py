"""Test machines: a Mastercam machine definition + the matching Mastercam simulation machine + shop limits.

Profiles live in tests/live/machines/*.json. Axis travel is read from the simulation machine's XML (the same file
Mastercam's Machine Simulation uses), so the envelope check and Mastercam's simulation agree on the machine.

The envelope check is a simplified model, stated in each profile's setup.note:
    machine = program position + work offset (+ tool gauge length on Z)
It catches over-travel, impossible rotary moves, and spindle / feed / tool-capacity limits. It is not a collision check.
"""

from __future__ import annotations

import json
import os
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw

from .nc import Program

MACHINES_DIR = Path(__file__).resolve().parents[2] / "machines"  # tests/live/machines
SHARED_CANDIDATES = [r"M:\Shared Mastercam 2027", r"C:\Users\Public\Documents\Shared Mastercam 2027"]
MM = 25.4


def shared_dir() -> Path | None:
    for c in [os.environ.get("MCAM_SHARED_DIR")] + SHARED_CANDIDATES:
        if c and Path(c, "CNC_MACHINES").is_dir():
            return Path(c)
    return None


@dataclass
class Axis:
    id: str
    type: str          # translation (mm) or rotation (deg)
    min: float
    max: float


@dataclass
class Machine:
    id: str
    name: str
    kind: str
    units: str
    description: str
    machine_definition: Path | None
    simulation: Path | None
    limits: dict
    setup: dict
    axes: dict[str, Axis] = field(default_factory=dict)

    @property
    def metric(self) -> bool:
        return self.units == "mm"

    def available(self) -> tuple[bool, str]:
        if not self.machine_definition or not self.machine_definition.is_file():
            return False, f"machine definition not found: {self.machine_definition}"
        if not self.simulation or not self.simulation.is_file():
            return False, f"simulation machine not found: {self.simulation}"
        return True, ""

    def _u(self, mm: float) -> float:
        return mm if self.metric else mm / MM

    def program_travel(self, offset: str = "G54") -> dict[str, list[float]]:
        """Allowed program-coordinate range per linear axis for one work offset (for check_nc_file travel_limits)."""
        off = self.setup["work_offsets_mm"].get(offset) or next(iter(self.setup["work_offsets_mm"].values()))
        gauge = self.setup.get("tool_gauge_length_mm", 0)
        out = {}
        for i, a in enumerate("XYZ"):
            ax = self.axes.get(a)
            if not ax:
                continue
            shift = off[i] + (gauge if a == "Z" else 0)
            out[a.lower()] = [round(self._u(ax.min - shift), 4), round(self._u(ax.max - shift), 4)]
        return out

    def envelope(self, prog: Program) -> dict:
        """Independent machine-limit check of a posted program."""
        issues: list[dict] = []
        per_offset: dict[str, dict] = {}
        for m in prog.moves:
            off = m.offset or "G54"
            rng = self.program_travel(off if off in self.setup["work_offsets_mm"] else "G54")
            box = per_offset.setdefault(off, {"min": [1e9] * 3, "max": [-1e9] * 3, "allowed": rng})
            for p in (m.start, m.end):
                for i, a in enumerate("xyz"):
                    box["min"][i] = min(box["min"][i], p[i])
                    box["max"][i] = max(box["max"][i], p[i])
                    lo, hi = rng.get(a, [-1e9, 1e9])
                    if not lo - 1e-4 <= p[i] <= hi + 1e-4 and len(issues) < 30:
                        issues.append({"line": m.line, "tool": m.tool, "axis": a.upper(), "value": round(p[i], 4), "allowed": [lo, hi], "offset": off})
        rot = self.limits.get("rotary")
        used_rotary = {round(b, 3) for bs in prog.b_positions.values() for b in bs}
        if used_rotary and not rot:
            issues.append({"axis": "B", "message": f"program moves a rotary axis ({sorted(used_rotary)}) but this machine has none"})
        elif rot and rot["axis"] in self.axes:
            ax = self.axes[rot["axis"]]
            for b in used_rotary:
                if not ax.min <= b <= ax.max:
                    issues.append({"axis": rot["axis"], "value": b, "allowed": [ax.min, ax.max]})
        max_s = max((s for ss in prog.spindle.values() for s in ss), default=0)
        if max_s > self.limits["max_rpm"]:
            issues.append({"message": f"spindle S{max_s:g} over the machine's {self.limits['max_rpm']} rpm"})
        max_f = max((f for fs in prog.feeds.values() for f in fs), default=0)
        limit_f = self.limits["max_cut_feed_ipm"] * (MM if self.metric else 1)
        if max_f > limit_f:
            issues.append({"message": f"feed F{max_f:g} over the machine's {limit_f:g} {'mm' if self.metric else 'in'}/min"})
        tools = sorted(set(prog.tools))
        if tools and max(tools) > self.limits["tool_capacity"]:
            issues.append({"message": f"tool T{max(tools)} beyond the {self.limits['tool_capacity']}-pocket magazine"})
        return {"machine": self.id, "ok": not issues, "issues": issues, "offsets": per_offset, "rotary_positions": sorted(used_rotary),
                "max_rpm_used": max_s, "max_feed_used": max_f, "tools": tools}

    def diagram(self, prog: Program, out: Path, title: str) -> Path:
        """Top (XY) and side (XZ) views of the machine's travel with the program's motion, in machine coordinates."""
        off_all = self.setup["work_offsets_mm"]
        gauge = self.setup.get("tool_gauge_length_mm", 0)
        k = 1 if self.metric else MM
        W, H, pad = 900, 430, 40
        img = Image.new("RGB", (W, H + 40), (250, 250, 252))
        d = ImageDraw.Draw(img)
        d.text((10, 8), f"{title} on {self.name}: travel (grey) and program motion in machine coordinates", fill=(30, 30, 40))
        views = [("X", "Y", 0, 1), ("X", "Z", 0, 2)]
        for vi, (ha, va, hi_, vi_) in enumerate(views):
            ax_h, ax_v = self.axes.get(ha), self.axes.get(va)
            if not ax_h or not ax_v:
                continue
            x0 = pad + vi * (W // 2)
            w = W // 2 - 2 * pad
            h = H - 2 * pad
            sx = w / (ax_h.max - ax_h.min)
            sy = h / (ax_v.max - ax_v.min)
            s = min(sx, sy)

            def P(xm, ym):
                return (x0 + (xm - ax_h.min) * s, 40 + pad + h - (ym - ax_v.min) * s)

            d.rectangle([P(ax_h.min, ax_v.max), P(ax_h.max, ax_v.min)], outline=(120, 120, 130), fill=(232, 233, 238))
            d.text((x0, 40 + pad - 18), f"{ha}{va} view ({ha} {ax_h.min:g}..{ax_h.max:g}, {va} {ax_v.min:g}..{ax_v.max:g} mm)", fill=(60, 60, 70))
            for m in prog.moves:
                off = off_all.get(m.offset or "G54") or next(iter(off_all.values()))
                def mc(p):
                    q = [p[i] * k + off[i] for i in range(3)]
                    q[2] += gauge
                    return q
                a, b = mc(m.start), mc(m.end)
                color = (200, 60, 60) if m.kind == "rapid" else (30, 90, 200)
                d.line([P(a[hi_], a[vi_]), P(b[hi_], b[vi_])], fill=color, width=1)
        d.text((10, H + 18), "blue = feed / cycles, red = rapids. Model: machine = program + work offset (+ gauge length on Z).", fill=(80, 80, 90))
        img.save(out)
        return out


def parse_axes(xml: Path) -> dict[str, Axis]:
    axes = {}
    for el in ET.parse(xml).getroot().iter("axis"):
        try:
            axes[el.get("id")] = Axis(el.get("id"), el.get("type"), float(el.get("minvalue")), float(el.get("maxvalue")))
        except (TypeError, ValueError):
            continue
    return axes


def load(machine_id: str) -> Machine:
    data = json.loads((MACHINES_DIR / f"{machine_id}.json").read_text(encoding="utf-8"))
    shared = shared_dir()

    def resolve(p: str | None) -> Path | None:
        if not p:
            return None
        if "{SHARED}" in p:
            if shared is None:
                return None
            p = p.replace("{SHARED}", str(shared))
        return Path(p)

    m = Machine(id=data["id"], name=data["name"], kind=data["kind"], units=data["units"], description=data["description"],
                machine_definition=resolve(data["machine_definition"]), simulation=resolve(data["simulation"]),
                limits=data["limits"], setup=data["setup"])
    if m.simulation and m.simulation.is_file():
        m.axes = parse_axes(m.simulation)
    return m


def all_ids() -> list[str]:
    return sorted(p.stem for p in MACHINES_DIR.glob("*.json"))
