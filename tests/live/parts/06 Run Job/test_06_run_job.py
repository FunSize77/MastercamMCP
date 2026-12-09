"""06 Run Job (inch): an operation template built once, then reused: import_operations, and run_job on a matrix of machines."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _harness import machines, nc, verify  # noqa: E402
from _harness.live import Mcp, Report, ids_of  # noqa: E402

HERE = Path(__file__).resolve().parent
PART = HERE.parent / "01 Pocket Plate" / "01 Pocket Plate.step"
TITLE = "06 Run Job"
MACHINE = "VMC-3X-IN"
MATRIX = ["VMC-3X-IN", "VMC-4X-A-IN", "HMC-4X-B-IN", "VMC-3X-MM"]
OBJECTIVES = [
    "Build a reusable operation template (machine, tools, facing, pocket, drill) and save it as a .mcam.",
    "list_library_operations reads the template; import_operations with import_geometry brings operations and chains into a new "
    "part and they regenerate to the same toolpath extents as in the template.",
    "run_job end to end (open, machine group, stock, import, regenerate, save, post, NC check, setup sheet) on a matrix of machines: "
    "3-axis VMC, 4-axis VMC, 4-axis HMC, and a metric VMC with an inch part.",
    "Every run_job program is checked against its machine: envelope (travel, rotary, spindle, feed, magazine) and check_nc_file with travel.",
    "run_job with template_path (template opened, part merged), and the run_job overwrite guard.",
]
OPS = ["FACE TOP", "POCKET A", "DRILL 4X"]


async def build_template(mcp: Mcp, rep: Report, path: Path) -> dict:
    await mcp.call("new_file")
    await mcp.call("open_file", path=str(PART))
    await verify.machine_group(mcp, rep, MACHINE)
    await mcp.call("set_stock", mode="all_solids", display=True)
    await mcp.call("set_level", number=10, name="TEMPLATE CHAINS", active=True)
    g = await mcp.call("create_geometry", level=10, z=0, entities=[
        {"type": "rectangle", "center": [0, 0], "width": 6, "height": 4, "corner_radius": 0.5},
        {"type": "rectangle", "center": [-1.25, 0.25], "width": 1.6, "height": 1.2, "corner_radius": 0.3}])
    outline, pocket = (ids_of(c) for c in g["created"])
    await mcp.call("create_tool", number=1, type="face_mill", diameter=2.0, flutes=5, rpm=6000, feed=60, plunge_feed=20, name="2.0 FACE MILL")
    await mcp.call("create_tool", number=2, type="flat_endmill", diameter=0.375, flutes=3, rpm=9000, feed=60, plunge_feed=15, name="3/8 ENDMILL")
    await mcp.call("create_tool", number=3, type="drill", diameter=0.201, tip_angle=118, rpm=3500, feed=12, name="#7 DRILL")
    link = {"clearance": 1.0, "retract": 0.25, "feed_plane": 0.1, "top_stock": 0.05}
    await mcp.call("create_toolpath_group", name="TEMPLATE")
    await mcp.call("create_facing", tool_number=1, depth=0, chain={"entity_ids": outline}, style="zigzag", linking=link, coolant="flood", name=OPS[0])
    await mcp.call("create_pocket", tool_number=2, depth=-0.25, chain={"entity_ids": pocket}, depth_cuts={"max_rough_step": 0.125},
                   linking={**link, "top_stock": 0.0}, coolant="flood", name=OPS[1])
    await mcp.call("create_drill", tool_number=3, depth=-0.4, positions=[[2.25, 1.5], [2.25, -1.5], [-2.25, 1.5], [-2.25, -1.5]], cycle="peck", peck=0.1,
                   linking={**link, "top_stock": 0.0}, coolant="flood", name=OPS[2])
    stats = {s["name"]: s for s in await mcp.call("operation_stats")}
    path.unlink(missing_ok=True)
    await mcp.call("save_file", path=str(path))
    await mcp.snap("template", view="iso", name="template_iso")
    return stats


def extents_match(a: dict, b: dict, tol: float = 1e-3) -> bool:
    return all(abs(x - y) <= tol for k in ("world_min", "world_max") for x, y in zip(a.get(k) or [], b.get(k) or [9e9] * 3)) and bool(a.get("world_min"))


async def run(mcp: Mcp, rep: Report) -> None:
    out = rep.out
    tpl = out / "template.mcam"
    tstats = await build_template(mcp, rep, tpl)
    rep.check("template: three operations regenerated", all(n in tstats and not tstats[n].get("dirty") for n in OPS), list(tstats))

    lib = await mcp.call("list_library_operations", path=str(tpl))
    names = [o.get("name") for o in (lib.get("operations") if isinstance(lib, dict) else lib) or []]
    rep.check("list_library_operations reads the template's operations", names[:3] == OPS, lib if not names else names)

    # import_operations with geometry into a new part: same toolpaths as in the template.
    await mcp.call("new_file")
    await mcp.call("open_file", path=str(PART))
    await verify.machine_group(mcp, rep, MACHINE)
    await mcp.call("set_stock", mode="all_solids")
    imp = await mcp.call("import_operations", path=str(tpl), names=OPS[:2], import_geometry=True)
    istats = {s["name"]: s for s in await mcp.call("operation_stats")}
    rep.check("import_operations (names subset, with geometry): FACE TOP and POCKET A only", sorted(istats) == sorted(OPS[:2]), {"imported": imp, "ops": list(istats)})
    for n in OPS[:2]:
        rep.check(f"imported {n} regenerates to the template's extents", n in istats and extents_match(istats[n], tstats[n]),
                  {"imported": {k: istats.get(n, {}).get(k) for k in ("world_min", "world_max", "dirty")}, "template": {k: tstats[n].get(k) for k in ("world_min", "world_max")}})
    await mcp.snap("imported with geometry", view="iso", name="imported_iso")

    # run_job on a matrix of machines.
    matrix_rows = []
    for mid in MATRIX:
        m = machines.load(mid)
        ok, why = m.available()
        if not rep.check(f"{mid}: machine available", ok, why):
            continue
        job_dir = out / f"job_{mid}"
        r = await mcp.call("run_job", part_path=str(PART), output_dir=str(job_dir), job_name=f"06 {mid}", machine_definition=str(m.machine_definition),
                           operations_library=str(tpl), overwrite=True, notes="Live test harness: not proven on a machine.")
        art = r.get("artifacts", {})
        regen_errors = art.get("regenerate_errors")
        rep.check(f"{mid}: run_job succeeded", bool(r.get("success")), r.get("error") or [s for s in r.get("steps", []) if not s.get("ok")])
        rep.check(f"{mid}: imported operations regenerate (run_job imports their geometry)", not regen_errors,
                  {"regenerate_errors": regen_errors, "warnings": [s.get("warning") for s in r.get("steps", []) if s.get("warning")]})
        if regen_errors:
            rep.check(f"{mid}: run_job does not report success when operations posted no motion", not r.get("success"),
                      {"success": r.get("success"), "failed_ops": [e.get("name") for e in regen_errors]})
        ncs = art.get("nc_files") or []
        row = {"machine": mid, "success": r.get("success"), "nc": [Path(f).name for f in ncs], "regen_errors": len(regen_errors or [])}
        if ncs:
            prog = nc.read(ncs[0])
            env = m.envelope(prog)
            review = await mcp.call("check_nc_file", path=ncs[0], travel_limits=m.program_travel())
            m.diagram(prog, job_dir / "machine_envelope.png", f"06 on {mid}")
            units_ok = (21 in prog.gcodes) == m.metric
            rep.check(f"{mid}: envelope (travel, rotary, spindle, feed, magazine)", env["ok"], env["issues"][:4])
            rep.check(f"{mid}: check_nc_file with this machine's travel: no errors", review.get("errors", 1) == 0,
                      [i for i in review.get("issues", []) if i["severity"] == "error"][:3])
            rep.check(f"{mid}: NC units match the machine ({'G21' if m.metric else 'G20'})", units_ok,
                      {"G20": 20 in prog.gcodes, "G21": 21 in prog.gcodes, "part": "inch"},
                      known="run_job has no units handling: an inch part on a metric machine definition posts inch" if m.metric and not units_ok else None)
            if m.kind == "hmc":
                bs = sorted({round(b, 3) for bb in prog.b_positions.values() for b in bb})
                rep.check(f"{mid}: Top-plane template on a horizontal is flagged (post_errors)", bool(art.get("post_errors")), {"B": bs},
                          known="same as 03 HMC Cube: the generic HMC post outputs a B position for an unreachable Top plane without an error")
            row.update(envelope_ok=env["ok"], nc_errors=review.get("errors"), cycle_s=art.get("estimated_cycle_seconds"))
        rep.check(f"{mid}: .mcam and setup sheet written", Path(str(art.get("mcam"))).is_file() and Path(str(art.get("setup_sheet"))).is_file(),
                  {k: art.get(k) for k in ("mcam", "setup_sheet")})
        matrix_rows.append(row)
    (out / "machine_matrix.json").write_text(json.dumps(matrix_rows, indent=2), encoding="utf-8")
    rep.note("Machine matrix: " + "; ".join(f"{r['machine']}: {'ok' if r.get('success') else 'failed'}, NC errors {r.get('nc_errors')}, "
                                            f"envelope {'ok' if r.get('envelope_ok') else 'issues'}, regen errors {r['regen_errors']}" for r in matrix_rows))

    # run_job with template_path: the template is opened (machine, tools, ops, chains) and the part merged into it.
    tdir = out / "job_template_path"
    r = await mcp.call("run_job", part_path=str(PART), output_dir=str(tdir), job_name="06 from template", template_path=str(tpl), overwrite=True)
    ops = [o["name"] for o in r.get("artifacts", {}).get("operations", [])]
    tpl_job = r.get("artifacts", {}).get("mcam")
    rep.check("run_job makes the job name file-safe ('06 from template' -> 06_from_template.mcam)", Path(str(tpl_job)).name == "06_from_template.mcam", tpl_job)
    rep.check("run_job template_path: success with the template's three operations", bool(r.get("success")) and ops == OPS, {"ops": ops, "error": r.get("error")})
    again = await mcp.call("run_job", part_path=str(PART), output_dir=str(tdir), job_name="06 from template", template_path=str(tpl))
    rep.check("run_job refuses to replace an existing job without overwrite (before doing any work)", again.get("success") is False and "FileExists" in str(again.get("error"))
              and not again.get("steps"), {k: again.get(k) for k in ("success", "error", "steps")})

    # The verification page for the template job on the 3-axis VMC.
    machine = machines.load(MACHINE)
    await mcp.call("open_file", path=str(tpl_job))
    await verify.post_and_verify(mcp, rep, machine=machine, title="06 Run Job (template job, VMC-3X-IN)", setup_sheets=False)
    await mcp.snap("template job", view="iso", name="toolpaths_iso")
