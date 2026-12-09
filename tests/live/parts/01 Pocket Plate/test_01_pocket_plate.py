"""01 Pocket Plate (inch): every pocket, contour and facing variant, checked by an independent Z-map."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _harness import nc, verify, zmap  # noqa: E402
from _harness.live import Mcp, Report, ids_of  # noqa: E402

HERE = Path(__file__).resolve().parent
TITLE = "01 Pocket Plate"
MACHINE = "VMC-3X-IN"
OBJECTIVES = [
    "Open a STEP solid in an inch session and read size and units back (open_file, get_part_info, get_extents).",
    "Draw chain wireframe with create_geometry: rounded rectangles, circles, a plain rectangle, lines and arcs, on a named level.",
    "Facing in all four styles: zigzag, one_way, one_pass, dynamic.",
    "Pocket subtypes: standard with two islands, remachining after a larger tool, island_facing with an island below the top, open (slot running off the part).",
    "Contour subtypes: basic with depth cuts and stock to leave, oscillate_2d, ramp_2d, remachining_2d, chamfer_2d (chamfer width set through the generic parameter tools).",
    "Generic parameters: find unknown parameter names with get_operation_parameters and set them with set_operation_parameters.",
    "Posted NC removes exactly the designed material: an independent Z-map finds no gouge, no material left, no rapid through stock.",
]

# Part: 6 x 4 x .75, R.5 corners, Z0 = finished top, XY0 = center. Stock 6.25 x 4.25, top at Z+.05.
STOCK_MIN, STOCK_MAX = [-3.125, -2.125, -0.8], [3.125, 2.125, 0.05]
OUTLINE = dict(cx=0, cy=0, w=6, h=4, r=0.5)
PA = dict(cx=-1.25, cy=0.6, w=2.75, h=2.0, r=0.25)          # pocket A, floor -.375
PA_ROUND = dict(cx=-1.9, cy=0.6, r=0.375)                     # island, top at Z0
PA_SQUARE = dict(cx=-0.55, cy=0.6, w=0.6, h=0.6, r=0.0)       # island, top at Z0
PB = dict(cx=1.6, cy=0.6, w=2.0, h=2.0, r=0.25)               # pocket B, floor -.5
PB_ISLAND = dict(cx=1.6, cy=0.6, r=0.375)                     # island, top at Z-.2
SLOT = dict(cx=2.6, cy=-1.0, w=3.2, h=0.75, r=0.1875)         # open slot x>=1.0, floor -.25 (right end off the part)
CHAMFER = 0.03


def expected(X, Y):
    """Finished Z and distance to the nearest feature edge for each grid cell."""
    sd = {
        "out": zmap.sd_rounded_rect(X, Y, **OUTLINE),
        "a": zmap.sd_rounded_rect(X, Y, **PA),
        "ar": zmap.sd_circle(X, Y, **PA_ROUND),
        "as": zmap.sd_rounded_rect(X, Y, **PA_SQUARE),
        "b": zmap.sd_rounded_rect(X, Y, **PB),
        "bi": zmap.sd_circle(X, Y, **PB_ISLAND),
        "slot": zmap.sd_rounded_rect(X, Y, **SLOT),
    }
    z = np.zeros_like(X)
    z = np.where((sd["b"] < 0), -0.5, z)
    z = np.where((sd["b"] < 0) & (sd["bi"] < 0), -0.2, z)
    z = np.where((sd["a"] < 0), -0.375, z)
    z = np.where((sd["a"] < 0) & ((sd["ar"] < 0) | (sd["as"] < 0)), 0.0, z)
    z = np.where(sd["slot"] < 0, -0.25, z)
    z = np.where(sd["out"] >= 0, -0.75, z)
    edge = np.min(np.abs(np.stack(list(sd.values()))), axis=0)
    # the top-edge chamfer is a band, not an edge: skip it as well
    edge = np.where((sd["out"] < 0) & (sd["out"] > -CHAMFER - 0.01), 0, edge)
    return z, edge


def flat(d: dict, prefix: str = "") -> dict:
    out = {}
    for k, v in (d or {}).items():
        key = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            out.update(flat(v, key))
        else:
            out[key] = v
    return out


async def op(rep: Report, mcp: Mcp, label: str, tool: str, **args):
    r = await rep.step(label, mcp.call(tool, **args))
    if r is not None:
        rep.check(f"{label}: regenerated", bool(r.get("regenerated")), {k: r.get(k) for k in ("warning", "mastercam_messages") if r.get(k)})
    return r


async def run(mcp: Mcp, rep: Report) -> None:
    out = rep.out
    await mcp.call("new_file")
    part = await mcp.call("open_file", path=str(HERE / "01 Pocket Plate.step"))
    info = await mcp.call("get_part_info")
    rep.check("part opens in inch units", str(info.get("units", "")).lower().startswith("inch") or info.get("metric") is False, info.get("units"))
    ext = await mcp.call("get_extents")
    size = ext.get("size")
    rep.check("STEP size reads 6 x 4 x .75 in", size is not None and all(abs(a - b) < 1e-3 for a, b in zip(size, [6, 4, 0.75])), size)

    machine = await verify.machine_group(mcp, rep, MACHINE)
    stock = await mcp.call("set_stock", mode="box", min=STOCK_MIN, max=STOCK_MAX, display=True)
    got = await mcp.call("get_stock")
    rep.check("stock box reads back", "Rect" in str(got) or "rect" in str(got).lower(), got)
    await mcp.call("set_planes", all="top")
    await mcp.call("set_level", number=10, name="CHAIN GEOMETRY", active=True)

    g = await mcp.call("create_geometry", level=10, z=0, entities=[
        {"type": "rectangle", "center": [0, 0], "width": 6, "height": 4, "corner_radius": 0.5},
        {"type": "rectangle", "center": [PA["cx"], PA["cy"]], "width": PA["w"], "height": PA["h"], "corner_radius": PA["r"]},
        {"type": "circle", "center": [PA_ROUND["cx"], PA_ROUND["cy"]], "radius": PA_ROUND["r"]},
        {"type": "rectangle", "center": [PA_SQUARE["cx"], PA_SQUARE["cy"]], "width": 0.6, "height": 0.6},
        {"type": "rectangle", "center": [PB["cx"], PB["cy"]], "width": 2, "height": 2, "corner_radius": 0.25},
        {"type": "circle", "center": [PB_ISLAND["cx"], PB_ISLAND["cy"], -0.2], "radius": PB_ISLAND["r"]},
        {"type": "line", "from": [3.2, -0.625], "to": [1.1875, -0.625]},
        {"type": "arc", "center": [1.1875, -0.8125], "radius": 0.1875, "start_angle": 90, "end_angle": 180},
        {"type": "line", "from": [1.0, -0.8125], "to": [1.0, -1.1875]},
        {"type": "arc", "center": [1.1875, -1.1875], "radius": 0.1875, "start_angle": 180, "end_angle": 270},
        {"type": "line", "from": [1.1875, -1.375], "to": [3.2, -1.375]},
    ])
    shapes = [ids_of(c) for c in g["created"]]
    outline, pa, pa_round, pa_square, pb, pb_island = shapes[:6]
    slot = [i for s in shapes[6:] for i in s]
    rep.check("create_geometry returns ids per shape", len(shapes) == 11 and all(shapes), [len(s) for s in shapes])
    rep.check("rounded rectangle = 4 lines + 4 arcs", len(outline) == 8, len(outline))
    island_z = [e for e in (await mcp.call("list_geometry", level=10, types=["arcs"]))["entities"] if e["id"] in pb_island]
    rep.check("circle with a third coordinate lands at that Z", bool(island_z) and abs((island_z[0].get("center") or [0, 0, 0])[2] + 0.2) < 1e-6, island_z)

    # tools (6061 aluminum)
    await mcp.call("create_tool", type="face_mill", diameter=2.0, number=1, flutes=5, rpm=6000, feed=60, plunge_feed=20, name="2.0 FACE MILL")
    await mcp.call("create_tool", type="flat_endmill", diameter=0.5, number=2, flutes=3, flute_length=1.0, rpm=9000, feed=72, plunge_feed=20)
    await mcp.call("create_tool", type="flat_endmill", diameter=0.25, number=3, flutes=3, flute_length=0.75, rpm=10000, feed=48, plunge_feed=12)
    await mcp.call("create_tool", type="chamfer_mill", diameter=0.5, number=4, tip_angle=90, rpm=8000, feed=40, plunge_feed=15)
    tools = {t["number"]: t for t in await mcp.call("list_tools")}
    rep.check("four tools in the part", set(tools) >= {1, 2, 3, 4}, sorted(tools))

    link = {"clearance": 1.0, "retract": 0.25, "feed_plane": 0.1, "top_stock": 0.05}
    await mcp.call("create_toolpath_group", name="TOP")
    face = await op(rep, mcp, "facing zigzag", "create_facing", tool_number=1, depth=0, chain={"entity_ids": outline}, style="zigzag", linking=link, coolant="flood", name="FACE TOP")
    pocket_a = await op(rep, mcp, "pocket standard with 2 islands", "create_pocket", tool_number=2, depth=-0.375,
                        chain={"entity_ids": pa + pa_round + pa_square}, depth_cuts={"max_rough_step": 0.2}, linking=link, name="POCKET A ROUGH")
    if pocket_a:
        rep.check("pocket A chained boundary + 2 islands", pocket_a.get("chains") == 3, pocket_a.get("chains"))
    remach = await op(rep, mcp, "pocket remachining (.25 after .5)", "create_pocket", tool_number=3, depth=-0.375, subtype="remachining",
                      chain={"entity_ids": pa + pa_round + pa_square}, linking=link, name="POCKET A REMACHINE")
    island_face = await op(rep, mcp, "pocket island_facing, island top Z-.2", "create_pocket", tool_number=2, depth=-0.5, subtype="island_facing",
                           chain={"entity_ids": pb + pb_island}, depth_cuts={"max_rough_step": 0.25}, linking=link, name="POCKET B ISLAND FACE")
    open_slot = await op(rep, mcp, "pocket open (slot off the part edge)", "create_pocket", tool_number=2, depth=-0.25, subtype="open",
                         chain={"entity_ids": slot}, linking=link, name="SLOT OPEN POCKET")
    slot_rem = await op(rep, mcp, "contour remachining_2d (slot corners)", "create_contour", tool_number=3, depth=-0.25, subtype="remachining_2d",
                        chain={"entity_ids": slot}, comp_side="left", lead={"line": 0.1, "arc_radius": 0.05}, linking=link, name="SLOT CORNERS REMACHINE")
    od_rough = await op(rep, mcp, "contour basic, depth cuts + .01 stock", "create_contour", tool_number=2, depth=-0.75, chain={"entity_ids": outline},
                        comp_side="left", leave_stock=0.01, depth_cuts={"max_rough_step": 0.25}, linking=link, name="OD ROUGH")
    od_finish = await op(rep, mcp, "contour oscillate_2d (OD finish)", "create_contour", tool_number=2, depth=-0.75, subtype="oscillate_2d",
                         chain={"entity_ids": outline}, comp_side="left", linking=link, name="OD FINISH OSCILLATE")
    b_wall = await op(rep, mcp, "contour ramp_2d (pocket B wall)", "create_contour", tool_number=3, depth=-0.5, subtype="ramp_2d",
                      chain={"entity_ids": pb}, comp_side="right", lead={"line": 0.1, "arc_radius": 0.1}, linking=link, name="POCKET B WALL RAMP")
    chamfer = await op(rep, mcp, "contour chamfer_2d (top edge)", "create_contour", tool_number=4, depth=0, subtype="chamfer_2d",
                       chain={"entity_ids": outline}, comp_side="left", linking=link, name="TOP EDGE CHAMFER")

    if chamfer:
        params = flat((await mcp.call("get_operation_parameters", id=chamfer["id"]))["parameters"])
        keys = sorted(k for k in params if "chamfer" in k.lower())
        rep.check("chamfer parameters are discoverable", bool(keys), keys[:20])
        width = next((k for k in keys if k.lower().endswith("width")), None)
        tip = next((k for k in keys if "tip" in k.lower() and "offset" in k.lower()), None)
        if width and tip:
            r = await rep.step("set chamfer width .03 / tip offset .05", mcp.call("set_operation_parameters", id=chamfer["id"], parameters={width: CHAMFER, tip: 0.05}))
            if r:
                rep.check("chamfer regenerated after set_operation_parameters", bool(r.get("regenerated")), r.get("warning"))
                back = flat((await mcp.call("get_operation_parameters", id=chamfer["id"]))["parameters"])
                rep.near("chamfer width reads back", back.get(width), CHAMFER, 1e-6)
        else:
            rep.check("chamfer width / tip offset parameter names found", False, keys)

    # The other facing styles, in their own group so the main program stays clean.
    await mcp.call("create_toolpath_group", name="FACING STYLES")
    styles = {}
    for style in ("one_way", "dynamic"):
        styles[style] = await op(rep, mcp, f"facing {style}", "create_facing", tool_number=1, depth=0, chain={"entity_ids": outline},
                                 style=style, linking=link, name=f"FACE {style.upper()}")
    small = await mcp.call("create_facing", tool_number=1, depth=0, chain={"entity_ids": outline}, style="one_pass", linking=link, name="FACE ONE_PASS 2IN")
    msgs = " ".join(m.get("text", "") for m in small.get("mastercam_messages", []))
    rep.check("one_pass with a tool narrower than the part: not regenerated, Mastercam's reason returned",
              not small.get("regenerated") and "not large enough" in msgs, {"regenerated": small.get("regenerated"), "messages": msgs[:300]})
    await mcp.call("delete_operations", ids=[small["id"]])
    await mcp.call("create_tool", type="face_mill", diameter=5.0, number=6, flutes=8, rpm=1500, feed=40, name="5.0 FACE MILL")
    styles["one_pass"] = await op(rep, mcp, "facing one_pass (5 in face mill)", "create_facing", tool_number=6, depth=0, chain={"entity_ids": outline},
                                  style="one_pass", linking=link, name="FACE ONE_PASS")

    # Checks per operation: deepest Z from Mastercam's own extents.
    stats = {s["name"]: s for s in await mcp.call("operation_stats")}
    for name, z in {"FACE TOP": 0, "POCKET A ROUGH": -0.375, "POCKET A REMACHINE": -0.375, "POCKET B ISLAND FACE": -0.5,
                    "SLOT OPEN POCKET": -0.25, "OD ROUGH": -0.75, "OD FINISH OSCILLATE": -0.75, "POCKET B WALL RAMP": -0.5,
                    "FACE ONE_WAY": 0, "FACE ONE_PASS": 0, "FACE DYNAMIC": 0}.items():
        s = stats.get(name)
        rep.near(f"{name}: deepest Z (operation_stats)", (s or {}).get("wcs_min", [None] * 3)[2] if s and s.get("wcs_min") else None, z, 0.0005)
    if "TOP EDGE CHAMFER" in stats and stats["TOP EDGE CHAMFER"].get("wcs_min"):
        rep.near("chamfer tool tip Z = -(width + tip offset)", stats["TOP EDGE CHAMFER"]["wcs_min"][2], -(CHAMFER + 0.05), 0.001)
    # Post only the TOP group, then verify it independently on the machine.
    top_ops = [o["id"] for o in await mcp.call("list_operations") if o["name"] in (
        "FACE TOP", "POCKET A ROUGH", "POCKET A REMACHINE", "POCKET B ISLAND FACE", "SLOT OPEN POCKET", "SLOT CORNERS REMACHINE",
        "OD ROUGH", "OD FINISH OSCILLATE", "POCKET B WALL RAMP", "TOP EDGE CHAMFER")]
    shapes_by_tool = {1: zmap.ToolShape(1.0), 2: zmap.ToolShape(0.25), 3: zmap.ToolShape(0.125), 4: zmap.ToolShape(0.25, "vee", half_angle=45)}
    v = await verify.post_and_verify(mcp, rep, machine=machine, ids=top_ops, stock=(STOCK_MIN, STOCK_MAX), tools=shapes_by_tool, expected=expected)
    prog = v.get("prog")
    if prog:
        rep.check("NC uses tools 1-4 (T4 = the chamfer)", set(prog.tools) >= {1, 2, 3, 4}, prog.tools)
        pre = zmap.ZMap(STOCK_MIN[0], STOCK_MAX[0], STOCK_MIN[1], STOCK_MAX[1], top=STOCK_MAX[2], res=0.01)
        pre.run(prog, shapes_by_tool, only_tools={1, 2})
        pa_only = lambda X, Y: (lambda z, e: (z, np.where(zmap.sd_rounded_rect(X, Y, **PA) < 0, e, 0)))(*expected(X, Y))
        before = pre.compare(pa_only, band=0.015, tol=0.002)
        rep.check("remachining needed: the .5 rough alone leaves material in pocket A", before["left_cells"] > 0, before["worst_left"])
        after_cells = [m for m in prog.moves if m.tool == 3 and abs(m.end[2] + 0.375) < 1e-4]
        rep.check("remachining (T3) cuts at the pocket A floor", bool(after_cells), len(after_cells))

    for view in ("iso", "top", "front"):
        await mcp.snap(f"all toolpaths, {view} view", view=view, name=f"toolpaths_{view}")
    saved = await mcp.call("save_file", path=str(out / "01 Pocket Plate.mcam"), overwrite=True)
    rep.check("saved .mcam", Path(out / "01 Pocket Plate.mcam").is_file(), saved)
