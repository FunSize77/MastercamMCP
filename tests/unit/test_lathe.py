"""Lathe support that runs without Mastercam: lathe tool libraries, and the lathe tools' argument handling."""

import sqlite3

from mastercam_mcp import tooldb

# The lathe tables of a Mastercam 2027 .tooldb, cut down to the columns the reader uses.
LATHE_SCHEMA = """
    create table TlTool (ID blob, ToolNumber int);
    create table TlAssemblyItem (ID blob, Name text, Description text, IsMetric int);
    create table TlToolLathe (ID blob, HolderID blob, InsertID blob);
    create table TlHolderLathe (ID blob, AnsiShapeCode text, LeftHandTool int);
    create table TlHolderLatheTurning (ID blob);
    create table TlHolderLatheBoring (ID blob);
    create table TlHolderLatheGrooving (ID blob);
    create table TlHolderLatheThreading (ID blob);
    create table TlHolderLatheDrill (ID blob);
    create table TlInsert (ID blob, AnsiShapeCode text, Width real, CornerRadius real);
    create table TlInsertLatheDrill (ID blob, Diameter real);
"""


def lathe_library(path, metric=False):
    con = sqlite3.connect(path)
    con.executescript(LATHE_SCHEMA)
    # Tool 1: OD rough, right hand, 80 degree diamond (C) insert, .031 nose radius.
    con.execute("insert into TlTool values (x'01', 1)")
    con.execute("insert into TlAssemblyItem values (x'01', 'OD ROUGH RIGHT - 80 DEG.', '', ?)", (int(metric),))
    con.execute("insert into TlToolLathe values (x'01', x'a1', x'b1')")
    con.execute("insert into TlHolderLathe values (x'a1', '76', 0)")
    con.execute("insert into TlHolderLatheTurning values (x'a1')")
    con.execute("insert into TlInsert values (x'b1', '0', 0, .031)")
    # Tool 41: OD groove, .125 wide.
    con.execute("insert into TlTool values (x'02', 41)")
    con.execute("insert into TlAssemblyItem values (x'02', 'OD GROOVE CENTER - NARROW', '', ?)", (int(metric),))
    con.execute("insert into TlToolLathe values (x'02', x'a2', x'b2')")
    con.execute("insert into TlHolderLathe values (x'a2', '83', 0)")
    con.execute("insert into TlHolderLatheGrooving values (x'a2')")
    con.execute("insert into TlInsert values (x'b2', '110', .125, .008)")
    # Tool 121: a .125 drill, left on purpose to check the hand flag.
    con.execute("insert into TlTool values (x'03', 121)")
    con.execute("insert into TlAssemblyItem values (x'03', 'DRILL .125 DIA.', '', ?)", (int(metric),))
    con.execute("insert into TlToolLathe values (x'03', x'a3', x'b3')")
    con.execute("insert into TlHolderLathe values (x'a3', '', 1)")
    con.execute("insert into TlHolderLatheDrill values (x'a3')")
    con.execute("insert into TlInsertLatheDrill values (x'b3', .125)")
    con.commit()
    con.close()


def test_tooldb_reads_lathe_tools(tmp_path):
    db = tmp_path / "Lathe_Inch.tooldb"
    lathe_library(db)
    tools = tooldb.read_tools(db)
    assert [(t["number"], t["kind"], t["hand"]) for t in tools] == [(1, "turning", "right"), (41, "groove", "right"), (121, "drill", "left")]
    rough, groove, drill = tools
    assert rough["type"] == "lathe" and rough["name"] == "OD ROUGH RIGHT - 80 DEG." and rough["nose_radius"] == .031
    assert rough["insert_shape"] == "76" and not rough["metric"]
    assert groove["width"] == .125
    assert drill["diameter"] == .125


def test_tooldb_lathe_library_marks_metric(tmp_path):
    db = tmp_path / "lathe_mm.tooldb"
    lathe_library(db, metric=True)
    assert all(t["metric"] for t in tooldb.read_tools(db))


def test_default_lathe_library_by_units(tmp_path):
    tools = tmp_path / "lathe" / "Tools"
    tools.mkdir(parents=True)
    (tools / "Lathe_Inch.Tooldb").write_bytes(b"")
    (tools / "lathe_mm.tooldb").write_bytes(b"")
    assert tooldb.default_lathe_library(tmp_path, metric=False) == tools / "Lathe_Inch.Tooldb"
    assert tooldb.default_lathe_library(tmp_path, metric=True) == tools / "lathe_mm.tooldb"


def test_default_lathe_library_missing(tmp_path):
    assert tooldb.default_lathe_library(tmp_path, metric=False) is None


# ---------------------------------------------------------------------------- MCP tools (against the fake Mastercam)
import anyio  # noqa: E402
import pytest  # noqa: E402

from mastercam_mcp.server import create_server  # noqa: E402
from tests.unit.fakes import FakeMastercam  # noqa: E402
from tests.unit.test_server import _call, is_error, structured  # noqa: E402


@pytest.fixture
def server(tmp_path):
    fake = FakeMastercam(tmp_path)
    return create_server(fake), fake


def call(server, name, args):
    return anyio.run(_call, server, name, args)


def failed(result):
    return isinstance(result, Exception) or is_error(result)


def test_add_lathe_tool_forwards_args(server):
    srv, fake = server
    r = structured(call(srv, "add_lathe_tool", {"number": 21, "as_number": 3}))
    assert fake.calls[-1] == ("add_lathe_tool", {"number": 21, "as_number": 3})
    assert r["number"] == 3


def test_add_lathe_tool_needs_number_or_name(server):
    srv, fake = server
    assert failed(call(srv, "add_lathe_tool", {"library": "C:/x.tooldb"}))
    assert not any(c[0] == "add_lathe_tool" for c in fake.calls)


def test_add_lathe_tool_is_in_the_lathe_group():
    from mastercam_mcp.server import TOOL_GROUPS
    assert "add_lathe_tool" in TOOL_GROUPS["lathe"]


def test_set_lathe_stock_forwards_diameters(server):
    srv, fake = server
    r = structured(call(srv, "set_lathe_stock", {"od": 2.0, "length": 3.55, "z_face": 0.05}))
    assert fake.calls[-1] == ("set_lathe_stock", {"od": 2.0, "length": 3.55, "z_face": 0.05})
    assert r["od"] == 2.0


def test_set_lathe_stock_rejects_bad_sizes(server):
    srv, fake = server
    for bad in ({"od": 0, "length": 1}, {"od": 2, "length": 0}, {"od": 2, "length": 1, "id": 2}, {"od": 2, "length": 1, "id": 2.5}):
        assert failed(call(srv, "set_lathe_stock", bad)), bad
    assert not any(c[0] == "set_lathe_stock" for c in fake.calls)


def test_create_lathe_face_forwards_args(server):
    srv, fake = server
    r = structured(call(srv, "create_lathe_face", {"tool": {"number": 1}, "z": 0, "from_diameter": 2.1}))
    assert fake.calls[-1] == ("create_lathe_face", {"tool": {"number": 1}, "z": 0, "from_diameter": 2.1, "to_diameter": 0})
    assert r["id"] == 1


def test_lathe_tool_arg_required(server):
    srv, fake = server
    assert failed(call(srv, "create_lathe_face", {"z": 0}))
    assert not any(c[0] == "create_lathe_face" for c in fake.calls)


def test_spindle_arg_one_of_css_rpm(server):
    srv, fake = server
    assert failed(call(srv, "create_lathe_face", {"tool": {"number": 1}, "spindle": {"css": 800, "rpm": 1500}}))
    assert failed(call(srv, "create_lathe_face", {"tool": {"number": 1}, "spindle": {"max_rpm": 3000}}))
    assert not any(c[0] == "create_lathe_face" for c in fake.calls)


def test_create_lathe_face_is_in_the_lathe_group():
    from mastercam_mcp.server import TOOL_GROUPS
    assert "create_lathe_face" in TOOL_GROUPS["lathe"]


def test_create_lathe_rough_forwards_chain_and_start(server):
    srv, fake = server
    r = structured(call(srv, "create_lathe_rough", {"tool": {"number": 1}, "chain": {"entity_ids": [5, 6, 7]}, "depth_of_cut": 0.05}))
    assert fake.calls[-1] == ("create_lathe_rough", {"tool": {"number": 1}, "chain": {"entity_ids": [5, 6, 7]}, "start": "face", "side": "od", "depth_of_cut": 0.05})
    assert r["type"] == "lathe_rough"


def test_lathe_start_point_is_diameter_z(server):
    srv, fake = server
    call(srv, "create_lathe_finish", {"tool": {"number": 2}, "chain": {"entity_ids": [5]}, "start": [1.5, -1], "comp": "wear"})
    assert fake.calls[-1][1]["start"] == [1.5, -1]
    assert fake.calls[-1][1]["comp"] == "wear"


def test_chain_required_for_rough_and_finish(server):
    srv, fake = server
    for tool in ("create_lathe_rough", "create_lathe_finish"):
        assert failed(call(srv, tool, {"tool": {"number": 1}})), tool
        assert failed(call(srv, tool, {"tool": {"number": 1}, "chain": {"entity_ids": []}})), tool
        assert failed(call(srv, tool, {"tool": {"number": 1}, "chain": {"entity_ids": [1]}, "start": "middle"})), tool
    assert not any(c[0] in ("create_lathe_rough", "create_lathe_finish") for c in fake.calls)


def test_create_lathe_groove_forwards_args(server):
    srv, fake = server
    r = structured(call(srv, "create_lathe_groove", {"tool": {"number": 4}, "chain": {"entity_ids": [363, 364, 365]},
                                                     "side": "face", "rough_step": 0.05, "finish": False, "stock_x": 0.005}))
    assert fake.calls[-1] == ("create_lathe_groove", {"tool": {"number": 4}, "chain": {"entity_ids": [363, 364, 365]}, "start": "face",
                                                      "side": "face", "rough_step": 0.05, "finish": False, "stock_x": 0.005})
    assert r["type"] == "lathe_groove"
    assert failed(call(srv, "create_lathe_groove", {"tool": {"number": 4}}))
    assert failed(call(srv, "create_lathe_groove", {"tool": {"number": 4}, "chain": {"entity_ids": [1]}, "side": "back"}))
    assert failed(call(srv, "create_lathe_groove", {"tool": {"number": 4}, "chain": {"entity_ids": [1]}, "rough_step": 0}))


def test_create_lathe_drill_forwards_args(server):
    srv, fake = server
    r = structured(call(srv, "create_lathe_drill", {"tool": {"number": 5}, "depth": -0.75, "depth_at": "full_diameter", "cycle": "peck", "peck": 0.25}))
    assert fake.calls[-1] == ("create_lathe_drill", {"tool": {"number": 5}, "depth": -0.75, "depth_at": "full_diameter", "cycle": "peck", "peck": 0.25,
                                                     "start_z": 0})
    assert r["type"] == "lathe_drill"
    call(srv, "create_lathe_drill", {"tool": {"number": 5}, "depth": -1})
    assert fake.calls[-1][1]["depth_at"] == "tip"
    assert failed(call(srv, "create_lathe_drill", {"tool": {"number": 5}}))                                 # depth is required
    assert failed(call(srv, "create_lathe_drill", {"tool": {"number": 5}, "depth": 0.5}))                   # below start_z
    assert failed(call(srv, "create_lathe_drill", {"tool": {"number": 5}, "depth": -1, "cycle": "bore"}))
    assert failed(call(srv, "create_lathe_drill", {"tool": {"number": 5}, "depth": -1, "peck": 0}))
