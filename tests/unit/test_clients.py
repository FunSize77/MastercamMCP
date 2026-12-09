import json
import sys

from mastercam_mcp import clients


def _point(monkeypatch, tmp_path):
    monkeypatch.setattr(clients, "CLIENTS", {
        **clients.CLIENTS,
        "cursor": (lambda: tmp_path / "cursor.json", "mcpServers"),
        "vscode": (lambda: tmp_path / "vscode.json", "vscode"),
        "codex": (lambda: tmp_path / "config.toml", "toml"),
    })


def test_json_merge_keeps_other_servers(monkeypatch, tmp_path):
    _point(monkeypatch, tmp_path)
    (tmp_path / "cursor.json").write_text('{"mcpServers": {"other": {"command": "x"}}, "keep": 1}')
    clients.configure("cursor")
    data = json.loads((tmp_path / "cursor.json").read_text())
    assert data["keep"] == 1 and "other" in data["mcpServers"]
    assert data["mcpServers"]["mastercam"] == {"command": sys.executable, "args": ["-m", "mastercam_mcp"]}
    assert list(tmp_path.glob("cursor.json.bak-*"))


def test_vscode_shape(monkeypatch, tmp_path):
    _point(monkeypatch, tmp_path)
    clients.configure("vscode", {"MCAM_MCP_TOOLS": "core"})
    entry = json.loads((tmp_path / "vscode.json").read_text())["servers"]["mastercam"]
    assert entry["type"] == "stdio" and entry["env"] == {"MCAM_MCP_TOOLS": "core"}


def test_codex_toml_replaces_only_its_table(monkeypatch, tmp_path):
    _point(monkeypatch, tmp_path)
    cfg = tmp_path / "config.toml"
    cfg.write_text('model = "x"\n\n[mcp_servers.mastercam]\ncommand = "old"\n\n[mcp_servers.other]\ncommand = "y"\n')
    clients.configure("codex")
    text = cfg.read_text()
    assert 'command = "old"' not in text and text.count("[mcp_servers.mastercam]") == 1
    assert '[mcp_servers.other]\ncommand = "y"' in text and text.startswith('model = "x"')
    try:
        import tomllib
    except ImportError:
        return
    parsed = tomllib.loads(text)
    assert parsed["mcp_servers"]["mastercam"]["args"] == ["-m", "mastercam_mcp"]


def test_snippets():
    assert '"mcpServers"' in clients.snippet("generic")
    assert "[mcp_servers.mastercam]" in clients.snippet("codex")
    assert clients.snippet("claude-code").startswith("claude mcp add")
