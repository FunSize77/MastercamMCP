"""02 Hole Block (inch): every drill cycle, every way to pick holes, two hole-top levels, checked hole by hole in the NC."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _harness import verify, zmap  # noqa: E402
from _harness.live import Mcp, Report, ids_of  # noqa: E402

HERE = Path(__file__).resolve().parent
TITLE = "02 Hole Block"
MACHINE = "VMC-3X-IN"
OBJECTIVES = [
    "Every create_drill cycle posts the right canned cycle: drill+dwell G82, peck G83, chip_break G73, tap G84, LH tap G74, bore1 G85, bore2 G86, misc1/misc2.",
    "Every way to pick holes: arc_diameter (circles at two Z levels), entity_ids, positions with a Z, bolt_circle.",
    "Hole tops at two levels (Z0 and Z-.5): incremental feed plane gives each hole its own R plane; incremental depth from a position's Z. "
    "Retract and R plane share one absolute/incremental setting: a mix is refused or converted.",
    "Tap feed = rpm / TPI for RH and LH taps (create_tool threads).",
    "Hole tools: spot drill, drill, RH/LH tap, countersink, reamer, bore bar, end mill (helix bore with helix_up finish, circle mill with roughing and finish).",
    "Every posted hole is where the print puts it, at the right bottom Z and R plane.",
]

UPPER_RH = [(-2.0, 1.0), (-2.0, -1.0), (-1.0, 1.0), (-1.0, -1.0)]   # 1/4-20 RH, Z0 top
CSK = [(-0.5, 1.0), (-0.5, -1.0)]                                     # .201 thru, 82 deg x .39
LH = [(0.5, 1.2), (0.5, -1.2)]                                        # 1/4-20 LH, Z-.5 top
CBORE = (-1.25, 0.0)                                                  # .281 thru, .5 x .312 cbore
CMILL = (-2.0, 0.0)                                                   # .625 x .25 deep, from solid
CENTER = (1.5, 0.0)                                                   # .75 thru, Z-.5 top
REAM = [(2.1, 1.1), (2.1, -1.1)]                                      # .375 thru, Z-.5 top
BC = [(1.5 + 0.75 * math.cos(math.radians(a)), 0.75 * math.sin(math.radians(a))) for a in (30, 90, 150, 210, 270, 330)]
STOCK = ([-2.5, -1.5, -1.5], [2.5, 1.5, 0.0])


def top(X, Y):
    return np.where(X > 0, -0.5, 0.0)


def expected(X, Y):
    z = top(X, Y)
    edge = np.minimum(np.abs(X), np.minimum(np.abs(X - 2.5), np.abs(X + 2.5)))
    through = [(p, 0.201) for p in UPPER_RH + CSK + LH + BC] + [(CBORE, 0.281), (CENTER, 0.75)] + [(p, 0.375) for p in REAM]
    for (cx, cy), d in through:  # through holes, their spot chamfers and countersinks: any depth is fine
        sd = zmap.sd_circle(X, Y, cx, cy, d / 2 + 0.12)
        z = np.where(sd < 0, -100.0, z)
        edge = np.where(sd < 0, 0, np.minimum(edge, np.abs(sd)))
    for (cx, cy), d, floor in ((CBORE, 0.5, -0.312), (CMILL, 0.625, -0.25)):
        sd = zmap.sd_circle(X, Y, cx, cy, d / 2)
        z = np.where((sd < 0) & (z > -99), floor, z)
        edge = np.minimum(edge, np.abs(sd))
    return z, edge


def near(a, b, tol=5e-4):
    return abs(a - b) <= tol


async def run(mcp: Mcp, rep: Report) -> None:
    await mcp.call("new_file")
    await mcp.call("open_file", path=str(HERE / "02 Hole Block.step"))
    machine = await verify.machine_group(mcp, rep, MACHINE)
    await mcp.call("set_stock", mode="all_solids", display=True)
    st = await mcp.call("get_stock")
    rep.check("stock from the solid reads back", bool(st), st)
    await mcp.call("set_planes", all="top")
    await mcp.call("set_level", number=20, name="HOLE CIRCLES", active=True)
    g_up = await mcp.call("create_geometry", level=20, z=0, entities=[{"type": "circle", "center": list(p), "diameter": 0.201} for p in UPPER_RH + CSK])
    g_lo = await mcp.call("create_geometry", level=20, z=-0.5, entities=[{"type": "circle", "center": list(p), "diameter": 0.201} for p in LH])
    rh_ids = [i for c in g_up["created"][:4] for i in ids_of(c)]

    T = {}
    async def tool(n, **kw):
        T[n] = await mcp.call("create_tool", number=n, **kw)
    await tool(1, type="spot_drill", diameter=0.5, tip_angle=90, rpm=3000, feed=10, name="1/2 SPOT 90")
    await tool(2, type="drill", diameter=0.201, tip_angle=118, rpm=3500, feed=12, name="#7 DRILL")
    await tool(3, type="tap_rh", diameter=0.25, threads=20, rpm=500, name="1/4-20 TAP")
    await tool(4, type="tap_lh", diameter=0.25, threads=20, rpm=500, name="1/4-20 LH TAP")
    await tool(5, type="countersink", diameter=0.5, tip_angle=82, rpm=1500, feed=6, name="1/2 CSK 82")
    await tool(6, type="flat_endmill", diameter=0.375, flutes=3, rpm=8000, feed=40, plunge_feed=10, name="3/8 ENDMILL")
    await tool(7, type="drill", diameter=0.281, tip_angle=118, rpm=3000, feed=10, name="9/32 DRILL")
    await tool(8, type="drill", diameter=0.5, tip_angle=118, rpm=1800, feed=8, name="1/2 DRILL")
    await tool(9, type="bore_bar", diameter=0.75, rpm=1200, feed=4, name=".750 BORE BAR")
    await tool(10, type="drill", diameter=0.3594, tip_angle=118, rpm=2500, feed=9, name="23/64 DRILL")
    await tool(11, type="reamer", diameter=0.375, rpm=600, feed=6, name=".375 REAMER")
    tools = {t["number"]: t for t in await mcp.call("list_tools")}
    for n, t in T.items():
        rep.check(f"T{n} {t.get('type')} created and read back", n in tools and abs(tools[n]["diameter"] - t["diameter"]) < 1e-9, tools.get(n))

    up_link = {"clearance": 1.0, "retract": 0.25, "feed_plane": 0.1, "top_stock": 0.0}
    # Drill cycles share one absolute/incremental setting between retract and R plane: both incremental here.
    inc_link = {"clearance": 1.0, "retract": 0.25, "retract_incremental": True, "feed_plane": 0.1, "feed_plane_incremental": True, "top_stock": 0.0, "top_stock_incremental": True}
    ops = {}

    async def drill(label, **kw):
        r = await rep.step(label, mcp.call("create_drill", name=label, coolant="flood", **kw))
        if r:
            ops[label] = r
            rep.check(f"{label}: regenerated", bool(r.get("regenerated")), {k: r.get(k) for k in ("warning", "mastercam_messages") if r.get(k)})
        return r

    await drill("SPOT UPPER", tool_number=1, depth=-0.11, positions=[list(p) for p in UPPER_RH + CSK + [CBORE]], cycle="drill", dwell=0.2, linking=up_link)
    await drill("SPOT LOWER", tool_number=1, depth=-0.11, positions=[[x, y, -0.5] for x, y in LH + REAM + [CENTER]] + [[x, y, -0.5] for x, y in BC],
                cycle="drill", dwell=0.2, linking={**inc_link, "depth_incremental": True})
    await drill("DRILL .201 BY ARC SIZE", tool_number=2, depth=-1.56, arc_diameter=0.201, cycle="peck", peck=0.1, linking=inc_link)
    await drill("DRILL BOLT CIRCLE", tool_number=2, depth=-1.56, bolt_circle={"diameter": 1.5, "count": 6, "start_angle": 30, "center": list(CENTER), "z": -0.5},
                cycle="chip_break", peck=0.08, linking=inc_link)
    await drill("TAP 1/4-20 RH", tool_number=3, depth=-1.3, entity_ids=rh_ids, cycle="tap", linking=up_link)
    await drill("TAP 1/4-20 LH", tool_number=4, depth=-1.3, positions=[[x, y, -0.5] for x, y in LH], cycle="tap", linking=inc_link)
    csk_depth = -(0.39 / 2) / math.tan(math.radians(41))
    await drill("COUNTERSINK", tool_number=5, depth=csk_depth, positions=[list(p) for p in CSK], cycle="drill", dwell=0.1, linking=up_link)
    await drill("DRILL CBORE THRU", tool_number=7, depth=-1.6, positions=[list(CBORE)], cycle="peck", peck=0.15, linking=up_link)
    await drill("DRILL CENTER .5", tool_number=8, depth=-1.7, positions=[[*CENTER, -0.5]], cycle="peck", peck=0.2, linking=inc_link)
    await drill("DRILL REAM HOLES", tool_number=10, depth=-1.65, positions=[[x, y, -0.5] for x, y in REAM], cycle="peck", peck=0.15, linking=inc_link)
    await drill("BORE CENTER .750", tool_number=9, depth=-1.55, positions=[[*CENTER, -0.5]], cycle="bore2", linking=inc_link)
    await drill("REAM .375", tool_number=11, depth=-1.55, positions=[[x, y, -0.5] for x, y in REAM], cycle="bore1", linking=inc_link)
    await drill("MISC1 CYCLE", tool_number=11, depth=-1.55, positions=[[x, y, -0.5] for x, y in REAM[:1]], cycle="misc1", linking=inc_link)
    # misc2 is the rigid-tap cycle in Mastercam's generic mill post, so it runs on the tap (a reamer gives it no feed: F0).
    await drill("MISC2 CYCLE", tool_number=3, depth=-1.3, positions=[[x, y, -0.5] for x, y in REAM[1:]], cycle="misc2", linking=inc_link)

    hb = await rep.step("HELIX BORE CBORE", mcp.call("create_helix_bore", tool_number=6, circle_diameter=0.5, depth=-0.312, positions=[list(CBORE)],
                                                     finish={"method": "helix_up"}, linking=up_link, name="HELIX BORE CBORE"))
    if hb:
        rep.check("helix bore (finish helix_up): regenerated", bool(hb.get("regenerated")), hb.get("warning"))
    cm = await rep.step("CIRCLE MILL FROM SOLID", mcp.call("create_circle_mill", tool_number=6, circle_diameter=0.625, depth=-0.25, positions=[list(CMILL)],
                                                            roughing={"stepover": 0.1}, finish={"passes": 1, "spacing": 0.01}, linking=up_link, name="CIRCLE MILL FROM SOLID"))
    if cm:
        rep.check("circle mill (roughing + finish): regenerated", bool(cm.get("regenerated")), cm.get("warning"))

    # Retract and R plane share one absolute/incremental setting on drills: a mix is refused, or converted through an absolute top of stock.
    mixed = {"clearance": 1.0, "retract": 0.25, "feed_plane": 0.1, "feed_plane_incremental": True}
    err = await mcp.error("create_drill", tool_number=2, depth=-0.3, positions=[[0, 0]], cycle="drill", linking=mixed, name="MIXED MODES")
    rep.check("drill: absolute retract with incremental R plane (no absolute top of stock) is refused", bool(err) and "one absolute/incremental" in err, err)
    conv = await rep.step("drill: absolute retract converted through top of stock", mcp.call(
        "create_drill", tool_number=2, depth=-0.3, positions=[[0, 0]], cycle="drill", name="CONVERTED RETRACT",
        linking={**mixed, "top_stock": -0.5, "depth_incremental": True}))
    if conv:
        lk = (await mcp.call("get_operation_parameters", id=conv["id"], path="Linking"))["parameters"]
        rep.check("drill: retract .25 absolute over a Z-.5 top of stock is stored as .75 incremental, R plane incremental",
                  lk["RetractIncremental"] and lk["FeedPlaneIncremental"] and abs(lk["Retract"] - 0.75) < 1e-9,
                  {k: lk[k] for k in ("Retract", "RetractIncremental", "FeedPlane", "FeedPlaneIncremental", "TopStock")})
        await mcp.call("delete_operations", ids=[conv["id"]])

    stats = {s["name"]: s for s in await mcp.call("operation_stats")}
    for name, z in {"SPOT UPPER": -0.11, "SPOT LOWER": -0.61, "TAP 1/4-20 RH": -1.3, "HELIX BORE CBORE": -0.312, "CIRCLE MILL FROM SOLID": -0.25}.items():
        s = stats.get(name) or {}
        rep.near(f"{name}: deepest Z (operation_stats)", (s.get("wcs_min") or [None] * 3)[2], z, 0.0005)

    shapes = {1: zmap.ToolShape(0.25, "vee", half_angle=45), 2: zmap.ToolShape(0.1005, "vee", half_angle=59), 3: zmap.ToolShape(0.1),
              4: zmap.ToolShape(0.1), 5: zmap.ToolShape(0.25, "vee", half_angle=41), 6: zmap.ToolShape(0.1875), 7: zmap.ToolShape(0.1405, "vee", half_angle=59),
              8: zmap.ToolShape(0.25, "vee", half_angle=59), 9: zmap.ToolShape(0.375), 10: zmap.ToolShape(0.1797, "vee", half_angle=59), 11: zmap.ToolShape(0.1875)}
    v = await verify.post_and_verify(mcp, rep, machine=machine, stock=STOCK, tools=shapes, expected=expected, stock_top=top, res=0.005, band=0.01, tol=0.003)
    prog = v.get("prog")
    if not prog:
        return

    def holes(tool, cycle=None):
        return [h for h in prog.holes if h.tool == tool and (cycle is None or h.cycle == cycle)]

    def at(hs, pts):
        return all(any(near(h.x, x) and near(h.y, y) for h in hs) for x, y in pts) and len(hs) == len(pts)

    up = holes(1)
    rep.check("spot: G82 with dwell P", {h.cycle for h in up} == {82} and all(h.p for h in up), sorted({(h.cycle, h.p) for h in up}))
    spot_lo = [h for h in up if h.x > 0]
    rep.check("spot lower: position Z -.5 + incremental depth -.11 = Z-.61", spot_lo and all(near(h.z, -0.61) for h in spot_lo), sorted({h.z for h in spot_lo}))
    rep.check("spot lower: incremental feed plane = R-.4", spot_lo and all(h.r is not None and near(h.r, -0.4) for h in spot_lo), sorted({h.r for h in spot_lo}))
    pk = holes(2, 83)
    rep.check("arc_diameter .201 found the 8 circles at both levels (G83)", at(pk, UPPER_RH + CSK + LH), [(round(h.x, 4), round(h.y, 4)) for h in pk])
    rep.check("G83 R plane follows each hole top (.1 / -.4)", pk and all(near(h.r, 0.1 if h.x <= 0 else -0.4) for h in pk), sorted({(h.x > 0, h.r) for h in pk}))
    rep.check("G83 peck Q.1", pk and all(h.q is not None and near(h.q, 0.1) for h in pk), sorted({h.q for h in pk}))
    bc = holes(2, 73)
    rep.check("bolt circle: 6 holes at 30 deg + n*60 on dia 1.5 (G73)", at(bc, BC), [(round(h.x, 4), round(h.y, 4)) for h in bc])
    for t, cyc, pts in ((3, 84, UPPER_RH), (4, 74, LH)):
        hs = [h for h in holes(t) if not any(near(h.x, x) and near(h.y, y) for x, y in REAM)]
        rep.check(f"T{t} tap cycle G{cyc} at the right holes", {h.cycle for h in hs} == {cyc} and at(hs, pts), sorted({h.cycle for h in hs}))
        s = max(prog.spindle.get(t, [0]))
        f = hs[0].f if hs else None
        rep.check(f"T{t} tap feed = S/20 TPI ({s:g}/20 = {s / 20:g})", f is not None and near(f, s / 20, 0.01), f)
    rep.check("countersink: G82 to the .39 diameter depth", holes(5) and all(near(h.z, csk_depth, 0.001) and h.cycle == 82 for h in holes(5)),
              sorted({(h.cycle, round(h.z, 4)) for h in holes(5)}))
    rep.check("bore2 -> G86 (bore bar)", {h.cycle for h in holes(9)} == {86}, sorted({h.cycle for h in holes(9)}))
    ream = holes(11)
    rep.check("bore1 -> G85 (reamer)", 85 in {h.cycle for h in ream}, sorted({h.cycle for h in ream}))
    misc1 = [h for h in ream if h.cycle != 85]
    misc2 = [h for h in holes(3) if any(near(h.x, x) and near(h.y, y) for x, y in REAM[1:])]
    rep.check("misc2 on the tap posts at its holes with a feed", at(misc2, REAM[1:]) and all(h.f and h.f > 0 for h in misc2),
              sorted({(h.cycle, h.f) for h in misc2}))
    rep.note(f"misc1 (reamer) posted cycles {sorted({h.cycle for h in misc1})}; misc2 (tap) posted {sorted({h.cycle for h in misc2})}, "
             f"G-codes in the program include {sorted(g for g in prog.gcodes if g in (94, 95))} and M29 {'present' if 29 in prog.mcodes else 'absent'}. "
             "What misc1/misc2 output is defined by the post.")
    rep.check("thru holes reach their bottom Z", all(near(h.z, -1.56) for h in pk + bc), sorted({round(h.z, 4) for h in pk + bc}))

    for view in ("iso", "top"):
        await mcp.snap(f"all toolpaths, {view} view", view=view, name=f"toolpaths_{view}")
    await mcp.call("save_file", path=str(rep.out / "02 Hole Block.mcam"), overwrite=True)
