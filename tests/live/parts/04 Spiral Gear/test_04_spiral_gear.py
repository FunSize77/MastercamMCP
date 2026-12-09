"""04 Spiral Gear (metric): the example print's keyway and radial M8 tap on a metric horizontal, from a modeled turned blank."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _harness import verify, zmap  # noqa: E402
from _harness.live import Mcp, Report, ids_of  # noqa: E402

HERE = Path(__file__).resolve().parent
TITLE = "04 Spiral Gear"
MACHINE = "HMC-4X-B-MM"
OBJECTIVES = [
    "A metric job end to end: the part is metric (new_file units=metric, then the mm STEP), the machine is the metric HMC, tools, feeds and NC are in mm.",
    "Stock from a modeled blank: the turned gear blank (merged STOCK STEP) assigned with set_stock entity, read back with get_stock.",
    "Keyway 12 wide x 23.4 from the axis, through the 40 bore: an open-chain contour from the hub end with depth cuts, the cutter kept "
    "inside the slot (comp side), checked in the Z-map.",
    "Radial M8x1.25 on the keyway centerline, 32 from the hub end: spot, 6.8 drill, tap from a plane on the taper with Z0 on the surface; "
    "tap feed = pitch x rpm.",
    "B and work offset per face on the metric HMC: hub end G54, radial hole G55.",
    "Audit the server's unit-sensitive defaults in a metric part (circle mill finish spacing).",
    "The gear teeth are out of scope (they need a gear hobbing or 4th-axis tooth toolpath the server does not offer).",
]

L = 79.85                       # overall length; the part axis is world Y, the hub end at Y = L
BORE_R = 20.0
KEY_W, KEY_R = 12.0, 23.4       # keyway width and floor radius from the axis
THRU_Z = -(L - 29.0)            # the keyway breaks into the 62 counterbore 29 from the gear face
HOLE_Y = L - 32.0               # M8: 32 from the hub end
SURF_R = 33.5 - 4.5 * (HOLE_Y - 43.0) / (L - 43.0)   # radius of the taper at the hole (Z0 of the radial plane)
TOOL_R = 4.0
X_IN = -17.0                    # open chain ends inside the bore (plane X = -world X on the hub-end plane)
KEY_STOCK = ([-27.0, -9.0, THRU_Z], [-13.0, 9.0, 0.0])
TAP_RPM = 300


def hub_top(X, Y):
    """The hub end face (Z0) between the bore and the taper; the bore is empty down to the counterbore."""
    return np.where(np.hypot(X, Y) < BORE_R, THRU_Z, 0.0)


def expected_hub(X, Y):
    r = np.hypot(X, Y)
    # The keyway as cut by an 8 mm end mill: R4 in its outer corners (the model's corners are sharp). The rectangle runs on
    # into the bore (X-10), where there is no material anyway.
    sd = zmap.sd_rounded_rect(X, Y, -(KEY_R + 10.0) / 2, 0.0, KEY_R - 10.0, KEY_W, TOOL_R)
    z = np.where((r < BORE_R) | (sd < 0), THRU_Z, 0.0)
    edge = np.minimum(np.abs(sd), np.abs(r - BORE_R))
    return z, edge


async def op(rep: Report, mcp: Mcp, label: str, tool: str, **args):
    r = await rep.step(label, mcp.call(tool, name=label, coolant="flood", **args))
    if r is not None:
        rep.check(f"{label}: regenerated", bool(r.get("regenerated")), {k: r.get(k) for k in ("warning", "mastercam_messages") if r.get(k)})
    return r


async def run(mcp: Mcp, rep: Report) -> None:
    # A mm part: start a metric part first, so the STEP comes in in mm.
    sw = await rep.step("new metric part (new_file units=metric)", mcp.call("new_file", units="metric"))
    rep.check("metric configuration active (new_file units)", bool(sw) and sw.get("units") == "mm", sw)
    await mcp.call("open_file", path=str(HERE / "04 Spiral Gear.step"))
    info = await mcp.call("get_part_info")
    rep.check("part is metric", str(info.get("units", "")).lower() in ("mm", "metric"), info.get("units"))
    ext = await mcp.call("get_extents")
    rep.check("part size 76 x 79.85 x 76 mm", all(abs(a - b) < 0.01 for a, b in zip(ext["size"], [76, L, 76])), ext["size"])

    machine = await verify.machine_group(mcp, rep, MACHINE)
    await mcp.call("set_level", number=50, name="PART STOCK", active=True)
    await mcp.call("open_file", path=str(HERE / "04 Spiral Gear STOCK.step"), merge=True)
    solids = (await mcp.call("list_geometry", types=["solids"]))["entities"]
    rep.check("merged STOCK STEP: a second solid (the blank)", len(solids) == 2, [(s.get("id"), s.get("level")) for s in solids])
    if any(s.get("level") != 50 for s in solids[1:]):
        rep.note("Merged geometry keeps the level it was read on, not the active level: find the blank by id (the newest solid).")
    if len(solids) == 2:
        await mcp.call("set_stock", mode="entity", entity_id=max(s["id"] for s in solids), display=True)
        st = await mcp.call("get_stock")
        rep.check("get_stock reads back the modeled blank", bool(st) and ("solid" in str(st).lower() or "mesh" in str(st).lower()), st)
    await mcp.call("set_level", number=10, name="CHAIN GEOMETRY", active=True)

    await mcp.call("create_plane", name="HUB END", base="back", origin=[0, L, 0], work_offset=0)
    await mcp.call("create_plane", name="M8 RADIAL", base="right", origin=[SURF_R, HOLE_Y, 0], work_offset=1)
    planes = {p["name"]: p for p in await mcp.call("list_planes")}
    rep.check("HUB END plane looks down the bore (+Y), origin on the hub end", [round(c, 6) for c in planes["HUB END"].get("z_axis", [])] == [0, 1, 0],
              planes.get("HUB END"))
    rep.near("M8 RADIAL plane: Z0 on the taper at the hole (r = 32.908)", (planes["M8 RADIAL"].get("origin") or [None])[0], SURF_R, 1e-3)

    yk = math.sqrt(BORE_R ** 2 - (KEY_W / 2) ** 2)
    rep.note(f"Keyway: open chain from inside the bore (X{X_IN}) out to the floor at X-{KEY_R} and back; the bore edge is at X-{yk:.3f}.")
    chain = ids_of(await mcp.call("create_geometry", plane="HUB END", z=0, entities=[
        {"type": "polyline", "points": [[X_IN, KEY_W / 2], [-KEY_R, KEY_W / 2], [-KEY_R, -KEY_W / 2], [X_IN, -KEY_W / 2]], "closed": False}]))

    for t in (dict(number=1, type="flat_endmill", diameter=8, flutes=3, flute_length=55, length=80, rpm=6000, feed=500, plunge_feed=150, name="8MM ENDMILL LONG"),
              dict(number=2, type="spot_drill", diameter=10, tip_angle=90, rpm=2500, feed=200, name="10MM SPOT 90"),
              dict(number=3, type="drill", diameter=6.8, tip_angle=118, rpm=2800, feed=250, name="6.8 DRILL"),
              dict(number=4, type="tap_rh", diameter=8, threads=1.25, rpm=TAP_RPM, name="M8X1.25 TAP"),
              dict(number=5, type="flat_endmill", diameter=4, flutes=3, rpm=9000, feed=400, plunge_feed=100, name="4MM ENDMILL")):
        await mcp.call("create_tool", **t)
    tools = {t["number"]: t for t in await mcp.call("list_tools")}
    rep.check("tools in mm (8 / 10 / 6.8 / 8 / 4)", [tools.get(n, {}).get("diameter") for n in (1, 2, 3, 4, 5)] == [8, 10, 6.8, 8, 4] and
              all(tools[n].get("metric") for n in tools), {n: (t.get("diameter"), t.get("metric")) for n, t in tools.items()})

    link = {"clearance": 25.0, "retract": 5.0, "feed_plane": 2.0, "top_stock": 0.0}
    g_hub = (await mcp.call("create_toolpath_group", name="HUB END"))["id"]
    key = await op(rep, mcp, "KEYWAY", "create_contour", tool_number=1, plane="HUB END", depth=THRU_Z - 1.0, chain={"entity_ids": chain},
                   comp_side="left", lead={"line": 2.0, "arc_radius": 2.0}, depth_cuts={"max_rough_step": 3.0}, linking=link)
    if key:
        # The open chain was drawn from the bore out to the floor and back, so the slot is on the left of the drawn direction.
        # Check where the cutter really went before trusting it. operation_stats reports world / WCS (Top) extents, not
        # tool-plane ones: the keyway floor is at world X+23.4, so the tool center must stay at or below world X+19.4.
        st = next(x for x in await mcp.call("operation_stats", ids=[key["id"]]) if x["id"] == key["id"])
        max_x = (st.get("world_max") or [None])[0]
        inside = max_x is not None and max_x <= KEY_R - TOOL_R + 0.01
        rep.check("open chain: comp_side left (the slot side of the drawn direction) keeps the cutter in the slot", inside,
                  {"toolpath_world_max_x": max_x, "keyway_floor_world_x": KEY_R, "tool_center_limit": KEY_R - TOOL_R})
        if not inside:
            rep.check("operation_stats shows the cutter on the wrong side (toolpath past the keyway floor)", max_x > KEY_R, max_x)
            await mcp.call("delete_operations", ids=[key["id"]])
            key = await op(rep, mcp, "KEYWAY", "create_contour", tool_number=1, plane="HUB END", depth=THRU_Z - 1.0, chain={"entity_ids": chain},
                           comp_side="right", lead={"line": 2.0, "arc_radius": 2.0}, depth_cuts={"max_rough_step": 3.0}, linking=link)
            st = next(x for x in await mcp.call("operation_stats", ids=[key["id"]]) if x["id"] == key["id"]) if key else {}
            rep.near("recreated with comp_side right: the cutter rides the keyway floor (world max X = 23.4 - 4)", (st.get("world_max") or [None])[0], KEY_R - TOOL_R, 0.01)

    g_m8 = (await mcp.call("create_toolpath_group", name="M8 RADIAL"))["id"]
    m8_link = {"clearance": 25.0, "retract": 5.0, "feed_plane": 3.0, "top_stock": 0.0}
    await op(rep, mcp, "M8 SPOT", "create_drill", tool_number=2, plane="M8 RADIAL", depth=-4.25, positions=[[0, 0]], cycle="drill", dwell=0.2, linking=m8_link)
    await op(rep, mcp, "M8 DRILL 6.8", "create_drill", tool_number=3, plane="M8 RADIAL", depth=-(SURF_R - KEY_R) - 3.2, positions=[[0, 0]], cycle="peck", peck=2.0, linking=m8_link)
    await op(rep, mcp, "M8 TAP", "create_drill", tool_number=4, plane="M8 RADIAL", depth=-(SURF_R - KEY_R) - 1.0, positions=[[0, 0]], cycle="tap", linking=m8_link)

    # Unit audit: a circle mill with the server's default finish spacing, read back, then removed.
    probe = await rep.step("circle mill (unit audit)", mcp.call("create_circle_mill", tool_number=5, plane="M8 RADIAL", circle_diameter=8.5, depth=-1.0,
                                                                positions=[[0, 0]], finish={"passes": 1}, linking=m8_link, name="UNIT AUDIT"))
    if probe:
        fp = (await mcp.call("get_operation_parameters", id=probe["id"])).get("parameters", {})
        spacing = ((fp.get("Finishing") or {}).get("Finish") or {}).get("PassSpacing")
        rep.check("circle mill default finish spacing is sensible in mm (>= 0.05 mm)", spacing is not None and spacing >= 0.05,
                  {"PassSpacing": spacing, "expected": "0.12 mm (the add-in default in a metric part)"})
        await mcp.call("delete_operations", ids=[probe["id"]])

    for view in ("iso", "back", "right"):
        await mcp.snap(f"{view} view", view=view, name=f"view_{view}")

    shapes = {1: zmap.ToolShape(TOOL_R)}
    v = await verify.post_and_verify(mcp, rep, machine=machine, stock=KEY_STOCK, tools=shapes, expected=expected_hub, stock_top=hub_top,
                                     zmap_offsets={"G54"}, res=0.05, band=0.15, tol=0.02)
    prog = v.get("prog")
    if not prog:
        return
    rep.check("NC is metric (G21)", 21 in prog.gcodes, sorted(prog.gcodes))
    for off, b, what in (("G54", -180.0, "hub end"), ("G55", -90.0, "radial hole")):
        bs = sorted({round(m.b, 3) for m in prog.moves if m.offset == off and m.b is not None})
        rep.check(f"{what}: {off} at B{b:g}", bs == [b], bs)
    kz = [p[2] for m in prog.moves if m.offset == "G54" and m.kind != "rapid" for p in (m.start, m.end)]
    rep.check(f"keyway reaches Z{THRU_Z - 1:g} in depth cuts of <= 3 mm", bool(kz) and abs(min(kz) - (THRU_Z - 1)) < 0.01 and
              len({round(z, 3) for z in kz if z < 0}) >= math.ceil((1 - THRU_Z) / 3.0), {"min_z": min(kz, default=None), "levels": len({round(z, 3) for z in kz if z < 0})})
    tap = [h for h in prog.holes if h.tool == 4]
    rep.check(f"M8 tap: G84 at X0 Y0 (G55), feed = 1.25 x {TAP_RPM} = {1.25 * TAP_RPM:g} mm/min",
              len(tap) == 1 and tap[0].cycle == 84 and abs(tap[0].x) < 1e-3 and abs(tap[0].y) < 1e-3 and tap[0].f is not None and abs(tap[0].f - 1.25 * TAP_RPM) < 0.5,
              [(h.cycle, h.x, h.y, h.z, h.f) for h in tap])
    drill = [h for h in prog.holes if h.tool == 3]
    rep.check("6.8 drill breaks into the keyway (bottom below the keyway floor)", len(drill) == 1 and drill[0].z < -(SURF_R - KEY_R) - 2.04,
              [(h.cycle, h.z) for h in drill])

    await mcp.snap("all toolpaths", view="iso", name="toolpaths_iso")
    await mcp.call("save_file", path=str(rep.out / "04 Spiral Gear.mcam"), overwrite=True)
