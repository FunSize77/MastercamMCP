"""03 HMC Cube (inch): four faces of a cube on a horizontal machine's B table, one plane + work offset + toolpath group per face."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _harness import verify, zmap  # noqa: E402
from _harness.live import Mcp, Report, ids_of  # noqa: E402

HERE = Path(__file__).resolve().parent
TITLE = "03 HMC Cube"
MACHINE = "HMC-4X-B-IN"
OBJECTIVES = [
    "create_plane for each face of a 3 in cube on a horizontal machine: origin at the face center (Z0 on the face), "
    "work offset G54 front, G55 right, G56 back, G57 left; update_plane renumbers an offset and list_planes reads it back.",
    "One toolpath group per face (create_toolpath_group), operations created with plane = that face, geometry (lines and corner arcs) "
    "drawn in that face's plane and chained there.",
    "Measure the B mapping on Mastercam's generic HMC (front B0, right B-90, back B-180, left B90) against the server's documentation.",
    "Catch an unreachable tool plane (the top face, its normal along the B axis) independently of the post processor.",
    "Each face posts in its own coordinates and work offset (pocket depth, hole positions and bore depth in face coordinates).",
    "move_operations moves an operation created in the wrong group into the right one.",
    "A tool plane the B axis cannot reach (the top face) posted with the side faces is reported by post_process (post_errors, "
    "unreachable_planes) instead of posting silently.",
    "Machine envelope with four work offsets on the HMC, and the front face simulated in the Z-map.",
]

S = 1.5                                       # half the cube size
HOLE = 0.75 / math.sqrt(2)                    # right face: 4 holes on a 1.5 bolt circle at 45 deg
RIGHT_HOLES = [(sx * HOLE, sy * HOLE) for sx in (1, -1) for sy in (1, -1)]
# Expected B: what Mastercam's generic "MILL 4 - AXIS HMC" machine posts (measured: the table turns negative to bring
# the right face to the spindle). Other machines may turn the other way; that is why the B check is per machine.
FACES = {  # name: (base view, origin on the face center, work offset, expected B)
    "FRONT FACE": ("front", [0, -S, S], 0, 0.0),
    "RIGHT FACE": ("right", [S, 0, S], 1, -90.0),
    "BACK FACE": ("back", [0, S, S], 2, -180.0),
    "LEFT FACE": ("left", [-S, 0, S], 3, 90.0),
}

OFFSET = {0: "G54", 1: "G55", 2: "G56", 3: "G57"}
FRONT_STOCK = ([-S, -S, -2 * S], [S, S, 0.0])   # the front face in its own coordinates: X = world X, Y = world Z - 1.5


def expected_front(X, Y):
    """Front face after machining: the 1.5 x .75 R.125 pocket .25 deep; everything else untouched at Z0."""
    sd = zmap.sd_rounded_rect(X, Y, 0, 0, 1.5, 0.75, 0.125)
    z = np.where(sd < 0, -0.25, 0.0)
    edge = np.minimum(np.abs(sd), np.minimum(S - np.abs(X), S - np.abs(Y)))
    return z, edge


async def op(rep: Report, mcp: Mcp, label: str, tool: str, **args):
    r = await rep.step(label, mcp.call(tool, name=label, coolant="flood", **args))
    if r is not None:
        rep.check(f"{label}: regenerated", bool(r.get("regenerated")), {k: r.get(k) for k in ("warning", "mastercam_messages") if r.get(k)})
    return r


async def run(mcp: Mcp, rep: Report) -> None:
    await mcp.call("new_file")
    await mcp.call("open_file", path=str(HERE / "03 HMC Cube.step"))
    machine = await verify.machine_group(mcp, rep, MACHINE)
    st = await mcp.call("set_stock", mode="box", min=[-S, -S, 0], max=[S, S, 2 * S], display=True)
    rep.check("stock: the 3 in cube blank", bool(st), st)

    # Planes: one per face; the back face first gets the wrong offset and is renumbered with update_plane.
    for name, (base, origin, wo, _) in FACES.items():
        await mcp.call("create_plane", name=name, base=base, origin=origin, work_offset=7 if name.startswith("BACK") else wo)
    await mcp.call("update_plane", name="BACK FACE", work_offset=2)
    await mcp.call("create_plane", name="TOP FACE", base="top", origin=[0, 0, 2 * S])
    planes = {p.get("name"): p for p in await mcp.call("list_planes")}
    for name, (_, origin, wo, _) in FACES.items():
        p = planes.get(name) or {}
        rep.check(f"plane {name}: work offset {OFFSET[wo]} and origin on the face", p.get("work_offset") == wo and
                  all(abs(a - b) < 1e-6 for a, b in zip(p.get("origin") or [9e9] * 3, origin)), {k: p.get(k) for k in ("origin", "work_offset", "z_axis")})
    for name in list(FACES) + ["TOP FACE"]:
        zax = (planes.get(name) or {}).get("z_axis") or [0, 0, 0]
        reachable = abs(zax[2]) < 1e-6  # the B axis is world Z on this horizontal: a face is reachable when its normal is level
        rep.check(f"independent reachability: {name} normal {[round(c, 3) for c in zax]} is {'level (B can index to it)' if reachable else 'along the B axis (unreachable)'}",
                  reachable == (name != "TOP FACE"), zax)
    rep.check("update_plane renumbered BACK FACE from G61 to G56", (planes.get("BACK FACE") or {}).get("work_offset") == 2, planes.get("BACK FACE"))

    # Wireframe, each in its own face plane (face coordinates: X0 Y0 = face center, Z0 = face).
    await mcp.call("set_level", number=10, name="FACE GEOMETRY", active=True)
    pocket = {"type": "rectangle", "center": [0, 0], "width": 1.5, "height": 0.75, "corner_radius": 0.125}
    g_front = ids_of(await mcp.call("create_geometry", plane="FRONT FACE", z=0, entities=[pocket]))
    g_left = ids_of(await mcp.call("create_geometry", plane="LEFT FACE", z=0, entities=[pocket]))
    lines = (await mcp.call("list_geometry", level=10, types=["lines"]))["entities"]
    front_y = sorted({round(c, 4) for e in lines if e["id"] in g_front for c in (e.get("start", [0, 0, 0])[1], e.get("end", [0, 0, 0])[1])})
    rep.check("lines drawn in the FRONT plane lie on the front face (world Y = -1.5)", front_y == [-S], front_y)
    arcs = (await mcp.call("list_geometry", level=10, types=["arcs"]))["entities"]
    front_arcs = sorted((round(e["center"][0], 4), round(e["center"][1], 4), round(e["center"][2], 4)) for e in arcs if e["id"] in g_front)
    left_x = sorted({round(e["center"][0], 4) for e in arcs if e["id"] in g_left})
    rep.check("corner arcs drawn in the FRONT plane are centered on the front face (world Y = -1.5, X +-.625, Z 1.5 +-.25)",
              front_arcs == sorted((x, -S, round(S + z, 4)) for x in (-0.625, 0.625) for z in (-0.25, 0.25)), front_arcs)
    rep.check("corner arcs drawn in the LEFT plane are centered on the left face (world X = -1.5)", left_x == [-S], left_x)

    tools = [dict(number=1, type="flat_endmill", diameter=0.1875, flutes=3, rpm=10000, feed=30, plunge_feed=8, name="3/16 ENDMILL"),
             dict(number=2, type="spot_drill", diameter=0.5, tip_angle=90, rpm=3000, feed=10, name="1/2 SPOT 90"),
             dict(number=3, type="drill", diameter=0.25, tip_angle=118, rpm=3200, feed=10, name="1/4 DRILL"),
             dict(number=4, type="flat_endmill", diameter=0.375, flutes=3, rpm=8000, feed=40, plunge_feed=10, name="3/8 ENDMILL"),
             dict(number=5, type="drill", diameter=0.5, tip_angle=118, rpm=1800, feed=8, name="1/2 DRILL")]
    for t in tools:
        await mcp.call("create_tool", **t)

    link = {"clearance": 1.0, "retract": 0.25, "feed_plane": 0.1, "top_stock": 0.0}
    groups = {}
    for name in FACES:
        groups[name] = (await mcp.call("create_toolpath_group", name=name))["id"]
        if name == "FRONT FACE":
            await op(rep, mcp, "FRONT POCKET", "create_pocket", tool_number=1, plane=name, depth=-0.25, chain={"entity_ids": g_front},
                     depth_cuts={"max_rough_step": 0.1}, finish={"passes": 1, "spacing": 0.01}, linking=link)
            # Created in the wrong group on purpose (the FRONT group is active): moved to BACK below.
            bore = await op(rep, mcp, "BACK BORE 1.0", "create_circle_mill", tool_number=4, plane="BACK FACE", circle_diameter=1.0, depth=-0.375,
                            positions=[[0, 0]], roughing={"stepover": 0.15}, finish={"passes": 1, "spacing": 0.01}, linking=link)
        elif name == "RIGHT FACE":
            pts = [list(p) for p in RIGHT_HOLES]
            await op(rep, mcp, "RIGHT SPOT", "create_drill", tool_number=2, plane=name, depth=-0.06, positions=pts, cycle="drill", dwell=0.1, linking=link)
            await op(rep, mcp, "RIGHT DRILL .25", "create_drill", tool_number=3, plane=name, depth=-0.5, positions=pts, cycle="peck", peck=0.1, linking=link)
        elif name == "LEFT FACE":
            await op(rep, mcp, "LEFT POCKET", "create_pocket", tool_number=1, plane=name, depth=-0.25, chain={"entity_ids": g_left},
                     depth_cuts={"max_rough_step": 0.1}, finish={"passes": 1, "spacing": 0.01}, linking=link)
    # Mastercam's 2D pocket rounds every tool-center corner by TrochoidalCuts.SmoothingRadius (default .1), also on the
    # finish pass. Corner R.125 - tool R.094 leaves .031 for the tool center, so the default leaves material in the corners.
    for o in await mcp.call("list_operations"):
        if o["name"] in ("FRONT POCKET", "LEFT POCKET"):
            r = await rep.step(f"{o['name']}: smoothing radius", mcp.call("set_operation_parameters", id=o["id"], parameters={"TrochoidalCuts.SmoothingRadius": 0.01}))
            rep.check(f"{o['name']}: corner smoothing .1 -> .01 by parameter path, regenerated clean", bool(r) and not r.get("dirty"), r and {k: r.get(k) for k in ("dirty", "warning")})
    if bore:
        moved = await rep.step("move_operations to the BACK group", mcp.call("move_operations", ids=[bore["id"]], group_id=groups["BACK FACE"]))
        ops = await mcp.call("list_operations")
        in_back = [o for o in ops if o["group_id"] == groups["BACK FACE"]]
        rep.check("move_operations: the bore is now in the BACK group", [o["name"] for o in in_back] == ["BACK BORE 1.0"],
                  {"moved": moved, "back_group": [o["name"] for o in in_back]})

    top_group = (await mcp.call("create_toolpath_group", name="TOP (B AXIS CANNOT REACH)"))["id"]
    top_op = await op(rep, mcp, "TOP HOLE (UNREACHABLE)", "create_drill", tool_number=5, plane="TOP FACE", depth=-0.5, positions=[[0, 0]],
                      cycle="peck", peck=0.15, linking=link)

    ops = await mcp.call("list_operations")
    rep.check("one toolpath group per face, in B order", [o["name"] for o in ops if o["group_id"] in groups.values()] ==
              ["FRONT POCKET", "RIGHT SPOT", "RIGHT DRILL .25", "BACK BORE 1.0", "LEFT POCKET"], [(o["name"], o["group_id"]) for o in ops])
    for view in ("front", "right", "back", "left", "iso"):
        await mcp.snap(f"{view} face", view=view, name=f"view_{view}")

    # The top face. Posted with the side faces, the add-in's plane check must flag it; posted alone, nothing can (no
    # machine kinematics are available to the add-in, and the post reports no error).
    if top_op:
        every = [o["id"] for o in ops]
        both = await rep.step("post the side faces and the top face together", mcp.call("post_process", output_dir=str(rep.out / "nc_top"), ids=every))
        if both is not None:
            flagged = [p_["plane"] for p_ in both.get("unreachable_planes") or []]
            rep.check("side faces + top face in one post: post_errors with unreachable_planes", bool(both.get("post_errors")) and "TOP FACE" in flagged,
                      {"post_errors": both.get("post_errors"), "unreachable_planes": flagged, "warning": both.get("warning")})
        bad = await rep.step("post the top-face operation alone", mcp.call("post_process", output_dir=str(rep.out / "nc_top"), ids=[top_op["id"]]))
        if bad is not None:
            top_b = sorted({ln.strip() for f in bad.get("files", []) for ln in Path(f["path"]).read_text(errors="replace").splitlines() if " B" in ln and "G0" in ln})
            rep.check("top face posted alone: post_process reports post errors", bool(bad.get("post_errors")),
                      {"post_errors": bad.get("post_errors"), "posted_anyway": top_b},
                      known="a single-plane job is not checked: the generic HMC post outputs a B position for the Top plane without an error, "
                            "and the add-in cannot read the machine's rotary axis")

    shapes = {1: zmap.ToolShape(0.09375), 4: zmap.ToolShape(0.1875), 2: zmap.ToolShape(0.25, "vee", half_angle=45), 3: zmap.ToolShape(0.125, "vee", half_angle=59)}
    face_ops = [o["id"] for o in ops if o["group_id"] in groups.values()]
    v = await verify.post_and_verify(mcp, rep, machine=machine, ids=face_ops, stock=FRONT_STOCK, tools=shapes, expected=expected_front,
                                     zmap_offsets={"G54"}, res=0.005, band=0.01, tol=0.002)
    prog = v.get("prog")
    if not prog:
        return

    by_off: dict[str, list] = {}
    for m in prog.moves:
        by_off.setdefault(m.offset or "?", []).append(m)
    for name, (_, _, wo, b) in FACES.items():
        moves = by_off.get(OFFSET[wo], [])
        bs = sorted({round(m.b, 3) for m in moves if m.b is not None})
        rep.check(f"{name}: posts {OFFSET[wo]} at B{b:g}", bool(moves) and bs == [b], {"offset_moves": len(moves), "B": bs})

    def feed_moves(off):
        return [m for m in by_off.get(off, []) if m.kind != "rapid"]

    fz = [p[2] for m in feed_moves("G54") for p in (m.start, m.end)]
    fx = [p[0] for m in feed_moves("G54") for p in (m.start, m.end)]
    rep.check("front pocket in face coordinates: floor Z-.25, X within the 1.5 pocket", bool(fz) and abs(min(fz) + 0.25) < 1e-3 and max(map(abs, fx)) <= 0.75 + 1e-3,
              {"min_z": min(fz, default=None), "max_abs_x": max(map(abs, fx), default=None)})
    holes = [h for h in prog.holes if h.offset == "G55" and h.tool == 3]
    rep.check("right holes at (+-.5303, +-.5303) Z-.5 in face coordinates (G83)", len(holes) == 4 and all(
        any(abs(h.x - x) < 5e-4 and abs(h.y - y) < 5e-4 for x, y in RIGHT_HOLES) and abs(h.z + 0.5) < 5e-4 and h.cycle == 83 for h in holes),
        [(h.cycle, h.x, h.y, h.z) for h in holes])
    bz = [p[2] for m in feed_moves("G56") for p in (m.start, m.end)]
    bx = [math.hypot(p[0], p[1]) for m in feed_moves("G56") for p in (m.start, m.end)]
    rep.check("back bore in face coordinates: bottom Z-.375, within the 1.0 circle", bool(bz) and abs(min(bz) + 0.375) < 1e-3 and max(bx) <= 0.5 - 0.1875 + 1e-3,
              {"min_z": min(bz, default=None), "max_r": max(bx, default=None)})
    lz = [p[2] for m in feed_moves("G57") for p in (m.start, m.end)]
    rep.check("left pocket in face coordinates: floor Z-.25", bool(lz) and abs(min(lz) + 0.25) < 1e-3, min(lz, default=None))

    await mcp.snap("all faces", view="iso", name="toolpaths_iso")
    await mcp.call("save_file", path=str(rep.out / "03 HMC Cube.mcam"), overwrite=True)
