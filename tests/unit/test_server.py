"""MCP server + workflows against an in-memory fake Mastercam."""

import json

import anyio
import pytest

from mastercam_mcp import security, workflows
from mastercam_mcp.server import create_server
from tests.unit.fakes import FakeMastercam


@pytest.fixture
def fake(tmp_path):
    return FakeMastercam(tmp_path)


def run(coro_fn, *args):
    return anyio.run(coro_fn, *args)


def structured(result):
    """Normalize a call_tool result to Python data (mcp 1.x returns tuples/lists, 2.x a CallToolResult)."""
    if hasattr(result, "structured_content") and result.structured_content is not None:
        data = result.structured_content
        return data.get("result", data) if isinstance(data, dict) and set(data) == {"result"} else data
    content = result.content if hasattr(result, "content") else result
    if isinstance(content, tuple):
        content = content[0]
    text = content[0].text
    return json.loads(text)


def is_error(result):
    return bool(getattr(result, "is_error", False) or getattr(result, "isError", False))


async def _call(server, name, args):
    try:
        return await server.call_tool(name, args)
    except Exception as exc:  # some mcp versions raise ToolError instead of returning is_error
        return exc


def test_tool_list(fake, monkeypatch):
    monkeypatch.delenv("MCAM_MCP_ALLOW_SCRIPTS", raising=False)
    server = create_server(fake)
    names = {t.name for t in run(server.list_tools)}
    for required in [
        "mastercam_status", "launch_mastercam", "open_file", "save_file", "screenshot", "get_part_info",
        "list_machine_groups", "create_machine_group", "set_stock", "list_operations", "import_operations",
        "regenerate_operations", "post_process", "generate_setup_sheet", "run_job", "read_nc_file",
    ]:
        assert required in names
    assert "execute_csharp" not in names


def test_execute_csharp_opt_in(fake, monkeypatch):
    monkeypatch.setenv("MCAM_MCP_ALLOW_SCRIPTS", "1")
    server = create_server(fake)
    assert "execute_csharp" in {t.name for t in run(server.list_tools)}
    out = structured(run(_call, server, "execute_csharp", {"code": "Print(\"hi\"); 42"}))
    assert out["return_value"] == 42
    assert "scripts_warning" not in structured(run(_call, server, "mastercam_status", {}))
    ping = fake.cmd_ping
    fake.cmd_ping = lambda: {**ping(), "scripts_enabled": False}
    assert "MCAM_MCP_ALLOW_SCRIPTS=1" in structured(run(_call, server, "mastercam_status", {}))["scripts_warning"]


def test_open_file_validates_paths(fake, tmp_path, monkeypatch):
    monkeypatch.delenv("MCAM_MCP_ALLOWED_DIRS", raising=False)
    server = create_server(fake)
    part = tmp_path / "bracket.sldprt"
    part.write_bytes(b"x")

    ok = run(_call, server, "open_file", {"path": str(part)})
    assert structured(ok)["opened"] == str(part)

    for bad in ["relative.sldprt", str(tmp_path / "missing.sldprt"), str(tmp_path / "evil.exe")]:
        res = run(_call, server, "open_file", {"path": bad})
        assert isinstance(res, Exception) or is_error(res), bad


def test_allowed_dirs_policy(tmp_path, monkeypatch):
    inside = tmp_path / "jobs"
    inside.mkdir()
    monkeypatch.setenv("MCAM_MCP_ALLOWED_DIRS", str(inside))
    assert security.check_path(inside / "a.nc") == (inside / "a.nc").resolve()
    with pytest.raises(security.PathPolicyError):
        security.check_path(tmp_path / "outside.nc")
    with pytest.raises(security.PathPolicyError):
        security.check_path(inside / ".." / "escape.nc")


def test_bridge_errors_become_tool_errors(fake):
    from mastercam_mcp.bridge import BridgeError

    fake.fail["list_operations"] = BridgeError("NoFile", "nothing open")
    server = create_server(fake)
    res = run(_call, server, "list_operations", {})
    assert isinstance(res, Exception) or is_error(res)
    assert "nothing open" in str(res if isinstance(res, Exception) else res.content[0].text)


def test_screenshot_returns_image(fake):
    server = create_server(fake)
    res = run(_call, server, "screenshot", {})
    content = res.content if hasattr(res, "content") else res
    if isinstance(content, tuple):
        content = content[0]
    assert content[0].type == "image"
    mime = content[0].mime_type if hasattr(content[0], "mime_type") else content[0].mimeType
    assert mime == "image/png"
    run(_call, server, "screenshot", {"view": "iso"})
    assert fake.calls[-1] == ("screenshot", {"fit": True, "view": "iso"})


def test_run_job_end_to_end(fake, tmp_path, monkeypatch):
    monkeypatch.delenv("MCAM_MCP_ALLOWED_DIRS", raising=False)
    part = tmp_path / "Bracket.sldprt"
    part.write_bytes(b"x")
    lib = tmp_path / "ops.mcam-operations"
    lib.write_bytes(b"x")
    out = tmp_path / "out"

    result = workflows.run_job(
        fake, part_path=str(part), output_dir=str(out), operations_library=str(lib), operation_names=["Face", "Profile"]
    )
    assert result["success"], result
    art = result["artifacts"]
    assert art["mcam"].endswith("Bracket.mcam") and (out / "Bracket.mcam").exists()
    assert len(art["nc_files"]) == 1 and art["nc_files"][0].endswith(".NC")
    sheet = (out / "Bracket_setup.html").read_text(encoding="utf-8")
    assert "Run sheet" in sheet and "Profile" in sheet and "T1" in sheet and "data:image/png;base64" in sheet
    assert art["estimated_cycle_seconds"] == 180.0
    commands = [c for c, _ in fake.calls]
    assert commands.index("create_machine_group") < commands.index("import_operations") < commands.index("regenerate_operations")
    assert commands.index("save_file") < commands.index("post_operations")


def test_run_job_reports_failing_step(fake, tmp_path):
    from mastercam_mcp.bridge import BridgeError

    part = tmp_path / "p.step"
    part.write_bytes(b"x")
    fake.fail["open_file"] = BridgeError("OpenFailed", "unsupported version")
    result = workflows.run_job(fake, part_path=str(part), output_dir=str(tmp_path / "o"))
    assert not result["success"]
    assert result["steps"][-1] == {"step": "open part", "ok": False, "error": "OpenFailed: unsupported version"}


def test_read_nc_file(fake, tmp_path):
    nc = tmp_path / "a.nc"
    nc.write_text("\n".join(f"N{i}" for i in range(1, 101)))
    server = create_server(fake)
    data = structured(run(_call, server, "read_nc_file", {"path": str(nc), "start_line": 11, "max_lines": 5}))
    assert data["lines"] == ["N11", "N12", "N13", "N14", "N15"] and data["truncated"] and data["total_lines"] == 100


def test_create_toolpaths_forward_structured_args(fake):
    server = create_server(fake)

    async def go():
        tool = structured(await _call(server, "create_tool", {"type": "flat_endmill", "diameter": 0.5, "number": 3, "rpm": 8000}))
        assert tool["number"] == 3
        op = structured(await _call(server, "create_contour", {
            "tool_number": 3, "depth": -0.25, "chain": {"level": 2}, "comp_side": "left",
            "depth_cuts": {"max_rough_step": 0.1}, "linking": {"clearance": 1.0},
        }))
        assert op["args"]["chain"] == {"level": 2} and op["args"]["linking"] == {"clearance": 1.0}
        assert "leave_stock" not in op["args"]  # unset optionals are not sent
        bad = await _call(server, "create_drill", {"tool_number": 1, "depth": -1})
        assert isinstance(bad, Exception) or is_error(bad)
        ok = structured(await _call(server, "create_drill", {"tool_number": 1, "depth": -1, "arc_diameter": 0.25, "cycle": "peck", "peck": 0.1}))
        assert ok["type"] == "Drill" and ok["args"]["arc_diameter"] == 0.25

    run(go)


def test_hole_tools_forward_patterns_plane_and_coolant(fake):
    server = create_server(fake)
    bolt = {"diameter": 2.75, "count": 4, "start_angle": 45}

    async def go():
        for name, extra in (("create_drill", {}), ("create_circle_mill", {"circle_diameter": 0.5}), ("create_helix_bore", {"circle_diameter": 0.5, "finish": False})):
            args = {"tool_number": 1, "depth": -1, "bolt_circle": bolt, "plane": "front", "coolant": "flood", **extra}
            sent = structured(await _call(server, name, args))["args"]
            for key, value in args.items():
                assert sent[key] == value, (name, key)
            missing = await _call(server, name, {"tool_number": 1, "depth": -1, **extra})
            assert isinstance(missing, Exception) or is_error(missing), name

    run(go)


def test_chain_tools_forward_plane_and_depth(fake):
    server = create_server(fake)

    async def go():
        for name in ("create_contour", "create_pocket", "create_facing"):
            chain = {"level": 5, "depth": -1.0}
            sent = structured(await _call(server, name, {"tool_number": 1, "depth": -1.25, "chain": chain, "plane": "front"}))["args"]
            assert sent["chain"] == chain and sent["plane"] == "front"

    run(go)


def test_save_as_keeps_existing_files_by_default(fake, tmp_path, monkeypatch):
    monkeypatch.delenv("MCAM_MCP_ALLOWED_DIRS", raising=False)
    server = create_server(fake)
    path = tmp_path / "job.mcam"
    path.write_bytes(b"the user's file")
    res = run(_call, server, "save_file", {"path": str(path)})
    assert isinstance(res, Exception) or is_error(res)
    assert path.read_bytes() == b"the user's file"
    run(_call, server, "save_file", {"path": str(path), "overwrite": True})
    assert path.read_bytes() == b"MCAM"


def test_run_job_keeps_existing_mcam_by_default(fake, tmp_path, monkeypatch):
    monkeypatch.delenv("MCAM_MCP_ALLOWED_DIRS", raising=False)
    part = tmp_path / "p.step"
    part.write_bytes(b"x")
    out = tmp_path / "o"
    out.mkdir()
    (out / "p.mcam").write_bytes(b"the user's file")
    result = workflows.run_job(fake, part_path=str(part), output_dir=str(out))
    assert not result["success"] and "FileExists" in result["error"] and not fake.calls
    assert workflows.run_job(fake, part_path=str(part), output_dir=str(out), overwrite=True)["success"]


def test_version_warning():
    from mastercam_mcp import __version__
    from mastercam_mcp.server import version_warning

    same = __version__.replace("rc", "-rc")
    assert version_warning(same) is None and version_warning(same + "+abc123") is None
    assert "1.0.0-rc1" in version_warning("1.0.0-rc1")
    assert version_warning(None)


def test_post_errors_are_flagged(fake, tmp_path, monkeypatch):
    monkeypatch.delenv("MCAM_MCP_ALLOWED_DIRS", raising=False)
    post = fake.cmd_post_operations
    dialog = {"title": "MP Post Processor", "text": "Errors were detected during posting!  Do you want to view the messages?", "action": "clicked No"}
    fake.cmd_post_operations = lambda **kw: {**post(**kw), "mastercam_messages": [dialog]}
    fake.file = str(tmp_path / "a.mcam")
    out = structured(run(_call, create_server(fake), "post_process", {"output_dir": str(tmp_path)}))
    assert out["post_errors"] is True and "Do not run" in out["warning"]

    part, lib = tmp_path / "p.step", tmp_path / "ops.mcam-operations"
    part.write_bytes(b"x")
    lib.write_bytes(b"x")
    job = workflows.run_job(fake, part_path=str(part), output_dir=str(tmp_path / "o"), operations_library=str(lib))
    assert job["artifacts"]["post_errors"] is True
    assert any("Do not run" in s.get("warning", "") for s in job["steps"])
    assert "post_errors" not in workflows.flag_post_errors({"files": []})


def test_post_log_errors_are_shown(fake, tmp_path, monkeypatch):
    monkeypatch.delenv("MCAM_MCP_ALLOWED_DIRS", raising=False)
    post = fake.cmd_post_operations
    reason = "RUN TIME -OPID(10)- Only single-axis rotation is allowed!  Angles may be incorrect."
    fake.cmd_post_operations = lambda **kw: {**post(**kw), "post_messages": [reason]}
    fake.file = str(tmp_path / "a.mcam")
    out = structured(run(_call, create_server(fake), "post_process", {"output_dir": str(tmp_path)}))
    assert out["post_errors"] is True and "OPID(10)" in out["warning"] and "Do not run" in out["warning"]

    # Informational log lines alone do not flag the post.
    assert "post_errors" not in workflows.flag_post_errors({"files": [], "post_messages": ["Using output units: inch"]})
    many = workflows.flag_post_errors({"post_messages": [f"RUN TIME -OPID({i})- x" for i in range(12)]})
    assert "+2 more" in many["warning"]


def test_new_safety_args_are_forwarded(fake, tmp_path, monkeypatch):
    monkeypatch.delenv("MCAM_MCP_ALLOWED_DIRS", raising=False)
    echo = lambda name: (lambda **kw: {"command": name, "args": kw})
    for name in ("export_file", "update_plane"):
        setattr(fake, "cmd_" + name, echo(name))
    server = create_server(fake)

    async def go():
        tool = structured(await _call(server, "create_tool", {"type": "chamfer_mill", "diameter": 0.5, "tip_diameter": 0.02}))
        assert tool["tip_diameter"] == 0.02
        sent = structured(await _call(server, "export_file", {"path": str(tmp_path / "a.step")}))["args"]
        assert sent["visible_only"] is True and "levels" not in sent
        sent = structured(await _call(server, "export_file", {"path": str(tmp_path / "a.step"), "levels": [1, 3]}))["args"]
        assert sent["levels"] == [1, 3]
        sent = structured(await _call(server, "update_plane", {"name": "FRONT G55", "work_offset": 1}))["args"]
        assert sent["update_operations"] is True
        sent = structured(await _call(server, "update_plane", {"name": "FRONT G55", "work_offset": 1, "update_operations": False}))["args"]
        assert sent["update_operations"] is False
        bad = await _call(server, "create_tool", {"type": "chamfer_mill", "diameter": 0.5, "tip_diameter": -1})
        assert isinstance(bad, Exception) or is_error(bad)

    run(go)


def test_model_tools_forward_args(fake):
    echo = lambda name: (lambda **kw: {"command": name, "args": kw})
    for name in ("get_state", "create_geometry", "create_plane", "set_planes", "move_operations", "copy_operations", "create_toolpath_group"):
        setattr(fake, "cmd_" + name, echo(name))
    server = create_server(fake)

    async def go():
        shapes = [{"type": "rectangle", "corner": [0, 0], "width": 3, "height": 2, "corner_radius": 0.25}]
        g = structured(await _call(server, "create_geometry", {"entities": shapes, "plane": "front", "z": -1, "level": 5}))
        assert g["args"] == {"entities": shapes, "plane": "front", "z": -1, "level": 5}
        p = structured(await _call(server, "create_plane", {"name": "B90", "base": "right", "work_offset": 1, "set": ["wcs", "tool_plane"]}))
        assert p["args"]["work_offset"] == 1 and p["args"]["set"] == ["wcs", "tool_plane"] and "origin" not in p["args"]
        assert structured(await _call(server, "set_planes", {"all": "top"}))["args"] == {"all": "top"}
        assert structured(await _call(server, "move_operations", {"ids": [3], "after": 1}))["args"] == {"ids": [3], "after": 1}
        for bad in ({"ids": [3]}, {"ids": [3], "after": 1, "group_id": 2}):
            r = await _call(server, "move_operations", bad)
            assert isinstance(r, Exception) or is_error(r)
        names = {t.name for t in await server.list_tools()}
        assert {"get_state", "create_geometry", "delete_geometry", "set_level", "list_planes", "create_plane", "update_plane",
                "set_planes", "create_toolpath_group", "set_active_group", "move_operations", "copy_operations", "operation_stats"} <= names

    run(go)


def test_file_tools_only_touch_their_own_file_types(fake, tmp_path, monkeypatch):
    monkeypatch.delenv("MCAM_MCP_ALLOWED_DIRS", raising=False)
    monkeypatch.delenv("MCAM_MCP_NC_EXTENSIONS", raising=False)
    server = create_server(fake)
    secret = tmp_path / "auth.json"
    secret.write_text('{"token": "x"}')
    nc = tmp_path / "O1000.nc"
    nc.write_text("%\nO1000\nG0 X0 Y0\nM30\n%\n")
    for tool, args in [
        ("read_nc_file", {"path": str(secret)}),
        ("check_nc_file", {"path": str(secret)}),
        ("save_file", {"path": str(tmp_path / "run.bat")}),
        ("screenshot", {"save_to": str(tmp_path / "x.exe")}),
        ("export_file", {"path": str(tmp_path / "x.ps1")}),
    ]:
        res = run(_call, server, tool, args)
        assert isinstance(res, Exception) or is_error(res), tool
    assert "O1000" in str(structured(run(_call, server, "read_nc_file", {"path": str(nc)})))
    monkeypatch.setenv("MCAM_MCP_NC_EXTENSIONS", "json")
    assert not is_error(run(_call, server, "read_nc_file", {"path": str(secret)}))


def test_post_errors_job_is_not_a_success(fake, tmp_path, monkeypatch):
    monkeypatch.delenv("MCAM_MCP_ALLOWED_DIRS", raising=False)
    post = fake.cmd_post_operations
    fake.cmd_post_operations = lambda **kw: {**post(**kw), "unreachable_planes": [{"plane": "Top"}], "warning": "unreachable"}
    part, lib = tmp_path / "p.step", tmp_path / "ops.mcam-operations"
    part.write_bytes(b"x")
    lib.write_bytes(b"x")
    job = workflows.run_job(fake, part_path=str(part), output_dir=str(tmp_path / "o"), operations_library=str(lib))
    assert job["success"] is False and "post_errors" in job["error"] and job["artifacts"]["post_errors"] is True
    assert job["artifacts"]["mcam"] and job["artifacts"]["nc_files"]  # still written, for inspection


def test_run_job_imports_geometry_and_fails_on_regen_errors(fake, tmp_path, monkeypatch):
    monkeypatch.delenv("MCAM_MCP_ALLOWED_DIRS", raising=False)
    part, lib = tmp_path / "p.step", tmp_path / "ops.mcam-operations"
    part.write_bytes(b"x")
    lib.write_bytes(b"x")
    ok = workflows.run_job(fake, part_path=str(part), output_dir=str(tmp_path / "a"), operations_library=str(lib))
    imports = [args for name, args in fake.calls if name == "import_operations"]
    assert ok["success"] and imports[-1]["import_geometry"] is True

    regen = fake.cmd_regenerate_operations
    fake.cmd_regenerate_operations = lambda **kw: {**regen(**kw), "errors": [{"id": 1, "name": "Face"}]}
    bad = workflows.run_job(fake, part_path=str(part), output_dir=str(tmp_path / "b"), operations_library=str(lib), import_geometry=False)
    imports = [args for name, args in fake.calls if name == "import_operations"]
    assert imports[-1]["import_geometry"] is False
    assert bad["success"] is False and "failed to regenerate" in bad["error"] and bad["artifacts"]["regenerate_errors"]


def test_tooldb_reads_tools_and_holder_libraries(tmp_path):
    import sqlite3
    from mastercam_mcp import tooldb

    db = tmp_path / "lib.tooldb"
    con = sqlite3.connect(db)
    con.executescript("""
        create table TlTool (ID blob, ToolNumber int);
        create table TlToolMill (ID blob, MCToolType int, OverallDiameter real, OverallLength real, ShoulderLength real,
            CuttingDepth real, FluteCount int, LengthOffsetNum int, DiameterOffsetNum int, TlOpParamsID blob);
        create table TlAssemblyItem (ID blob, Name text, Description text, IsMetric int);
        create table TlToolEndmill (ID blob, CornerRadius real, TaperAngle real);
        create table TlToolDrill (ID blob, TipAngle real, CornerRadius real);
        create table TlOpParams (ID blob, SpindleSpeed real, FeedRate real, PlungeRate real, RetractRate real);
    """)
    con.execute("insert into TlTool values (x'01', 5)")
    con.execute("insert into TlToolMill values (x'01', 12, .5, 2, 1.5, .5, 4, 5, 5, x'aa')")
    con.execute("insert into TlAssemblyItem values (x'01', '1/2 CHAMFER MILL', '', 0)")
    con.execute("insert into TlToolEndmill values (x'01', 0, 45)")
    con.execute("insert into TlOpParams values (x'aa', 8000, 40, 15, 40)")
    con.execute("insert into TlTool values (x'02', 7)")
    con.execute("insert into TlToolMill values (x'02', 3, .201, 3, 2, 1.5, 2, 7, 7, null)")
    con.execute("insert into TlAssemblyItem values (x'02', '#7 DRILL', '', 0)")
    con.execute("insert into TlToolDrill values (x'02', 118, 0)")
    con.commit()
    con.close()

    tools = tooldb.read_tools(db)
    assert [t["number"] for t in tools] == [5, 7]
    chamfer, drill = tools
    assert chamfer["type"] == "chamfer_mill" and chamfer["tip_angle"] == 90 and chamfer["rpm"] == 8000
    assert drill["type"] == "drill" and drill["is_drill"] and drill["tip_angle"] == 118 and drill["rpm"] is None

    empty = tmp_path / "holders.tooldb"
    con = sqlite3.connect(empty)
    con.executescript("create table TlTool (ID blob, ToolNumber int);"
                      "create table TlToolMill (ID blob, MCToolType int, OverallDiameter real, OverallLength real, ShoulderLength real,"
                      " CuttingDepth real, FluteCount int, LengthOffsetNum int, DiameterOffsetNum int, TlOpParamsID blob);"
                      "create table TlAssemblyItem (ID blob, Name text, Description text, IsMetric int);"
                      "create table TlToolEndmill (ID blob, CornerRadius real, TaperAngle real);"
                      "create table TlToolDrill (ID blob, TipAngle real, CornerRadius real);"
                      "create table TlOpParams (ID blob, SpindleSpeed real, FeedRate real, PlungeRate real, RetractRate real);")
    con.close()
    assert tooldb.read_tools(empty) == []

    bad = tmp_path / "bad.tooldb"
    bad.write_bytes(b"not a database")
    try:
        tooldb.read_tools(bad)
    except ValueError:
        pass
    else:
        raise AssertionError("a corrupt library must raise")


def test_solid_tools_forward_args(fake):
    echo = lambda name: (lambda **kw: {"command": name, "args": kw})
    for name in ("create_solid", "fillet_solid", "chamfer_solid", "boolean_solids", "list_solids"):
        setattr(fake, "cmd_" + name, echo(name))
    server = create_server(fake)

    async def go():
        e = structured(await _call(server, "create_solid", {"type": "extrude", "entity_ids": [1, 2, 3, 4], "operation": "cut",
                                                             "distance": -0.5, "draft_angle": -10}))
        assert e["args"] == {"type": "extrude", "entity_ids": [1, 2, 3, 4], "operation": "cut", "distance": -0.5, "draft_angle": -10}
        r = structured(await _call(server, "create_solid", {"type": "revolve", "entity_ids": [5, 6, 7], "plane": "front",
                                                             "axis": {"from": [0, 0, -1], "to": [0, 0, 1]}}))
        assert r["args"]["axis"] == {"from": [0, 0, -1], "to": [0, 0, 1]} and r["args"]["plane"] == "front" and r["args"]["operation"] == "new"
        for bad in ({"type": "extrude", "entity_ids": [1]}, {"type": "revolve", "entity_ids": [1]}):
            res = await _call(server, "create_solid", bad)
            assert isinstance(res, Exception) or is_error(res)
        f = structured(await _call(server, "fillet_solid", {"radius": 0.125, "faces": [386]}))
        assert f["args"] == {"radius": 0.125, "faces": [386], "propagate": True}
        res = await _call(server, "fillet_solid", {"radius": 0.125})
        assert isinstance(res, Exception) or is_error(res)
        assert structured(await _call(server, "list_solids", {"normal": [0, 0, 1]}))["args"] == {"normal": [0, 0, 1], "boundaries": True, "edges": False}
        b = structured(await _call(server, "boolean_solids", {"operation": "remove", "target": 14, "tools": [20]}))
        assert b["args"] == {"operation": "remove", "target": 14, "tools": [20]}

    run(go)


def test_regenerate_waits_for_mastercam_and_reports_ops_left_dirty(fake, tmp_path, monkeypatch):
    fake.ops = [
        {"id": 1, "name": "FACE", "dirty": True},
        {"id": 2, "name": "ROUGH", "dirty": False},
        {"id": 3, "name": "FINISH", "dirty": True, "broken": True},
    ]
    r = workflows.regenerate(fake, stall=0, poll=0)
    assert r["regenerated"] == [1, 2] and r["still_dirty"] == [3]
    assert r["errors"] == [{"id": 3, "name": "FINISH", "error": "still dirty after regenerating (see Mastercam's messages)"}]
    assert [c for c, _ in fake.calls][:2] == ["regenerate_operations", "operation_status"]
    # the dialog Mastercam raised in the background is reported, and the watcher is told to stop at the end
    assert [m["text"] for m in r["mastercam_messages"]] == ["Toolpath regeneration failed: FINISH"]
    assert fake.calls[-1] == ("operation_status", {"finish": True})

    # post_process regenerates dirty operations with Mastercam's command before posting
    monkeypatch.delenv("MCAM_MCP_ALLOWED_DIRS", raising=False)
    fake.ops[2].pop("broken")
    fake.file = str(tmp_path / "a.mcam")
    fake.calls.clear()
    out = structured(run(_call, create_server(fake), "post_process", {"output_dir": str(tmp_path)}))
    commands = [c for c, _ in fake.calls]
    assert out["files"] and commands.index("regenerate_operations") < commands.index("post_operations")
    assert fake.calls[0][1] == {"only_dirty": True} and not fake.ops[2]["dirty"]


def test_editing_a_2d_operation_regenerates_in_the_call_and_3d_ones_are_refused(fake):
    fake.ops = [
        {"id": 1, "name": "CONTOUR", "dirty": False, "type": "Contour"},
        {"id": 2, "name": "FINISH DOME", "dirty": False, "type": "HighSpeed3D"},
    ]
    server = create_server(fake)
    r = structured(run(_call, server, "set_operation_parameters", {"id": 1, "parameters": {"Linking.Depth": -0.5}}))
    assert r["regenerated"] and "regenerate_operations" not in [c for c, _ in fake.calls]

    res = run(_call, server, "set_operation_parameters", {"id": 2, "parameters": {"StepDown": 0.01}})
    assert isinstance(res, Exception) or is_error(res)
    assert "regenerate_operations" not in [c for c, _ in fake.calls]


def test_regenerate_reports_a_failed_2d_operation_at_once_and_stops_waiting_after_a_failure_box(fake):
    # A contour whose chain was deleted: the add-in's direct regenerate fails it in the call; nothing waits for it.
    fake.ops = [
        {"id": 1, "name": "FACE", "dirty": False, "type": "Facing"},
        {"id": 2, "name": "RING CONTOUR", "dirty": False, "type": "Contour", "broken": True},
    ]
    r = workflows.regenerate(fake, [2], stall=900, poll=0)
    assert r["regenerated"] == [] and r["still_dirty"] == [2] and r["errors"][0]["id"] == 2
    assert [c for c, _ in fake.calls].count("operation_status") == 1  # only the final 'finish' call

    # A 3D operation Mastercam fails in the background: once its failure box is in, a short quiet spell ends the wait.
    fake.ops = [{"id": 1, "name": "FINISH DOME", "dirty": False, "type": "HighSpeed3D", "broken": True}]
    r = workflows.regenerate(fake, [1], stall=900, failed_stall=0, poll=0)
    assert r["still_dirty"] == [1] and r["seconds"] < 60
    assert [m["text"] for m in r["mastercam_messages"]] == ["Toolpath regeneration failed: FINISH DOME"]


def test_regenerate_waits_for_rest_material_operations_their_sources_make_dirty(fake):
    # 08's layout: FINISH DOME and FINISH POCKET use the roughing ops as rest-material sources.
    def ops():
        return [
            {"id": 1, "name": "ROUGH", "dirty": False, "type": "HighSpeed3D"},
            {"id": 2, "name": "CONTOUR OD", "dirty": False, "type": "Contour"},
            {"id": 3, "name": "FINISH DOME", "dirty": False, "type": "HighSpeed3D", "rest_of": [1, 2]},
            {"id": 4, "name": "FINISH POCKET", "dirty": False, "type": "HighSpeed3D", "rest_of": [1, 2, 3]},
        ]

    # Without the add-in marking them, one pass leaves the dependents dirty; the server sees that and says so.
    fake.ops, fake.regen_misses_dependents = ops(), True
    r = workflows.regenerate(fake, [1], stall=0, poll=0)
    assert r["regenerated"] == [1] and r["still_dirty"] == [3, 4]

    # With them in the same pass, everything comes clean and the dependents are reported.
    fake.ops, fake.regen_misses_dependents = ops(), False
    r = workflows.regenerate(fake, [1], stall=0, poll=0)
    assert r["regenerated"] == [1] and r["also_regenerated"] == [3, 4] and not r["still_dirty"]

    # Editing the 2D source regenerates it in the call; the server then regenerates the ops that use it.
    fake.ops = ops()
    r = structured(run(_call, create_server(fake), "set_operation_parameters", {"id": 2, "parameters": {"DepthCuts.MaxRoughStep": 0.25}}))
    assert r["regenerated"] and r["also_regenerated"] == [3, 4] and not any(o["dirty"] for o in fake.ops)
