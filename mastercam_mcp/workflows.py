"""Multi-step workflows built from bridge commands (synchronous; run them in a worker thread)."""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from . import setup_sheet
from .nc_check import check_nc
from .bridge import BridgeError, Transport
from .security import CAD_EXTENSIONS, check_path

LONG = 1800.0  # regen / post / import can take a long time on big parts


def safe_stem(name: str) -> str:
    return re.sub(r"[^\w.-]+", "_", name).strip("._") or "job"


def flag_post_errors(posted: Any) -> Any:
    """Mastercam writes the NC file even when its post processor reports errors (it only offers to show them in a dialog)."""
    if not isinstance(posted, dict):
        return posted
    messages = posted.get("mastercam_messages") or []
    if any("errors were detected during posting" in str(m.get("text", "")).lower() for m in messages):
        note = "The post processor reported errors (often a tool plane the machine cannot reach). Do not run this program until they are explained."
        posted["post_errors"] = True
        posted["warning"] = f"{posted['warning']} {note}" if posted.get("warning") else note
    if posted.get("unreachable_planes"):
        posted["post_errors"] = True  # the add-in already put the reason in the warning
    return posted


def generate_setup_sheet(
    bridge: Transport,
    output_path: str,
    *,
    title: str | None = None,
    include_screenshot: bool = True,
    nc_files: list[str] | None = None,
    notes: str | None = None,
    programmer: str | None = None,
) -> dict:
    out = check_path(output_path)
    if out.suffix.lower() not in (".html", ".htm"):
        out = out.with_suffix(".html")
    out.parent.mkdir(parents=True, exist_ok=True)

    part = bridge.call("part_info")
    ops = bridge.call("list_operations")
    tools = bridge.call("list_tools")
    try:
        cycle = bridge.call("cycle_time", timeout=LONG) if ops else None
    except BridgeError:
        cycle = None
    png = None
    if include_screenshot:
        try:
            shot = bridge.call("screenshot", {"fit": True})
            png = Path(shot["path"]).read_bytes()
        except (BridgeError, OSError, KeyError, TypeError):
            png = None

    doc = setup_sheet.render(
        title=title or Path(part.get("file") or "Mastercam job").stem,
        part=part,
        machine_groups=part.get("machine_groups", []),
        operations=ops,
        tools=tools,
        cycle=cycle,
        nc_files=nc_files,
        screenshot_png=png,
        notes=notes,
        programmer=programmer,
    )
    out.write_text(doc, encoding="utf-8")
    return {
        "path": str(out),
        "operations": len(ops),
        "tools": len(tools),
        "estimated_cycle_seconds": (cycle or {}).get("total_seconds"),
    }


def run_job(
    bridge: Transport,
    *,
    part_path: str,
    output_dir: str,
    job_name: str | None = None,
    template_path: str | None = None,
    machine_definition: str | None = None,
    stock: Any = "all_solids",
    operations_library: str | None = None,
    operation_names: list[str] | None = None,
    import_geometry: bool = True,
    post: bool = True,
    setup_sheet_html: bool = True,
    programmer: str | None = None,
    notes: str | None = None,
    overwrite: bool = False,
) -> dict:
    """CAD file -> machine group + stock -> operations -> regen -> .mcam + .nc + setup/run sheet."""
    part = check_path(part_path, must_exist=True, extensions=CAD_EXTENSIONS)
    out_dir = check_path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    name = safe_stem(job_name or part.stem)
    steps: list[dict] = []
    artifacts: dict[str, Any] = {}
    mcam = out_dir / f"{name}.mcam"
    if mcam.exists() and not overwrite:  # before any work, not after a long regeneration
        error = f"FileExists: {mcam} exists; pass overwrite=true, another job_name or another output_dir"
        return {"success": False, "job": name, "error": error, "artifacts": {}, "steps": []}

    def step(label: str, command: str, args: dict | None = None, timeout: float | None = None) -> Any:
        t0 = time.monotonic()
        try:
            result = bridge.call(command, args or {}, timeout=timeout)
        except BridgeError as exc:
            steps.append({"step": label, "ok": False, "error": f"{exc.error_type}: {exc.message}"})
            raise
        steps.append({"step": label, "ok": True, "seconds": round(time.monotonic() - t0, 1)})
        return result

    try:
        if template_path:
            tpl = check_path(template_path, must_exist=True, extensions=CAD_EXTENSIONS)
            step("open template", "open_file", {"path": str(tpl)}, timeout=600)
            step("merge part", "open_file", {"path": str(part), "merge": True}, timeout=600)
        else:
            step("open part", "open_file", {"path": str(part)}, timeout=600)

        groups = step("inspect machine groups", "list_machine_groups")
        if machine_definition or not groups:
            args = {"product": "mill"}
            if machine_definition:
                args["machine_definition"] = str(check_path(machine_definition, must_exist=True))
            step("create machine group", "create_machine_group", args)

        if stock:
            if isinstance(stock, dict):
                step("set stock (box)", "set_stock", {"mode": "box", "min": stock["min"], "max": stock["max"]})
            else:
                step(f"set stock ({stock})", "set_stock", {"mode": str(stock)})

        if operations_library:
            lib = check_path(operations_library, must_exist=True)
            # The library's operations are chained to its geometry: without it they cannot regenerate.
            args = {"path": str(lib), "regenerate": False, "import_geometry": import_geometry}
            if operation_names:
                args["names"] = operation_names
            imported = step("import operations", "import_operations", args, timeout=LONG)
            if imported.get("not_found"):
                steps[-1]["warning"] = f"not found in library: {imported['not_found']}"

        ops = bridge.call("list_operations")
        if ops:
            regen = step("regenerate toolpaths", "regenerate_operations", {}, timeout=LONG)
            if regen.get("errors"):
                steps[-1]["warning"] = f"{len(regen['errors'])} operation(s) failed to regenerate"
                artifacts["regenerate_errors"] = regen["errors"]
        else:
            steps.append({"step": "regenerate toolpaths", "ok": True, "skipped": "no operations in file"})

        step("save .mcam", "save_file", {"path": str(mcam), "overwrite": overwrite}, timeout=600)
        artifacts["mcam"] = str(mcam)

        nc_files: list[str] = []
        if post and ops:
            posted = flag_post_errors(step("post NC", "post_operations", {"output_dir": str(out_dir)}, timeout=LONG))
            if posted.get("warning"):
                steps[-1]["warning"] = posted["warning"]
            if posted.get("post_errors"):
                artifacts["post_errors"] = True
            nc_files = [f["path"] for f in posted.get("files", [])]
            artifacts["nc_files"] = nc_files
            checks = {}
            for f in nc_files:
                try:
                    r = check_nc(Path(f).read_text(encoding="utf-8", errors="replace"))
                    checks[f] = {"ok": r["ok"], "errors": r["errors"], "warnings": r["warnings"], "issues": r["issues"][:20]}
                except OSError as exc:
                    checks[f] = {"ok": False, "error": str(exc)}
            artifacts["nc_check"] = checks
        elif post:
            steps.append({"step": "post NC", "ok": True, "skipped": "no operations to post"})

        if setup_sheet_html:
            t0 = time.monotonic()
            sheet = generate_setup_sheet(
                bridge,
                str(out_dir / f"{name}_setup.html"),
                title=name,
                nc_files=nc_files,
                notes=notes,
                programmer=programmer,
            )
            steps.append({"step": "setup + run sheet", "ok": True, "seconds": round(time.monotonic() - t0, 1)})
            artifacts["setup_sheet"] = sheet["path"]
            artifacts["estimated_cycle_seconds"] = sheet["estimated_cycle_seconds"]

        artifacts["operations"] = bridge.call("list_operations")
        problems = []
        if artifacts.get("regenerate_errors"):
            problems.append(f"{len(artifacts['regenerate_errors'])} operation(s) failed to regenerate")
        if post and ops and posted.get("dirty_operations"):
            problems.append(f"operations {posted['dirty_operations']} posted no motion")
        if artifacts.get("post_errors"):
            problems.append("the post was flagged (post_errors): do not run the NC until it is explained")
        if problems:
            # Every artifact was still written; the job is not usable as it is.
            return {"success": False, "job": name, "error": "; ".join(problems), "artifacts": artifacts, "steps": steps}
        return {"success": True, "job": name, "artifacts": artifacts, "steps": steps}
    except BridgeError as exc:
        return {
            "success": False,
            "job": name,
            "error": f"{exc.error_type}: {exc.message}",
            "artifacts": artifacts,
            "steps": steps,
        }
