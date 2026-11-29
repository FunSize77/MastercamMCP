"""Locate, detect and launch Mastercam."""

from __future__ import annotations

import csv
import io
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from .bridge import BridgeError, Transport

DEFAULT_EXE = Path(r"C:\Program Files\mcam\Mastercam.exe")


def find_mastercam_exe() -> Path | None:
    """MASTERCAM_EXE env var, else the newest 'Mastercam 20xx' in the Windows uninstall registry, else the default path."""
    env = os.environ.get("MASTERCAM_EXE")
    if env:
        p = Path(env)
        return p if p.is_file() else None

    candidates: list[tuple[int, Path]] = []
    if sys.platform == "win32":
        import winreg

        roots = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        ]
        for hive, key in roots:
            try:
                with winreg.OpenKey(hive, key) as k:
                    for i in range(winreg.QueryInfoKey(k)[0]):
                        try:
                            with winreg.OpenKey(k, winreg.EnumKey(k, i)) as sub:
                                name = winreg.QueryValueEx(sub, "DisplayName")[0]
                                m = re.fullmatch(r"Mastercam (20\d\d)", str(name).strip())
                                if not m:
                                    continue
                                loc = Path(winreg.QueryValueEx(sub, "InstallLocation")[0])
                                exe = loc / "Mastercam.exe"
                                if exe.is_file():
                                    candidates.append((int(m.group(1)), exe))
                        except OSError:
                            continue
            except OSError:
                continue
    if candidates:
        return max(candidates)[1]
    return DEFAULT_EXE if DEFAULT_EXE.is_file() else None


def running_mastercam_pids() -> list[int]:
    if sys.platform != "win32":
        return []
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq Mastercam.exe", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    pids = []
    for row in csv.reader(io.StringIO(out)):
        if len(row) >= 2 and row[0].lower() == "mastercam.exe":
            try:
                pids.append(int(row[1]))
            except ValueError:
                pass
    return pids


def launch_mastercam(bridge: Transport, exe: Path | None = None, wait_seconds: float = 240.0) -> dict:
    """Start Mastercam (if needed) and wait until the bridge answers a ping."""
    try:
        return {"already_running": True, "launched": False, **bridge.call("ping", timeout=10)}
    except BridgeError:
        pass

    pids = running_mastercam_pids()
    launched = False
    exe = exe or find_mastercam_exe()
    if not pids:
        if exe is None:
            raise BridgeError(
                "MastercamNotFound",
                "Mastercam.exe was not found. Set the MASTERCAM_EXE environment variable to its full path.",
            )
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen([str(exe)], cwd=str(exe.parent), creationflags=flags, close_fds=True)
        launched = True

    deadline = time.monotonic() + wait_seconds
    last_error: BridgeError | None = None
    while time.monotonic() < deadline:
        time.sleep(2.0)
        try:
            info = bridge.call("ping", timeout=10)
            return {"already_running": bool(pids), "launched": launched, "exe": str(exe) if exe else None, **info}
        except BridgeError as exc:
            last_error = exc

    hint = (
        "Mastercam is running but the MCP Bridge add-in is not answering. Run Add-Ins > 'MCP Bridge' in Mastercam, "
        "or run scripts/install-plugin.ps1 -Startup so it loads automatically."
    )
    raise BridgeError("BridgeUnavailable", f"{hint} (last error: {last_error})")
