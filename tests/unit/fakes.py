"""Test doubles: an in-memory Mastercam bridge and a fake plug-in serving a real named pipe."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from mastercam_mcp.bridge import BridgeError

PNG_1PX = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"
)


class FakeMastercam:
    """Behaves like the NET-Hook command set closely enough to exercise the server and workflows."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.calls: list[tuple[str, dict]] = []
        self.file: str | None = None
        self.regen_misses_dependents = False  # True: an add-in without the dependents fix
        self.machine_groups: list[dict] = []
        self.ops: list[dict] = []
        self.fail: dict[str, BridgeError] = {}

    def call(self, command: str, args: dict | None = None, timeout: float | None = None) -> Any:
        args = args or {}
        self.calls.append((command, args))
        if command in self.fail:
            raise self.fail[command]
        handler = getattr(self, "cmd_" + command, None)
        if handler is None:
            raise BridgeError("UnknownCommand", f"Unknown command '{command}'")
        return handler(**args)

    # --- commands ---------------------------------------------------------------------
    def cmd_ping(self):
        return {"bridge_version": "test", "mastercam_version": "29.1", "current_file": self.file, "metric": False}

    def cmd_open_file(self, path, merge=False):
        self.file = path if not merge else (self.file or path)
        return {"opened": path, "merged": merge, "current_file": self.file}

    def cmd_list_machine_groups(self):
        return self.machine_groups

    def cmd_create_machine_group(self, product="mill", machine_definition=None):
        g = {"id": 1, "name": "Machine Group-1", "machine": machine_definition or "MILL DEFAULT", "toolpath_groups": []}
        self.machine_groups.append(g)
        return g

    def cmd_set_stock(self, mode, min=None, max=None, group_id=None, entity_id=None, display=None):
        self.stock = {"shape": "SolidOrMesh" if entity_id else "Rectangular", "entity_id": entity_id}
        return {"group_id": 1, "mode": mode, "stock": self.stock}

    def cmd_get_stock(self, group_id=None):
        return {"group_id": 1, "stock": getattr(self, "stock", {"shape": "Rectangular"})}

    def cmd_import_operations(self, path, names=None, ids=None, regenerate=True, **_):
        tool = {"number": 1, "name": "1/2 FLAT ENDMILL", "type": "EndMillFlatTool", "diameter": 0.5, "length_offset": 1, "diameter_offset": 1}
        names = names or ["Facing", "Contour"]
        for n in names:
            self.ops.append(
                {"id": len(self.ops) + 1, "name": n, "type": "Contour", "dirty": True, "tool": tool, "spindle_speed": 6000, "feed_rate": 40.0, "plunge_rate": 10.0}
            )
        return {"imported": self.ops[-len(names):], "not_found": []}

    def cmd_list_operations(self, group_id=None):
        return self.ops

    def cmd_list_tools(self, group_id=None):
        return [op["tool"] for op in self.ops][:1]

    def cmd_regenerate_operations(self, ids=None, only_dirty=False):
        # Like Mastercam's own command: starts, and the operations come clean while the caller polls operation_status.
        pending = [o["id"] for o in self.ops if (ids is None or o["id"] in ids) and (o["dirty"] or not only_dirty)]
        for o in self.ops:
            if o["id"] in pending:
                o["dirty"] = True
        # Like the add-in: 2D operations (before the first dirty 3D one) regenerate in the call and fail at once.
        failed, errors = [], []
        for o in self.ops:
            if not o["dirty"]:
                continue
            if o.get("type") in (None, "HighSpeed3D"):
                break
            if o.get("broken"):
                failed.append(o["id"])
                errors.append({"id": o["id"], "name": o["name"], "error": "Mastercam could not regenerate it"})
            else:
                o["dirty"] = False
                for d in self.ops:  # Mastercam dirties the rest-material operations that use it
                    if o["id"] in d.get("rest_of", []):
                        d["dirty"] = True
        sources = [i for i, o in enumerate(self.ops) if o["dirty"] and o["id"] not in failed]
        if sources and not self.regen_misses_dependents:
            # Like the add-in: the 3D operations after the first dirty one go in the same pass.
            first = min(sources)
            for o in self.ops[first + 1:]:
                if o.get("type") == "HighSpeed3D":
                    o["dirty"] = True
        for op in self.ops:
            op["regenerating"] = op["dirty"] and op["id"] not in failed
        return {"started": True, "pending": pending, "failed": failed, "errors": errors,
                "also_regenerating": [o["id"] for o in self.ops if o["dirty"] and o["id"] not in pending and o["id"] not in failed],
                "locked_skipped": [], "not_found": []}

    def cmd_set_operation_parameters(self, id, parameters):
        # 2D operations regenerate in the call; 3D high-speed ones are refused (the API saves them through a generic class).
        op = next(o for o in self.ops if o["id"] == id)
        if op.get("type") == "HighSpeed3D":
            raise BridgeError("NotEditable", f"Operation {id} cannot be changed through the API")
        out = {"id": id, "name": op["name"], "parameters_set": list(parameters), "regenerated": True}
        for o in self.ops:  # rest-material operations that use it as a source are now dirty
            if id in o.get("rest_of", []):
                o["dirty"] = out["regenerate_pending"] = True
        return out

    def cmd_operation_status(self, ids=None, finish=False):
        out, dialogs = [], []
        for o in self.ops:
            if ids is None or o["id"] in ids:
                if o.pop("regenerating", False):
                    if o.get("broken"):
                        dialogs.append({"title": "Mastercam", "text": f"Toolpath regeneration failed: {o['name']}",
                                        "buttons": ["OK"], "action": "clicked OK"})
                    else:
                        o["dirty"] = False
                        # Mastercam dirties the rest-material operations that use it; one pass leaves those.
                        for d in self.ops:
                            if o["id"] in d.get("rest_of", []) and not d.get("regenerating"):
                                d["dirty"] = True
                out.append({"id": o["id"], "name": o["name"], "dirty": o["dirty"], "locked": False})
        return {"operations": out, "dialogs": dialogs}

    def cmd_save_file(self, path=None, overwrite=False):
        if path and Path(path).exists() and not overwrite:
            raise BridgeError("FileExists", f"'{path}' exists")
        Path(path).write_bytes(b"MCAM")
        self.file = path
        return {"saved": path, "bytes": 4}

    def cmd_post_operations(self, output_dir=None, ids=None, also_nci=False):
        nc = Path(output_dir) / (Path(self.file).stem + ".NC")
        nc.write_text("%\nO0001\nT1 M6\nG0 X0 Y0\nM30\n%\n")
        return {"output_dir": output_dir, "files": [{"path": str(nc), "bytes": nc.stat().st_size}], "operations_posted": len(self.ops)}

    def cmd_part_info(self):
        return {
            "file": self.file,
            "units": "inch",
            "entity_count": 12,
            "extents": {"min": [0, 0, -1], "max": [4, 3, 0], "size": [4, 3, 1]},
            "operation_count": len(self.ops),
            "levels": [],
            "machine_groups": self.machine_groups,
        }

    def cmd_cycle_time(self, ids=None):
        per = [{"id": o["id"], "name": o["name"], "seconds": 90.0} for o in self.ops]
        return {"operations": per, "total_seconds": 90.0 * len(per)}

    def cmd_screenshot(self, fit=True, path=None, view=None):
        p = Path(path) if path else self.tmp / "shot.png"
        p.write_bytes(PNG_1PX)
        return {"path": str(p), "bytes": len(PNG_1PX)}

    def _create(self, kind, **args):
        op = {"id": len(self.ops) + 1, "name": args.get("name") or kind, "type": kind, "dirty": False, "args": args}
        self.ops.append(op)
        return op

    def cmd_create_tool(self, **args):
        return {"number": args.get("number", 1), **args}

    def cmd_create_contour(self, **args):
        return self._create("Contour", **args)

    def cmd_create_drill(self, **args):
        return self._create("Drill", **args)

    def cmd_create_pocket(self, **args):
        return self._create("Pocket", **args)

    def cmd_create_facing(self, **args):
        return self._create("Facing", **args)

    def cmd_create_circle_mill(self, **args):
        return self._create("CircleMill", **args)

    def cmd_create_helix_bore(self, **args):
        return self._create("HelixBore", **args)

    def cmd_add_lathe_tool(self, number=None, name=None, library=None, as_number=None):
        return {"number": as_number or number or 1, "name": name or "LATHE TOOL", "slot": 1, "added": True, "renumbered": False}

    def cmd_set_lathe_stock(self, od, length, z_face=0.0, id=None):
        return {"od": od, "id": id or 0.0, "length": length, "z_face": z_face, "boundary_id": 1, "marked_dirty": []}

    def cmd_create_lathe_face(self, tool, z=0.0, from_diameter=None, to_diameter=0.0, rough_step=None, finish_stock=None,
                              spindle=None, feed=None, coolant=None, name=None):
        return {"id": 1, "name": name or "FACE", "type": "lathe_face", "tool": {"number": tool.get("number", 1)},
                "regenerated": True, "nci_moves": 5, "cycle_time": 3.2}

    def cmd_create_lathe_rough(self, tool, chain, start="face", side="od", **kw):
        return {"id": 2, "name": kw.get("name") or "ROUGH", "type": "lathe_rough", "tool": {"number": tool.get("number", 1)},
                "regenerated": True, "nci_moves": 40, "cycle_time": 30.0}

    def cmd_create_lathe_finish(self, tool, chain, start="face", side="od", **kw):
        return {"id": 3, "name": kw.get("name") or "FINISH", "type": "lathe_finish", "tool": {"number": tool.get("number", 1)},
                "regenerated": True, "nci_moves": 12, "cycle_time": 10.0}

    def cmd_create_lathe_groove(self, tool, chain, start="face", side="od", **kw):
        return {"id": 4, "name": kw.get("name") or "GROOVE", "type": "lathe_groove", "tool": {"number": tool.get("number", 1)},
                "regenerated": True, "nci_moves": 30, "cycle_time": 12.0}

    def cmd_create_lathe_drill(self, tool, depth, depth_at="tip", start_z=0, **kw):
        return {"id": 5, "name": kw.get("name") or "DRILL", "type": "lathe_drill", "tool": {"number": tool.get("number", 1)},
                "regenerated": True, "nci_moves": 8, "cycle_time": 6.0}

    def cmd_execute_csharp(self, code, args=None):
        return {"success": True, "return_value": 42, "output": "hi\n"}


def serve_fake_plugin(pipe_name: str, handler, ready: threading.Event, stop: threading.Event, max_clients: int = 4) -> None:
    """Minimal pywin32 named-pipe server speaking the bridge's newline-JSON protocol."""
    import pywintypes
    import win32file
    import win32pipe

    path = rf"\\.\pipe\{pipe_name}"
    served = 0
    while not stop.is_set() and served < max_clients:
        h = win32pipe.CreateNamedPipe(
            path,
            win32pipe.PIPE_ACCESS_DUPLEX,
            win32pipe.PIPE_TYPE_BYTE | win32pipe.PIPE_READMODE_BYTE | win32pipe.PIPE_WAIT,
            4,
            65536,
            65536,
            0,
            None,
        )
        ready.set()
        try:
            win32pipe.ConnectNamedPipe(h, None)
        except pywintypes.error:
            pass
        served += 1
        buf = b""
        try:
            while not stop.is_set():
                try:
                    _, chunk = win32file.ReadFile(h, 65536)
                except pywintypes.error:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, _, buf = buf.partition(b"\n")
                    req = json.loads(line)
                    resp = handler(req)
                    if resp is None:
                        continue
                    try:
                        win32file.WriteFile(h, (json.dumps(resp) + "\n").encode())
                    except pywintypes.error:  # client went away (e.g. after a timeout)
                        break
                else:
                    continue
                break
        finally:
            win32file.CloseHandle(h)
