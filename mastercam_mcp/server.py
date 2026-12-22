"""MCP server exposing Mastercam to AI agents.

Run with ``mastercam-mcp`` (or ``python -m mastercam_mcp``); speaks MCP over stdio.
"""

from __future__ import annotations

import functools
import json
import os
from pathlib import Path
from typing import Annotated, Any, Callable, Literal

import anyio
from pydantic import Field

from . import __version__, knowledge_base, launcher, nc_check, tooldb, workflows
from .bridge import BridgeError, PipeBridge, Transport, base_pipe_name, list_instance_pipes
from .security import CAD_EXTENSIONS, PathPolicyError, check_path, nc_extensions

try:  # mcp >= 2.0
    from mcp.server.mcpserver import Image, MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as MCPServer  # type: ignore[no-redef]
    from mcp.server.fastmcp import Image  # type: ignore[no-redef]
    from mcp.server.fastmcp.exceptions import ToolError  # type: ignore[no-redef]

from mcp.types import ToolAnnotations

LONG = workflows.LONG

INSTRUCTIONS = """\
Tools for driving Mastercam (CAD/CAM) on this Windows PC. The Mastercam window is in front of the user:
work like a careful CAM programmer and report what you changed.
Call knowledge (no arguments) once before programming a part: it is the master guide, and its topics (workflow,
toolpaths, chaining, linking, holes, planes, posting, gotchas, csharp, troubleshooting) hold measured facts.

Typical workflow
1. mastercam_status (launch_mastercam if it is not running). If several Mastercam windows are open,
   status lists them: select_mastercam the one the user means before changing anything.
2. open_file the part (.sldprt/.step/.x_t/.mcam ...), then get_part_info + screenshot to understand it.
   get_state shows the active groups and planes. create_geometry draws missing wireframe; create_plane sets up
   fixture faces with their work offsets; create_toolpath_group starts a new setup.
3. Make sure there is a machine group (list_machine_groups / create_machine_group) and stock (set_stock).
4. Add toolpaths: import_operations from an operation library (list_library_operations shows what is in it), or
   build them: create_tool, then create_facing / create_contour / create_pocket (chain by entity ids from
   list_geometry, or by level and depth), create_drill / create_circle_mill (pre-drilled holes) / create_helix_bore
   (holes and counterbores from solid), with holes by entity, position or bolt_circle. Tune anything with get_operation_parameters / set_operation_parameters.
   execute_csharp (when enabled) covers whatever the structured tools do not.
5. regenerate_operations; fix anything left dirty. Check get_cycle_time.
6. save_file (.mcam), post_process (.nc), check_nc_file (with the machine's travel and the stock top),
   generate_setup_sheet (setup + run sheet HTML). read_nc_file to look at the code.
run_job does steps 2-6 in one call for template / operation-library driven programming.

Rules
* All paths are absolute Windows paths. Never overwrite the user's files unless asked: save to a new name.
* Toolpaths from automation must be verified (simulation / review) before they run on a machine. Say so.
* Units follow the open file (get_part_info.units). Feeds/speeds are in those units.
* Mastercam pop-ups raised during a call are answered automatically and returned as mastercam_messages (or appended
  to the error). Read them: "Toolpath regeneration failed" means the operation exists but has no toolpath.
* A post_process result with dirty_operations means those operations posted no motion: fix them and post again.
* post_errors: true means the post processor reported errors, or unreachable_planes lists tool planes that one rotary axis
  cannot all reach. The NC file exists but must not be run: find out why first. A job on a single plane is not checked:
  a Top plane on a horizontal posts a B position without any error.
"""


# Tool groups for MCAM_MCP_TOOLS / --tools. Clients that cap the number of tools, and small models, can load fewer.
TOOL_GROUPS: dict[str, list[str]] = {
    "session": ["mastercam_status", "select_mastercam", "launch_mastercam", "get_state", "knowledge"],
    "files": ["open_file", "new_file", "save_file", "export_file", "screenshot"],
    "part": ["get_part_info", "get_extents", "list_levels", "list_geometry"],
    "wireframe": ["create_geometry", "delete_geometry", "set_level"],
    "solids": ["create_solid", "fillet_solid", "chamfer_solid", "boolean_solids", "list_solids"],
    "planes": ["list_planes", "create_plane", "update_plane", "set_planes"],
    "setup": ["list_machine_groups", "create_machine_group", "set_output_folder", "set_stock", "get_stock", "create_toolpath_group", "set_active_group"],
    "tools": ["create_tool", "list_tools", "list_library_tools"],
    "lathe": ["add_lathe_tool", "set_lathe_stock", "create_lathe_face", "create_lathe_rough", "create_lathe_finish", "create_lathe_groove", "create_lathe_drill"],
    "toolpaths": ["create_facing", "create_contour", "create_pocket", "create_drill", "create_circle_mill", "create_helix_bore",
                  "list_library_operations", "import_operations"],
    "edit": ["list_operations", "get_operation_parameters", "set_operation_parameters", "update_operation", "move_operations",
             "copy_operations", "delete_operations", "regenerate_operations"],
    "check": ["operation_stats", "get_cycle_time", "check_nc_file", "read_nc_file"],
    "output": ["post_process", "generate_setup_sheet", "run_native_setup_sheet", "run_job", "send_to_karledit"],
    "scripting": ["execute_csharp"],
}
# About 25 tools: enough to program a 2D part end to end.
CORE_TOOLS = [
    "mastercam_status", "select_mastercam", "get_state", "knowledge", "open_file", "save_file", "screenshot", "get_part_info",
    "list_geometry", "list_machine_groups", "create_machine_group", "set_stock", "create_tool", "create_facing", "create_contour",
    "create_pocket", "create_drill", "list_operations", "set_operation_parameters", "regenerate_operations", "post_process",
    "check_nc_file", "read_nc_file", "generate_setup_sheet",
]


def selected_tools(spec: str | None) -> set[str] | None:
    """Tool names for a spec like 'all', 'core', 'core,planes', 'session,toolpaths,create_plane'. None means all."""
    spec = (spec or "").strip().lower()
    if spec in ("", "all", "*"):
        return None
    names: set[str] = set()
    known = {t for group in TOOL_GROUPS.values() for t in group}
    for item in (x.strip() for x in spec.split(",")):
        if not item:
            continue
        if item == "all":
            return None
        if item == "core":
            names.update(CORE_TOOLS)
        elif item in TOOL_GROUPS:
            names.update(TOOL_GROUPS[item])
        elif item in known:
            names.add(item)
        else:
            raise ValueError(f"Unknown tool group or tool '{item}'. Groups: core, all, {', '.join(TOOL_GROUPS)}")
    names.add("mastercam_status")
    return names


def _annotations(read_only: bool = False, destructive: bool = False, idempotent: bool = False, title: str | None = None):
    values = {"read_only_hint": read_only, "destructive_hint": destructive, "idempotent_hint": idempotent, "open_world_hint": False}
    if title:
        values["title"] = title
    try:
        return ToolAnnotations(**values)
    except Exception:  # mcp 1.x uses camelCase field names
        return ToolAnnotations(**{"".join(w if i == 0 else w.title() for i, w in enumerate(k.split("_"))): v for k, v in values.items()})


def scripts_enabled() -> bool:
    return os.environ.get("MCAM_MCP_ALLOW_SCRIPTS", "").strip().lower() in ("1", "true", "yes", "on")


ChainArg = Annotated[
    dict | None,
    Field(description='Geometry to machine: {"entity_ids": [..]} (ids from list_geometry), or {"level": n, "depth": z or "all", "closed_only": bool}: curves lying flat in the tool plane. Omit = all levels. If curves are at several depths, depth (plane Z) is required. Closed chains run clockwise seen from the plane, so comp_side left = outside, right = inside.'),
]
LinkingArg = Annotated[
    dict | None,
    Field(description='Heights: {"clearance", "retract", "feed_plane", "top_stock"} are absolute Z unless the matching "*_incremental": true (also "depth_incremental"); "clearance_on", "retract_on", "rapid_retract". For drilling, feed_plane is the R plane; retract and R plane share one absolute/incremental mode (the R plane mode wins; a retract in the other mode needs an absolute top_stock to convert).'),
]
DepthCutsArg = Annotated[dict | None, Field(description='Multiple Z steps: {"max_rough_step", "finish_cuts", "finish_step"}')]
BoltCircleArg = Annotated[
    dict[str, Any] | list[dict[str, Any]] | None,
    Field(description="Hole pattern(s) like a print callout: {diameter, count, start_angle (deg from +X, CCW; default 0), "
                      "center [x, y] (default 0,0), z (default 0)}; a list for several patterns"),
]
CoolantArg = Annotated[str | None, Field(description="flood, mist, thru or off")]
HArg = Annotated[int | None, Field(ge=0, description="H number (default: the tool's)")]
DArg = Annotated[int | None, Field(ge=0, description="D number (default: the tool's)")]
_PLANES = "Tool plane: top, front, back, bottom, left, right or a plane name (HMC: front = B0)"
ChainPlaneArg = Annotated[str | None, Field(description=_PLANES + ". Curves are chained in this plane")]
HolePlaneArg = Annotated[str | None, Field(description=_PLANES + ". Positions and bolt circles are in this plane")]
ParamsArg = Annotated[
    dict | None,
    Field(description='Any other parameter by path, e.g. {"LeadInOut.Enabled": true}. See get_operation_parameters for names.'),
]
Speed = Annotated[int | None, Field(ge=0)]
Feed = Annotated[float | None, Field(ge=0)]



def version_warning(bridge_version: str | None) -> str | None:
    """None when the add-in is the same release as this server ('1.0.0-rc2+commit' is the same as '1.0.0rc2')."""
    def norm(v: str) -> str:
        return v.split("+", 1)[0].replace("-", "").lower()

    if bridge_version and norm(bridge_version) == norm(__version__):
        return None
    return (
        f"The Mastercam add-in is version {bridge_version or 'unknown'} but this server is {__version__}. Commands and options may not "
        "match: close Mastercam, reinstall (install.ps1 from the release, or scripts\\install-plugin.ps1), and restart."
    )


def _ping_pipe(pipe: str) -> dict:
    b = PipeBridge(pipe, default_timeout=5)
    try:
        return b.call("ping", timeout=5)
    finally:
        b.close()


# Arguments shared by the create_lathe_* tools.
LatheToolArg = Annotated[dict, Field(description=(
    'The tool: {"number": n} for a lathe tool already in the part, or {"library": path (optional), "number": n or '
    '"name": s, "as": n (optional)} to copy one from a tool library first (default: Mastercam\'s lathe library for '
    "the part's units; see list_library_tools). A different tool on that number moves the copy to the next free number."))]
SpindleArg = Annotated[dict | None, Field(description=(
    'Spindle speed: {"css": surface speed (SFM or m/min)} or {"rpm": n}, plus optional "max_rpm" (the CSS clamp). '
    "Default: the tool's."))]
LatheFeed = Annotated[float | None, Field(gt=0, description="Feed per revolution. Default: the tool's.")]
LatheCoolant = Annotated[Literal["off", "flood", "mist", "thru"] | None, Field(description="Coolant. Default: Mastercam's for the operation.")]
LatheChain = Annotated[dict, Field(description=(
    'The profile to cut: {"entity_ids": [...]}, lines/arcs/splines drawn in the lathe plane (world XZ, Y = 0: X is the '
    "radius, Z the spindle axis) that join end to end into one open chain (list_geometry gives the ids). Their order does not matter."))]
LatheStart = Annotated[Literal["face", "chuck"] | list[float], Field(description=(
    'Which end of the chain the cut starts at: "face" (the end with the greatest Z, default), "chuck" (the least Z), '
    "or [diameter, z] for the end nearest that point. Starting at the wrong end cuts nothing."))]
LatheSide = Annotated[Literal["od", "id"], Field(description="od (outside) or id (bore)")]
GrooveSide = Annotated[Literal["od", "id", "face"], Field(description="od (outside diameter), id (bore) or face (a groove in the front face)")]


def create_server(bridge: Transport | None = None, tools: str | None = None) -> MCPServer:
    keep = selected_tools(tools if tools is not None else os.environ.get("MCAM_MCP_TOOLS"))
    state: dict[str, Any] = {"bridge": bridge, "injected": bridge is not None, "pid": None}

    def get_bridge() -> Transport:
        if state["bridge"] is None:
            state["bridge"] = PipeBridge()
        return state["bridge"]  # type: ignore[return-value]

    mcp = MCPServer(name="mastercam", instructions=INSTRUCTIONS, version=__version__) if _accepts_version() else MCPServer(
        name="mastercam", instructions=INSTRUCTIONS
    )

    async def run_sync(fn: Callable[[], Any]) -> Any:
        try:
            return await anyio.to_thread.run_sync(fn)
        except PathPolicyError as exc:
            raise ToolError(str(exc)) from None
        except BridgeError as exc:
            raise ToolError(f"{exc.error_type}: {exc.message}") from None

    async def call(command: str, args: dict | None = None, timeout: float | None = None) -> Any:
        clean = {k: v for k, v in (args or {}).items() if v is not None}
        return await run_sync(lambda: get_bridge().call(command, clean, timeout=timeout))

    def tool(read_only: bool = False, destructive: bool = False, idempotent: bool = False):
        return mcp.tool(annotations=_annotations(read_only, destructive, idempotent))

    # ------------------------------------------------------------------ session
    @tool(read_only=True)
    async def mastercam_status() -> dict:
        """Start here. Is Mastercam running and is the MCP Bridge add-in answering? Returns versions, open file,
        units and, when several Mastercam windows are open, each instance so you can select_mastercam the right one.
        Before programming a part, read the knowledge tool's master guide (call knowledge with no arguments)."""
        pids = await anyio.to_thread.run_sync(launcher.running_mastercam_pids)
        status: dict[str, Any] = {
            "server_version": __version__,
            "mastercam_running": bool(pids),
            "pids": pids,
            "scripts_enabled": scripts_enabled(),
            "selected_pid": state["pid"],
        }
        try:
            status["bridge"] = await call("ping", timeout=10)
            status["bridge_connected"] = True
            if warning := version_warning(status["bridge"].get("bridge_version")):
                status["version_warning"] = warning
            if scripts_enabled() and status["bridge"].get("scripts_enabled") is False:
                status["scripts_warning"] = ("execute_csharp is on in this server but off in Mastercam: set the user environment variable "
                                             "MCAM_MCP_ALLOW_SCRIPTS=1 and restart Mastercam.")
        except ToolError as exc:
            status["bridge_connected"] = False
            status["bridge_error"] = str(exc)
        if not state["injected"]:
            pipes = await anyio.to_thread.run_sync(list_instance_pipes)
            instances = []
            for pid, pipe in pipes.items():
                entry: dict[str, Any] = {"pid": pid, "pipe": pipe}
                try:
                    info = await anyio.to_thread.run_sync(lambda p=pipe: _ping_pipe(p))
                    entry.update(current_file=info.get("current_file"), owns_shared_pipe=info.get("owns_shared_pipe"))
                except BridgeError as exc:
                    entry["error"] = exc.message
                instances.append(entry)
            status["instances"] = instances
            if len(instances) > 1 and state["pid"] is None:
                status["warning"] = (
                    f"{len(instances)} Mastercam windows are running. Commands go to pid "
                    f"{status.get('bridge', {}).get('pid', '?')} (owner of the shared pipe). Ask the user which one to use "
                    "and call select_mastercam(pid) before changing anything."
                )
        return status

    @tool(idempotent=True)
    async def select_mastercam(
        pid: Annotated[int | None, Field(description="Mastercam process id from mastercam_status.instances; omit to use the default instance")] = None,
    ) -> dict:
        """Send all following commands to one specific Mastercam window (when several are open)."""
        if state["injected"]:
            raise ToolError("select_mastercam is not available with an injected bridge")
        if pid is not None and pid not in await anyio.to_thread.run_sync(list_instance_pipes):
            raise ToolError(f"No Mastercam with the MCP Bridge is running as pid {pid}; see mastercam_status.instances")
        old = state["bridge"]
        state["bridge"] = PipeBridge(f"{base_pipe_name()}_{pid}" if pid is not None else base_pipe_name())
        state["pid"] = pid
        if old is not None:
            await anyio.to_thread.run_sync(old.close)
        return {"selected_pid": pid, "bridge": await call("ping", timeout=10)}

    @tool()
    async def launch_mastercam(
        wait_seconds: Annotated[float, Field(description="How long to wait for the bridge to come up", ge=10, le=900)] = 240,
    ) -> dict:
        """Start Mastercam (if it is not running) and wait for the MCP Bridge add-in to answer."""
        return await run_sync(lambda: launcher.launch_mastercam(get_bridge(), wait_seconds=wait_seconds))

    # ------------------------------------------------------------------ files
    @tool(destructive=True)
    async def open_file(
        path: Annotated[str, Field(description="Absolute path to a .mcam or CAD file (sldprt, step, x_t, igs, stl, dxf, ...)")],
        merge: Annotated[bool, Field(description="Merge into the current file instead of replacing it")] = False,
    ) -> dict:
        """Open a part in Mastercam (unsaved changes in the current file are discarded unless merge=true)."""
        p = await run_sync(lambda: check_path(path, must_exist=True, extensions=CAD_EXTENSIONS))
        return await call("open_file", {"path": str(p), "merge": merge}, timeout=600)

    @tool(destructive=True)
    async def new_file(
        units: Annotated[str | None, Field(description="inch or metric: switch the configuration first, so a CAD file opened next comes in in these units (a .mcam keeps its own). Omit to keep the current units.")] = None,
    ) -> dict:
        """Start a new empty part. Unsaved changes in the current file are discarded. To open a mm STEP as a metric part
        in an inch session, call new_file(units="metric") first, then open_file."""
        return await call("new_file", {"units": units} if units else {})

    @tool()
    async def save_file(
        path: Annotated[str | None, Field(description="Absolute .mcam path for Save As. Omit to save in place.")] = None,
        overwrite: Annotated[bool, Field(description="Allow Save As to replace an existing file")] = False,
    ) -> dict:
        """Save the current file (Save As when path is given; existing files are kept unless overwrite=true)."""
        p = None if path is None else str(await run_sync(lambda: check_path(path, extensions=frozenset({".mcam"}))))
        return await call("save_file", {"path": p, "overwrite": overwrite}, timeout=600)

    @tool()
    async def export_file(
        path: Annotated[str, Field(description="Absolute path ending in .step/.stp, .x_t/.x_b (Parasolid), .sat, .stl or .dxf")],
        overwrite: Annotated[bool, Field(description="Replace an existing file")] = False,
        visible_only: Annotated[bool, Field(description="Leave out geometry on hidden levels (default). False exports every level")] = True,
        levels: Annotated[list[int] | None, Field(description="Export only these level numbers (overrides visible_only)")] = None,
    ) -> dict:
        """Export the part's geometry to a CAD file (e.g. STEP for a customer or a fixture designer). The open .mcam
        stays the current file. By default only visible levels are exported (fixtures, stock models and construction
        geometry on hidden levels stay out); the result says how many entities were exported and left_out."""
        p = str(await run_sync(lambda: check_path(path, extensions=frozenset({".step", ".stp", ".x_t", ".x_b", ".sat", ".stl", ".dxf"}))))
        return await call("export_file", op_args(path=p, overwrite=overwrite, visible_only=visible_only, levels=levels), timeout=600)

    @tool(read_only=True)
    async def screenshot(
        fit: Annotated[bool, Field(description="Zoom to fit all geometry first")] = True,
        save_to: Annotated[str | None, Field(description="Optional absolute .png path to keep the image")] = None,
        view: Annotated[str | None, Field(description="Graphics view first: top, front, back, bottom, left, right, iso, trimetric, iso_reverse")] = None,
    ) -> Image:
        """Capture Mastercam's graphics window as an image."""
        p = None if save_to is None else str(await run_sync(lambda: check_path(save_to, extensions=frozenset({".png"}))))
        result = await call("screenshot", {"fit": fit, "path": p, **({"view": view} if view else {})})
        data = await anyio.to_thread.run_sync(Path(result["path"]).read_bytes)
        return Image(data=data, format="png")

    # ------------------------------------------------------------------ part inspection
    @tool(read_only=True)
    async def get_part_info() -> dict:
        """Open file, units, geometry counts by type, bounding box, levels, machine groups and operation counts."""
        return await call("part_info")

    @tool(read_only=True)
    async def get_extents() -> dict:
        """Bounding box of all geometry: min, max and size as [x, y, z]."""
        return await call("get_extents")

    @tool(read_only=True)
    async def list_levels(include_empty: bool = False) -> list:
        """Levels (layers) with names, entity counts and visibility."""
        return await call("list_levels", {"all": include_empty})

    @tool(read_only=True)
    async def list_geometry(
        level: Annotated[int | None, Field(description="Only this level")] = None,
        types: Annotated[list[str] | None, Field(description="Any of: lines, arcs, points, splines, surfaces, solids, meshes")] = None,
        selected_only: bool = False,
        limit: Annotated[int, Field(ge=1, le=20000)] = 500,
    ) -> dict:
        """List geometry entities (ids, type, level; arc centers/radii, line endpoints, point positions)."""
        return await call("list_geometry", {"level": level, "types": types, "selected_only": selected_only, "limit": limit})

    @tool(read_only=True)
    async def get_state() -> dict:
        """What Mastercam is set to now: file, units, active machine/toolpath group, WCS / tool / construction planes
        (with work offsets), active level, selection count, operation and dirty-operation counts. Check it before
        creating geometry or operations: new operations go into the active group and take the current tool plane.
        The knowledge tool explains planes, chaining, linking and posting with measured facts."""
        return await call("get_state")

    # ------------------------------------------------------------------ wireframe / levels
    @tool()
    async def create_geometry(
        entities: Annotated[list[dict[str, Any]], Field(description=(
            '{"type":"point","at":[x,y,z]} | {"type":"line","from":[x,y],"to":[x,y]} | '
            '{"type":"arc","center":[x,y],"radius":r,"start_angle":deg,"end_angle":deg} (CCW from plane X) | '
            '{"type":"circle","center":[x,y],"radius":r or "diameter":d} | '
            '{"type":"rectangle","corner":[x,y] or "center":[x,y],"width":w,"height":h,"corner_radius":r} | '
            '{"type":"polyline","points":[[x,y],...],"closed":true}. A third coordinate overrides z.'))],
        plane: Annotated[str | None, Field(description="Coordinates are in this plane (top = world, default; front, right, ... or a plane name)")] = None,
        z: Annotated[float | None, Field(description="Depth in the plane for 2D shapes (default 0)")] = None,
        level: Annotated[int | None, Field(ge=1, description="Level (default: the active level)")] = None,
        color: Annotated[int | None, Field(ge=0, le=255)] = None,
    ) -> dict:
        """Create wireframe (all or nothing). Returns the new entity ids per shape, ready for chain={"entity_ids": [...]}
        or drilling by entity_ids. Rectangles are lines (and corner arcs) in a closed loop."""
        return await call("create_geometry", {"entities": entities, "plane": plane, "z": z, "level": level, "color": color})

    @tool(destructive=True)
    async def delete_geometry(
        ids: Annotated[list[int] | None, Field(description="Entity ids")] = None,
        level: Annotated[int | None, Field(description="Delete every entity on this level")] = None,
    ) -> dict:
        """Delete entities from the open part (never files). Operations chained to them keep their old toolpath until
        regenerated: regenerate_operations and check them afterwards."""
        return await call("delete_geometry", {"ids": ids, "level": level})

    @tool(idempotent=True)
    async def set_level(
        number: Annotated[int, Field(ge=1)],
        name: str | None = None,
        active: Annotated[bool, Field(description="New geometry goes on this level")] = False,
        visible: bool | None = None,
    ) -> dict:
        """Create, name, activate or show/hide a level."""
        return await call("set_level", {"number": number, "name": name, "active": active, "visible": visible})

    # ------------------------------------------------------------------ solids
    @tool()
    async def create_solid(
        type: Annotated[Literal["extrude", "revolve"], Field(description="extrude a profile along its plane's Z, or revolve it about an axis")],
        entity_ids: Annotated[list[int], Field(description="Curves of one closed profile (create_geometry ids). A revolve profile closes along its axis too.")],
        plane: Annotated[str | None, Field(description="Plane the curves lie in: top (default), front, right, ... or a plane name")] = None,
        operation: Annotated[Literal["new", "cut", "add"], Field(description="new body, cut from a body, or add a boss to it")] = "new",
        body: Annotated[int | None, Field(description="Target body for cut/add (default: the only body)")] = None,
        distance: Annotated[float | None, Field(description="Extrude: along the plane's +Z; negative goes the other way (from the top plane, -1 = 1 down)")] = None,
        both_directions: Annotated[bool, Field(description="Extrude: the distance each way")] = False,
        draft_angle: Annotated[float | None, Field(description="Extrude: degrees; negative narrows along the extrusion (a drafted pocket), positive flares out")] = None,
        axis_id: Annotated[int | None, Field(description="Revolve: a line entity as the axis")] = None,
        axis: Annotated[dict[str, list[float]] | None, Field(description='Revolve: {"from":[x,y,z],"to":[x,y,z]} in world; a line is drawn for it')] = None,
        start_angle: Annotated[float | None, Field(description="Revolve: degrees (default 0)")] = None,
        end_angle: Annotated[float | None, Field(description="Revolve: degrees (default 360)")] = None,
        name: str | None = None,
    ) -> dict:
        """Model a solid in Mastercam: extrude or revolve a closed wireframe profile as a new body, a cut, or a boss.
        Draw the profile with create_geometry first (a revolve profile in the plane that holds its axis, e.g. front for a
        turned part about Z). Returns the bodies and every new face with its position; list_solids describes them all."""
        if type == "extrude" and distance is None:
            raise ToolError("ArgumentError: extrude needs distance")
        if type == "revolve" and axis_id is None and axis is None:
            raise ToolError("ArgumentError: revolve needs axis_id or axis")
        return await call("create_solid", {"type": type, "entity_ids": entity_ids, "plane": plane, "operation": operation, "body": body,
                                           "distance": distance, "both_directions": both_directions or None, "draft_angle": draft_angle,
                                           "axis_id": axis_id, "axis": axis, "start_angle": start_angle, "end_angle": end_angle, "name": name})

    @tool()
    async def fillet_solid(
        radius: Annotated[float, Field(gt=0)],
        edges: Annotated[list[int] | None, Field(description="Edge tags (list_solids edges=true)")] = None,
        faces: Annotated[list[int] | None, Field(description="Face tags: every edge of these faces (a pocket floor fillets the whole floor)")] = None,
        propagate: Annotated[bool, Field(description="Follow tangent edges")] = True,
        name: str | None = None,
    ) -> dict:
        """Constant-radius fillet on solid edges, picked by edge or face tag from list_solids."""
        if not edges and not faces:
            raise ToolError("ArgumentError: pass edges and/or faces")
        return await call("fillet_solid", {"radius": radius, "edges": edges, "faces": faces, "propagate": propagate, "name": name})

    @tool()
    async def chamfer_solid(
        distance: Annotated[float, Field(gt=0)],
        distance2: Annotated[float | None, Field(gt=0, description="Unequal chamfer: the second distance")] = None,
        edges: Annotated[list[int] | None, Field(description="Edge tags (list_solids edges=true)")] = None,
        faces: Annotated[list[int] | None, Field(description="Face tags: every edge of these faces")] = None,
        propagate: bool = True,
        name: str | None = None,
    ) -> dict:
        """Chamfer solid edges, picked by edge or face tag from list_solids."""
        if not edges and not faces:
            raise ToolError("ArgumentError: pass edges and/or faces")
        return await call("chamfer_solid", {"distance": distance, "distance2": distance2, "edges": edges, "faces": faces,
                                            "propagate": propagate, "name": name})

    @tool()
    async def boolean_solids(
        operation: Literal["add", "remove", "common"],
        target: Annotated[int, Field(description="Body id")],
        tools: Annotated[list[int], Field(description="Body ids; remove subtracts them from the target")],
        name: str | None = None,
    ) -> dict:
        """Combine solid bodies (list_solids shows the ids)."""
        return await call("boolean_solids", {"operation": operation, "target": target, "tools": tools, "name": name})

    @tool(read_only=True)
    async def list_solids(
        body: Annotated[int | None, Field(description="Only this body")] = None,
        type: Annotated[str | None, Field(description="Only faces of this type: plane, cylinder, cone, sphere, torus, ...")] = None,
        normal: Annotated[list[float] | None, Field(description="Only plane faces facing this way, e.g. [0,0,1]")] = None,
        boundaries: Annotated[bool, Field(description="Box (min/max) around each face's boundary")] = True,
        edges: Annotated[bool, Field(description="Add every edge with its start/mid/end points")] = False,
    ) -> dict:
        """Solid bodies with their faces (tag, type, normal or axis/radius, boundary box, edge tags) and their box. Use the
        tags to aim fillet_solid / chamfer_solid: a plane face's min/max z tells a pocket floor from the top face."""
        return await call("list_solids", {"body": body, "type": type, "normal": normal, "boundaries": boundaries, "edges": edges})

    # ------------------------------------------------------------------ planes / WCS / work offsets
    @tool(read_only=True)
    async def list_planes() -> list:
        """Planes in the part (origin, X/Y/Z axes in world, work offset) and which is the current WCS / tool / construction plane."""
        return await call("list_planes")

    @tool()
    async def create_plane(
        name: str,
        base: Annotated[str | None, Field(description="Orientation to start from: top (default), front, back, bottom, left, right or a plane name")] = None,
        origin: Annotated[list[float] | None, Field(description="Origin [x, y, z] in world coordinates (default 0,0,0)")] = None,
        rotate: Annotated[float | None, Field(description="Degrees about the base plane's Z")] = None,
        work_offset: Annotated[int | None, Field(ge=-1, description="0 = G54, 1 = G55, ... (-1 = none)")] = None,
        set: Annotated[list[str] | None, Field(description="Make it current: any of wcs, tool_plane, construction_plane")] = None,
    ) -> dict:
        """Create a work/tool plane, e.g. a fixture face with its own work offset. On a horizontal machine B0 is usually
        base front; the sign of B for the other faces depends on the machine (Mastercam's generic HMC: right B-90,
        back B-180, left B90). Check against the machine before posting."""
        return await call("create_plane", {"name": name, "base": base, "origin": origin, "rotate": rotate, "work_offset": work_offset, "set": set})

    @tool(idempotent=True)
    async def update_plane(
        name: str,
        origin: Annotated[list[float] | None, Field(description="New origin [x, y, z] in world")] = None,
        work_offset: Annotated[int | None, Field(ge=-1, description="0 = G54, 1 = G55, ... (-1 = none)")] = None,
        new_name: str | None = None,
        set: Annotated[list[str] | None, Field(description="Make it current: any of wcs, tool_plane, construction_plane")] = None,
        update_operations: Annotated[bool, Field(description="Also update operations that use this plane (their own copies keep the old origin/work offset otherwise), then regenerate them")] = True,
    ) -> dict:
        """Move, renumber or rename a plane you created (system planes can only get a work offset). Operations keep
        their own copy of a plane, so by default the operations using it are updated too: see operations.updated /
        not_updated in the result."""
        return await call("update_plane", {"name": name, "origin": origin, "work_offset": work_offset, "new_name": new_name, "set": set,
                                           "update_operations": update_operations}, timeout=LONG)

    @tool(idempotent=True)
    async def set_planes(
        all: Annotated[str | None, Field(description="One plane for WCS, tool and construction plane")] = None,
        wcs: str | None = None,
        tool_plane: str | None = None,
        construction_plane: str | None = None,
    ) -> dict:
        """Set the current WCS / tool plane / construction plane. New operations take the tool plane; the WCS decides
        which coordinates are posted."""
        return await call("set_planes", {"all": all, "wcs": wcs, "tool_plane": tool_plane, "construction_plane": construction_plane})

    # ------------------------------------------------------------------ machine / stock
    @tool(read_only=True)
    async def list_machine_groups() -> list:
        """Machine groups with machine definition, NC output folder, and toolpath groups."""
        return await call("list_machine_groups")

    @tool()
    async def create_machine_group(
        product: Annotated[str, Field(description="mill, lathe, router, wire or millturn")] = "mill",
        machine_definition: Annotated[str | None, Field(description="Absolute path to a machine definition (.mcam-mmd, .mcam-lmd, ...). Omit for the default machine.")] = None,
    ) -> dict:
        """Create a machine group (this selects the machine, control definition and post processor)."""
        md = None if machine_definition is None else str(await run_sync(lambda: check_path(machine_definition, must_exist=True)))
        return await call("create_machine_group", {"product": product, "machine_definition": md})

    @tool()
    async def set_output_folder(
        folder: Annotated[str, Field(description="Absolute folder for NC output")],
        group_id: Annotated[int | None, Field(description="Machine group id (default: active)")] = None,
    ) -> dict:
        """Set where a machine group's NC files are written."""
        f = str(await run_sync(lambda: check_path(folder)))
        return await call("set_machine_group_output_folder", {"folder": f, "group_id": group_id})

    @tool()
    async def set_stock(
        mode: Annotated[str, Field(description="all_solids, all_entities, box, or entity (one solid/mesh: the modeled blank)")] = "all_solids",
        min: Annotated[list[float] | None, Field(description="box mode: lower corner [x, y, z]")] = None,
        max: Annotated[list[float] | None, Field(description="box mode: upper corner [x, y, z]")] = None,
        entity_id: Annotated[int | None, Field(description="entity mode: id of the stock solid or mesh")] = None,
        display: Annotated[bool | None, Field(description="Show the stock in the graphics window")] = None,
        group_id: Annotated[int | None, Field(description="Machine group id (default: active)")] = None,
    ) -> dict:
        """Define the mill stock of a machine group, so the toolpaths can be simulated.

        Best practice: model the blank as it arrives at this operation (e.g. the turned part without the milled
        features) as its own solid on a 'PART STOCK' level, then use mode='entity' with its id. A bounding box of
        the part (all_solids) is only right when the blank really is a box. Returns the resulting stock."""
        if mode == "box" and (min is None or max is None):
            raise ToolError("box mode needs both 'min' and 'max'")
        if mode in ("entity", "solid", "mesh") and entity_id is None:
            raise ToolError("entity mode needs 'entity_id' (the stock solid or mesh)")
        return await call("set_stock", {"mode": mode, "min": min, "max": max, "entity_id": entity_id,
                                        "display": display, "group_id": group_id})

    @tool(read_only=True)
    async def get_stock(group_id: Annotated[int | None, Field(description="Machine group id (default: active)")] = None) -> dict:
        """Read the mill stock of a machine group: shape, size, origin, plane and the stock solid/mesh, if any."""
        return await call("get_stock", {"group_id": group_id})

    # ------------------------------------------------------------------ operations / tools
    @tool(read_only=True)
    async def list_operations(group_id: Annotated[int | None, Field(description="Only this toolpath group")] = None) -> list:
        """Operations in the Toolpaths Manager: id, index (1-based position, the order they post in), name, type,
        tool, spindle/feeds, dirty/locked status. Ids are not positions: use index for order."""
        return await call("list_operations", {"group_id": group_id})

    @tool(read_only=True)
    async def list_tools(group_id: Annotated[int | None, Field(description="Only this machine group")] = None) -> list:
        """Tools defined in the current part (number, name, type, diameter, corner radius, lengths, offsets)."""
        return await call("list_tools", {"group_id": group_id})

    @tool(read_only=True)
    async def list_library_operations(path: Annotated[str, Field(description="Absolute path to an operation library (.mcam-operations) or .mcam")]) -> dict:
        """List the operations and toolpath groups stored in an operation library / other Mastercam file."""
        p = str(await run_sync(lambda: check_path(path, must_exist=True)))
        return await call("list_library_operations", {"path": p}, timeout=300)

    @tool(read_only=True)
    async def list_library_tools(path: Annotated[str, Field(description="Absolute path to a tool library (.tooldb) or .mcam")]) -> list:
        """List the tools in a tool library or another Mastercam file. A .tooldb is read directly (Mastercam does not
        need to be open); holder libraries such as BT40-in.tooldb hold no cutting tools. Lathe libraries
        (lathe/Tools/Lathe_Inch.tooldb in the Shared Mastercam folder, or lathe_mm.tooldb) also list their lathe tools,
        with type "lathe", kind (turning, boring, groove, thread, drill), hand, insert_shape, nose_radius, width and
        diameter: pick one by number for the create_lathe_* tools."""
        p = await run_sync(lambda: check_path(path, must_exist=True))
        if p.suffix.lower() == ".tooldb":
            try:
                return await run_sync(lambda: tooldb.read_tools(p))
            except ValueError as exc:
                raise ToolError(f"LibraryReadFailed: {exc}") from exc
        return await call("list_library_tools", {"path": str(p)}, timeout=300)

    @tool()
    async def add_lathe_tool(
        number: Annotated[int | None, Field(ge=1, description="Tool number in the library (see list_library_tools)")] = None,
        name: Annotated[str | None, Field(description="Tool name in the library, when no number is given")] = None,
        library: Annotated[str | None, Field(description="Lathe tool library (.tooldb). Default: Mastercam's own for the part's units (lathe/Tools/Lathe_Inch.tooldb or lathe_mm.tooldb in the Shared Mastercam folder)")] = None,
        as_number: Annotated[int | None, Field(ge=1, description="Tool number in the part (default: the library's). If a different tool already has it, the next free number is used")] = None,
    ) -> dict:
        """Copy a lathe tool from a tool library into the open part, for the create_lathe_* tools. The same tool already
        in the part (same name and number) is reused, not added twice. Returns number (the one used), name, slot,
        added and renumbered."""
        if number is None and not name:
            raise ToolError("ArgumentError: give the library tool's number or name")
        lib = None
        if library:
            lib = str(await run_sync(lambda: check_path(library, must_exist=True)))
        return await call("add_lathe_tool", op_args(number=number, name=name, library=lib, as_number=as_number))

    @tool()
    async def set_lathe_stock(
        od: Annotated[float, Field(gt=0, description="Bar diameter")],
        length: Annotated[float, Field(gt=0, description="Bar length along Z")],
        z_face: Annotated[float, Field(description="Z of the bar's front face (the end the tool faces); the bar runs from z_face - length to z_face")] = 0.0,
        id: Annotated[float, Field(ge=0, description="Bore diameter of a tube (0 = solid bar)")] = 0.0,
    ) -> dict:
        """Define the lathe stock of the active lathe machine group: a bar (or tube) on the spindle axis, in part units.
        Lathe toolpaths cut what is left of this stock (remaining-stock analysis), so set it before creating them; the
        lathe operations already in the group are marked for regeneration. Replaces any earlier stock definition."""
        if id >= od:
            raise ToolError("ArgumentError: the bore (id) must be smaller than the bar diameter (od)")
        return await call("set_lathe_stock", op_args(od=od, length=length, z_face=z_face, id=id or None))

    def lathe_common(tool: dict, spindle: dict | None, feed: float | None, coolant: str | None, name: str | None) -> dict:
        """The shared create_lathe_* arguments, checked; unset ones are left out so Mastercam's defaults apply."""
        if not isinstance(tool, dict) or not ({"number", "name"} & tool.keys()):
            raise ToolError('ArgumentError: tool needs "number" (a tool in the part) or a library "number" or "name"')
        if spindle is not None:
            speeds = [k for k in ("css", "rpm") if spindle.get(k) is not None]
            if len(speeds) != 1:
                raise ToolError('ArgumentError: spindle needs exactly one of "css" or "rpm" (plus optional "max_rpm")')
            unknown = set(spindle) - {"css", "rpm", "max_rpm"}
            if unknown:
                raise ToolError(f"ArgumentError: unknown spindle keys {sorted(unknown)}")
            if any(not isinstance(v, (int, float)) or v <= 0 for v in spindle.values()):
                raise ToolError("ArgumentError: spindle values must be numbers greater than 0")
        return op_args(tool=tool, spindle=spindle, feed=feed, coolant=coolant, name=name)

    def lathe_chain(chain: dict, start: Any) -> dict:
        ids = chain.get("entity_ids") if isinstance(chain, dict) else None
        if not isinstance(ids, list) or not ids or not all(isinstance(i, int) for i in ids):
            raise ToolError('ArgumentError: chain needs "entity_ids", a non-empty list of entity ids')
        if isinstance(start, list) and (len(start) != 2 or not all(isinstance(v, (int, float)) for v in start)):
            raise ToolError("ArgumentError: start as a point is [diameter, z]")
        return {"chain": {"entity_ids": ids}, "start": start}

    @tool()
    async def create_lathe_rough(
        tool: LatheToolArg,
        chain: LatheChain,
        start: LatheStart = "face",
        side: LatheSide = "od",
        depth_of_cut: Annotated[float | None, Field(gt=0, description="Depth of each roughing pass (on the radius)")] = None,
        stock_x: Annotated[float | None, Field(ge=0, description="Stock left on diameters (X) for the finish pass")] = None,
        stock_z: Annotated[float | None, Field(ge=0, description="Stock left on faces (Z) for the finish pass")] = None,
        spindle: SpindleArg = None,
        feed: LatheFeed = None,
        coolant: LatheCoolant = None,
        name: Annotated[str | None, Field(description="Operation name (default ROUGH)")] = None,
    ) -> dict:
        """Rough-turn a profile on a lathe: a Rough operation in the active lathe machine group that removes the stock left
        by the operations before it down to the chained profile (plus stock_x/stock_z). Added at the end of the group and
        regenerated; an empty toolpath or failed regenerate is an error naming the kept operation. Geometry that is not
        curves in the lathe plane, or does not make one open chain, fails GeometryFailed and adds nothing."""
        args = lathe_common(tool, spindle, feed, coolant, name)
        args.update(lathe_chain(chain, start))
        args.update(op_args(side=side, depth_of_cut=depth_of_cut, stock_x=stock_x, stock_z=stock_z))
        return await call("create_lathe_rough", args, timeout=LONG)

    @tool()
    async def create_lathe_finish(
        tool: LatheToolArg,
        chain: LatheChain,
        start: LatheStart = "face",
        side: LatheSide = "od",
        passes: Annotated[int | None, Field(ge=1, description="Number of finish passes")] = None,
        stock_x: Annotated[float | None, Field(description="Stock left on diameters (X); 0 = to size")] = None,
        stock_z: Annotated[float | None, Field(description="Stock left on faces (Z); 0 = to size")] = None,
        comp: Annotated[Literal["computer", "control", "wear"] | None, Field(description="Cutter compensation type (wear = computer path plus G41/G42 for wear offsets)")] = None,
        spindle: SpindleArg = None,
        feed: LatheFeed = None,
        coolant: LatheCoolant = None,
        name: Annotated[str | None, Field(description="Operation name (default FINISH)")] = None,
    ) -> dict:
        """Finish-turn a profile on a lathe: a Finish operation in the active lathe machine group that follows the chained
        profile. Added at the end of the group and regenerated; errors as create_lathe_rough."""
        args = lathe_common(tool, spindle, feed, coolant, name)
        args.update(lathe_chain(chain, start))
        args.update(op_args(side=side, passes=passes, stock_x=stock_x, stock_z=stock_z, comp=comp))
        return await call("create_lathe_finish", args, timeout=LONG)

    @tool()
    async def create_lathe_groove(
        tool: LatheToolArg,
        chain: LatheChain,
        start: LatheStart = "face",
        side: GrooveSide = "od",
        rough_step: Annotated[float | None, Field(gt=0, description="Step across the groove between rough plunges")] = None,
        finish: Annotated[bool | None, Field(description="Finish the groove's walls and bottom after roughing (default: Mastercam's, on)")] = None,
        stock_x: Annotated[float | None, Field(ge=0, description="Stock left on the groove's bottom (X)")] = None,
        stock_z: Annotated[float | None, Field(ge=0, description="Stock left on the groove's walls (Z)")] = None,
        spindle: SpindleArg = None,
        feed: LatheFeed = None,
        coolant: LatheCoolant = None,
        name: Annotated[str | None, Field(description="Operation name (default GROOVE)")] = None,
    ) -> dict:
        """Groove on a lathe: a Groove operation in the active lathe machine group that plunges out the shape of the chained
        groove walls and bottom with a grooving tool. Added at the end of the group and regenerated; errors as
        create_lathe_rough."""
        args = lathe_common(tool, spindle, feed, coolant, name)
        args.update(lathe_chain(chain, start))
        args.update(op_args(side=side, rough_step=rough_step, finish=finish, stock_x=stock_x, stock_z=stock_z))
        return await call("create_lathe_groove", args, timeout=LONG)

    @tool()
    async def create_lathe_face(
        tool: LatheToolArg,
        z: Annotated[float, Field(description="Z of the finished face")] = 0.0,
        from_diameter: Annotated[float | None, Field(gt=0, description="Diameter the face starts at. Default: the stock OD (Mastercam adds its overcut and clearance)")] = None,
        to_diameter: Annotated[float, Field(description="Diameter the face ends at: 0 = the centre line (Mastercam adds its overcut past it)")] = 0.0,
        rough_step: Annotated[float | None, Field(gt=0, description="Rough step along Z, when there is more than one pass of stock on the face")] = None,
        finish_stock: Annotated[float | None, Field(ge=0, description="Stock left on the face")] = None,
        spindle: SpindleArg = None,
        feed: LatheFeed = None,
        coolant: LatheCoolant = None,
        name: Annotated[str | None, Field(description="Operation name (default FACE)")] = None,
    ) -> dict:
        """Face the front of the part on a lathe: a Face operation in the active lathe machine group, from from_diameter
        down to to_diameter at Z = z, cutting the stock left by the operations before it (set_lathe_stock first). The
        operation is added at the end of the group and regenerated; an empty toolpath or a failed regenerate is an
        error that names the operation (it is kept, to inspect or delete). Returns the op id, name, tool, regenerated,
        nci_moves and cycle_time."""
        if from_diameter is not None and to_diameter >= from_diameter:
            raise ToolError("ArgumentError: to_diameter must be smaller than from_diameter")
        if to_diameter < 0:
            raise ToolError("ArgumentError: to_diameter must be 0 or more")
        args = lathe_common(tool, spindle, feed, coolant, name)
        args.update(op_args(z=z, from_diameter=from_diameter, to_diameter=to_diameter, rough_step=rough_step, finish_stock=finish_stock))
        return await call("create_lathe_face", args, timeout=LONG)

    @tool()
    async def create_lathe_drill(
        tool: LatheToolArg,
        depth: Annotated[float, Field(description="Z the hole is drilled to (below start_z): the drill's tip, or with depth_at=full_diameter the depth of the full diameter (Mastercam adds the point)")],
        depth_at: Annotated[Literal["tip", "full_diameter"], Field(description="What depth measures: the drill's tip or where its full diameter reaches")] = "tip",
        cycle: Annotated[Literal["drill", "peck", "chip_break", "tap"] | None, Field(description="Canned cycle: drill (straight in), peck (full retract), chip_break (short retract) or tap. Default: Mastercam's")] = None,
        peck: Annotated[float | None, Field(gt=0, description="Peck depth, for peck and chip_break")] = None,
        dwell: Annotated[float | None, Field(ge=0, description="Dwell at the bottom, seconds")] = None,
        start_z: Annotated[float, Field(description="Z the hole starts at (the face)")] = 0.0,
        spindle: SpindleArg = None,
        feed: LatheFeed = None,
        coolant: LatheCoolant = None,
        name: Annotated[str | None, Field(description="Operation name (default DRILL)")] = None,
    ) -> dict:
        """Drill on the spindle axis of a lathe: a Drill operation in the active lathe machine group at X0, from start_z down
        to depth. Added at the end of the group and regenerated; errors as create_lathe_face."""
        if depth >= start_z:
            raise ToolError("ArgumentError: depth must be below start_z (the hole is drilled toward -Z)")
        args = lathe_common(tool, spindle, feed, coolant, name)
        args.update(op_args(depth=depth, depth_at=depth_at, cycle=cycle, peck=peck, dwell=dwell, start_z=start_z))
        return await call("create_lathe_drill", args, timeout=LONG)

    @tool()
    async def import_operations(
        path: Annotated[str, Field(description="Operation library / .mcam to import from")],
        names: Annotated[list[str] | None, Field(description="Operation names to import (omit names and ids to import all)")] = None,
        ids: Annotated[list[int] | None, Field(description="Operation ids in the library to import")] = None,
        import_geometry: Annotated[bool, Field(description="Also import the operations' geometry/chains")] = False,
        use_current_views: Annotated[bool, Field(description="Reset imported ops' planes to the current WCS/Tplane/Cplane")] = True,
        regenerate: bool = True,
    ) -> dict:
        """Import toolpath operations (with their tools and parameters) into the active machine group."""
        p = str(await run_sync(lambda: check_path(path, must_exist=True)))
        return await call(
            "import_operations",
            {"path": p, "names": names, "ids": ids, "import_geometry": import_geometry, "use_current_views": use_current_views, "regenerate": regenerate},
            timeout=LONG,
        )

    @tool()
    async def update_operation(
        id: int,
        name: str | None = None,
        spindle_speed: Annotated[int | None, Field(ge=0)] = None,
        feed_rate: Annotated[float | None, Field(ge=0)] = None,
        plunge_rate: Annotated[float | None, Field(ge=0)] = None,
        retract_rate: Annotated[float | None, Field(ge=0)] = None,
        locked: bool | None = None,
        length_offset: Annotated[int | None, Field(ge=0)] = None,
        diameter_offset: Annotated[int | None, Field(ge=0)] = None,
    ) -> dict:
        """Change an operation's name, spindle speed, feeds or H/D offset numbers (then it is regenerated, with the
        rest-material operations that use it). Lathe and 3D high-speed operations are refused (NotEditable)."""
        r = await call(
            "update_operation",
            {"id": id, "name": name, "spindle_speed": spindle_speed, "feed_rate": feed_rate, "plunge_rate": plunge_rate, "retract_rate": retract_rate, "locked": locked,
             "length_offset": length_offset, "diameter_offset": diameter_offset},
            timeout=LONG,
        )
        return await run_sync(lambda: workflows.finish_edit(get_bridge(), r))

    @tool()
    async def create_toolpath_group(
        name: str,
        machine_group_id: Annotated[int | None, Field(description="Default: the active machine group")] = None,
    ) -> dict:
        """Create a toolpath group (e.g. one per setup or fixture side) and make it active: new operations go there."""
        return await call("create_toolpath_group", {"name": name, "machine_group_id": machine_group_id})

    @tool(idempotent=True)
    async def set_active_group(group_id: int) -> dict:
        """Make a toolpath group active (ids from list_machine_groups): new operations are added to it."""
        return await call("set_active_group", {"group_id": group_id})

    @tool()
    async def move_operations(
        ids: list[int],
        after: Annotated[int | None, Field(description="Put them after this operation id")] = None,
        before: Annotated[int | None, Field(description="Put them before this operation id")] = None,
        group_id: Annotated[int | None, Field(description="Move them to the end of this toolpath group (they get new ids: see new_ids)")] = None,
    ) -> dict:
        """Reorder operations (they keep their order among themselves). Returns the new order."""
        if sum(x is not None for x in (after, before, group_id)) != 1:
            raise ToolError("Give exactly one of after, before or group_id")
        return await call("move_operations", {"ids": ids, "after": after, "before": before, "group_id": group_id})

    @tool()
    async def copy_operations(
        ids: list[int],
        group_id: Annotated[int | None, Field(description="Toolpath group for the copies (default: the same group)")] = None,
        name_suffix: Annotated[str | None, Field(description='Added to the copy names (default " COPY"; "" for none)')] = None,
    ) -> dict:
        """Duplicate operations with their geometry; the copies are regenerated. Returns new_ids."""
        return await call("copy_operations", {"ids": ids, "group_id": group_id, "name_suffix": name_suffix})

    @tool(read_only=True)
    async def operation_stats(ids: Annotated[list[int] | None, Field(description="Default: all")] = None) -> list:
        """Per operation: toolpath extents (min/max in WCS and world, so deepest Z and XY reach) and cycle time."""
        return await call("operation_stats", {"ids": ids})

    @tool(destructive=True)
    async def delete_operations(ids: list[int]) -> dict:
        """Delete operations by id."""
        return await call("delete_operations", {"ids": ids})

    @tool(idempotent=True)
    async def regenerate_operations(
        ids: Annotated[list[int] | None, Field(description="Operation ids (default: all)")] = None,
        only_dirty: bool = False,
    ) -> dict:
        """Recalculate toolpaths with Mastercam's own regenerate (lathe and 3D operations included) and wait for it.
        Any other dirty operation is regenerated too. Returns regenerated ids, per-operation errors, and anything still dirty."""
        return await run_sync(lambda: workflows.regenerate(get_bridge(), ids, only_dirty))

    @tool(read_only=True)
    async def get_cycle_time(ids: Annotated[list[int] | None, Field(description="Operation ids (default: all)")] = None) -> dict:
        """Estimated machining time per operation and in total (seconds)."""
        return await call("cycle_time", {"ids": ids}, timeout=LONG)

    # ------------------------------------------------------------------ tool & toolpath creation
    def op_args(**kw: Any) -> dict:
        return {k: v for k, v in kw.items() if v is not None}

    @tool()
    async def create_tool(
        type: Annotated[str, Field(description="flat_endmill, bull_endmill, ball_endmill, drill, spot_drill, center_drill, tap_rh, tap_lh, reamer, bore_bar, counterbore, countersink, chamfer_mill, face_mill, slot_mill, thread_mill, high_feed_mill, engrave, taper_mill, lollipop, dovetail, radius_mill")],
        diameter: Annotated[float, Field(gt=0)],
        number: Annotated[int | None, Field(ge=1, description="Tool number (default: next free)")] = None,
        corner_radius: Annotated[float | None, Field(ge=0)] = None,
        flute_length: Annotated[float | None, Field(gt=0)] = None,
        length: Annotated[float | None, Field(gt=0, description="Overall length")] = None,
        shoulder_length: Annotated[float | None, Field(gt=0)] = None,
        flutes: Annotated[int | None, Field(ge=1)] = None,
        tip_angle: Annotated[float | None, Field(gt=0, lt=180)] = None,
        tip_diameter: Annotated[float | None, Field(ge=0, description="chamfer_mill only: diameter of the flat tip (0 = sharp). Mastercam's default moves the toolpath, so always give it")] = None,
        threads: Annotated[float | None, Field(gt=0, description="Taps: threads per inch (pitch in mm for metric parts). Required for taps to post a feed")] = None,
        name: str | None = None,
        rpm: Speed = None,
        feed: Feed = None,
        plunge_feed: Feed = None,
        retract_feed: Feed = None,
        length_offset: Annotated[int | None, Field(ge=0)] = None,
        diameter_offset: Annotated[int | None, Field(ge=0)] = None,
    ) -> dict:
        """Create a tool in the open part (units follow the part). Its rpm/feeds become the default for toolpaths that use it.
        A number that is already used is refused (AlreadyExists): two tools with one number post the same T."""
        return await call("create_tool", op_args(
            type=type, diameter=diameter, number=number, corner_radius=corner_radius, flute_length=flute_length, length=length,
            shoulder_length=shoulder_length, flutes=flutes, tip_angle=tip_angle, tip_diameter=tip_diameter, threads=threads, name=name, rpm=rpm, feed=feed,
            plunge_feed=plunge_feed, retract_feed=retract_feed, length_offset=length_offset, diameter_offset=diameter_offset,
        ))

    @tool()
    async def create_contour(
        tool_number: int,
        depth: Annotated[float, Field(description="Final depth (absolute Z unless linking.depth_incremental)")],
        chain: ChainArg = None,
        subtype: Annotated[str | None, Field(description="basic, chamfer_2d, ramp_2d, remachining_2d, oscillate_2d")] = None,
        comp_type: Annotated[str | None, Field(description="computer, control, wear, reverse_wear, off")] = None,
        comp_side: Annotated[str | None, Field(description="left or right of the chain direction")] = None,
        leave_stock: Annotated[float | None, Field(description="Stock to leave on walls (default 0)")] = None,
        leave_stock_floor: float | None = None,
        lead: Annotated[dict | bool | None, Field(description='Lead in/out: {"line": length, "arc_radius": r} (default both 100% of the tool diameter), or false for none')] = None,
        depth_cuts: DepthCutsArg = None,
        oscillate: Annotated[dict | None, Field(description='oscillate_2d only: {"distance": length of one up-and-down wave, "depth": how far the tool moves up and down} (Mastercam defaults 2 and .5). depth is still the deepest Z: the contour runs oscillate.depth above it')] = None,
        linking: LinkingArg = None,
        spindle_speed: Speed = None,
        feed_rate: Feed = None,
        plunge_rate: Feed = None,
        retract_rate: Feed = None,
        length_offset: HArg = None,
        diameter_offset: DArg = None,
        coolant: CoolantArg = None,
        plane: ChainPlaneArg = None,
        name: str | None = None,
        parameters: ParamsArg = None,
    ) -> dict:
        """Create and regenerate a 2D contour toolpath in the active machine group. Closed chains run clockwise, so
        comp_side left cuts outside and right cuts inside. Open chains run in the drawn direction of their curves (starting at the first one drawn), so left is left of that direction. Lead in/out arcs and lines are sized to the tool."""
        return await call("create_contour", op_args(
            tool_number=tool_number, depth=depth, chain=chain, subtype=subtype, comp_type=comp_type, comp_side=comp_side,
            leave_stock=leave_stock, leave_stock_floor=leave_stock_floor, lead=lead, depth_cuts=depth_cuts, oscillate=oscillate, linking=linking,
            spindle_speed=spindle_speed, feed_rate=feed_rate, plunge_rate=plunge_rate, retract_rate=retract_rate, length_offset=length_offset, diameter_offset=diameter_offset, coolant=coolant, plane=plane, name=name, parameters=parameters,
        ), timeout=LONG)

    @tool()
    async def create_pocket(
        tool_number: int,
        depth: Annotated[float, Field(description="Pocket floor (absolute Z unless linking.depth_incremental)")],
        chain: ChainArg = None,
        subtype: Annotated[str | None, Field(description="standard, facing, island_facing, remachining, open")] = None,
        stepover: Annotated[float | None, Field(gt=0, description="Roughing stepover distance (default 50% of the tool diameter)")] = None,
        finish: Annotated[dict | bool | None, Field(description='{"passes": n, "spacing": d}, or false to disable finishing')] = None,
        leave_stock: float | None = None,
        leave_stock_floor: float | None = None,
        depth_cuts: DepthCutsArg = None,
        linking: LinkingArg = None,
        spindle_speed: Speed = None,
        feed_rate: Feed = None,
        plunge_rate: Feed = None,
        retract_rate: Feed = None,
        length_offset: HArg = None,
        diameter_offset: DArg = None,
        coolant: CoolantArg = None,
        plane: ChainPlaneArg = None,
        name: str | None = None,
        parameters: ParamsArg = None,
    ) -> dict:
        """Create and regenerate a 2D pocket (closed chains; chains inside others are islands). A helix entry is sized
        to fit the narrowest pocket (entry.max_radius); when there is no room for one it becomes a ramp, with a warning."""
        if finish is True:
            finish = {}
        return await call("create_pocket", op_args(
            tool_number=tool_number, depth=depth, chain=chain, subtype=subtype, stepover=stepover, finish=finish,
            leave_stock=leave_stock, leave_stock_floor=leave_stock_floor, depth_cuts=depth_cuts, linking=linking,
            spindle_speed=spindle_speed, feed_rate=feed_rate, plunge_rate=plunge_rate, retract_rate=retract_rate, length_offset=length_offset, diameter_offset=diameter_offset, coolant=coolant, plane=plane, name=name, parameters=parameters,
        ), timeout=LONG)

    @tool()
    async def create_facing(
        tool_number: int,
        depth: Annotated[float, Field(description="Final faced Z")],
        chain: ChainArg = None,
        style: Annotated[str | None, Field(description="zigzag, one_way, one_pass, dynamic")] = None,
        stepover: Annotated[float | None, Field(gt=0, description="Max stepover distance (default 75% of the tool diameter)")] = None,
        across_overlap: Annotated[float | None, Field(ge=0, le=100, description="Percent of tool diameter (50 = 50%, converted to a distance); default 50; Mastercam needs at least 50 to face a boundary")] = None,
        along_overlap: Annotated[float | None, Field(ge=0, le=200, description="Percent of tool diameter (default 110)")] = None,
        leave_stock_floor: Annotated[float | None, Field(description="Floor stock (default 0)")] = None,
        depth_cuts: DepthCutsArg = None,
        linking: LinkingArg = None,
        spindle_speed: Speed = None,
        feed_rate: Feed = None,
        plunge_rate: Feed = None,
        retract_rate: Feed = None,
        length_offset: HArg = None,
        diameter_offset: DArg = None,
        coolant: CoolantArg = None,
        plane: ChainPlaneArg = None,
        name: str | None = None,
        parameters: ParamsArg = None,
    ) -> dict:
        """Create and regenerate a facing toolpath over the chained boundary (usually the part outline)."""
        return await call("create_facing", op_args(
            tool_number=tool_number, depth=depth, chain=chain, style=style, stepover=stepover, across_overlap=across_overlap,
            along_overlap=along_overlap, leave_stock_floor=leave_stock_floor, depth_cuts=depth_cuts, linking=linking, spindle_speed=spindle_speed, feed_rate=feed_rate,
            plunge_rate=plunge_rate, retract_rate=retract_rate, length_offset=length_offset, diameter_offset=diameter_offset, coolant=coolant, plane=plane, name=name, parameters=parameters,
        ), timeout=LONG)

    @tool()
    async def create_drill(
        tool_number: int,
        depth: Annotated[float, Field(description="Hole bottom (absolute Z unless linking.depth_incremental)")],
        entity_ids: Annotated[list[int] | None, Field(description="Arcs/points to drill (ids from list_geometry)")] = None,
        arc_diameter: Annotated[float | None, Field(gt=0, description="Drill every full circle of this diameter")] = None,
        tolerance: Annotated[float | None, Field(gt=0)] = None,
        positions: Annotated[list[list[float]] | None, Field(description="[[x, y] or [x, y, z], ...]")] = None,
        bolt_circle: BoltCircleArg = None,
        cycle: Annotated[str | None, Field(description="drill, peck, chip_break, tap, bore1, bore2, misc1, misc2")] = None,
        peck: Annotated[float | None, Field(gt=0)] = None,
        peck2: Annotated[float | None, Field(gt=0)] = None,
        dwell: Annotated[float | None, Field(ge=0, description="Seconds at the bottom (default 0)")] = None,
        shift: Annotated[float | None, Field(ge=0, description="Bore shift distance (default 0 except bore/misc cycles)")] = None,
        linking: LinkingArg = None,
        spindle_speed: Speed = None,
        feed_rate: Feed = None,
        plunge_rate: Feed = None,
        retract_rate: Feed = None,
        length_offset: HArg = None,
        diameter_offset: DArg = None,
        coolant: CoolantArg = None,
        plane: HolePlaneArg = None,
        name: str | None = None,
        parameters: ParamsArg = None,
    ) -> dict:
        """Create and regenerate a drill/peck/tap/bore toolpath. Give entity_ids, arc_diameter, positions and/or bolt_circle."""
        if not (entity_ids or arc_diameter or positions or bolt_circle):
            raise ToolError("Give entity_ids, arc_diameter, positions or bolt_circle for the drill points")
        return await call("create_drill", op_args(
            tool_number=tool_number, depth=depth, entity_ids=entity_ids, arc_diameter=arc_diameter, tolerance=tolerance,
            positions=positions, bolt_circle=bolt_circle, cycle=cycle, peck=peck, peck2=peck2, dwell=dwell, shift=shift, linking=linking, spindle_speed=spindle_speed,
            feed_rate=feed_rate, plunge_rate=plunge_rate, retract_rate=retract_rate, length_offset=length_offset, diameter_offset=diameter_offset, coolant=coolant, plane=plane, name=name, parameters=parameters,
        ), timeout=LONG)

    @tool()
    async def create_circle_mill(
        tool_number: int,
        circle_diameter: Annotated[float, Field(gt=0, description="Finished hole/counterbore diameter")],
        depth: Annotated[float, Field(description="Bottom Z (absolute unless linking.depth_incremental)")],
        entity_ids: Annotated[list[int] | None, Field(description="Arcs/points at the hole centers")] = None,
        arc_diameter: Annotated[float | None, Field(gt=0, description="Every full circle of this diameter")] = None,
        tolerance: Annotated[float | None, Field(gt=0)] = None,
        positions: Annotated[list[list[float]] | None, Field(description="[[x, y] or [x, y, z], ...]")] = None,
        bolt_circle: BoltCircleArg = None,
        leave_stock: Annotated[float | None, Field(description="Wall stock")] = None,
        leave_stock_floor: Annotated[float | None, Field(description="Floor stock")] = None,
        start_angle: float | None = None,
        helical_entry: Annotated[dict[str, Any] | bool | None, Field(description="{min_radius, max_radius, plunge_angle}; false to plunge. Default: on, sized to fit the hole")] = None,
        roughing: Annotated[dict[str, Any] | None, Field(description="{stepover}: spiral out from the center (holes not pre-drilled)")] = None,
        finish: Annotated[dict[str, Any] | None, Field(description="{passes, spacing}")] = None,
        depth_cuts: DepthCutsArg = None,
        comp_type: Annotated[str | None, Field(description="computer, control, wear, reverse_wear, off")] = None,
        linking: LinkingArg = None,
        spindle_speed: Speed = None,
        feed_rate: Feed = None,
        plunge_rate: Feed = None,
        retract_rate: Feed = None,
        length_offset: HArg = None,
        diameter_offset: DArg = None,
        coolant: CoolantArg = None,
        plane: HolePlaneArg = None,
        name: str | None = None,
        parameters: ParamsArg = None,
    ) -> dict:
        """Circle mill round holes at the given centers (best for pre-drilled holes; it plunges at the center).
        For counterbores or holes cut from solid use create_helix_bore."""
        if not (entity_ids or arc_diameter or positions or bolt_circle):
            raise ToolError("Give entity_ids, arc_diameter, positions or bolt_circle for the hole centers")
        return await call("create_circle_mill", op_args(
            tool_number=tool_number, circle_diameter=circle_diameter, depth=depth, entity_ids=entity_ids, arc_diameter=arc_diameter,
            tolerance=tolerance, positions=positions, bolt_circle=bolt_circle, leave_stock=leave_stock, leave_stock_floor=leave_stock_floor,
            start_angle=start_angle, helical_entry=helical_entry, roughing=roughing, finish=finish, depth_cuts=depth_cuts, comp_type=comp_type,
            linking=linking, spindle_speed=spindle_speed, feed_rate=feed_rate, plunge_rate=plunge_rate, retract_rate=retract_rate,
            length_offset=length_offset, diameter_offset=diameter_offset, coolant=coolant, plane=plane, name=name, parameters=parameters,
        ), timeout=LONG)

    @tool()
    async def create_helix_bore(
        tool_number: int,
        circle_diameter: Annotated[float, Field(gt=0, description="Finished hole/counterbore diameter")],
        depth: Annotated[float, Field(description="Bottom Z (absolute unless linking.depth_incremental)")],
        entity_ids: Annotated[list[int] | None, Field(description="Arcs/points at the hole centers")] = None,
        arc_diameter: Annotated[float | None, Field(gt=0, description="Every full circle of this diameter")] = None,
        tolerance: Annotated[float | None, Field(gt=0)] = None,
        positions: Annotated[list[list[float]] | None, Field(description="[[x, y] or [x, y, z], ...]")] = None,
        bolt_circle: BoltCircleArg = None,
        pitch: Annotated[float | None, Field(gt=0, description="Rough Z per helix revolution (default 0.1 x tool diameter)")] = None,
        start_at_center: Annotated[bool | None, Field(description="Start the helix from the hole center (default true)")] = None,
        finish: Annotated[dict[str, Any] | bool | None, Field(description="{stepover (default .005), method: circle|helix_down|helix_up, pitch, rpm, feed}; false for no finish pass")] = None,
        leave_stock: Annotated[float | None, Field(description="Wall stock (default 0)")] = None,
        leave_stock_floor: Annotated[float | None, Field(description="Floor stock (default 0)")] = None,
        comp_type: Annotated[str | None, Field(description="computer, control, wear, reverse_wear, off")] = None,
        linking: LinkingArg = None,
        spindle_speed: Speed = None,
        feed_rate: Feed = None,
        plunge_rate: Feed = None,
        retract_rate: Feed = None,
        length_offset: HArg = None,
        diameter_offset: DArg = None,
        coolant: CoolantArg = None,
        plane: HolePlaneArg = None,
        name: str | None = None,
        parameters: ParamsArg = None,
    ) -> dict:
        """Helix bore counterbores / round holes from solid with an end mill (helix down, then a finish circle)."""
        if not (entity_ids or arc_diameter or positions or bolt_circle):
            raise ToolError("Give entity_ids, arc_diameter, positions or bolt_circle for the hole centers")
        return await call("create_helix_bore", op_args(
            tool_number=tool_number, circle_diameter=circle_diameter, depth=depth, entity_ids=entity_ids, arc_diameter=arc_diameter,
            tolerance=tolerance, positions=positions, bolt_circle=bolt_circle, pitch=pitch, start_at_center=start_at_center, finish=finish,
            leave_stock=leave_stock, leave_stock_floor=leave_stock_floor, comp_type=comp_type, linking=linking, spindle_speed=spindle_speed,
            feed_rate=feed_rate, plunge_rate=plunge_rate, retract_rate=retract_rate, length_offset=length_offset,
            diameter_offset=diameter_offset, coolant=coolant, plane=plane, name=name, parameters=parameters,
        ), timeout=LONG)

    @tool(read_only=True)
    async def get_operation_parameters(
        id: int,
        path: Annotated[str | None, Field(description="Only this group, e.g. 'Linking' or 'DepthCuts'")] = None,
    ) -> dict:
        """All parameter groups of an operation with current values (names usable in set_operation_parameters)."""
        return await call("get_operation_parameters", {"id": id, "path": path})

    @tool()
    async def set_operation_parameters(
        id: int,
        parameters: Annotated[dict, Field(description='{"Linking.Depth": -0.5, "DepthCuts.Enabled": true, "CutterComp.Type": "control", ...}')],
    ) -> dict:
        """Change any operation parameters by path, then regenerate it and the rest-material operations that use it.
        Lathe and 3D high-speed operations are refused (NotEditable): the API has no class for them, and saving one
        through the generic class loses its own settings. list_operations marks them with api_access."""
        r = await call("set_operation_parameters", {"id": id, "parameters": parameters}, timeout=LONG)
        return await run_sync(lambda: workflows.finish_edit(get_bridge(), r))

    # ------------------------------------------------------------------ outputs
    @tool()
    async def post_process(
        output_dir: Annotated[str | None, Field(description="Folder for the NC file(s); default is the machine group's output folder")] = None,
        ids: Annotated[list[int] | None, Field(description="Only post these operations (default: all)")] = None,
        also_nci: bool = False,
    ) -> dict:
        """Post-process toolpaths to G-code with the machine group's post. Regenerates dirty operations first.
        post_messages lists what the post processor logged (its .err file); errors there set post_errors."""
        d = None if output_dir is None else str(await run_sync(lambda: check_path(output_dir)))
        # Regenerate the way Mastercam's toolbar does first: the add-in's own fallback cannot do lathe or rest-material ops.
        await run_sync(lambda: workflows.regenerate(get_bridge(), ids, only_dirty=True))
        return workflows.flag_post_errors(await call("post_operations", {"output_dir": d, "ids": ids, "also_nci": also_nci}, timeout=LONG))

    @tool()
    async def send_to_karledit(
        ids: Annotated[list[int] | None, Field(description="Operations to post (default all)")] = None,
        output_dir: Annotated[str | None, Field(description="Folder for the NC file (default the machine group's NC folder)")] = None,
        fixture_levels: Annotated[list[int] | None, Field(description="Levels whose solids are fixtures (default: levels named FIXTURE, VISE, VICE, CLAMP, JAW, TOMBSTONE, PALLET)")] = None,
        part_levels: Annotated[list[int] | None, Field(description="Levels whose solids are the part (default: other visible solids, not STOCK levels)")] = None,
        open: Annotated[bool, Field(description="Open the program in KarlEdit's solid simulation")] = True,
        karledit: Annotated[str | None, Field(description="Path of KarlEdit.exe if not in Mastercam's Editors folder")] = None,
    ) -> dict:
        """Post the job and hand it to KarlEdit's simulation: writes <program>.setup (CIMCO format) with the stock, part and
        fixture STL models and the tools with their holders beside the NC file, in the NC program's coordinates, then opens it
        in KarlEdit so nothing has to be rebuilt there. Simulate before running it on a machine. If KarlEdit is not installed
        the files are still written and karledit_missing says how to install it: pass that on to the user."""
        d = None if output_dir is None else str(await run_sync(lambda: check_path(output_dir)))
        await run_sync(lambda: workflows.regenerate(get_bridge(), ids, only_dirty=True))
        return await call("send_to_karledit", {"ids": ids, "output_dir": d, "fixture_levels": fixture_levels, "part_levels": part_levels,
                                                "open": open, "karledit": karledit}, timeout=LONG)

    @tool()
    async def generate_setup_sheet(
        output_path: Annotated[str, Field(description="Absolute .html path")],
        title: str | None = None,
        include_screenshot: bool = True,
        nc_files: Annotated[list[str] | None, Field(description="NC files to list on the sheet")] = None,
        notes: str | None = None,
        programmer: str | None = None,
    ) -> dict:
        """Write a printable HTML setup sheet + operator run sheet (operations, tools, offsets, times, part image)."""
        return await run_sync(
            lambda: workflows.generate_setup_sheet(
                get_bridge(), output_path, title=title, include_screenshot=include_screenshot, nc_files=nc_files, notes=notes, programmer=programmer
            )
        )

    @tool()
    async def run_native_setup_sheet(pdf: bool = True, images: bool = True) -> dict:
        """Run Mastercam's own setup-sheet report (configured template) without its dialog."""
        return await call("run_setup_sheet", {"pdf": pdf, "images": images}, timeout=LONG)

    @tool(read_only=True)
    async def read_nc_file(
        path: Annotated[str, Field(description="Absolute path of a posted NC file (.nc, .tap, .cnc, .eia, .mpf, ...)")],
        max_lines: Annotated[int, Field(ge=1, le=20000)] = 400,
        start_line: Annotated[int, Field(ge=1)] = 1,
    ) -> dict:
        """Read (part of) a posted NC program or other text output to verify it."""
        p = await run_sync(lambda: check_path(path, must_exist=True, extensions=nc_extensions()))

        def read() -> dict:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
            chunk = lines[start_line - 1 : start_line - 1 + max_lines]
            return {"path": str(p), "total_lines": len(lines), "start_line": start_line, "lines": chunk, "truncated": start_line - 1 + max_lines < len(lines)}

        return await run_sync(read)

    @tool(read_only=True, idempotent=True)
    async def knowledge(
        topic: Annotated[str | None, Field(description="Guide to read, e.g. 'workflow', 'holes', 'planes'. Omit for the master guide.")] = None,
        search: Annotated[str | None, Field(description="Words to find in every guide (all must appear on a line)")] = None,
    ) -> dict:
        """How to program Mastercam well with these tools: the master guide (default), one topic, or a search across
        all guides. Built from behaviour measured on Mastercam 2027."""
        if search:
            hits = knowledge_base.search(search)
            return {"search": search, "hits": hits, "topics": knowledge_base.topics()}
        try:
            text = knowledge_base.read(topic or "index")
        except KeyError:
            raise ToolError(f"UnknownTopic: '{topic}'. Topics: {', '.join(knowledge_base.topics())}") from None
        return {"topic": topic or "index", "text": text, "topics": knowledge_base.topics()}

    @tool(read_only=True)
    async def check_nc_file(
        path: Annotated[str, Field(description="Absolute path of a posted NC file")],
        travel_limits: Annotated[dict[str, list[float]] | None, Field(description='Machine travel in program coordinates, e.g. {"x": [-10, 10], "y": [-8, 8], "z": [-20, 0.5]}')] = None,
        stock_top_z: Annotated[float | None, Field(description="Top of the stock: rapids below it are flagged")] = None,
    ) -> dict:
        """Review posted G-code before it runs: F0 feeds, cutting with the spindle off, H/D numbers that do not match
        the tool, rapids into the stock zone, moves outside the machine travel, missing program end; plus each tool's
        Z range, feeds and speeds and the program extents. A review aid, not a simulation."""
        p = await run_sync(lambda: check_path(path, must_exist=True, extensions=nc_extensions()))
        text = await run_sync(lambda: p.read_text(encoding="utf-8", errors="replace"))
        result = nc_check.check_nc(text, travel_limits=travel_limits, stock_top_z=stock_top_z)
        result["path"] = str(p)
        return result

    @tool()
    async def run_job(
        part_path: Annotated[str, Field(description="CAD/part file to program")],
        output_dir: Annotated[str, Field(description="Folder for the .mcam, .nc and setup sheet")],
        job_name: Annotated[str | None, Field(description="Base name for outputs (default: part file name)")] = None,
        template_path: Annotated[str | None, Field(description="Template .mcam (machine, stock, maybe operations) to merge the part into")] = None,
        machine_definition: Annotated[str | None, Field(description="Machine definition to create a machine group from")] = None,
        stock: Annotated[Any, Field(description="'all_solids', 'all_entities', {'min':[x,y,z],'max':[x,y,z]}, or null to leave as is")] = "all_solids",
        operations_library: Annotated[str | None, Field(description="Operation library to import toolpaths from")] = None,
        operation_names: Annotated[list[str] | None, Field(description="Subset of library operations to import")] = None,
        import_geometry: Annotated[bool, Field(description="Import the library operations' geometry/chains with them (without it they cannot regenerate)")] = True,
        post: bool = True,
        setup_sheet: bool = True,
        programmer: str | None = None,
        notes: str | None = None,
        overwrite: Annotated[bool, Field(description="Replace an existing .mcam of the same name in output_dir")] = False,
    ) -> dict:
        """One-shot CAD-to-CAM: open part (optionally into a template), machine group, stock, import operations,
        regenerate, save .mcam, post .nc and write the setup/run sheet. Returns every artifact path and a step log.
        success is false (with error) when an operation fails to regenerate, posts no motion or the post is flagged;
        the files are still written so the problem can be inspected."""
        return await run_sync(
            lambda: workflows.run_job(
                get_bridge(),
                part_path=part_path,
                output_dir=output_dir,
                job_name=job_name,
                template_path=template_path,
                machine_definition=machine_definition,
                stock=stock,
                operations_library=operations_library,
                operation_names=operation_names,
                import_geometry=import_geometry,
                post=post,
                setup_sheet_html=setup_sheet,
                programmer=programmer,
                notes=notes,
                overwrite=overwrite,
            )
        )

    # ------------------------------------------------------------------ scripting (opt-in)
    if scripts_enabled():

        @tool(destructive=True)
        async def execute_csharp(
            code: Annotated[str, Field(description="C# script. Mastercam namespaces are imported. Use Print(x) for output; the last expression is returned.")],
            args: Annotated[Any, Field(description="Optional JSON passed to the script as `Args` (a JsonElement)")] = None,
            timeout_seconds: Annotated[float, Field(ge=1, le=3600)] = 300,
        ) -> dict:
            """Run C# inside Mastercam with the full NET-Hook API (Mastercam.IO, .Database, .Operations, .Support, ...).
            Use it for anything the other tools do not cover: creating geometry, chaining, building toolpaths, editing
            parameters. Runs on Mastercam's UI thread; keep scripts synchronous and short-running."""
            return await call("execute_csharp", {"code": code, "args": args}, timeout=timeout_seconds)

    @mcp.prompt()
    def program_part(part_path: str, machine: str = "the default mill", notes: str = "") -> str:
        """Step-by-step instructions for programming a part end to end."""
        return (
            f"Program the part {part_path} for {machine} in Mastercam.\n"
            "1. Check mastercam_status (launch_mastercam if needed), then open_file the part.\n"
            "2. Inspect it: get_part_info, screenshot, list_levels. Describe the features you see (outer profile, pockets, holes, faces).\n"
            "3. Ensure a machine group and stock (create_machine_group / set_stock).\n"
            "4. Plan the operations (face, rough, finish, drill, chamfer...) and the tools; explain the plan before creating anything.\n"
            "5. Create tools and operations (create_tool + create_facing/create_contour/create_pocket/create_drill/create_circle_mill/create_helix_bore, or "
            "import_operations from a library). Fix any that did not regenerate (see warning / mastercam_messages) with set_operation_parameters.\n"
            "6. Report get_cycle_time; save_file to a NEW .mcam; post_process; generate_setup_sheet; read_nc_file to sanity-check.\n"
            "7. Summarize what was produced and what must be verified in simulation before running.\n"
            + (f"Additional notes: {notes}\n" if notes else "")
        )

    if keep is not None:
        for name in {t for group in TOOL_GROUPS.values() for t in group} - keep:
            try:
                mcp.remove_tool(name)
            except Exception:  # not registered (execute_csharp when scripts are off)
                pass
    return mcp


@functools.cache
def _accepts_version() -> bool:
    import inspect

    try:
        return "version" in inspect.signature(MCPServer.__init__).parameters
    except (TypeError, ValueError):
        return False


def main() -> None:
    import argparse
    import sys

    parser = argparse.ArgumentParser(prog="mastercam-mcp", description="Mastercam MCP server (stdio by default, or HTTP).")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--pipe", help="Named pipe of the Mastercam bridge (default: mastercam_mcp or $MCAM_MCP_PIPE)")
    parser.add_argument("--allow-scripts", action="store_true", help="Expose execute_csharp (same as MCAM_MCP_ALLOW_SCRIPTS=1)")
    parser.add_argument("--check", action="store_true", help="Ping the bridge, print the result and exit")
    parser.add_argument("--tools", help="Tools to expose: all (default), core, or groups/tool names separated by commas "
                        f"({', '.join(TOOL_GROUPS)}). Same as MCAM_MCP_TOOLS.")
    parser.add_argument("--configure", metavar="CLIENTS", help="Register this server with MCP clients (comma separated): "
                        "claude-desktop, claude-code, cursor, vscode, windsurf, codex, gemini, lmstudio. Backs up each file.")
    parser.add_argument("--print-config", metavar="CLIENT", nargs="?", const="generic",
                        help="Print the config block for a client (default: the common mcpServers JSON) and exit")
    parser.add_argument("--http", action="store_true", help="Serve MCP over streamable HTTP instead of stdio")
    parser.add_argument("--host", default="127.0.0.1", help="HTTP address (default 127.0.0.1: this PC only)")
    parser.add_argument("--port", type=int, default=8765, help="HTTP port (default 8765); the endpoint is /mcp")
    ns = parser.parse_args()
    if ns.tools is not None:
        try:
            selected_tools(ns.tools)
        except ValueError as exc:
            raise SystemExit(str(exc))
        os.environ["MCAM_MCP_TOOLS"] = ns.tools
    if ns.pipe:
        os.environ["MCAM_MCP_PIPE"] = ns.pipe
    if ns.allow_scripts:
        os.environ["MCAM_MCP_ALLOW_SCRIPTS"] = "1"
    if ns.print_config or ns.configure:
        from . import clients

        env = {"MCAM_MCP_TOOLS": ns.tools} if ns.tools else None
        if ns.print_config:
            print(clients.snippet(ns.print_config, env))
            return
        failed = False
        for name in (c.strip().lower() for c in ns.configure.split(",") if c.strip()):
            try:
                print(clients.configure(name, env))
            except (ValueError, RuntimeError, OSError) as exc:
                failed = True
                print(f"{name}: {exc}", file=sys.stderr)
        raise SystemExit(1 if failed else 0)
    if ns.check:
        try:
            print(json.dumps(PipeBridge().call("ping", timeout=10), indent=2))
        except BridgeError as exc:
            raise SystemExit(f"Bridge not reachable: {exc}")
        return
    try:
        server = create_server()
    except ValueError as exc:  # bad MCAM_MCP_TOOLS
        raise SystemExit(str(exc))
    if ns.http:
        if ns.host not in ("127.0.0.1", "localhost", "::1"):
            print(f"WARNING: serving on {ns.host}: anyone who can reach this port can drive Mastercam. There is no "
                  "authentication; use a firewall or a tunnel you control.", file=sys.stderr)
        print(f"Mastercam MCP on http://{ns.host}:{ns.port}/mcp", file=sys.stderr)
        from mcp.server.transport_security import TransportSecuritySettings

        hosts = [f"{h}:{ns.port}" for h in ("127.0.0.1", "localhost", "[::1]")]
        if ns.host not in ("127.0.0.1", "localhost", "::1"):
            hosts.append(f"{ns.host}:{ns.port}")
        # Rejects requests whose Host header is not this server (DNS rebinding from a web page) and any browser Origin.
        security = TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts, allowed_origins=[])
        server.run("streamable-http", host=ns.host, port=ns.port, transport_security=security)
    else:
        server.run("stdio")


if __name__ == "__main__":
    main()
