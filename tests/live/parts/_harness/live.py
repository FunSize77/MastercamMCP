"""Live test harness: drives the real Mastercam MCP server over stdio, exactly as an agent client does.

Every tool call is logged to results/transcript.jsonl, and every check to results/report.json + REPORT.md,
so a run doubles as a worked example of the tool calls for that part.
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

REPO = Path(__file__).resolve().parents[4]  # tests/live/parts/_harness -> repo root


LIST_TOOLS = {"list_levels", "list_planes", "list_machine_groups", "list_operations", "list_tools", "list_library_tools", "operation_stats"}


def scrub_text(text: str) -> str:
    """Replace this PC's paths (user folder, network share, repo) with placeholders before results are published."""
    import re
    reps = [(str(REPO), "<repo>"), (str(REPO).replace("\\", "\\\\"), "<repo>"),
            (os.path.expanduser("~"), "<home>")]
    out = text
    for a, b in reps:
        if a:
            for variant in {a, a.replace("\\", "\\\\"), a.replace("\\", "/")}:
                out = re.sub(re.escape(variant), lambda _m, b=b: b, out, flags=re.IGNORECASE)
    # The Mastercam shared folder on any mapped drive or UNC share (single or JSON-doubled backslashes).
    sep = r"(?:\\\\|\\)"
    out = re.sub(r"(?:" + sep + r"{2}[^\\/'\"\s]+" + sep + r"[^\\/'\"]+?|[A-Za-z]:)" + sep + r"Shared Mastercam (20\d\d)",
                 r"<shared \1>", out, flags=re.IGNORECASE)
    # Any other UNC server name.
    out = re.sub(r"(?<![\w>])" + sep + r"{2}([A-Za-z0-9_.-]+)" + sep, r"<server>\\", out)
    return out


def scrub_dir(folder: Path) -> int:
    n = 0
    for f in folder.rglob("*"):
        if f.is_file() and f.suffix.lower() in (".md", ".json", ".jsonl", ".html", ".htm", ".nc", ".txt", ".xml", ".csv", ".log"):
            t = f.read_text(encoding="utf-8", errors="replace")
            s = scrub_text(t)
            if s != t:
                f.write_text(s, encoding="utf-8")
                n += 1
    return n


class ToolFailed(Exception):
    def __init__(self, tool: str, message: str):
        super().__init__(f"{tool}: {message}")
        self.tool = tool
        self.message = message


def _data(result: Any) -> Any:
    sc = getattr(result, "structured_content", None)
    if sc is not None:
        return sc.get("result", sc) if isinstance(sc, dict) and set(sc) == {"result"} else sc
    out = []
    for block in getattr(result, "content", []) or []:
        if getattr(block, "type", "") == "text":
            try:
                out.append(json.loads(block.text))
            except json.JSONDecodeError:
                out.append(block.text)
        elif getattr(block, "type", "") == "image":
            out.append({"image": True, "bytes": len(block.data or "")})
    return out[0] if len(out) == 1 else out


class Mcp:
    """One MCP server process (python -m mastercam_mcp) talking to the Mastercam bridge."""

    def __init__(self, transcript: Path | None = None, pipe: str | None = None, tools: str | None = None, allowed_dirs: str | None = None):
        self.transcript = transcript
        self.pipe = pipe
        self.tools = tools
        self.allowed_dirs = allowed_dirs
        self._stack = AsyncExitStack()
        self.session: ClientSession | None = None
        self.calls = 0
        self.frames_dir: Path | None = None
        self.frames: list[tuple[Path, str]] = []

    async def __aenter__(self) -> "Mcp":
        env = dict(os.environ)
        env["PYTHONPATH"] = str(REPO) + os.pathsep + env.get("PYTHONPATH", "")
        env["MCAM_MCP_ALLOW_SCRIPTS"] = "1"
        if self.pipe:
            env["MCAM_MCP_PIPE"] = self.pipe
        if self.tools:
            env["MCAM_MCP_TOOLS"] = self.tools
        if self.allowed_dirs:
            env["MCAM_MCP_ALLOWED_DIRS"] = self.allowed_dirs
        params = StdioServerParameters(command=sys.executable, args=["-m", "mastercam_mcp"], env=env, cwd=str(REPO))
        read, write = await self._stack.enter_async_context(stdio_client(params))
        self.session = await self._stack.enter_async_context(ClientSession(read, write))
        await self.session.initialize()
        return self

    async def __aexit__(self, *exc) -> None:
        await self._stack.aclose()

    async def list_tools(self) -> list[str]:
        assert self.session
        return [t.name for t in (await self.session.list_tools()).tools]

    def _log(self, entry: dict) -> None:
        if self.transcript:
            self.transcript.parent.mkdir(parents=True, exist_ok=True)
            with self.transcript.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, default=str) + "\n")

    async def raw(self, tool: str, /, **args: Any) -> tuple[bool, Any, float]:
        assert self.session
        self.calls += 1
        t0 = time.perf_counter()
        result = await self.session.call_tool(tool, args, read_timeout_seconds=1800)
        dt = time.perf_counter() - t0
        is_err = bool(getattr(result, "is_error", False))
        data = _data(result)
        self._log({"n": self.calls, "tool": tool, "args": args, "error": is_err, "seconds": round(dt, 2),
                   "result": data if len(json.dumps(data, default=str)) < 20000 else "(large result omitted)"})
        return is_err, data, dt

    # Tools whose result changes what the graphics window shows: a timelapse frame is taken after each.
    SNAP_AFTER = {"open_file", "set_stock", "create_geometry", "delete_geometry", "create_facing", "create_contour", "create_pocket",
                  "create_drill", "create_circle_mill", "create_helix_bore", "set_operation_parameters", "copy_operations",
                  "import_operations", "regenerate_operations", "run_job"}
    snap_view = "iso"

    async def call(self, tool: str, /, **args: Any) -> Any:
        """Call a tool; raise ToolFailed if it returns an error."""
        is_err, data, _ = await self.raw(tool, **args)
        if is_err:
            raise ToolFailed(tool, data if isinstance(data, str) else json.dumps(data, default=str))
        if tool in LIST_TOOLS and not isinstance(data, list):
            data = [] if data in (None, "", []) else [data]  # one item over plain content arrives unwrapped
        if tool in self.SNAP_AFTER and self.frames_dir is not None:
            label = args.get("name") or tool.replace("_", " ")
            await self.snap(f"{tool}: {label}" if args.get("name") else label)
        return data

    async def snap(self, label: str, view: str | None = None, name: str | None = None) -> Path | None:
        """Save a screenshot of Mastercam's graphics window as a timelapse frame (or a named still)."""
        if self.frames_dir is None:
            return None
        self.frames_dir.mkdir(parents=True, exist_ok=True)
        path = (self.frames_dir.parent / f"{name}.png") if name else self.frames_dir / f"{len(self.frames):03d}.png"
        is_err, data, _ = await self.raw("screenshot", fit=True, view=view or self.snap_view, save_to=str(path))
        if is_err or not path.is_file():
            return None
        self.frames.append((path, label))
        return path

    async def error(self, tool: str, /, **args: Any) -> str | None:
        """Call a tool that should fail; return its error text (None if it unexpectedly succeeded)."""
        is_err, data, _ = await self.raw(tool, **args)
        return (data if isinstance(data, str) else json.dumps(data, default=str)) if is_err else None


class Report:
    """Checks for one test part. A check is a named claim with pass/fail and the evidence behind it."""

    def __init__(self, part_dir: Path, title: str, objectives: list[str]):
        self.dir = part_dir
        self.out = part_dir / "results"
        self.out.mkdir(parents=True, exist_ok=True)
        for stale in ("transcript.jsonl",):
            (self.out / stale).unlink(missing_ok=True)
        self.title = title
        self.objectives = objectives
        self.checks: list[dict] = []
        self.notes: list[str] = []
        self.started = time.time()

    @property
    def transcript(self) -> Path:
        return self.out / "transcript.jsonl"

    def check(self, name: str, passed: bool, detail: Any = None, known: str | None = None) -> bool:
        """known: the check documents a known limitation; a failure is reported but expected."""
        status = "pass" if passed else ("known" if known else "FAIL")
        self.checks.append({"check": name, "status": status, "detail": detail, **({"known": known} if known else {})})
        mark = {"pass": "ok  ", "known": "KNWN", "FAIL": "FAIL"}[status]
        print(f"  [{mark}] {name}" + (f"  -- {detail}" if detail is not None and not passed else ""), flush=True)
        return passed

    def near(self, name: str, actual: float | None, expected: float, tol: float, known: str | None = None) -> bool:
        ok = actual is not None and abs(actual - expected) <= tol
        return self.check(name, ok, {"actual": actual, "expected": expected, "tol": tol}, known)

    def note(self, text: str) -> None:
        self.notes.append(text)
        print(f"  note: {text}", flush=True)

    async def step(self, name: str, coro) -> Any:
        """Run one awaited step; an exception becomes a failed check instead of ending the test."""
        try:
            return await coro
        except Exception as exc:  # noqa: BLE001 - every failure is a result
            msg = exc.message if isinstance(exc, ToolFailed) else f"{type(exc).__name__}: {exc}"
            self.check(name, False, msg[:2000])
            if not isinstance(exc, ToolFailed):
                self.notes.append(traceback.format_exc(limit=3))
            return None

    def summary(self) -> dict:
        counts = {s: sum(c["status"] == s for c in self.checks) for s in ("pass", "FAIL", "known")}
        return {"title": self.title, **counts, "seconds": round(time.time() - self.started, 1)}

    def write(self) -> dict:
        s = self.summary()
        (self.out / "report.json").write_text(json.dumps({"summary": s, "objectives": self.objectives, "checks": self.checks,
                                                           "notes": self.notes}, indent=2, default=str), encoding="utf-8")
        lines = [f"# {self.title}: results", "",
                 f"{s['pass']} passed, {s['FAIL']} failed, {s['known']} known limitations ({s['seconds']} s).",
                 "Generated by `run_tests.py`; the tool calls are in `transcript.jsonl`.", "",
                 "| Status | Check | Detail |", "|---|---|---|"]
        for c in self.checks:
            detail = c.get("known") or ("" if c["status"] == "pass" or c["detail"] is None else json.dumps(c["detail"], default=str))
            detail = detail.replace("|", "\\|").replace("\n", " ")[:400]
            lines.append(f"| {c['status']} | {c['check']} | {detail} |")
        if self.notes:
            lines += ["", "## Notes", ""] + [f"- {n.strip()}" for n in self.notes]
        (self.out / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return s


def ids_of(created: Any) -> list[int]:
    """Entity ids from a create_geometry result (shape: {"entities": [{"ids": [...]}, ...]} or similar)."""
    out: list[int] = []

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            for k, v in x.items():
                if k in ("ids", "entity_ids") and isinstance(v, list):
                    out.extend(int(i) for i in v if isinstance(i, int))
                elif k == "id" and isinstance(v, int):
                    out.append(v)
                else:
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(created)
    return out
