"""07 Turned Shaft (inch): a lathe part modeled in Mastercam with the MCP's solid tools and checked against its design."""

from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _harness import solid  # noqa: E402
from _harness.live import Mcp, Report, ids_of  # noqa: E402

HERE = Path(__file__).resolve().parent
TITLE = "07 Turned Shaft"
OBJECTIVES = [
    "Model a turned part in Mastercam through the MCP: revolve the half profile (drawn in the front plane) about Z.",
    "Model the drilled hole as its own body and subtract it (boolean_solids remove).",
    "Chamfer one edge picked from list_solids by its position: the Ø1.75 corner at Z-2.0 (chamfer_solid).",
    "Read every face back: the cylinder radii, the 45 degree chamfer cones, the 118 degree drill point, the R.125 fillet "
    "(a torus) and which way each shoulder faces.",
    "Model the bar stock (Ø2.0, Z+.05 to Z-3.5) as its own solid on a PART STOCK level.",
    "The model matches the design and an independent reference model: 19 faces, the box, and the volume.",
]

# Design (inch), turned about Z, Z0 = the front face. Profile as (radius, depth below Z0):
TIP = 0.1875 / math.tan(math.radians(59))   # 118 degree drill point below the Ø.375 hole, .75 deep
OUTER_A = [(0, 0), (0.325, 0), (0.375, 0.05), (0.375, 1.0), (0.3, 1.0), (0.3, 1.15), (0.595, 1.15), (0.625, 1.18), (0.625, 1.875)]
# R.125 fillet from (.625, 1.875) to (.75, 2.0), centre (.75, 1.875); the .03 chamfer at (.875, 2.0) comes later
OUTER_B = [(0.75, 2.0), (0.875, 2.0), (0.875, 2.30), (0.775, 2.30), (0.775, 2.425), (0.875, 2.425), (0.875, 2.75), (0, 2.75)]
DRILL = [(0, -0.1), (0.1875, -0.1), (0.1875, 0.75), (0, 0.75 + TIP)]   # starts .1 above the face so the cut is clean
VOLUME = 3.18625          # in^3, from the design
STOCK_R, STOCK_Z = 1.0, (-3.5, 0.05)
# shoulders: (z, which way the flat face points)
SHOULDERS = {0.0: [0, 0, 1], -1.0: [0, 0, -1], -1.15: [0, 0, 1], -2.0: [0, 0, 1], -2.3: [0, 0, -1], -2.425: [0, 0, 1], -2.75: [0, 0, -1]}


def pts(profile):
    return [[r, -d] for r, d in profile]


async def run(mcp: Mcp, rep: Report) -> None:
    out = rep.out
    await mcp.call("new_file")
    info = await mcp.call("get_part_info")
    rep.check("new part is in inch", str(info.get("units", "")).lower().startswith("inch"), info.get("units"))
    await mcp.call("set_planes", all="top")
    await mcp.call("set_level", number=1, name="PART", active=True)

    g = await mcp.call("create_geometry", plane="front", entities=[
        {"type": "polyline", "points": pts(OUTER_A)},
        {"type": "arc", "center": [0.75, -1.875], "radius": 0.125, "start_angle": 180, "end_angle": 270},
        {"type": "polyline", "points": pts(OUTER_B)},
        {"type": "line", "from": [0, -2.75], "to": [0, 0]}])
    prof = [i for c in g["created"] for i in ids_of(c)]
    sh = await rep.step("revolve the shaft profile about Z", mcp.call("create_solid", type="revolve", entity_ids=prof, plane="front",
                                                                      axis={"from": [0, 0, -3], "to": [0, 0, 0]}, name="SHAFT"))
    shaft = (sh or {}).get("created_bodies", [None])[0]
    rep.check("shaft: one new body", bool(sh) and len(sh["created_bodies"]) == 1, sh and sh.get("created_bodies"))
    await mcp.snap("shaft")

    g = await mcp.call("create_geometry", plane="front", entities=[{"type": "polyline", "points": pts(DRILL), "closed": True}])
    dr = await rep.step("revolve the drill body", mcp.call("create_solid", type="revolve", entity_ids=ids_of(g["created"][0]), plane="front",
                                                           axis={"from": [0, 0, -3], "to": [0, 0, 0]}, name="DRILL"))
    drill = (dr or {}).get("created_bodies", [None])[0]
    rep.check("drill is a second body", bool(dr) and len(dr["bodies"]) == 2, dr and dr.get("bodies"))
    bo = await rep.step("subtract the drill from the shaft", mcp.call("boolean_solids", operation="remove", target=shaft, tools=[drill], name="DRILL HOLE"))
    rep.check("one body left after the boolean, the drill reported removed", bool(bo) and len(bo["bodies"]) == 1 and bo.get("removed_bodies") == [drill],
              bo and {k: bo.get(k) for k in ("bodies", "removed_bodies", "result_body")})
    if bo and len(bo["bodies"]) == 1:
        shaft = bo["bodies"][0]

    ls = await mcp.call("list_solids", edges=True)
    corner = solid.edges_on_circle(ls, 0.875, -2.0, shaft)
    rep.check("list_solids finds the Ø1.75 edge at Z-2.0", len(corner) == 1, corner)
    if corner:
        ch = await rep.step("chamfer it .03", mcp.call("chamfer_solid", distance=0.03, edges=corner, name="CHAMFER"))
        if ch:
            cone = [f for f in ch["new_faces"] if f["type"] == "cone"]
            rep.check("chamfer adds a 45 degree cone from Z-2.0 to Z-2.03", len(cone) == 1 and solid.near(cone[0].get("half_angle"), 45, 1e-3)
                      and solid.near(cone[0]["min"][2], -2.03) and solid.near(cone[0]["max"][2], -2.0), cone)
    await mcp.snap("drilled and chamfered")

    # every face against the design
    ls = await mcp.call("list_solids")
    b = solid.body(ls, shaft) or {}
    fs = solid.faces(ls, shaft)
    rep.check("shaft: 19 faces", b.get("face_count") == 19, b.get("face_count"))
    rep.check("box Ø1.75 x 2.75 (Z0 = front face)", solid.near(b.get("min"), [-0.875, -0.875, -2.75], 1e-3) and solid.near(b.get("max"), [0.875, 0.875, 0], 1e-3),
              (b.get("min"), b.get("max")))
    cyl = sorted(round(f["radius"], 4) for f in fs if f["type"] == "cylinder")
    rep.check("cylinders: hole Ø.375, Ø.6 relief, Ø.75, Ø1.25, Ø1.55 groove, Ø1.75 twice", cyl == [0.1875, 0.3, 0.375, 0.625, 0.775, 0.875, 0.875], cyl)
    cones = sorted(round(f["half_angle"], 3) for f in fs if f["type"] == "cone")
    rep.check("cones: three 45 degree chamfers and the 118 degree drill point", cones == [45, 45, 45, 59], cones)
    tor = [f for f in fs if f["type"] == "torus"]
    rep.check("R.125 fillet is a torus, major radius .75 at Z-1.875", len(tor) == 1 and solid.near(tor[0].get("minor_radius"), 0.125)
              and solid.near(tor[0].get("major_radius"), 0.75) and solid.near(tor[0].get("center"), [0, 0, -1.875]), tor)
    for z, n in SHOULDERS.items():
        hit = solid.plane_at(ls, z, body_id=shaft)
        rep.check(f"flat face at Z{z:g} faces {'+Z' if n[2] > 0 else '-Z'}", len(hit) == 1 and solid.near(hit[0].get("normal"), n, 1e-3),
                  [f.get("normal") for f in hit])
    stl = out / "07 model.stl"
    await mcp.call("export_file", path=str(stl), overwrite=True)
    vol, lo, hi = solid.stl_volume(stl)
    rep.near("STL volume vs the design (in^3, facets cut inside round faces)", vol, VOLUME, VOLUME * 0.003)

    # bar stock on its own level
    await mcp.call("set_level", number=2, name="PART STOCK", active=True)
    g = await mcp.call("create_geometry", z=STOCK_Z[0], entities=[{"type": "circle", "center": [0, 0], "radius": STOCK_R}])
    st = await rep.step("model the bar stock", mcp.call("create_solid", type="extrude", entity_ids=ids_of(g["created"][0]),
                                                        distance=STOCK_Z[1] - STOCK_Z[0], name="STOCK"))
    stock = (st or {}).get("created_bodies", [None])[0]
    ls = await mcp.call("list_solids", boundaries=False)
    sb = solid.body(ls, stock) or {}
    rep.check("stock is a second body on level 2", len(ls["bodies"]) == 2 and sb.get("level") == 2, [(x["id"], x.get("level")) for x in ls["bodies"]])
    rep.check("stock box Ø2.0, Z-3.5 .. Z+.05", solid.near(sb.get("min"), [-1, -1, -3.5], 1e-3) and solid.near(sb.get("max"), [1, 1, 0.05], 1e-3),
              (sb.get("min"), sb.get("max")))
    rep.note("Lathe stock is not set yet: set_stock covers mill stock only, and the lathe test machine is still to come.")
    await mcp.call("set_level", number=1, active=True)
    await mcp.snap("with stock")
    await mcp.call("save_file", path=str(out / "07 Turned Shaft.mcam"), overwrite=True)

    ref = HERE / "07 Turned Shaft.step"
    await mcp.call("open_file", path=str(ref))
    ref_stl = out / "07 reference.stl"
    await mcp.call("export_file", path=str(ref_stl), overwrite=True)
    rvol, rlo, rhi = solid.stl_volume(ref_stl)
    rep.near("volume vs the reference model (same tessellation)", vol, rvol, rvol * 0.0005)
    rep.check("box matches the reference model", solid.near(lo, rlo, 1e-3) and solid.near(hi, rhi, 1e-3), {"model": (lo, hi), "reference": (rlo, rhi)})
    await mcp.call("open_file", path=str(out / "07 Turned Shaft.mcam"))
