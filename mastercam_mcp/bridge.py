"""Client for the McamMcp NET-Hook's named pipe.

Wire format: UTF-8, one JSON object per line in each direction.

    -> {"id": "1", "command": "open_file", "args": {"path": "C:\\parts\\a.sldprt"}}
    <- {"id": "1", "ok": true, "result": {...}}
    <- {"id": "1", "ok": false, "error": {"type": "OpenFailed", "message": "..."}}
    Either response may carry "messages": Mastercam dialogs that appeared during the command
    ({"title", "text", "buttons", "action"}); the bridge answers them so commands never hang on a popup.
"""

from __future__ import annotations

import itertools
import json
import os
import sys
import threading
import time
from typing import Any, Protocol

DEFAULT_PIPE_NAME = "mastercam_mcp"
DEFAULT_TIMEOUT = 120.0


def _message_text(m: dict) -> str:
    text = " ".join(str(m.get("text") or "").split())
    times = f" x{m['count']}" if m.get("count") else ""
    return f"[{m.get('title') or 'dialog'}] {text} ({m.get('action', '')}{times})"


class BridgeError(Exception):
    """The plug-in ran the command and reported an error."""

    def __init__(self, error_type: str, message: str, detail: str | None = None):
        super().__init__(f"{error_type}: {message}")
        self.error_type = error_type
        self.message = message
        self.detail = detail


class BridgeUnavailable(BridgeError):
    """Mastercam (or the bridge add-in inside it) is not reachable."""

    def __init__(self, message: str):
        super().__init__("BridgeUnavailable", message)


class BridgeTimeout(BridgeError):
    """The command did not answer in time. Mastercam may still be working on it."""

    def __init__(self, command: str, timeout: float):
        super().__init__(
            "Timeout",
            f"'{command}' did not finish within {timeout:.0f}s. Mastercam may still be busy; "
            "check its window, then retry or raise the timeout.",
        )


class Transport(Protocol):
    def call(self, command: str, args: dict[str, Any] | None = None, timeout: float | None = None) -> Any: ...


PIPE_DIR = "\\\\.\\pipe\\"


def base_pipe_name() -> str:
    """Shared pipe name (served by one Mastercam); each Mastercam also serves ``<base>_<pid>``."""
    return os.environ.get("MCAM_MCP_PIPE") or DEFAULT_PIPE_NAME


def pipe_name_from_env() -> str:
    """The pipe to use: ``MCAM_MCP_PID`` pins a specific Mastercam process, otherwise the shared name."""
    pid = os.environ.get("MCAM_MCP_PID", "").strip()
    return f"{base_pipe_name()}_{int(pid)}" if pid else base_pipe_name()


def list_instance_pipes(base: str | None = None) -> dict[int, str]:
    """PIDs of Mastercam processes whose bridge is listening, mapped to their per-process pipe names."""
    base = base or base_pipe_name()
    prefix = base.lower() + "_"
    found: dict[int, str] = {}
    try:
        names = os.listdir(PIPE_DIR)
    except OSError:
        return found
    for name in names:
        if name.lower().startswith(prefix) and name[len(prefix):].isdigit():
            found[int(name[len(prefix):])] = name
    return dict(sorted(found.items()))


def default_timeout_from_env() -> float:
    try:
        return float(os.environ.get("MCAM_MCP_TIMEOUT", DEFAULT_TIMEOUT))
    except ValueError:
        return DEFAULT_TIMEOUT


class PipeBridge:
    """Thread-safe, reconnecting client. One request is in flight at a time per client."""

    def __init__(self, pipe_name: str | None = None, default_timeout: float | None = None):
        if sys.platform != "win32":
            raise RuntimeError("The Mastercam bridge requires Windows (named pipes + Mastercam).")
        import win32file  # noqa: F401  (fail early with a clear ImportError if pywin32 is missing)

        self.pipe_name = pipe_name or pipe_name_from_env()
        self.path = rf"\\.\pipe\{self.pipe_name}"
        self.default_timeout = default_timeout or default_timeout_from_env()
        self._handle = None
        self._buffer = b""
        self._lock = threading.Lock()
        self._ids = itertools.count(1)

    # -- connection -------------------------------------------------------------------------
    def _connect(self, wait: float = 3.0) -> None:
        import pywintypes
        import win32file
        import win32pipe
        import winerror

        deadline = time.monotonic() + wait
        while True:
            try:
                self._handle = win32file.CreateFile(
                    self.path,
                    win32file.GENERIC_READ | win32file.GENERIC_WRITE,
                    0,
                    None,
                    win32file.OPEN_EXISTING,
                    0,
                    None,
                )
                self._buffer = b""
                return
            except pywintypes.error as exc:
                if exc.winerror == winerror.ERROR_PIPE_BUSY and time.monotonic() < deadline:
                    try:
                        win32pipe.WaitNamedPipe(self.path, 1000)
                    except pywintypes.error:
                        time.sleep(0.1)
                    continue
                if exc.winerror in (winerror.ERROR_FILE_NOT_FOUND, winerror.ERROR_PATH_NOT_FOUND):
                    raise BridgeUnavailable(
                        f"No bridge is listening on {self.path}. Start Mastercam (launch_mastercam) and make sure "
                        "the 'MCP Bridge' add-in is loaded (Add-Ins > MCP Bridge, or install it as the startup add-in)."
                    ) from None
                raise BridgeUnavailable(f"Could not connect to {self.path}: {exc.strerror}") from None

    def close(self) -> None:
        with self._lock:
            self._close_handle()

    def _close_handle(self) -> None:
        if self._handle is not None:
            try:
                import win32file

                win32file.CloseHandle(self._handle)
            except Exception:
                pass
        self._handle = None
        self._buffer = b""

    # -- I/O ----------------------------------------------------------------------------------
    def _write(self, data: bytes) -> None:
        import win32file

        view = memoryview(data)
        while view:
            _, written = win32file.WriteFile(self._handle, view.tobytes())
            view = view[written:]

    def _read_line(self, deadline: float, command: str, timeout: float) -> bytes:
        import win32file
        import win32pipe

        delay = 0.002
        while b"\n" not in self._buffer:
            _, available, _ = win32pipe.PeekNamedPipe(self._handle, 0)
            if available:
                _, chunk = win32file.ReadFile(self._handle, min(available, 1 << 20))
                self._buffer += chunk
                delay = 0.002
                continue
            if time.monotonic() > deadline:
                raise BridgeTimeout(command, timeout)
            time.sleep(delay)
            delay = min(delay * 2, 0.05)
        line, _, self._buffer = self._buffer.partition(b"\n")
        return line

    # -- public -------------------------------------------------------------------------------
    def call(self, command: str, args: dict[str, Any] | None = None, timeout: float | None = None) -> Any:
        """Run a bridge command and return its ``result``. Raises BridgeError subclasses."""
        import pywintypes

        timeout = timeout or self.default_timeout
        request_id = str(next(self._ids))
        payload = (
            json.dumps({"id": request_id, "command": command, "args": args or {}}, ensure_ascii=False) + "\n"
        ).encode("utf-8")

        with self._lock:
            for attempt in (1, 2):
                if self._handle is None:
                    self._connect()
                try:
                    self._write(payload)
                    break
                except pywintypes.error:
                    # Stale connection (Mastercam restarted, bridge reloaded): reconnect once.
                    self._close_handle()
                    if attempt == 2:
                        raise BridgeUnavailable("Lost the connection to Mastercam while sending the request.")
            try:
                while True:
                    line = self._read_line(time.monotonic() + timeout, command, timeout)
                    response = json.loads(line.decode("utf-8"))
                    if response.get("id") in (request_id, None):
                        break  # ignore late responses to earlier, timed-out requests
            except BridgeTimeout:
                self._close_handle()  # the late answer would desynchronize the stream
                raise
            except pywintypes.error as exc:
                self._close_handle()
                raise BridgeUnavailable(f"Lost the connection to Mastercam: {exc.strerror}") from None
            except (ValueError, UnicodeDecodeError) as exc:
                self._close_handle()
                raise BridgeError("ProtocolError", f"Malformed response from the bridge: {exc}") from None

        messages = response.get("messages") or []
        if response.get("ok"):
            result = response.get("result")
            if messages:
                # Mastercam dialogs that popped up while the command ran (answered by the bridge).
                if isinstance(result, dict):
                    result = {**result, "mastercam_messages": messages}
                else:
                    result = {"result": result, "mastercam_messages": messages}
            return result
        err = response.get("error") or {}
        message = err.get("message", "Unknown error")
        if messages:
            message += " | Mastercam said: " + "; ".join(_message_text(m) for m in messages)
        raise BridgeError(err.get("type", "Error"), message, err.get("detail"))

    def is_available(self) -> bool:
        try:
            self.call("ping", timeout=5)
            return True
        except BridgeError:
            return False
