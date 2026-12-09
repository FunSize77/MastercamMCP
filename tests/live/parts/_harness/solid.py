"""Checks for solids modeled through the MCP: volume and box from an exported STL, and face lookups in list_solids."""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np


def stl_volume(path: Path) -> tuple[float, list[float], list[float]]:
    """Volume (signed-tetrahedron sum) and box of a closed STL, ASCII or binary, in the file's units.

    The facets lie inside curved faces, so a part with round faces reads a little under its true volume
    (measured: 0.16 % on a turned shaft, 0.01 % on a block with a dome).
    """
    d = Path(path).read_bytes()
    if d[:5] == b"solid" and b"facet" in d[:300]:
        v = [list(map(float, ln.split()[1:4])) for ln in d.decode(errors="replace").splitlines() if ln.strip().startswith("vertex")]
        t = np.array(v, dtype=float).reshape(-1, 3, 3)
    else:
        n = struct.unpack("<I", d[80:84])[0]
        a = np.frombuffer(d[84:84 + n * 50], dtype=np.dtype([("n", "<3f4"), ("v", "<9f4"), ("a", "<u2")]))
        t = a["v"].reshape(-1, 3, 3).astype(float)
    vol = float(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6)
    pts = t.reshape(-1, 3)
    return abs(vol), pts.min(0).round(4).tolist(), pts.max(0).round(4).tolist()


def faces(listing: dict, body: int | None = None) -> list[dict]:
    """Every face in a list_solids result (or of one body)."""
    return [f for b in listing.get("bodies", []) if body is None or b["id"] == body for f in b.get("faces", [])]


def body(listing: dict, body_id: int) -> dict | None:
    return next((b for b in listing.get("bodies", []) if b["id"] == body_id), None)


def near(a, b, tol: float = 1e-4) -> bool:
    if a is None or b is None:
        return False
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(abs(x - y) <= tol for x, y in zip(a, b))
    return abs(a - b) <= tol


def plane_at(listing: dict, z: float, normal: list[float] | None = None, body_id: int | None = None) -> list[dict]:
    """Flat faces lying at height z (min and max z both there), optionally facing `normal`."""
    out = []
    for f in faces(listing, body_id):
        if f.get("type") != "plane" or not f.get("min"):
            continue
        if near(f["min"][2], z) and near(f["max"][2], z) and (normal is None or near(f.get("normal"), normal, 1e-3)):
            out.append(f)
    return out


def edges_on_circle(listing: dict, radius: float, z: float, body_id: int | None = None) -> list[int]:
    """Tags of edges whose start, middle and end all lie on the circle of this radius about Z at height z
    (list_solids with edges=true)."""
    tags = []
    for b in listing.get("bodies", []):
        if body_id is not None and b["id"] != body_id:
            continue
        for e in b.get("edges", []):
            pts = [e.get(k) for k in ("start", "mid", "end")]
            if all(p and near(p[2], z) and near((p[0] ** 2 + p[1] ** 2) ** 0.5, radius, 1e-3) for p in pts):
                tags.append(e["tag"])
    return tags
