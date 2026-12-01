"""Read the tools in a Mastercam tool library (.tooldb) without Mastercam.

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
        rows = con.execute(_QUERY).fetchall()
    except sqlite3.Error as exc:
        raise ValueError(f"{path} is not a Mastercam mill tool library: {exc}") from exc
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
    return tools
