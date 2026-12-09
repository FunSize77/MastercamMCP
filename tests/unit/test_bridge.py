"""PipeBridge against a fake plug-in on a real Windows named pipe (verifies framing, errors, timeouts)."""

import sys
import threading
import time
import uuid

import pytest

from mastercam_mcp.bridge import BridgeError, BridgeTimeout, BridgeUnavailable, PipeBridge

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="named pipes are Windows-only")

from tests.unit.fakes import serve_fake_plugin  # noqa: E402


@pytest.fixture
def fake_pipe():
    name = f"mcam_mcp_test_{uuid.uuid4().hex[:8]}"
    ready, stop = threading.Event(), threading.Event()

    def handler(req):
        cmd, args = req["command"], req.get("args", {})
        if cmd == "ping":
            return {"id": req["id"], "ok": True, "result": {"pong": True}}
        if cmd == "echo":
            return {"id": req["id"], "ok": True, "result": args}
        if cmd == "popup_ok":
            return {"id": req["id"], "ok": True, "result": {"done": True},
                    "messages": [{"title": "Warning", "text": "Toolpath regeneration failed.", "buttons": ["OK"], "action": "clicked OK"}]}
        if cmd == "popup_err":
            return {"id": req["id"], "ok": False, "error": {"type": "CommitFailed", "message": "rejected"},
                    "messages": [{"title": "Warning", "text": "Overlap too small", "buttons": ["OK"], "action": "clicked OK"}]}
        if cmd == "big":
            return {"id": req["id"], "ok": True, "result": {"data": "x" * 3_000_000}}
        if cmd == "slow":
            time.sleep(1.5)
            return {"id": req["id"], "ok": True, "result": "late"}
        return {"id": req["id"], "ok": False, "error": {"type": "UnknownCommand", "message": f"no {cmd}"}}

    t = threading.Thread(target=serve_fake_plugin, args=(name, handler, ready, stop), daemon=True)
    t.start()
    assert ready.wait(5)
    yield name
    stop.set()


def test_roundtrip_and_unicode(fake_pipe):
    b = PipeBridge(fake_pipe)
    assert b.call("ping") == {"pong": True}
    payload = {"path": r"C:\Teile\Flansch Ø50 — rev B.sldprt", "n": [1, 2, 3]}
    assert b.call("echo", payload) == payload
    b.close()


def test_large_response(fake_pipe):
    b = PipeBridge(fake_pipe)
    assert len(b.call("big")["data"]) == 3_000_000


def test_error_response_raises(fake_pipe):
    b = PipeBridge(fake_pipe)
    with pytest.raises(BridgeError) as ei:
        b.call("nope")
    assert ei.value.error_type == "UnknownCommand"
    # connection still usable after an error response
    assert b.call("ping") == {"pong": True}


def test_timeout_then_reconnect(fake_pipe):
    b = PipeBridge(fake_pipe)
    with pytest.raises(BridgeTimeout):
        b.call("slow", timeout=0.3)
    # the timed-out connection was dropped; the next call reconnects to a fresh pipe instance
    time.sleep(1.6)
    assert b.call("ping") == {"pong": True}


def test_unavailable_when_no_server():
    b = PipeBridge(f"mcam_mcp_missing_{uuid.uuid4().hex[:8]}")
    with pytest.raises(BridgeUnavailable):
        b.call("ping")
    assert b.is_available() is False


def test_instance_discovery_and_pid_pinning(monkeypatch):
    """Each Mastercam serves <base>_<pid>; discovery finds it and MCAM_MCP_PID targets it."""
    from mastercam_mcp.bridge import list_instance_pipes, pipe_name_from_env

    base = f"mcam_mcp_disc_{uuid.uuid4().hex[:6]}"
    pid = 424242
    ready, stop = threading.Event(), threading.Event()
    handler = lambda req: {"id": req["id"], "ok": True, "result": {"pid": pid}}  # noqa: E731
    threading.Thread(target=serve_fake_plugin, args=(f"{base}_{pid}", handler, ready, stop), daemon=True).start()
    assert ready.wait(5)
    try:
        monkeypatch.setenv("MCAM_MCP_PIPE", base)
        assert list_instance_pipes() == {pid: f"{base}_{pid}"}
        monkeypatch.setenv("MCAM_MCP_PID", str(pid))
        assert pipe_name_from_env() == f"{base}_{pid}"
        b = PipeBridge()
        try:
            assert b.call("ping", timeout=5) == {"pid": pid}
        finally:
            b.close()
    finally:
        stop.set()


def test_dialog_messages_are_surfaced(fake_pipe):
    b = PipeBridge(fake_pipe)
    try:
        r = b.call("popup_ok", timeout=5)
        assert r["done"] is True and r["mastercam_messages"][0]["text"] == "Toolpath regeneration failed."
        with pytest.raises(BridgeError) as ei:
            b.call("popup_err", timeout=5)
        assert "Overlap too small" in ei.value.message and ei.value.error_type == "CommitFailed"
    finally:
        b.close()
