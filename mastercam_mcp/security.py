"""File-path policy for paths that agents pass to the server.

* Paths must be absolute.
* If ``MCAM_MCP_ALLOWED_DIRS`` is set (``;``-separated), every path the server reads or
  writes must be inside one of those folders.
* Files opened as parts must have a known CAD/CAM extension.
"""

from __future__ import annotations

import os
from pathlib import Path

CAD_EXTENSIONS = frozenset(
    {
        ".mcam", ".mcx", ".mcx-9", ".mcx-8", ".mcx-7", ".mcx-6", ".mcx-5", ".mcam-content",
        ".sldprt", ".sldasm", ".step", ".stp", ".x_t", ".x_b", ".xmt_txt", ".xmt_bin",
        ".igs", ".iges", ".sat", ".sab", ".stl", ".dxf", ".dwg", ".ipt", ".iam", ".prt",
        ".catpart", ".catproduct", ".3dm", ".par", ".psm", ".asm", ".jt", ".obj", ".3mf",
        ".vda", ".ifc", ".x3d",
    }
)


# Files that read_nc_file / check_nc_file may read: posted NC programs, not arbitrary files on the PC (an agent that
# was fed hostile instructions must not be able to read, say, saved logins). Extend with MCAM_MCP_NC_EXTENSIONS.
NC_EXTENSIONS = frozenset(
    {
        ".nc", ".tap", ".cnc", ".ngc", ".gcode", ".eia", ".iso", ".min", ".mpf", ".spf", ".ptp", ".h", ".anc", ".ncc",
        ".ncf", ".nci", ".prg", ".pim", ".dnc", ".fnc", ".hnc", ".ncp", ".m", ".txt", ".001",
    }
)


def nc_extensions() -> frozenset[str]:
    extra = os.environ.get("MCAM_MCP_NC_EXTENSIONS", "")
    more = {("." + e.strip().lstrip(".")).lower() for e in extra.replace(",", ";").split(";") if e.strip()}
    return NC_EXTENSIONS | more


class PathPolicyError(ValueError):
    pass


def allowed_roots() -> list[Path]:
    raw = os.environ.get("MCAM_MCP_ALLOWED_DIRS", "")
    return [Path(os.path.expandvars(p.strip())).resolve() for p in raw.split(";") if p.strip()]


def check_path(path: str | os.PathLike[str], *, must_exist: bool = False, extensions: frozenset[str] | None = None) -> Path:
    if not path or "\x00" in str(path):
        raise PathPolicyError("Empty or invalid path")
    p = Path(os.path.expandvars(str(path).strip().strip('"')))
    if not p.is_absolute():
        raise PathPolicyError(f"Path must be absolute: {path}")
    p = p.resolve()
    roots = allowed_roots()
    if roots and not any(p == r or p.is_relative_to(r) for r in roots):
        raise PathPolicyError(f"{p} is outside the allowed folders (MCAM_MCP_ALLOWED_DIRS): {'; '.join(map(str, roots))}")
    if extensions is not None and p.suffix.lower() not in extensions:
        raise PathPolicyError(f"Unsupported file type '{p.suffix}' for {p.name}")
    if must_exist and not p.exists():
        raise PathPolicyError(f"Not found: {p}")
    return p
