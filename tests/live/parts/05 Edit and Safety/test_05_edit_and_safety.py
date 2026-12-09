"""05 Edit and Safety (inch): the editing, checking, file and safety tools on a small job, with deliberate mistakes."""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _harness import verify  # noqa: E402
from _harness.live import Mcp, Report, ids_of  # noqa: E402
from _harness.machines import shared_dir  # noqa: E402

HERE = Path(__file__).resolve().parent
PART = HERE.parent / "01 Pocket Plate" / "01 Pocket Plate.step"
TITLE = "05 Edit and Safety"
MACHINE = "VMC-3X-IN"
OBJECTIVES = [
    "Session tools: mastercam_status, get_state, knowledge (master guide and search), list_levels.",
    "create_tool makes all 22 tool types and list_tools reads every one back with its type.",
    "Operation edits round-trip: set_operation_parameters then get_operation_parameters; update_operation (name, speeds, feeds, "
    "offsets, lock); copy_operations, move_operations, delete_operations; set_active_group, set_output_folder.",
    "Bad input is refused with a useful message (unknown parameter path, missing tool), and a locked operation is protected.",
    "Deleting an operation's geometry and regenerating is reported, not silently accepted.",
    "get_cycle_time, post_process with also_nci, read_nc_file paging, check_nc_file catching deliberate faults in copies of the NC.",
    "Files: save_file overwrite guard, export_file in every format (and a refused one), screenshots of every view.",
    "Path policy: with MCAM_MCP_ALLOWED_DIRS set, paths outside the allowed folders are refused before Mastercam sees them.",
]

TOOLS = [
    dict(type="flat_endmill", diameter=0.5), dict(type="bull_endmill", diameter=0.5, corner_radius=0.03), dict(type="ball_endmill", diameter=0.25),
    dict(type="drill", diameter=0.201, tip_angle=118), dict(type="spot_drill", diameter=0.5, tip_angle=90), dict(type="center_drill", diameter=0.125),
    dict(type="tap_rh", diameter=0.25, threads=20), dict(type="tap_lh", diameter=0.25, threads=20), dict(type="reamer", diameter=0.375),
    dict(type="bore_bar", diameter=0.75), dict(type="counterbore", diameter=0.4375), dict(type="countersink", diameter=0.5, tip_angle=82),
    dict(type="chamfer_mill", diameter=0.5, tip_angle=45), dict(type="face_mill", diameter=2.0), dict(type="slot_mill", diameter=1.0),
    dict(type="thread_mill", diameter=0.375, threads=20), dict(type="high_feed_mill", diameter=1.0), dict(type="engrave", diameter=0.125, tip_angle=60),
    dict(type="taper_mill", diameter=0.25, tip_angle=5), dict(type="lollipop", diameter=0.5), dict(type="dovetail", diameter=0.75),
    dict(type="radius_mill", diameter=0.5, corner_radius=0.125),
]


def faulty_copies(nc_text: str) -> dict[str, tuple[str, str]]:
    """Deliberately broken copies of a good program: name -> (text, message check_nc_file must report)."""
    lines = nc_text.splitlines()
    first_feed = next(i for i, ln in enumerate(lines) if re.search(r"\bG1\b.*F\d", ln))
    out = {
        "F0": ("\n".join(lines[:first_feed] + [re.sub(r"F[\d.]+", "F0.", lines[first_feed])] + lines[first_feed + 1:]), "F0"),
        "spindle off": ("\n".join(ln.replace(" M3", "") for ln in lines), "spindle off"),
        "wrong H": ("\n".join(re.sub(r"\bH(\d+)", lambda m: f"H{int(m.group(1)) + 40}", ln, count=1) if "G43" in ln else ln for ln in lines), "length offset H"),
        "no M30": ("\n".join(ln for ln in lines if "M30" not in ln), "No program end"),
        "rapid into stock": ("\n".join(lines[:first_feed] + ["G0 Z-.2", "X-1.5"] + lines[first_feed:]), "below the stock top"),
        "over travel": ("\n".join(lines[:first_feed] + ["G1 X45. F20."] + lines[first_feed:]), "outside the travel"),
    }
    return out


async def run(mcp: Mcp, rep: Report) -> None:
    out = rep.out
    st = await mcp.call("mastercam_status")
    rep.check("mastercam_status: bridge connected, Mastercam version reported", bool(st.get("bridge_connected")) and "Mastercam" in str((st.get("bridge") or {}).get("mastercam_product")),
              {k: st.get(k) for k in ("server_version", "bridge_connected", "scripts_enabled")})
    guide = await mcp.call("knowledge")
    rep.check("knowledge: master guide lists the guides", isinstance(guide, (str, dict)) and "planes" in json.dumps(guide), str(guide)[:200])
    hits = await mcp.call("knowledge", search="post_errors")
    rep.check("knowledge search finds post_errors", "post_errors" in json.dumps(hits), str(hits)[:200])

    await mcp.call("new_file")
    await mcp.call("open_file", path=str(PART))
    machine = await verify.machine_group(mcp, rep, MACHINE)
    await mcp.call("set_stock", mode="all_solids", display=True)
    state = await mcp.call("get_state")
    rep.check("get_state: file, machine group and planes", bool(state.get("file") or state.get("current_file")) and "tool_plane" in json.dumps(state),
              {k: state.get(k) for k in list(state)[:8]})
    levels = await mcp.call("list_levels")
    rep.check("list_levels: the solid's level is listed", len(levels) >= 1, levels[:3])

    # All 22 tool types.
    made = {}
    for n, t in enumerate(TOOLS, start=1):
        r = await rep.step(f"create_tool {t['type']}", mcp.call("create_tool", number=n, rpm=3000, feed=20, **t))
        if r:
            made[n] = t["type"]
    tools = {t["number"]: t for t in await mcp.call("list_tools")}
    rep.check("all 22 tool types created and listed", len(made) == 22 and all(n in tools for n in made), {"made": len(made), "listed": len(tools)})
    types = {n: tools[n].get("type") for n in made if n in tools}
    rep.check("every tool reads back a distinct Mastercam tool type", len(set(types.values())) >= 20, types)
    rep.note("Tool types as Mastercam reports them: " + ", ".join(f"{TOOLS[n - 1]['type']} -> {v}" for n, v in types.items()))
    err = await mcp.error("create_pocket", tool_number=99, depth=-0.1, chain={"level": 1})
    rep.check("create_pocket with a missing tool is refused and names the tool", bool(err) and "99" in err, err)

    # Geometry and operations.
    g = await mcp.call("create_geometry", level=20, z=0, entities=[
        {"type": "rectangle", "center": [-1.25, 0.25], "width": 1.6, "height": 1.2, "corner_radius": 0.3},
        {"type": "circle", "center": [1.75, -1.25], "diameter": 0.201}, {"type": "circle", "center": [2.25, -1.25], "diameter": 0.201},
        {"type": "circle", "center": [1.5, 1.0], "diameter": 0.75}])
    pocket_ids, c1, c2, ring = (ids_of(c) for c in g["created"])
    link = {"clearance": 1.0, "retract": 0.25, "feed_plane": 0.1, "top_stock": 0.0}
    first_group = (await mcp.call("create_toolpath_group", name="EDITS"))["id"]
    pocket = await mcp.call("create_pocket", tool_number=1, depth=-0.25, chain={"entity_ids": pocket_ids}, linking=link, name="POCKET")
    drill = await mcp.call("create_drill", tool_number=4, depth=-0.5, entity_ids=c1 + c2, cycle="peck", peck=0.1, linking=link, name="DRILL 2 HOLES")

    # Parameter round trip, unknown path refused.
    await mcp.call("set_operation_parameters", id=pocket["id"], parameters={"DepthCuts.Enabled": True, "DepthCuts.MaxRoughStep": 0.08, "Linking.Depth": -0.3})
    p = (await mcp.call("get_operation_parameters", id=pocket["id"]))["parameters"]
    rep.check("set/get parameters round trip (DepthCuts.MaxRoughStep .08, Linking.Depth -.3)",
              p["DepthCuts"]["MaxRoughStep"] == 0.08 and p["DepthCuts"]["Enabled"] is True and abs(p["Linking"]["Depth"] + 0.3) < 1e-9,
              {"DepthCuts": p.get("DepthCuts"), "Depth": p.get("Linking", {}).get("Depth")})
    err = await mcp.error("set_operation_parameters", id=pocket["id"], parameters={"DepthCuts.NoSuchThing": 1})
    rep.check("unknown parameter path refused with a useful message", bool(err) and "NoSuchThing" in err, err)

    # update_operation and the lock.
    u = await mcp.call("update_operation", id=pocket["id"], name="POCKET RENAMED", spindle_speed=8500, feed_rate=55, plunge_rate=15, length_offset=21, diameter_offset=21)
    ops = {o["id"]: o for o in await mcp.call("list_operations")}
    po = ops[pocket["id"]]
    rep.check("update_operation: name, rpm, feeds, H/D offsets read back", (po["name"], po["spindle_speed"], po["feed_rate"], po["plunge_rate"], po["length_offset"], po["diameter_offset"]) ==
              ("POCKET RENAMED", 8500, 55, 15, 21, 21), {k: po.get(k) for k in ("name", "spindle_speed", "feed_rate", "plunge_rate", "length_offset", "diameter_offset")})
    await mcp.call("update_operation", id=pocket["id"], locked=True)
    err = await mcp.error("set_operation_parameters", id=pocket["id"], parameters={"Linking.Depth": -0.5})
    after = (await mcp.call("get_operation_parameters", id=pocket["id"]))["parameters"]["Linking"]["Depth"]
    rep.check("a locked operation is not changed by set_operation_parameters", abs(after + 0.3) < 1e-9, {"error": err, "depth_after": after})
    await mcp.call("update_operation", id=pocket["id"], locked=False)

    # copy, move, delete; active group and output folder.
    cp = await mcp.call("copy_operations", ids=[pocket["id"]], name_suffix=" B")
    new_ids = cp.get("new_ids") or []
    rep.check("copy_operations: one regenerated copy named '... B'", len(new_ids) == 1 and any(o["name"] == "POCKET RENAMED B" and not o["dirty"] for o in await mcp.call("list_operations") if o["id"] in new_ids), cp)
    if new_ids:
        mv = await mcp.call("move_operations", ids=new_ids, before=pocket["id"])
        order = [o["name"] for o in await mcp.call("list_operations")]
        rep.check("move_operations: the copy now runs first", order[:2] == ["POCKET RENAMED B", "POCKET RENAMED"], {"order": order, "result": mv})
        await mcp.call("delete_operations", ids=new_ids)
        rep.check("delete_operations: the copy is gone", "POCKET RENAMED B" not in [o["name"] for o in await mcp.call("list_operations")])
    second = (await mcp.call("create_toolpath_group", name="SECOND"))["id"]
    await mcp.call("set_active_group", group_id=first_group)
    face = await mcp.call("create_facing", tool_number=14, depth=0, chain={"entity_ids": pocket_ids}, linking=link, name="FACE INTO FIRST GROUP")
    rep.check("set_active_group: a new operation goes into the group made active", face["group_id"] == first_group, {"group": face["group_id"], "first": first_group, "second": second})
    await mcp.call("delete_operations", ids=[face["id"]])
    nc_dir = out / "nc"
    await mcp.call("set_output_folder", folder=str(nc_dir))
    mg = (await mcp.call("list_machine_groups"))[0]
    rep.check("set_output_folder reads back", Path(str(mg.get("output_folder", ""))).resolve() == nc_dir.resolve(), mg.get("output_folder"))

    # Deleting geometry under operations, then regenerating.
    await mcp.call("delete_geometry", ids=c2)
    await mcp.call("regenerate_operations", ids=[drill["id"]])
    stats = next((s for s in await mcp.call("operation_stats", ids=[drill["id"]]) if s["id"] == drill["id"]), {})
    rep.note(f"Drill points are copies, not links: after deleting one of the two drilled circles the drill still reaches X{(stats.get('world_max') or ['?'])[0]} (both holes).")
    contour = await mcp.call("create_contour", tool_number=1, depth=-0.1, chain={"entity_ids": ring}, comp_side="left", linking=link, name="RING CONTOUR")
    await mcp.call("delete_geometry", ids=ring)
    regen = await mcp.call("regenerate_operations", ids=[contour["id"]])
    co = next(o for o in await mcp.call("list_operations") if o["id"] == contour["id"])
    rep.check("deleting a contour's chain then regenerating is reported (error or still dirty), not silently accepted",
              bool(regen.get("errors")) or bool(regen.get("still_dirty")) or co["dirty"], {"regen": regen, "dirty": co["dirty"]})
    await mcp.call("delete_operations", ids=[contour["id"]])

    # Cycle time, post with NCI, read_nc_file paging.
    ct = await mcp.call("get_cycle_time")
    per = ct.get("operations") or []
    rep.check("get_cycle_time: total equals the sum of the operations", ct.get("total_seconds", 0) > 0 and abs(sum(o.get("seconds", 0) for o in per) - ct["total_seconds"]) < 1, ct)
    posted = await mcp.call("post_process", output_dir=str(nc_dir), also_nci=True)
    files = [f["path"] for f in posted.get("files", [])]
    ncfile = next((f for f in files if not f.lower().endswith(".nci")), None)
    rep.check("post_process: the NC is written to output_dir", bool(ncfile) and Path(ncfile).parent.resolve() == nc_dir.resolve(), files)
    nci_name = next((o.get("nci_name") for o in await mcp.call("list_operations")), None)
    rep.check("post_process also_nci: the NCI is written to output_dir and reported", any(f.lower().endswith(".nci") for f in files),
              {"files": files, "nci_went_to": nci_name})
    if ncfile:
        text = Path(ncfile).read_text(errors="replace")
        n_lines = len(text.splitlines())
        a = await mcp.call("read_nc_file", path=ncfile, max_lines=20)
        b = await mcp.call("read_nc_file", path=ncfile, start_line=21, max_lines=20)
        ja, jb = json.dumps(a), json.dumps(b)
        line21 = text.splitlines()[20].strip()
        rep.check("read_nc_file pages: lines 1-20, then 21-40 starting with line 21", line21 in jb and line21 not in ja.split("\\n")[-1] and
                  str(n_lines) in ja, {"total_lines": n_lines, "page2_first": line21})
        travel = machine.program_travel() if machine else None
        bad_dir = out / "bad_nc"
        bad_dir.mkdir(exist_ok=True)
        for name, (bad, expect) in faulty_copies(text).items():
            f = bad_dir / f"{name.replace(' ', '_')}.nc"
            f.write_text(bad, encoding="utf-8")
            r = await mcp.call("check_nc_file", path=str(f), travel_limits=travel, stock_top_z=0.0)
            rep.check(f"check_nc_file catches a deliberate fault: {name}", any(expect.lower() in i["message"].lower() for i in r.get("issues", [])),
                      [i["message"] for i in r.get("issues", [])][:4])
        clean = await mcp.call("check_nc_file", path=ncfile, travel_limits=travel, stock_top_z=0.0)
        rep.check("check_nc_file: the real program has no errors", clean.get("errors", 1) == 0, [i for i in clean.get("issues", []) if i["severity"] == "error"][:3])

    # Files: save guard, exports, screenshots.
    mc = out / "05 Edit and Safety.mcam"
    mc.unlink(missing_ok=True)
    await mcp.call("save_file", path=str(mc))
    err = await mcp.error("save_file", path=str(mc))
    rep.check("save_file refuses to replace an existing .mcam without overwrite", bool(err), err)
    rep.check("save_file with overwrite replaces it", bool(await rep.step("save overwrite", mcp.call("save_file", path=str(mc), overwrite=True))))
    rep.check("save_file in place (no path)", bool(await rep.step("save in place", mcp.call("save_file"))))
    exp = out / "export"
    exp.mkdir(exist_ok=True)
    for ext in (".step", ".x_t", ".sat", ".stl", ".dxf"):
        f = exp / f"05 export{ext}"
        f.unlink(missing_ok=True)
        r = await rep.step(f"export {ext}", mcp.call("export_file", path=str(f)))
        rep.check(f"export_file {ext} written", r is not None and f.is_file() and f.stat().st_size > 100, f.stat().st_size if f.is_file() else None)
    err = await mcp.error("export_file", path=str(exp / "05 export.step"))
    rep.check("export_file refuses to replace a file without overwrite", bool(err), err)
    err = await mcp.error("export_file", path=str(exp / "05 export.igs"))
    rep.check("export_file refuses an unsupported format (.igs) with a message", bool(err), err)
    for view in ("top", "front", "back", "bottom", "left", "right", "iso", "trimetric", "iso_reverse"):
        p = await mcp.snap(f"{view} view", view=view, name=f"view_{view}")
        rep.check(f"screenshot view {view}", p is not None and p.is_file())

    # Path policy: a second server session restricted to this part's results folder.
    outside = Path(tempfile.gettempdir()) / "mcam_policy_probe.mcam"
    async with Mcp(rep.out / "transcript_policy.jsonl", pipe=mcp.pipe, allowed_dirs=str(out)) as locked:
        err = await locked.error("save_file", path=str(outside))
        rep.check("path policy: save_file outside the allowed folder is refused", bool(err) and "allowed" in err.lower(), err)
        rep.check("path policy: nothing was written outside", not outside.exists())
        err = await locked.error("read_nc_file", path=str(PART))
        rep.check("path policy: read_nc_file outside the allowed folder is refused", bool(err) and "allowed" in err.lower(), err)
        if ncfile:
            ok = await locked.raw("read_nc_file", path=ncfile, max_lines=5)
            rep.check("path policy: reading inside the allowed folder works", not ok[0], str(ok[1])[:200])
        err = await locked.error("export_file", path=str(Path(os.path.expanduser("~")) / "policy_probe.step"))
        rep.check("path policy: export outside the allowed folder is refused", bool(err) and "allowed" in err.lower(), err)

    t = await rep.step("list_library_tools (.mcam)", mcp.call("list_library_tools", path=str(mc)))
    rep.check("list_library_tools reads the tools of a saved .mcam (22)", bool(t) and len(t) == 22, len(t or []))
    lib = shared_dir()
    if lib:
        is_err, t, _ = await mcp.raw("list_library_tools", path=str(lib / "mill" / "Tools" / "Mill_Inch.tooldb"))
        rep.check("list_library_tools reads a shipped .tooldb tool library (Mill_Inch)", not is_err and isinstance(t, list) and len(t) > 5
                  and all(x.get("type") and x.get("diameter") for x in t), str(t)[:300])
        drills = [x for x in t if x.get("type") == "drill"] if isinstance(t, list) else []
        rep.check("tool library drills read with their point angle", bool(drills) and all(x.get("tip_angle") for x in drills), str(drills[:1]))
        is_err, t, _ = await mcp.raw("list_library_tools", path=str(lib / "mill" / "Tools" / "BT30-in.tooldb"))
        rep.check("a holder library (BT30-in) lists no cutting tools", not is_err and t == [], str(t)[:300])
