"""The verification pipeline every part runs after posting, so all reports are built the same way."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import numpy as np

from . import machines, nc, report, video, zmap
from .live import Mcp, Report


NATIVE_SHEET_KNOWN = (
    "run_native_setup_sheet passes no .rpx template, and Mastercam needs one per machine group. With a template (tested through "
    "execute_csharp) the setup sheet runs, but its PDF writer then stops on a modal 'file not found' for every bitmap the screenshot "
    "tool wrote and deleted earlier in the session. The add-in needs a fix for both.")


async def machine_group(mcp: Mcp, rep: Report, machine_id: str) -> machines.Machine | None:
    """Create the machine group from the profile's Mastercam machine definition and check it took."""
    m = machines.load(machine_id)
    ok, why = m.available()
    if not rep.check(f"machine {machine_id} available (definition + simulation machine)", ok, why):
        return None
    g = await mcp.call("create_machine_group", product="mill", machine_definition=str(m.machine_definition))
    groups = await mcp.call("list_machine_groups")
    used = " ".join(str(x.get("machine", "")) for x in groups).lower()
    rep.check(f"machine group uses {m.machine_definition.name}", m.machine_definition.stem.lower() in used, [x.get("machine") for x in groups])
    return m


async def post_and_verify(mcp: Mcp, rep: Report, *, machine: machines.Machine | None, ids: list[int] | None = None,
                          stock: tuple[list[float], list[float]] | None = None, tools: dict[int, zmap.ToolShape] | None = None,
                          expected: Callable | None = None, res: float = 0.01, band: float = 0.015, tol: float = 0.002,
                          expect_post_errors: bool = False, title: str | None = None, setup_sheets: bool = True,
                          zmap_offsets: set[str] | None = None, stock_top: Callable | None = None,
                          known: dict[str, str] | None = None) -> dict:
    """Post, review the NC (MCP check + independent checks), simulate, and write verification.html.

    known: check name -> why its failure is expected (a limit of the part's program, documented in its README)."""
    known = known or {}
    out = rep.out
    title = title or rep.title
    result: dict = {}
    posted = await mcp.call("post_process", output_dir=str(out / "nc"), ids=ids)
    result["posted"] = posted
    if expect_post_errors:
        rep.check("post: errors reported as expected", bool(posted.get("post_errors")), {k: posted.get(k) for k in ("post_errors", "warning")})
    else:
        rep.check("post: no dirty operations, no post errors", not posted.get("dirty_operations") and not posted.get("post_errors"),
                  {k: posted.get(k) for k in ("dirty_operations", "post_errors", "warning", "mastercam_messages") if posted.get(k)})
    ncfile = next((f["path"] for f in posted.get("files", []) if not f["path"].lower().endswith(".nci")), None)
    if not ncfile:
        rep.check("an NC file was written", False, posted)
        return result
    result["ncfile"] = ncfile
    prog = nc.read(ncfile)
    result["prog"] = prog

    travel = machine.program_travel() if machine else None
    review = await mcp.call("check_nc_file", path=ncfile, travel_limits=travel,
                            stock_top_z=stock[1][2] if stock else None)
    result["review"] = review
    errs = [i for i in review.get("issues", []) if i["severity"] == "error"]
    # check_nc_file knows only the stock box: a 3D program's rapids down to levels it already cleared, or beside the
    # block, read as plunges below the stock top. A part can mark those known; the Z-map checks rapids against real stock.
    plunge_known = known.get("check_nc_file: rapid plunges below the stock top")
    plunges = [i for i in errs if "below the stock top" in i["message"]] if plunge_known else []
    rest = [i for i in errs if i not in plunges]
    rep.check("check_nc_file: no errors" + (" (with this machine's travel)" if travel else ""), not rest, rest[:5])
    if plunges:
        rep.check("check_nc_file: rapid plunges below the stock top", False, {"count": len(plunges), "first": plunges[:3]}, plunge_known)
    rep.check("program ends (M30/M2)", bool({30, 2} & prog.mcodes), sorted(prog.mcodes))
    rep.check("every tool change has G43 with its own H", all(prog.h_numbers.get(t) == {t} for t in set(prog.tools)),
              {t: sorted(prog.h_numbers.get(t, [])) for t in set(prog.tools)})
    rep.check("no cutting feed is F0", all(f > 0 for fs in prog.feeds.values() for f in fs), {t: min(fs) for t, fs in prog.feeds.items() if fs})

    env = None
    if machine:
        env = machine.envelope(prog)
        result["envelope"] = env
        rep.check(f"machine envelope on {machine.id}: travel, rotary, spindle, feed, magazine", env["ok"], env["issues"][:6])
        machine.diagram(prog, out / "machine_envelope.png", title)

    zres = None
    if stock and tools and expected:
        (x0, y0, z0), (x1, y1, z1) = stock
        if zmap_offsets is not None:
            prog_z = nc.Program(prog.path, prog.lines, moves=[m for m in prog.moves if (m.offset or "G54") in zmap_offsets], holes=prog.holes)
        else:
            prog_z = prog
        zm = zmap.ZMap(x0, x1, y0, y1, top=z1, res=res)
        if stock_top is not None:  # incoming blank that is not flat (e.g. already stepped)
            X, Y = np.meshgrid(zm.x, zm.y)
            zm.z = np.minimum(zm.z, stock_top(X, Y)).astype(float)
        rec = video.RemovalRecorder(zmin=z0, zmax=z1, res=res, every=max(200, int(((x1 - x0) * (y1 - y0) / res ** 2) // 300)))
        zm.run(prog_z, tools, recorder=rec)
        zm.z = np.maximum(zm.z, z0)  # there is no material below the stock bottom: cutting past it (a through feature) is not a gouge
        rec.save(out / "material_removal.gif", title)
        zres = zm.compare(expected, band=band, tol=tol)
        result["zmap"] = zres
        rep.check("Z-map: no gouges", zres["gouge_cells"] == 0, {k: zres[k] for k in ("gouge_cells", "worst_gouge")}, known.get("Z-map: no gouges"))
        rep.check("Z-map: no material left", zres["left_cells"] == 0, {k: zres[k] for k in ("left_cells", "worst_left")}, known.get("Z-map: no material left"))
        rep.check("Z-map: no rapid moves through stock", not zres["rapid_hits"], zres["rapid_hits"], known.get("Z-map: no rapid moves through stock"))
        np.save(out / "zmap.npy", zm.z.astype(np.float32))

    docs: dict[str, str] = {}
    if setup_sheets:
        sheet = await rep.step("generate_setup_sheet", mcp.call("generate_setup_sheet", output_path=str(out / "setup_sheet.html"), title=title,
                                                                 nc_files=[ncfile], notes="Generated by the live test harness. Not proven on a machine."))
        if sheet:
            rep.check("HTML setup sheet written", Path(out / "setup_sheet.html").is_file(), sheet)
            docs["Setup sheet + operator run sheet (generate_setup_sheet)"] = str(out / "setup_sheet.html")
            for k, v in (sheet.items() if isinstance(sheet, dict) else []):
                if isinstance(v, str) and v.lower().endswith(".html") and Path(v).is_file() and Path(v) != out / "setup_sheet.html":
                    docs[f"{k} (generate_setup_sheet)"] = v
        is_err, native, _ = await mcp.raw("run_native_setup_sheet", pdf=True, images=True)
        rep.check("Mastercam's native setup sheet (run_native_setup_sheet)", not is_err, str(native)[:300], known=NATIVE_SHEET_KNOWN)
        if not is_err and native is not None:
            files = [v for v in _strings(native) if v.lower().endswith((".pdf", ".htm", ".html", ".xml"))]
            rep.check("Mastercam's native setup sheet ran", bool(native), {"files": files[:5]})
            for f in files[:3]:
                docs[f"Native setup sheet: {Path(f).name}"] = f
    docs["NC program"] = ncfile
    # verification.html is written by the runner at the very end, so the timelapse and final stills are in it.
    rep.verification = dict(machine=machine, prog=prog, zmap_result=zres, envelope=env, nc_review=review, ncfile=ncfile, extra_files=docs)
    return result


def _strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from _strings(v)
