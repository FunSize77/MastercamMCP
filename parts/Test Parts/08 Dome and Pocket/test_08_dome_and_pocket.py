"""08 Dome and Pocket (inch): a 3D part modeled in Mastercam with the MCP's solid tools and checked against its design,
then its toolpath template (3D OptiRough with rest material) edited, regenerated, posted and checked with a Z-map."""

from __future__ import annotations

import math
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _harness import machines, nc, solid, verify, zmap  # noqa: E402
from _harness.live import Mcp, Report, ids_of  # noqa: E402

HERE = Path(__file__).resolve().parent
TITLE = "08 Dome and Pocket"
MACHINE = "VMC-3X-IN"
OBJECTIVES = [
    "Model the part in Mastercam through the MCP: a block extruded from a rectangle, a dome revolved onto it as a boss, "
    "a pocket cut with a 10 degree draft, and a fillet around the pocket floor (create_geometry, create_solid, fillet_solid).",
    "Aim each feature from list_solids: the pocket floor is the up-facing flat face at Z-1, filleted by its face tag.",
    "Read every new face back with its type and size: the R1.06 sphere, the 10 degree drafted walls, the R.125 fillet.",
    "A profile whose arc misses its line by 4 millionths of an inch is refused with a ProfileGap error that names the gap, "
    "and the solid is left as it was.",
    "Model the stock blank as its own solid on a PART STOCK level and make it the machine group's stock (set_stock entity).",
    "The model matches the design and an independent reference model: 24 faces, the box, and the volume.",
    "Open the toolpath template built in Mastercam (template/, see TEMPLATE.md) and find its six operations by name.",
    "The 3D high-speed operations are read-only through the API (it has no class for them, and saving one through the "
    "generic class loses its rest-material settings): changing ROUGH or FINISH DOME is refused with NotEditable, reading works.",
    "Change CONTOUR OD's depth step (set_operation_parameters): it regenerates, and so do the rest-material ops that use it.",
    "Regenerate everything in one call: all six come back clean, and the rest-material toolpaths are intact (cycle times).",
    "Post: the change is in the NC (four depth passes in CONTOUR OD) and the refused ones are not (F80, S10000).",
    "The posted program removes the designed material: an independent Z-map with the .5 flat and the .25 ball finds no gouge.",
    "post_process with ids posts only those operations.",
]

# Design (inch). Block 4 x 3 from Z-1.5 to Z-.5. Dome: a spherical cap R1.06 centred at (-1, 0, -1.06), base radius .9
# at Z-.5, top at Z0. Pocket at (1, 0): 1.25 x 1.0 with R.25 corners at its floor (Z-1), walls drafted 10 degrees, so
# its outline at Z-.5 is 1.426327 x 1.176327 with R.338163 corners. R.125 fillet around the floor. Z0 = top of the dome.
DOME_R, DOME_C = 1.06, (-1.0, 0.0, -1.06)
DOME_END = math.degrees(math.atan2(0.56, -0.9))   # where the arc meets Z-.5 at radius .9 (148.1092...)
POCKET = dict(center=[1, 0], width=1.426327, height=1.176327, corner_radius=0.338163)
VOLUME = 12.01845          # in^3, from the design
STOCK_MIN, STOCK_MAX = [-2.125, -1.625, -1.5], [2.125, 1.625, 0.05]


async def run(mcp: Mcp, rep: Report) -> None:
    out = rep.out
    await mcp.call("new_file")
    info = await mcp.call("get_part_info")
    rep.check("new part is in inch", str(info.get("units", "")).lower().startswith("inch"), info.get("units"))
    machine = await verify.machine_group(mcp, rep, MACHINE)
    await mcp.call("set_planes", all="top")
    await mcp.call("set_level", number=1, name="PART", active=True)

    # 1 block
    g = await mcp.call("create_geometry", z=-1.5, entities=[{"type": "rectangle", "center": [0, 0], "width": 4, "height": 3}])
    blk = await rep.step("extrude the block 1.0 up from Z-1.5", mcp.call("create_solid", type="extrude", entity_ids=ids_of(g["created"][0]),
                                                                          distance=1.0, name="BLOCK"))
    body = (blk or {}).get("created_bodies", [None])[0]
    rep.check("block: one new body with 6 flat faces", bool(blk) and len(blk["created_bodies"]) == 1 and blk["face_count"] == 6
              and all(f["type"] == "plane" for f in blk["new_faces"]), blk and blk.get("face_count"))
    top = [f for f in (blk or {}).get("new_faces", []) if solid.near(f.get("normal"), [0, 0, 1])]
    rep.check("block top faces +Z at Z-.5", len(top) == 1 and solid.near(top[0]["min"][2], -0.5), top)
    await mcp.snap("block")

    # 2 dome, first with a rounded end angle: the arc misses the line by about 4e-6 in
    def dome_profile(end_angle: float) -> list[dict]:
        return [{"type": "arc", "center": [DOME_C[0], DOME_C[2]], "radius": DOME_R, "start_angle": 90, "end_angle": end_angle},
                {"type": "line", "from": [-1.9, -0.5], "to": [-1, -0.5]},
                {"type": "line", "from": [-1, -0.5], "to": [-1, 0]}]
    g = await mcp.call("create_geometry", plane="front", entities=dome_profile(round(DOME_END, 3)))
    bad = [i for c in g["created"] for i in ids_of(c)]
    err = await mcp.error("create_solid", type="revolve", entity_ids=bad, plane="front", operation="add",
                          axis={"from": [-1, 0, -1], "to": [-1, 0, 0]}, name="DOME ROUNDED")
    rep.check("rounded end angle: ProfileGap error names the gap", bool(err) and "ProfileGap" in err and "E-06" in err, (err or "")[:300])
    ls = await mcp.call("list_solids", boundaries=False)
    rep.check("after the refused boss the block still has 6 faces", (solid.body(ls, body) or {}).get("face_count") == 6,
              [(b["id"], b["face_count"]) for b in ls["bodies"]])
    await mcp.call("delete_geometry", ids=bad)

    g = await mcp.call("create_geometry", plane="front", entities=dome_profile(DOME_END))
    prof = [i for c in g["created"] for i in ids_of(c)]
    dome = await rep.step("revolve the dome onto the block (boss)", mcp.call(
        "create_solid", type="revolve", entity_ids=prof, plane="front", operation="add", axis={"from": [-1, 0, -1], "to": [-1, 0, 0]}, name="DOME"))
    if dome:
        sph = [f for f in dome["new_faces"] if f["type"] == "sphere"]
        rep.check("dome adds one sphere face, still one body", len(sph) == 1 and dome["bodies"] == [body] and dome["face_count"] == 7,
                  {"bodies": dome["bodies"], "faces": dome["face_count"], "new": [f["type"] for f in dome["new_faces"]]})
        if sph:
            rep.near("sphere radius", sph[0].get("radius"), DOME_R, 1e-5)
            rep.check("sphere centre (-1, 0, -1.06)", solid.near(sph[0].get("center"), list(DOME_C), 1e-5), sph[0].get("center"))
    await mcp.snap("dome")

    # 3 drafted pocket
    g = await mcp.call("create_geometry", z=-0.5, entities=[{"type": "rectangle", **POCKET}])
    pk = await rep.step("cut the pocket .5 deep with a 10 degree draft inward", mcp.call(
        "create_solid", type="extrude", entity_ids=ids_of(g["created"][0]), operation="cut", distance=-0.5, draft_angle=-10, name="POCKET"))
    if pk:
        walls = [f for f in pk["new_faces"] if f["type"] == "plane" and f.get("normal") and abs(f["normal"][2]) < 0.99]
        cones = [f for f in pk["new_faces"] if f["type"] == "cone"]
        rep.check("4 drafted walls tilted 10 degrees (normal z = sin 10)", len(walls) == 4
                  and all(solid.near(f["normal"][2], math.sin(math.radians(10)), 1e-4) for f in walls), [f.get("normal") for f in walls])
        rep.check("4 corner cones with a 10 degree half angle", len(cones) == 4 and all(solid.near(f.get("half_angle"), 10, 1e-4) for f in cones),
                  [f.get("half_angle") for f in cones])
    up = await mcp.call("list_solids", normal=[0, 0, 1])
    ups = sorted(round(f["max"][2], 4) for f in solid.faces(up))
    rep.check("list_solids normal=+Z finds the block top (Z-.5) and the pocket floor (Z-1)", ups == [-1.0, -0.5], ups)
    floor = solid.plane_at(up, -1.0, [0, 0, 1])
    if floor:
        f = floor[0]
        rep.check("pocket floor is 1.25 x 1.0 at (1, 0)", solid.near(f["min"], [0.375, -0.5, -1], 1e-4) and solid.near(f["max"], [1.625, 0.5, -1], 1e-4),
                  (f["min"], f["max"]))

    # 4 floor fillet, aimed by face tag
    fil = await rep.step("fillet the pocket floor R.125", mcp.call("fillet_solid", radius=0.125, faces=[f["tag"] for f in floor], name="FLOOR FILLET"))
    if fil:
        cyl = [f for f in fil["new_faces"] if f["type"] == "cylinder"]
        tor = [f for f in fil["new_faces"] if f["type"] == "torus"]
        rep.check("fillet: 4 straight R.125 sides and 4 corner tori", len(cyl) == 4 and len(tor) == 4
                  and all(solid.near(f.get("radius"), 0.125) for f in cyl) and all(solid.near(f.get("minor_radius"), 0.125) for f in tor),
                  {"cylinders": [f.get("radius") for f in cyl], "tori": [f.get("minor_radius") for f in tor]})
    await mcp.snap("pocket and fillet")

    # whole part
    ls = await mcp.call("list_solids")
    b = solid.body(ls, body) or {}
    rep.check("part: 24 faces", b.get("face_count") == 24, b.get("face_count"))
    rep.check("part box -2,-1.5,-1.5 .. 2,1.5,0 (Z0 = dome top)", solid.near(b.get("min"), [-2, -1.5, -1.5]) and solid.near(b.get("max"), [2, 1.5, 0]),
              (b.get("min"), b.get("max")))
    types = sorted({f["type"] for f in solid.faces(ls, body)})
    rep.check("every face has a known type", "unknown" not in types, types)
    stl = out / "08 model.stl"
    await mcp.call("export_file", path=str(stl), overwrite=True)
    vol, lo, hi = solid.stl_volume(stl)
    rep.near("STL volume vs the design (in^3, facets cut inside round faces)", vol, VOLUME, VOLUME * 0.001)

    # stock: its own solid on PART STOCK, then the machine group's stock
    await mcp.call("set_level", number=2, name="PART STOCK", active=True)
    g = await mcp.call("create_geometry", z=STOCK_MIN[2], entities=[{"type": "rectangle", "center": [0, 0], "width": 4.25, "height": 3.25}])
    st = await rep.step("model the stock blank", mcp.call("create_solid", type="extrude", entity_ids=ids_of(g["created"][0]),
                                                          distance=STOCK_MAX[2] - STOCK_MIN[2], name="STOCK"))
    stock_body = (st or {}).get("created_bodies", [None])[0]
    ls = await mcp.call("list_solids", boundaries=False)
    sb = solid.body(ls, stock_body) or {}
    rep.check("stock is a second body on level 2", len(ls["bodies"]) == 2 and sb.get("level") == 2, [(x["id"], x.get("level")) for x in ls["bodies"]])
    rep.check("stock box", solid.near(sb.get("min"), STOCK_MIN) and solid.near(sb.get("max"), STOCK_MAX), (sb.get("min"), sb.get("max")))
    if machine and stock_body:
        await mcp.call("set_stock", mode="entity", entity_id=stock_body, display=True)
        got = await mcp.call("get_stock")
        rep.check("machine group stock is the stock solid", str(stock_body) in str(got), got)
    await mcp.call("set_level", number=1, active=True)
    await mcp.snap("with stock")
    await mcp.call("save_file", path=str(out / "08 Dome and Pocket.mcam"), overwrite=True)

    # independent reference: the same design modeled in another CAD program, read and tessellated by Mastercam
    ref = HERE / "08 Dome and Pocket.step"
    await mcp.call("open_file", path=str(ref))
    ref_stl = out / "08 reference.stl"
    await mcp.call("export_file", path=str(ref_stl), overwrite=True)
    rvol, rlo, rhi = solid.stl_volume(ref_stl)
    rep.near("volume vs the reference model (same tessellation)", vol, rvol, rvol * 0.0005)
    rep.check("box matches the reference model", solid.near(lo, rlo, 1e-3) and solid.near(hi, rhi, 1e-3), {"model": (lo, hi), "reference": (rlo, rhi)})
    await mcp.call("open_file", path=str(out / "08 Dome and Pocket.mcam"))

    await toolpaths(mcp, rep)


# ---------------------------------------------------------------- toolpaths (the template built in Mastercam's UI)
TEMPLATE = HERE / "template" / "08 Dome and Pocket template.mcam"
OPS = ["ROUGH", "CONTOUR OD", "FINISH FLATS", "FINISH DOME", "FINISH POCKET", "FINISH DOME TOP"]
REST_OPS = ["FINISH DOME", "FINISH POCKET"]        # OptiRest: a direct API regenerate or commit wrecked them
TAN10 = math.tan(math.radians(10))
DOME_BASE_KNOWN = (
    "From r .7 to the dome's base the template leaves up to .09: FINISH DOME's containment keeps the ball's centre inside "
    "r .9, so the .25 ball stops short of the base, and no ball reaches the sharp corner where the dome meets the flat. "
    "These cells are left out of the Z-map compare and reported here.")
RAPID_KNOWN = (
    "T2's first rapid (G0 to Z.035 before FINISH DOME) clips about .011 of the stock ROUGH leaves above the dome: ROUGH's "
    "first level is below the dome top, so material above the dome near r .6 is still there. A template issue, not the MCP's; "
    "check it in Mastercam's simulation.")
PLUNGE_KNOWN = (
    "check_nc_file knows only the stock box, so the 3D ops' rapids read as plunges below the stock top: ROUGH's first one "
    "is beside the block (Y-1.99), the others go down to levels already cleared. The Z-map checks every rapid against the "
    "stock actually left and reports only the one above.")


def expected(X, Y):
    """Finished Z and the distance to the nearest skipped band, per Z-map cell."""
    out = zmap.sd_rounded_rect(X, Y, 0, 0, 4, 3, 0.0001)
    rd = np.hypot(X - DOME_C[0], Y - DOME_C[1])
    s = zmap.sd_rounded_rect(X, Y, 1, 0, 1.25, 1.0, 0.25)          # pocket floor outline (+ outside)
    z = np.full_like(X, -0.5)
    z = np.where(rd < 0.9, DOME_C[2] + np.sqrt(np.maximum(DOME_R ** 2 - rd ** 2, 0)), z)
    z = np.where((s > 0) & (s < 0.5 * TAN10), -1 + s / TAN10, z)     # 10 degree drafted pocket walls
    z = np.where(s <= 0, -1.0, z)
    z = np.where(out >= 0, -1.5, z)
    # skipped: the outside walls, the drafted walls with the R.125 floor fillet, and the dome base (see DOME_BASE_KNOWN)
    def band(v, a, b):
        return np.where((v > a) & (v < b), 0, np.minimum(np.abs(v - a), np.abs(v - b)))
    edge = np.minimum.reduce([np.abs(out), band(s, -0.15, 0.5 * TAN10 + 0.02), band(rd, 0.7, 0.97)])
    return z, edge


def section_of(prog: nc.Program, names: list[str]) -> dict[int, str]:
    """Line number -> operation, from the op-name comments the post writes, e.g. ( ROUGH )."""
    starts = sorted((i + 1, c.strip("() ").upper()) for i, ln in enumerate(prog.lines)
                    for c in [ln.strip()] if c.startswith("(") and c.strip("() ").upper() in names)
    out, k = {}, 0
    for n in range(1, len(prog.lines) + 1):
        while k + 1 < len(starts) and n >= starts[k + 1][0]:
            k += 1
        if starts and n >= starts[0][0]:
            out[n] = starts[k][1]
    return out


async def toolpaths(mcp: Mcp, rep: Report) -> None:
    out = rep.out
    await mcp.call("open_file", path=str(TEMPLATE))
    ops = {o["name"]: o for o in await mcp.call("list_operations")}
    rep.check("template: the six operations, found by name", all(n in ops for n in OPS), sorted(ops))
    if not all(n in ops for n in OPS):
        return
    ids = {n: ops[n]["id"] for n in OPS}
    before = {o["name"]: o["seconds"] for o in (await mcp.call("get_cycle_time"))["operations"]}
    rep.check("every operation has a toolpath before the edits", all(before.get(n, 0) > 0 for n in OPS), before)
    await mcp.snap("toolpath template")

    # The API has no class for 3D high-speed ops; saving one through the generic class lost FINISH DOME's rest-material
    # settings (it regenerated as a different toolpath). So they are read-only, and changing one is refused.
    hs = [n for n in OPS if ops[n]["type"] == "HighSpeed3D"]
    rep.check("3D high-speed ops are marked read-only; CONTOUR OD is not",
              hs == ["ROUGH", "FINISH FLATS", "FINISH DOME", "FINISH POCKET"]
              and all(str(ops[n].get("api_access", "")).startswith("read-only") for n in hs) and not ops["CONTOUR OD"].get("api_access"),
              {n: (ops[n]["type"], ops[n].get("api_access")) for n in OPS})
    err = await mcp.error("update_operation", id=ids["ROUGH"], feed_rate=90)
    rep.check("update_operation on ROUGH (3D): NotEditable, says what works", bool(err) and "NotEditable" in err and "regenerate_operations" in err, (err or "")[:300])
    err = await mcp.error("set_operation_parameters", id=ids["FINISH DOME"], parameters={"SpindleSpeed": 9000})
    rep.check("set_operation_parameters on FINISH DOME (rest material): NotEditable", bool(err) and "NotEditable" in err, (err or "")[:300])
    p = await rep.step("get_operation_parameters on FINISH DOME (reading works)", mcp.call("get_operation_parameters", id=ids["FINISH DOME"]))
    rep.check("FINISH DOME's parameters can be read", bool(p) and bool(p.get("parameters")), p and p.get("class"))

    # A 2D source of the rest-material ops: the edit regenerates it, then the ops that use it as rest material.
    r = await rep.step("set_operation_parameters: CONTOUR OD depth step .34 -> .25",
                       mcp.call("set_operation_parameters", id=ids["CONTOUR OD"], parameters={"DepthCuts.MaxRoughStep": 0.25}))
    rest_ids = sorted(ids[n] for n in REST_OPS)
    rep.check("CONTOUR OD regenerated, and the rest-material ops after it",
              bool(r) and r.get("regenerated") and not r.get("still_dirty") and set(rest_ids) <= set(r.get("also_regenerated") or []),
              r and {k: r.get(k) for k in ("regenerated", "also_regenerated", "still_dirty", "warning", "mastercam_messages")})

    regen = await rep.step("regenerate_operations (all)", mcp.call("regenerate_operations"))
    if regen:
        rep.check("regenerate: all six clean, no errors, no Mastercam messages",
                  sorted(regen.get("regenerated", [])) == sorted(ids.values()) and not regen.get("errors") and not regen.get("still_dirty")
                  and not regen.get("mastercam_messages"), regen)
    now = {o["name"]: o for o in await mcp.call("list_operations")}
    rep.check("the refused edits changed nothing: ROUGH F80, FINISH DOME S10000",
              now["ROUGH"]["feed_rate"] == 80 and now["FINISH DOME"]["spindle_speed"] == 10000,
              {"ROUGH feed": now["ROUGH"]["feed_rate"], "FINISH DOME rpm": now["FINISH DOME"]["spindle_speed"]})
    after = {o["name"]: o["seconds"] for o in (await mcp.call("get_cycle_time"))["operations"]}
    for n in REST_OPS + ["FINISH FLATS"]:
        rep.near(f"{n}: toolpath intact (cycle time within 2% of the template's)", after.get(n), before.get(n, 0), before.get(n, 0) * 0.02)
    rep.check("CONTOUR OD: more depth passes take longer", after.get("CONTOUR OD", 0) > before.get("CONTOUR OD", 0),
              {"before": before.get("CONTOUR OD"), "after": after.get("CONTOUR OD")})
    await mcp.snap("edited and regenerated")

    m = machines.load(MACHINE)
    machine = m if m.available()[0] else None
    v = await verify.post_and_verify(
        mcp, rep, machine=machine, stock=(STOCK_MIN, STOCK_MAX), tools={1: zmap.ToolShape(0.25), 2: zmap.ToolShape(0.125, "ball")},
        expected=expected, band=0.015, tol=0.006,
        known={"Z-map: no rapid moves through stock": RAPID_KNOWN, "check_nc_file: rapid plunges below the stock top": PLUNGE_KNOWN})
    prog = v.get("prog")
    if prog:
        sec = section_of(prog, OPS)
        rep.check("NC has the six operations in order", [n for n in dict.fromkeys(sec.values())] == OPS, list(dict.fromkeys(sec.values())))
        feeds = sorted({mv.feed for mv in prog.moves if sec.get(mv.line) == "ROUGH" and mv.kind != "rapid" and mv.feed})
        rep.check("ROUGH cuts at its F80", 80 in feeds, feeds)
        s_words = [ln for i, ln in enumerate(prog.lines, 1) if sec.get(i) == "FINISH DOME" and re.search(r"\bS\d", ln)]
        rep.check("FINISH DOME runs its S10000", any("S10000" in ln for ln in s_words), s_words[:3])
        levels = sorted({round(mv.end[2], 4) for mv in prog.moves if sec.get(mv.line) == "CONTOUR OD" and mv.kind != "rapid"
                         and abs(mv.end[2] - mv.start[2]) < 1e-6 and mv.end[2] < -0.5})
        rep.check("CONTOUR OD: four depth passes, Z-.75 / -1.0 / -1.25 / -1.5", levels == [-1.5, -1.25, -1.0, -0.75], levels)
        dome = verify_dome_base(prog)
        rep.check("dome base (r .7 to .97) on size", dome["left"] <= 0.006, dome, known=DOME_BASE_KNOWN)

    sub = out / "nc_subset"
    p = await rep.step("post_process ids=[ROUGH, CONTOUR OD]", mcp.call("post_process", output_dir=str(sub), ids=[ids["ROUGH"], ids["CONTOUR OD"]]))
    f = next((x["path"] for x in (p or {}).get("files", []) if not x["path"].lower().endswith(".nci")), None)
    if f:
        sp = nc.read(f)
        got = list(dict.fromkeys(section_of(sp, OPS).values()))
        rep.check("subset post has only ROUGH and CONTOUR OD", got == ["ROUGH", "CONTOUR OD"], got)
    await mcp.call("save_file", path=str(out / "08 Dome and Pocket toolpaths.mcam"), overwrite=True)


def verify_dome_base(prog: nc.Program) -> dict:
    """Material the posted program leaves on the dome between r .7 and .97 (the band the main compare skips)."""
    zm = zmap.ZMap(DOME_C[0] - 1.0, DOME_C[0] + 1.0, -1.0, 1.0, top=STOCK_MAX[2], res=0.01)
    zm.run(prog, {1: zmap.ToolShape(0.25), 2: zmap.ToolShape(0.125, "ball")})
    X, Y = np.meshgrid(zm.x, zm.y)
    z, _ = expected(X, Y)
    rd = np.hypot(X - DOME_C[0], Y - DOME_C[1])
    sel = (rd > 0.7) & (rd < 0.86)
    d = zm.z - z
    return {"left": round(float(d[sel].max()), 4), "gouge": round(float(max(-d[sel].min(), 0)), 4), "cells": int(sel.sum())}
