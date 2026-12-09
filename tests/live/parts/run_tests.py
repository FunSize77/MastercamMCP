"""Run the live example-part tests against a running Mastercam with the MCP Bridge add-in.

    python "tests/live/parts/run_tests.py"              # every part
    python "tests/live/parts/run_tests.py" 01 04        # only these
    python "tests/live/parts/run_tests.py" --pipe mastercam_mcp_24868   # a specific Mastercam instance

Each part writes <part>/results/: REPORT.md, report.json, transcript.jsonl (every tool call), NC, .mcam, screenshots.
RESULTS.md here collects the summary: a full run updates its counts and keeps the notes. Nothing produced here is proven for a machine: see each REPORT.md.
"""

from __future__ import annotations

import argparse
import importlib.util
import re
import sys
import time
from pathlib import Path

import anyio

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from _harness import report, video  # noqa: E402
from _harness.live import Mcp, Report, scrub_dir  # noqa: E402


def discover(only: list[str]) -> list[Path]:
    tests = sorted(HERE.glob("[0-9][0-9] */test_*.py"))
    return [t for t in tests if not only or t.parent.name[:2] in only]


async def run_one(path: Path, pipe: str | None) -> dict:
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rep = Report(path.parent, mod.TITLE, mod.OBJECTIVES)
    print(f"\n== {mod.TITLE}", flush=True)
    try:
        async with Mcp(rep.transcript, pipe=pipe, **getattr(mod, "SERVER_OPTIONS", {})) as mcp:
            mcp.frames_dir = rep.out / "frames"
            for old in mcp.frames_dir.glob("*.png"):
                old.unlink()
            await rep.step("test ran to the end", mod.run(mcp, rep))
            await mcp.snap("finished", name="final_iso")
            gif = video.timelapse(mcp.frames, rep.out / "timelapse.gif", mod.TITLE)
            rep.check("timelapse video written", gif is not None and gif.is_file(), str(gif))
        report.write(rep, **getattr(rep, "verification", {}))
    except Exception as exc:  # noqa: BLE001
        rep.check("server session", False, f"{type(exc).__name__}: {exc}")
    summary = rep.write()
    if not getattr(rep, "verification", None):
        report.write(rep)
    scrub_dir(rep.out)  # no user folders, server names or shared-drive paths in published results
    return summary


def update_results(path: Path, results: list[dict], fresh: str) -> None:
    """Update the counts in RESULTS.md and keep everything written by hand (machine column, notes, findings).

    Rows are | Part | Machine | Passed | Failed | Known limits | Failures are |. A part with no failures gets an empty
    last column; a new failure with no explanation yet points at the part's REPORT.md. Without a RESULTS.md, or with
    no table in it, the plain summary is written instead.
    """
    if not path.exists():
        path.write_text(fresh, encoding="utf-8")
        return
    lines = path.read_text(encoding="utf-8").splitlines()
    by_title = {r["title"]: r for r in results}
    found = set()
    for i, line in enumerate(lines):
        if line.startswith("Last valid run of each part"):
            lines[i] = re.sub(r"\d{4}-\d{2}-\d{2}( \d{2}:\d{2})?", time.strftime("%Y-%m-%d %H:%M"), line, count=1)
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")] if line.startswith("| ") else []
        if len(cells) != 6 or cells[0] not in by_title:
            continue
        r = by_title[cells[0]]
        note = "" if not r["FAIL"] else (cells[5] or "see results/REPORT.md")
        lines[i] = f"| {cells[0]} | {cells[1]} | {r['pass']} | {r['FAIL']} | {r['known']} |" + (f" {note} |" if note else " |")
        found.add(cells[0])
    missing = [t for t in by_title if t not in found]
    if len(found) == 0:
        path.write_text(fresh, encoding="utf-8")
        return
    if missing:
        print(f"RESULTS.md has no row for {missing}; add one by hand.")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("only", nargs="*", help="part numbers, e.g. 01 03")
    ap.add_argument("--pipe", help="bridge pipe name (default: the shared pipe)")
    ns = ap.parse_args()
    results = []
    for t in discover(ns.only):
        results.append(anyio.run(run_one, t, ns.pipe))
    lines = ["# Live test results", "", f"Run {time.strftime('%Y-%m-%d %H:%M')}. Details in each part's `results/REPORT.md`.", "",
             "| Part | Passed | Failed | Known limits | Seconds |", "|---|---|---|---|---|"]
    lines += [f"| {r['title']} | {r['pass']} | {r['FAIL']} | {r['known']} | {r['seconds']} |" for r in results]
    if not ns.only:
        update_results(HERE / "RESULTS.md", results, "\n".join(lines) + "\n")
    print("\n" + "\n".join(lines))
    sys.exit(1 if any(r["FAIL"] for r in results) else 0)


if __name__ == "__main__":
    main()
