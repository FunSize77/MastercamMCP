"""Read the tools in a Mastercam tool library (.tooldb) without Mastercam: mill tools and lathe tools.

A .tooldb is a SQLite database. Mastercam's add-in API only reads tools from .mcam files, so the server opens the
library read-only itself. Holder libraries (BT40-in.tooldb and the like) hold no cutting tools and return none.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from urllib.parse import quote

# Mastercam's mill tool type codes (TlToolMill.MCToolType), named as create_tool names them. Only codes seen in shipped
# libraries are named; any other code is reported as a number.
TOOL_TYPES = {
    1: "center_drill",
    2: "spot_drill",
    3: "drill",
    4: "tap_rh",
    5: "tap_lh",
    6: "reamer",
    7: "bore_bar",
    8: "counterbore",
    9: "countersink",
    10: "flat_endmill",
    11: "ball_endmill",
    12: "chamfer_mill",
    13: "face_mill",
    19: "bull_endmill",
    21: "engrave",
}
DRILL_TYPES = {"center_drill", "spot_drill", "drill", "tap_rh", "tap_lh", "reamer", "counterbore", "countersink"}

_QUERY = """
select t.ToolNumber, a.Name, a.Description, a.IsMetric, m.MCToolType, m.OverallDiameter, m.OverallLength,
       m.ShoulderLength, m.CuttingDepth, m.FluteCount, m.LengthOffsetNum, m.DiameterOffsetNum,
       e.CornerRadius, e.TaperAngle, d.TipAngle, d.CornerRadius,
       o.SpindleSpeed, o.FeedRate, o.PlungeRate, o.RetractRate
from TlTool t
join TlToolMill m on m.ID = t.ID
left join TlAssemblyItem a on a.ID = t.ID
left join TlToolEndmill e on e.ID = t.ID
left join TlToolDrill d on d.ID = t.ID
left join TlOpParams o on o.ID = m.TlOpParamsID
order by t.ToolNumber, a.Name
"""

# Lathe tools: the holder says what kind of tool it is (one table per kind), the insert its size.
_LATHE_KINDS = {
    "TlHolderLatheTurning": "turning",
    "TlHolderLatheBoring": "boring",
    "TlHolderLatheGrooving": "groove",
    "TlHolderLatheThreading": "thread",
    "TlHolderLatheDrill": "drill",
}
_LATHE_QUERY = """
select t.ToolNumber, a.Name, a.Description, a.IsMetric, h.AnsiShapeCode, h.LeftHandTool,
       i.AnsiShapeCode, i.Width, i.CornerRadius, d.Diameter, {kinds}
from TlTool t
join TlToolLathe l on l.ID = t.ID
left join TlAssemblyItem a on a.ID = t.ID
left join TlHolderLathe h on h.ID = l.HolderID
left join TlInsert i on i.ID = l.InsertID
left join TlInsertLatheDrill d on d.ID = l.InsertID
order by t.ToolNumber, a.Name
"""


def read_tools(path: str | Path) -> list[dict]:
    """Tools in a .tooldb, in the same shape as list_tools where the library has the value."""
    # file:////server/share/... keeps a UNC path (an authority other than localhost is refused); read-only, never created.
    full = str(Path(path).resolve()).replace("\\", "/")
    uri = "file:" + ("//" if full.startswith("//") else "/") + quote(full, safe="/:") + "?mode=ro"
    try:
        con = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise ValueError(f"Could not open tool library {path}: {exc}") from exc
    try:
        tables = {r[0] for r in con.execute("select name from sqlite_master where type = 'table'")}
        if "TlToolMill" not in tables and "TlToolLathe" not in tables:
            raise ValueError(f"{path} is not a Mastercam tool library (no mill or lathe tools table)")
        rows = con.execute(_QUERY).fetchall() if "TlToolMill" in tables else []
        lathe_rows = _lathe_rows(con, tables) if "TlToolLathe" in tables else []
    except sqlite3.Error as exc:
        raise ValueError(f"{path} is not a Mastercam tool library: {exc}") from exc
    finally:
        con.close()

    tools = []
    for (number, name, description, metric, code, dia, length, shoulder, flute_len, flutes, h, d,
         corner, taper, drill_tip, drill_corner, rpm, feed, plunge, retract) in rows:
        kind = TOOL_TYPES.get(code, f"mastercam_type_{code}")
        tool = {
            "number": number,
            "name": name or "",
            "type": kind,
            "diameter": dia,
            "corner_radius": corner if corner is not None else drill_corner or 0.0,
            "flute_length": flute_len,
            "shoulder_length": shoulder,
            "length": length,
            "flutes": flutes,
            "length_offset": h,
            "diameter_offset": d,
            "rpm": rpm,
            "feed": feed,
            "plunge_feed": plunge,
            "retract_feed": retract,
            "is_drill": kind in DRILL_TYPES,
            "metric": bool(metric),
        }
        # Included angle, as create_tool takes it: drills store the point angle, chamfer mills the half angle.
        if drill_tip is not None:
            tool["tip_angle"] = drill_tip
        elif kind == "chamfer_mill" and taper is not None:
            tool["tip_angle"] = taper * 2
        if description and description.strip():
            tool["description"] = description.strip()
        tools.append(tool)
    tools.extend(_lathe_tool(r) for r in lathe_rows)
    tools.sort(key=lambda t: (t["number"], t["name"]))
    return tools


def _lathe_rows(con: sqlite3.Connection, tables: set[str]) -> list[tuple]:
    kinds = [t for t in _LATHE_KINDS if t in tables]
    # One flag per kind table: 1 when the tool's holder is in it.
    flags = ", ".join(f"exists(select 1 from {t} k where k.ID = l.HolderID)" for t in kinds) or "null"
    have = {t for t in ("TlAssemblyItem", "TlHolderLathe", "TlInsert", "TlInsertLatheDrill") if t in tables}
    query = _LATHE_QUERY.format(kinds=flags)
    if have != {"TlAssemblyItem", "TlHolderLathe", "TlInsert", "TlInsertLatheDrill"}:
        raise ValueError(f"lathe tables missing: {sorted({'TlAssemblyItem', 'TlHolderLathe', 'TlInsert', 'TlInsertLatheDrill'} - have)}")
    return [r[:10] + (next((_LATHE_KINDS[k] for k, f in zip(kinds, r[10:]) if f), None),) for r in con.execute(query)]


def _lathe_tool(row: tuple) -> dict:
    number, name, description, metric, holder_shape, left, insert_shape, width, corner, drill_dia, kind = row
    tool = {
        "number": number,
        "name": name or "",
        "type": "lathe",
        "kind": kind or "other",
        "hand": "left" if left else "right",
        "insert_shape": insert_shape if insert_shape not in (None, "", "0") else holder_shape or None,
        "nose_radius": corner if kind in ("turning", "boring", "groove", "thread") else None,
        "width": width if kind == "groove" else None,
        "diameter": drill_dia if kind == "drill" else None,
        "metric": bool(metric),
    }
    if description and description.strip():
        tool["description"] = description.strip()
    return tool


def default_lathe_library(shared_dir: str | Path, metric: bool) -> Path | None:
    """Mastercam's own lathe tool library for the part's units, in the Shared Mastercam folder (None if absent)."""
    folder = Path(shared_dir) / "lathe" / "Tools"
    want = "lathe_mm.tooldb" if metric else "lathe_inch.tooldb"
    if folder.is_dir():
        for f in folder.iterdir():
            if f.name.lower() == want:
                return f
    return None
