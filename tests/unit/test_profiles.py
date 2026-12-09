import re

import anyio
import pytest

from mastercam_mcp import server
from tests.unit.fakes import FakeMastercam


def FakeBridge():
    from pathlib import Path
    return FakeMastercam(Path("."))


def _names(srv):
    return {t.name for t in anyio.run(srv.list_tools)}


def test_every_tool_is_in_a_group(monkeypatch):
    monkeypatch.setenv("MCAM_MCP_ALLOW_SCRIPTS", "1")
    registered = _names(server.create_server(FakeBridge(), tools="all"))
    grouped = {t for g in server.TOOL_GROUPS.values() for t in g}
    assert registered == grouped
    assert set(server.CORE_TOOLS) <= grouped


def test_core_profile_is_small():
    names = _names(server.create_server(FakeBridge(), tools="core"))
    assert names == set(server.CORE_TOOLS)
    assert len(names) <= 30


def test_groups_and_names_combine(monkeypatch):
    monkeypatch.setenv("MCAM_MCP_TOOLS", "planes,create_drill")
    names = _names(server.create_server(FakeBridge()))
    assert names == set(server.TOOL_GROUPS["planes"]) | {"create_drill", "mastercam_status"}


def test_unknown_group_rejected():
    with pytest.raises(ValueError):
        server.create_server(FakeBridge(), tools="core,lathe")


def test_start_here_hint():
    tools = {t.name: t for t in anyio.run(server.create_server(FakeBridge()).list_tools)}
    assert "knowledge" in tools["mastercam_status"].description
    assert "knowledge" in tools["get_state"].description
