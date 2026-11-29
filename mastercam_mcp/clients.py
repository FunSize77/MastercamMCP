"""Register the server with MCP clients, or print the config block for any other client.

Every change backs up the client's file first (``<file>.bak-<time>``) and only adds or replaces the ``mastercam`` entry.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

NAME = "mastercam"
HOME = Path.home()
APPDATA = Path(os.environ.get("APPDATA", HOME / "AppData" / "Roaming"))
LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA", HOME / "AppData" / "Local"))


def _claude_desktop() -> Path:
    for d in [APPDATA / "Claude", *sorted((LOCALAPPDATA / "Packages").glob("Claude_*/LocalCache/Roaming/Claude"))]:
        if d.is_dir():
            return d / "claude_desktop_config.json"
    return APPDATA / "Claude" / "claude_desktop_config.json"


# client -> (config file, style). "mcpServers" is the common JSON shape; VS Code uses "servers"; Codex uses TOML.
CLIENTS = {
    "claude-desktop": (_claude_desktop, "mcpServers"),
    "cursor": (lambda: HOME / ".cursor" / "mcp.json", "mcpServers"),
    "windsurf": (lambda: HOME / ".codeium" / "windsurf" / "mcp_config.json", "mcpServers"),
    "gemini": (lambda: HOME / ".gemini" / "settings.json", "mcpServers"),
    "lmstudio": (lambda: HOME / ".lmstudio" / "mcp.json", "mcpServers"),
    "vscode": (lambda: APPDATA / "Code" / "User" / "mcp.json", "vscode"),
    "codex": (lambda: Path(os.environ.get("CODEX_HOME", HOME / ".codex")) / "config.toml", "toml"),
    "claude-code": (None, "cli"),
}


def server_entry(env: dict[str, str] | None = None) -> dict:
    entry: dict = {"command": sys.executable, "args": ["-m", "mastercam_mcp"]}
    if env:
        entry["env"] = env
    return entry


def _toml_str(s: str) -> str:
    return json.dumps(s)  # a JSON string is a valid TOML basic string


def _toml_block(entry: dict) -> str:
    lines = [f"[mcp_servers.{NAME}]", f"command = {_toml_str(entry['command'])}",
             "args = [" + ", ".join(_toml_str(a) for a in entry["args"]) + "]"]
    if entry.get("env"):
        lines.append("env = { " + ", ".join(f"{k} = {_toml_str(v)}" for k, v in entry["env"].items()) + " }")
    return "\n".join(lines) + "\n"


def snippet(client: str, env: dict[str, str] | None = None) -> str:
    """The text to paste into a client's config."""
    entry = server_entry(env)
    style = CLIENTS.get(client, (None, "mcpServers"))[1]
    if style == "toml":
        return _toml_block(entry)
    if style == "cli":
        extra = " ".join(f"-e {k}={v}" for k, v in (env or {}).items())
        return f'claude mcp add --scope user {extra + " " if extra else ""}{NAME} -- "{entry["command"]}" -m mastercam_mcp'
    if style == "vscode":
        return json.dumps({"servers": {NAME: {"type": "stdio", **entry}}}, indent=2)
    return json.dumps({"mcpServers": {NAME: entry}}, indent=2)


def _backup(path: Path) -> Path | None:
    if path.exists():
        dest = path.with_name(path.name + ".bak-" + time.strftime("%Y%m%d%H%M%S"))
        shutil.copy2(path, dest)
        return dest
    return None


def _merge_json(path: Path, key: str, value: dict) -> None:
    data: dict = {}
    if path.exists():
        text = path.read_text(encoding="utf-8-sig").strip()
        if text:
            # VS Code's mcp.json allows comments; refuse rather than drop them.
            try:
                data = json.loads(text)
            except json.JSONDecodeError as exc:
                raise RuntimeError(f"{path} is not plain JSON ({exc}); add this by hand:\n{json.dumps({key: {NAME: value}}, indent=2)}") from None
    data.setdefault(key, {})[NAME] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _merge_toml(path: Path, block: str) -> None:
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    pattern = re.compile(rf"(?ms)^\[mcp_servers\.{NAME}\]\s*$.*?(?=^\[|\Z)")
    if pattern.search(text):
        text = pattern.sub(lambda _: block + "\n", text, count=1)
    else:
        text = (text.rstrip() + "\n\n" if text.strip() else "") + block
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def configure(client: str, env: dict[str, str] | None = None) -> str:
    """Add or replace the mastercam entry in one client's config. Returns a message."""
    if client not in CLIENTS:
        raise ValueError(f"Unknown client '{client}'. Known: {', '.join(CLIENTS)}")
    where, style = CLIENTS[client]
    entry = server_entry(env)
    if style == "cli":
        exe = shutil.which("claude")
        if not exe:
            return f"claude-code: the 'claude' command was not found. Run:\n  {snippet(client, env)}"
        cmd = [exe, "mcp", "add", "--scope", "user"]
        for k, v in (env or {}).items():
            cmd += ["-e", f"{k}={v}"]
        cmd += [NAME, "--", entry["command"], "-m", "mastercam_mcp"]
        subprocess.run([exe, "mcp", "remove", "--scope", "user", NAME], capture_output=True)
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"claude mcp add failed: {r.stderr.strip() or r.stdout.strip()}")
        return "claude-code: added 'mastercam' (user scope). Start a new Claude Code session."
    path = where()
    backup = _backup(path)
    if style == "toml":
        _merge_toml(path, _toml_block(entry))
    elif style == "vscode":
        _merge_json(path, "servers", {"type": "stdio", **entry})
    else:
        _merge_json(path, "mcpServers", entry)
    note = f" (backup: {backup.name})" if backup else ""
    return f"{client}: added 'mastercam' to {path}{note}. Restart the client."
