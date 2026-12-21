"""07 Turned Shaft (inch): a lathe part modeled in Mastercam with the MCP's solid tools and checked against its design,
then its lathe toolpath template regenerated, posted and the NC checked against the design."""

from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _harness import lathe, solid  # noqa: E402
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
    "Open the lathe toolpath template built in Mastercam (template/, see TEMPLATE.md): list_operations shows the seven "
    "lathe operations, marked as limited (the API has no lathe classes).",
    "Editing a lathe operation's parameters is refused with a NotEditable error that says what does work.",
    "regenerate_operations regenerates every lathe operation; the cycle times and the posted program do not change.",
    "The posted program, read independently: tools and offsets, constant surface speed with a spindle clamp, feed per rev, "
    "the drill depth, the G76 thread, the groove and the cutoff, and a turned profile with every diameter on size.",
    "post_process with ids posts only those lathe operations.",
    "create_lathe_face builds a Face from scratch (the template's tool, Mastercam's defaults) whose program is the "
    "template FACE's; in a mill machine group it fails with NotLathe and adds nothing.",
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

    await toolpaths(mcp, rep)
    await create_on_template(mcp, rep)


# ---------------------------------------------------------------- toolpaths (the template built in Mastercam's UI)
TEMPLATE = HERE / "template" / "07 Turned Shaft template.mcam"
OPS = ["FACE", "ROUGH OD", "FINISH OD", "DRILL", "GROOVE", "THREAD", "CUTOFF"]
TOOLS = {"FACE": 1, "ROUGH OD": 1, "FINISH OD": 2, "DRILL": 5, "GROOVE": 4, "THREAD": 6, "CUTOFF": 7}
BLADE = 0.125            # groove insert and cutoff blade width; the post gives their reference (-Z) corner
# The finished part's straight diameters (z from, z to, diameter). Chamfers and the fillet are not compared: there the
# programmed point (the insert's imaginary tip) is off the surface by up to the nose radius.
DIAMETERS = [(-0.05, -1.0, 0.75), (-1.18, -1.875, 1.25), (-2.03, -2.3, 1.75), (-2.3, -2.425, 1.55), (-2.425, -2.75, 1.75)]
RELIEF = (-1.0, -1.15, 0.6)
RELIEF_KNOWN = ("The 35 degree finishing insert cannot plunge square into the thread relief: it ramps in, so the Ø.6 starts "
                "at about Z-1.09 instead of Z-1.0. The thread ends at Z-1.0, so the part is not affected.")
G76_ANGLE_KNOWN = ("The first G76 block's last two digits are the tool angle on a Fanuc control (60 for a 60 degree thread). "
                   "The template's post writes 29. Check the thread parameters and the post before running it.")
UNSTABLE = ("DATE=", "NC FILE", "MCAM FILE")   # header lines that change from one post to the next


def body(path: str) -> list[str]:
    return [ln for ln in Path(path).read_text(encoding="utf-8", errors="replace").splitlines() if not any(u in ln.upper() for u in UNSTABLE)]


async def post(mcp: Mcp, rep: Report, folder: Path, ids: list[int] | None = None) -> str | None:
    p = await rep.step(f"post_process to {folder.name}", mcp.call("post_process", output_dir=str(folder), ids=ids))
    files = [x["path"] for x in (p or {}).get("files", []) if not x["path"].lower().endswith(".nci")]
    rep.check(f"{folder.name}: one NC file, no post errors", len(files) == 1 and not (p or {}).get("post_errors"),
              p and {k: p.get(k) for k in ("files", "post_errors", "warning", "mastercam_messages")})
    return files[0] if files else None


async def toolpaths(mcp: Mcp, rep: Report) -> None:
    out = rep.out
    await mcp.call("open_file", path=str(TEMPLATE))
    info = await mcp.call("get_part_info")
    level = str(info.get("license_level") or "")
    if not rep.check("the lathe template opens under a Lathe license", "lathe" in level.lower(),
                     level or "license_level not reported (the add-in is older than this test)"):
        rep.note("Without a Lathe license Mastercam opens the file as Design and regenerates none of its lathe operations: "
                 "the toolpath checks were skipped.")
        return
    ops = {o["name"]: o for o in await mcp.call("list_operations")}
    rep.check("template: the seven lathe operations, found by name", all(n in ops for n in OPS), sorted(ops))
    if not all(n in ops for n in OPS):
        return
    ids = {n: ops[n]["id"] for n in OPS}
    rep.check("each is a lathe type with its tool", all(ops[n]["type"].startswith("Lathe") and ops[n]["tool"]["number"] == TOOLS[n] for n in OPS),
              {n: (ops[n]["type"], ops[n]["tool"]["number"]) for n in OPS})
    rep.check("each is marked limited (list, regenerate, post, cycle time)", all(str(ops[n].get("api_access", "")).startswith("limited") for n in OPS),
              {n: ops[n].get("api_access") for n in OPS})
    await mcp.snap("lathe toolpath template")

    err = await mcp.error("set_operation_parameters", id=ids["ROUGH OD"], parameters={"FeedRate": 0.015})
    rep.check("set_operation_parameters on a lathe op: NotEditable, says what works", bool(err) and "NotEditable" in err and "regenerate_operations" in err, (err or "")[:300])
    err = await mcp.error("update_operation", id=ids["FINISH OD"], feed_rate=0.005)
    rep.check("update_operation on a lathe op: NotEditable", bool(err) and "NotEditable" in err, (err or "")[:300])

    before = {o["name"]: o["seconds"] for o in (await mcp.call("get_cycle_time"))["operations"]}
    first = await post(mcp, rep, out / "nc_template")
    regen = await rep.step("regenerate_operations (all)", mcp.call("regenerate_operations"))
    if regen:
        rep.check("regenerate: all seven lathe ops clean, no errors, no Mastercam messages",
                  sorted(regen.get("regenerated", [])) == sorted(ids.values()) and not regen.get("errors") and not regen.get("still_dirty")
                  and not regen.get("mastercam_messages"), regen)
    after = {o["name"]: o["seconds"] for o in (await mcp.call("get_cycle_time"))["operations"]}
    rep.check("cycle times unchanged by the regenerate", all(abs(after.get(n, 0) - before.get(n, -1)) < 0.05 for n in OPS), {"before": before, "after": after})
    ncfile = await post(mcp, rep, out / "nc")
    if not (first and ncfile):
        return
    rep.check("the regenerated program is the template's, line for line", body(first) == body(ncfile),
              {"lines": [len(body(first)), len(body(ncfile))]})

    prog = lathe.read(ncfile, OPS)
    rep.check("NC has the seven operations in order", [o for _, o in prog.ops] == OPS, [o for _, o in prog.ops])
    rep.check("tools called T0101 T0202 T0505 T0404 T0606 T0707 (offset = tool)", prog.tools == [1, 2, 5, 4, 6, 7]
              and all(prog.offsets[t] == {t} for t in prog.tools), {"tools": prog.tools, "offsets": {t: sorted(v) for t, v in prog.offsets.items()}})
    rep.check("program ends M30", 30 in prog.mcodes, sorted(prog.mcodes))
    css = [o for o in OPS if any(96 in [int(g) for g in w["G"]] for w in prog.words(o))]
    clamp = {o: [w["S"] for w in prog.words(o, "S") if 50 in [int(g) for g in w["G"]]] for o in css}
    rep.check("every constant-surface-speed op (G96) clamps the spindle first (G50 S)", bool(css) and all(clamp[o] for o in css), clamp)
    g99 = any(99 in [int(g) for g in w["G"]] for w in prog.words())
    feeds = sorted({m.feed for m in prog.moves if m.kind != "rapid" and m.feed})
    rep.check("feeds are per rev (G99), all between .001 and .02", g99 and feeds and feeds[0] >= 0.001 and feeds[-1] <= 0.02, {"G99": g99, "feeds": feeds})

    drill = prog.section("DRILL")
    rep.check("DRILL stays on the centreline (X0)", bool(drill) and all(abs(m.end[0]) < 1e-6 for m in drill), sorted({m.end[0] * 2 for m in drill}))
    rep.near("DRILL depth: the point at Z-.8627 (.75 full diameter + 118 degree point)", min((m.end[1] for m in drill), default=None), -(0.75 + TIP), 0.0005)
    pecks = [m for m in drill if m.kind == "line" and m.end[1] < m.start[1]]
    rep.check("DRILL pecks (more than one feed in)", len(pecks) >= 3, len(pecks))

    g76 = prog.words("THREAD", "F")
    t = g76[0] if g76 else {}
    rep.check("THREAD: G76 to Z-1.0, pitch .1 (10 TPI)", bool(t) and abs(t.get("Z", 0) + 1.0) < 1e-6 and abs(t.get("F", 0) - 0.1) < 1e-6, t)
    rep.near("THREAD: minor diameter (3/4-10 external)", t.get("X"), 0.6309, 0.005)
    rep.near("THREAD: thread height P in .0001 = (Ø.75 - minor)/2", t.get("P"), round((0.75 - t.get("X", 0)) / 2 * 10000), 1)
    first_g76 = next((w for w in prog.words("THREAD", "P") if "X" not in w), {})
    angle = int(first_g76.get("P", 0)) % 100 if first_g76 else None
    rep.check("THREAD: G76 tool angle 60", angle == 60, {"first block P": first_g76.get("P")}, known=G76_ANGLE_KNOWN)

    groove = prog.section("GROOVE")
    rep.check("GROOVE plunges to Ø1.55 at Z-2.425 (blade covers to Z-2.3)", any(abs(m.end[0] * 2 - 1.55) < 1e-4 and abs(m.end[1] + 2.425) < 1e-4 for m in groove),
              [(round(m.end[0] * 2, 4), m.end[1]) for m in groove])
    cut = prog.section("CUTOFF")
    rep.check("CUTOFF feeds past the centre at Z-2.875 (blade face at Z-2.75)",
              any(m.kind == "line" and m.end[0] < 0 and abs(m.end[1] + 2.875) < 1e-4 for m in cut), [(round(m.end[0] * 2, 4), m.end[1]) for m in cut])

    prof = lathe.Profile(STOCK_R, STOCK_Z[0], STOCK_Z[1])
    prof.run(prog, {1: 0.0, 2: 0.0, 4: BLADE, 7: BLADE}, facing_ops={"FACE"})
    res = prof.compare(DIAMETERS, band=0.035, tol=0.001)
    rep.check("turned profile: every diameter on size (within .001 on radius), no gouge", res["gouge_z"] == 0 and res["left_z"] == 0,
              {k: res[k] for k in ("z_checked", "gouge_z", "left_z", "worst_gouge", "worst_left")})
    rep.check("turned profile: no rapid through the bar", not res["rapid_hits"], res["rapid_hits"])
    rep.check("faced to Z0 (nothing left in front of the face)", prof.diameter_at(0.01) == 0 and prof.diameter_at(0.045) == 0,
              [prof.diameter_at(0.01), prof.diameter_at(0.045)])
    rel = prof.compare([RELIEF], band=0.0, tol=0.001)
    rep.check("thread relief Ø.6 from Z-1.0 to Z-1.15", rel["left_z"] == 0 and rel["gouge_z"] == 0, rel["diameters"], known=RELIEF_KNOWN)

    sub = await post(mcp, rep, out / "nc_subset", ids=[ids["FACE"], ids["ROUGH OD"]])
    if sub:
        got = [o for _, o in lathe.read(sub, OPS).ops]
        rep.check("subset post has only FACE and ROUGH OD", got == ["FACE", "ROUGH OD"], got)
    await mcp.call("save_file", path=str(out / "07 Turned Shaft toolpaths.mcam"), overwrite=True)


PROFILE = list(range(351, 363))   # the template's toolpath profile (level 3), face end first
GROOVE_CHAIN = [363, 364, 365]   # the groove's walls and bottom (level 3)


def differences(a: list[str], b: list[str]) -> list[tuple[str, str]]:
    return [(x, y) for x, y in zip(a, b) if x != y] + [("(missing)", y) for y in b[len(a):]] + [(x, "(extra in template)") for x in a[len(b):]]


def overlap_shift(pair: tuple[str, str]) -> bool:
    """The same block with X larger by .02 and Z within .011: Mastercam's default pass overlap (.01 a side), which the
    template's ROUGH OD set to 0, moves each pass's retract and its step up along the profile."""
    a, b = pair[0].split(), pair[1].split()
    if len(a) != len(b) or [t[0] for t in a] != [t[0] for t in b] or not any(t[0] == "X" for t in a):
        return False
    for x, y in zip(a, b):
        if x[0] == "X":
            if round(float(y[1:]) - float(x[1:]), 4) != 0.02:
                return False
        elif x[0] == "Z":
            if abs(float(y[1:]) - float(x[1:])) > 0.011:
                return False
        elif x != y:
            return False
    return True


async def create_on_template(mcp: Mcp, rep: Report) -> None:
    """Parity: a Face made by create_lathe_face posts the same program as the template's hand-made FACE.

    The template's operations are deleted first. A lathe face cuts the stock the operations before it leave, so a face
    added after the template's CUTOFF would face the bar left behind at Z-2.875, not the part."""
    out = rep.out
    await mcp.call("open_file", path=str(TEMPLATE))
    ops = {o["name"]: o for o in await mcp.call("list_operations")}
    if "FACE" not in ops:
        rep.check("template FACE found", False, sorted(ops))
        return
    ref = await post(mcp, rep, out / "nc_face_template", ids=[ops["FACE"]["id"]])
    ref_rough = await post(mcp, rep, out / "nc_rough_template", ids=[ops["ROUGH OD"]["id"]])
    ref_finish = await post(mcp, rep, out / "nc_finish_template", ids=[ops["FINISH OD"]["id"]])
    ref_groove = await post(mcp, rep, out / "nc_groove_template", ids=[ops["GROOVE"]["id"]])
    ref_drill = await post(mcp, rep, out / "nc_drill_template", ids=[ops["DRILL"]["id"]])
    solids = [g["id"] for g in (await mcp.call("list_geometry", types=["solids"]))["entities"]]
    await rep.step("delete the template's operations", mcp.call("delete_operations", ids=[o["id"] for o in ops.values()]))
    rep.check("no operations left", await mcp.call("list_operations") == [], None)

    # The template FACE's spindle and coolant were set by hand (the tool's own are CSS 200, max 3600, no coolant).
    face = await rep.step("create_lathe_face, template FACE's tool, spindle and coolant",
                          mcp.call("create_lathe_face", tool={"number": TOOLS["FACE"]}, spindle={"css": 800, "max_rpm": 3000}, coolant="flood"))
    if not face:
        return
    rep.check("create_lathe_face: regenerated with motion, named FACE, tool 1",
              face.get("regenerated") is True and face.get("nci_moves", 0) > 0 and face.get("name") == "FACE" and face["tool"]["number"] == 1,
              face)
    new = await post(mcp, rep, out / "nc_face_created", ids=[face["id"]])
    if ref and new:
        a, b = body(ref), body(new)
        diff = differences(a, b)
        # Allowed: the program name (from the op's NC file name, which the template op kept from the file it was made
        # in) and the template's hand-set overcut past the centre and retract, which the new op leaves at Mastercam's.
        allowed = [d for d in diff if d[0].startswith("(PROGRAM NAME") or d[1] == "G99 G1 X-.0825 F.01" or d[1] == "G0 Z.05"]
        rep.check("created face posts the template FACE's program, apart from the program name, overcut and retract",
                  len(diff) == len(allowed) == 3, diff[:10])

    # Rough and finish on the template's profile (level 3: face at Z0 to past the part's back at Z-2.8).
    # The template ROUGH OD's and FINISH OD's depth, Z stock, speeds, feeds and coolant were set by hand; pass them.
    rough = await rep.step("create_lathe_rough, template ROUGH OD's tool and values, on the profile",
                           mcp.call("create_lathe_rough", tool={"number": TOOLS["ROUGH OD"]}, chain={"entity_ids": PROFILE}, name="ROUGH OD",
                                    depth_of_cut=0.06, stock_z=0.005, spindle={"css": 800, "max_rpm": 3000}, feed=0.012, coolant="flood"))
    if rough:
        rep.check("create_lathe_rough: regenerated with motion, started at the face", rough.get("nci_moves", 0) > 0 and rough.get("start") == [0, 0], rough)
        new = await post(mcp, rep, out / "nc_rough_created", ids=[rough["id"]])
        if ref_rough and new:
            diff = [d for d in differences(body(ref_rough), body(new)) if not d[0].startswith("(PROGRAM NAME")]
            rep.check("created rough posts the template ROUGH OD's program, apart from the pass overlap",
                      bool(diff) and all(overlap_shift(d) for d in diff), diff[:12])
    finish = await rep.step("create_lathe_finish, template FINISH OD's tool and values, on the profile",
                            mcp.call("create_lathe_finish", tool={"number": TOOLS["FINISH OD"]}, chain={"entity_ids": PROFILE}, name="FINISH OD",
                                     spindle={"css": 1000, "max_rpm": 3500}, feed=0.004, coolant="flood"))
    if finish:
        new = await post(mcp, rep, out / "nc_finish_created", ids=[finish["id"]])
        if ref_finish and new:
            diff = [d for d in differences(body(ref_finish), body(new)) if not d[0].startswith("(PROGRAM NAME")]
            rep.check("created finish posts the template FINISH OD's program (into the thread relief)", not diff, diff[:12])

    # Groove on the template's groove chain after the rough and finish, so it sees the stock the template's GROOVE does.
    # The groove is exactly the insert's width: one plunge, no finish (Mastercam's default rough stock for a finish pass
    # can't fit). The template GROOVE's 500 SFM, .002 ipr and coolant were set by hand.
    groove = await rep.step("create_lathe_groove, template GROOVE's tool and speeds, finish off, on the groove chain",
                            mcp.call("create_lathe_groove", tool={"number": TOOLS["GROOVE"]}, chain={"entity_ids": GROOVE_CHAIN}, name="GROOVE",
                                     finish=False, spindle={"css": 500, "max_rpm": 3000}, feed=0.002, coolant="flood"))
    if groove:
        rep.check("create_lathe_groove: regenerated with motion", groove.get("nci_moves", 0) > 0, groove)
        new = await post(mcp, rep, out / "nc_groove_created", ids=[groove["id"]])
        if ref_groove and new:
            diff = [d for d in differences(body(ref_groove), body(new)) if not d[0].startswith("(PROGRAM NAME")]
            rep.check("created groove posts the template GROOVE's program", not diff, diff[:12])
        await mcp.call("delete_operations", ids=[groove["id"]])
        back = await rep.step("create_lathe_groove with the chain reversed",
                              mcp.call("create_lathe_groove", tool={"number": TOOLS["GROOVE"]}, chain={"entity_ids": GROOVE_CHAIN[::-1]}, finish=False))
        rep.check("... also regenerates with motion", bool(back) and back.get("nci_moves", 0) > 0, back)
        if back:
            await mcp.call("delete_operations", ids=[back["id"]])

    # Drill: .75 deep to full diameter, peck .25; the template DRILL's 2000 RPM, .006 ipr and coolant were set by hand.
    dr = await rep.step("create_lathe_drill, template DRILL's tool and values, depth -.75 to full diameter, peck",
                        mcp.call("create_lathe_drill", tool={"number": TOOLS["DRILL"]}, depth=-0.75, depth_at="full_diameter", cycle="peck",
                                 peck=0.25, name="DRILL", spindle={"rpm": 2000}, feed=0.006, coolant="flood"))
    if dr:
        new = await post(mcp, rep, out / "nc_drill_created", ids=[dr["id"]])
        if new:
            drill = lathe.read(new, ["DRILL"]).section("DRILL")
            rep.check("created DRILL stays on the centreline (X0)", bool(drill) and all(abs(m.end[0]) < 1e-6 for m in drill), sorted({m.end[0] * 2 for m in drill}))
            rep.near("created DRILL depth: the point at Z-.8627", min((m.end[1] for m in drill), default=None), -(0.75 + TIP), 0.0005)
            pecks = [m for m in drill if m.kind == "line" and m.end[1] < m.start[1]]
            rep.check("created DRILL pecks (more than one feed in)", len(pecks) >= 3, len(pecks))
            if ref_drill:
                diff = [d for d in differences(body(ref_drill), body(new)) if not d[0].startswith("(PROGRAM NAME")]
                rep.check("created drill posts the template DRILL's program", not diff, diff[:12])
        await mcp.call("delete_operations", ids=[dr["id"]])

    # A rough cuts only what the operations before it leave: delete the rough and finish so there is stock to cut.
    await mcp.call("delete_operations", ids=[o["id"] for o in (rough, finish) if o])
    # Review Focus 1: ids listed chuck end first still start at the face (start="face" picks the end, not the list order).
    count = len(await mcp.call("list_operations"))
    back = await rep.step("create_lathe_rough with the ids listed chuck end first", mcp.call("create_lathe_rough", tool={"number": TOOLS["ROUGH OD"]}, chain={"entity_ids": PROFILE[::-1]}))
    rep.check("... still regenerates with motion, from the face", bool(back) and back.get("nci_moves", 0) > 0 and back.get("start") == [0, 0], back)
    if back:
        await mcp.call("delete_operations", ids=[back["id"]])
    # Review Focus 5: a solid is not a chain.
    err = await mcp.error("create_lathe_rough", tool={"number": TOOLS["ROUGH OD"]}, chain={"entity_ids": solids[:1]})
    rep.check("create_lathe_rough on a solid: GeometryFailed naming it", bool(err) and "GeometryFailed" in err and str(solids[:1][0] if solids else "?") in err, (err or "")[:300])
    rep.check("... and adds no operation", len(await mcp.call("list_operations")) == count, count)

    # In a mill machine group: NotLathe, and no operation is added.
    await mcp.call("create_machine_group", product="mill")
    before = len(await mcp.call("list_operations"))
    err = await mcp.error("create_lathe_face", tool={"number": TOOLS["FACE"]})
    rep.check("create_lathe_face in a mill machine group: NotLathe", bool(err) and "NotLathe" in err, (err or "")[:300])
    rep.check("... and adds no operation", len(await mcp.call("list_operations")) == before, before)
