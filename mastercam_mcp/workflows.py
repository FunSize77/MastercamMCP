"""Multi-step workflows built from bridge commands (synchronous; run them in a worker thread)."""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any, Callable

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
    details = [str(m) for m in posted.get("post_messages") or []]
    dialog = any("errors were detected during posting" in str(m.get("text", "")).lower() for m in messages)
    # The .err log also holds informational lines: only errors (or the dialog) flag the post.
    if dialog or any(re.search(r"error|run time|fatal", d, re.I) for d in details):
        if details:
            shown = "; ".join(details[:10]) + (f" (+{len(details) - 10} more in post_messages)" if len(details) > 10 else "")
            note = f"The post processor reported: {shown}. Do not run this program until these are explained."
        else:
            note = "The post processor reported errors (often a tool plane the machine cannot reach), but its log (.err next to the NC file) was not found. Do not run this program until they are explained."
        posted["post_errors"] = True
        posted["warning"] = f"{posted['warning']} {note}" if posted.get("warning") else note
    if posted.get("unreachable_planes"):
        posted["post_errors"] = True  # the add-in already put the reason in the warning
    return posted


def regenerate(
    bridge: Transport,
    ids: list[int] | None = None,
    only_dirty: bool = False,
    *,
    timeout: float = LONG,
    stall: float = 900.0,
    failed_stall: float = 60.0,
    poll: float = 1.0,
) -> dict:
    """Regenerate with Mastercam's own command and wait until the operations are clean.

    The add-in starts the command and returns at once: Mastercam finishes it on background threads after the call
    returns, and it does not say when an operation fails: it shows a box and leaves the operation dirty. So an
    operation that stays dirty for `stall` seconds with no other progress is reported as failed, or for
    `failed_stall` seconds once Mastercam has shown a failure box. The add-in regenerates the 2D operations itself
    and reports their failures at once (`failed`); those are not waited for."""
    t0 = time.monotonic()
    args = {k: v for k, v in {"ids": ids, "only_dirty": only_dirty}.items() if v is not None}
    start = bridge.call("regenerate_operations", args, timeout=LONG)
    if "pending" not in start:  # an older add-in regenerates synchronously
        return start
    failed = set(start.get("failed") or [])
    watch = [i for i in list(start.get("pending", [])) + list(start.get("also_regenerating", [])) if i not in failed]
    dirty, names = list(watch), {}
    seen_dirty = set(watch)  # every operation that was dirty at some point while this ran
    messages = list(start.get("mastercam_messages") or [])

    def status(finish: bool = False) -> list[dict]:
        # Every operation, not only the ones asked for: regenerating a source dirties the rest-material operations
        # that use it, and the call is not done until those are clean too.
        args: dict[str, Any] = {}
        if finish:
            args["finish"] = True
        got = bridge.call("operation_status", args, timeout=60)
        if isinstance(got, list):  # older add-in: no dialog reporting
            return got
        # Dialogs answered while Mastercam regenerated in the background, and any raised during this call.
        messages.extend(got.get("dialogs") or [])
        messages.extend(got.get("mastercam_messages") or [])
        return got.get("operations", got.get("result", []))

    changed = time.monotonic()
    while dirty:
        ops = status()
        names = {s["id"]: s.get("name") for s in ops}
        now = [s["id"] for s in ops if s.get("dirty") and not s.get("locked") and s["id"] not in failed]
        seen_dirty.update(now)
        if now != dirty:
            dirty, changed = now, time.monotonic()
        quiet = time.monotonic() - changed
        if not dirty or time.monotonic() - t0 > timeout or quiet > stall or (quiet > failed_stall and _failure_box(messages)):
            break
        time.sleep(poll)
    if watch or failed:
        status(finish=True)
    errors = list(start.get("errors", []))
    errors += [{"id": i, "name": names.get(i), "error": "still dirty after regenerating (see Mastercam's messages)"} for i in dirty]
    if not start.get("started", True):
        errors.append({"error": "Mastercam's regenerate command did not run"})
    result = {
        "regenerated": [i for i in start.get("pending", []) if i not in dirty and i not in failed],
        "also_regenerated": sorted(i for i in seen_dirty if i not in dirty and i not in start.get("pending", [])),
        "errors": errors,
        "still_dirty": sorted(set(dirty) | failed),
        "seconds": round(time.monotonic() - t0, 1),
    }
    for key in ("locked_skipped", "not_found"):
        if start.get(key):
            result[key] = start[key]
    if messages:
        # An operation can come back clean after Mastercam reported a problem with it, so pass the dialogs on.
        result["mastercam_messages"] = messages
    return result


def _failure_box(messages: list[dict]) -> bool:
    """A box Mastercam shows when a regenerate fails (not the "source operation requires regeneration" warning,
    after which it goes on)."""
    return any("fail" in str(m.get("text", "")).lower() or "error" in str(m.get("title", "")).lower() for m in messages)


def finish_edit(bridge: Transport, result: Any) -> Any:
    """Finish update_operation / set_operation_parameters with Mastercam's own regenerate: for a 3D operation (a
    direct regenerate wipes the ones that use rest material), or for the rest-material operations that an edited
    2D operation made dirty."""
    if not isinstance(result, dict) or not result.pop("regenerate_pending", False):
        return result
    op_id = result["id"]
    regen = regenerate(bridge, [op_id], only_dirty=True)
    # A 2D operation the add-in already regenerated is not pending here; only its dependents are.
    still = regen.get("still_dirty") or []
    done = op_id not in still and not any(e.get("id") == op_id for e in regen.get("errors", []))
    result.update(regenerated=done, dirty=not done)
    if regen.get("also_regenerated"):
        result["also_regenerated"] = regen["also_regenerated"]
    if regen.get("mastercam_messages"):
        result["mastercam_messages"] = list(result.get("mastercam_messages") or []) + regen["mastercam_messages"]
    if not done:
        result["warning"] = "The parameters were saved but the toolpath did not regenerate; see mastercam_messages for Mastercam's reason."
    elif still:
        result["still_dirty"] = still
        result["warning"] = f"Operations {still} that depend on this one did not regenerate; see mastercam_messages."
    return result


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

    def step(label: str, command: str | Callable[[], Any], args: dict | None = None, timeout: float | None = None) -> Any:
        t0 = time.monotonic()
        try:
            result = command() if callable(command) else bridge.call(command, args or {}, timeout=timeout)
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
            regen = step("regenerate toolpaths", lambda: regenerate(bridge))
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
