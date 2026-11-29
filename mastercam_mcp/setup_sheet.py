"""Setup sheet + run sheet rendering (self-contained HTML, printable)."""

from __future__ import annotations

import base64
import datetime as _dt
import html
from pathlib import Path
from typing import Any


def _e(v: Any) -> str:
    return html.escape("" if v is None else str(v))


def _num(v: Any, digits: int = 4) -> str:
    if isinstance(v, (int, float)):
        return f"{v:.{digits}f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)
    return _e(v)


def _duration(seconds: float | None) -> str:
    if not seconds:
        return "-"
    s = int(round(seconds))
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def render(
    *,
    title: str,
    part: dict,
    machine_groups: list[dict],
    operations: list[dict],
    tools: list[dict],
    cycle: dict | None = None,
    nc_files: list[str] | None = None,
    screenshot_png: bytes | None = None,
    notes: str | None = None,
    programmer: str | None = None,
) -> str:
    units = part.get("units", "")
    times = {o["id"]: o.get("seconds") for o in (cycle or {}).get("operations", [])}
    total = (cycle or {}).get("total_seconds")
    ext = part.get("extents") or {}
    size = ext.get("size")

    # Tool list in first-use order, plus any part tools not used by an operation.
    seen: dict[int, dict] = {}
    for op in operations:
        t = op.get("tool")
        if t and t.get("number") not in seen:
            seen[t["number"]] = t
    for t in tools:
        seen.setdefault(t.get("number"), t)

    mg = machine_groups[0] if machine_groups else {}
    img = (
        f'<img class="shot" alt="Part" src="data:image/png;base64,{base64.b64encode(screenshot_png).decode()}">'
        if screenshot_png
        else ""
    )
    now = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")

    op_rows = "".join(
        f"<tr><td>{i}</td><td>{_e(op.get('name') or op.get('type'))}</td><td>{_e(op.get('type'))}</td>"
        f"<td>T{_e((op.get('tool') or {}).get('number'))}</td><td>{_e((op.get('tool') or {}).get('name'))}</td>"
        f"<td>{_num((op.get('tool') or {}).get('diameter'))}</td><td>{_num(op.get('spindle_speed'))}</td>"
        f"<td>{_num(op.get('feed_rate'), 2)}</td><td>{_num(op.get('plunge_rate'), 2)}</td>"
        f"<td>{_duration(times.get(op.get('id')))}</td>"
        f"<td>{'<b class=warn>DIRTY</b>' if op.get('dirty') else 'ok'}</td></tr>"
        for i, op in enumerate(operations, 1)
    )
    tool_rows = "".join(
        f"<tr><td>T{_e(t.get('number'))}</td><td>{_e(t.get('name'))}</td><td>{_e(t.get('type'))}</td>"
        f"<td>{_num(t.get('diameter'))}</td><td>{_num(t.get('corner_radius'))}</td><td>{_num(t.get('flute_length'))}</td>"
        f"<td>{_num(t.get('length'))}</td><td>{_e(t.get('flutes'))}</td><td>H{_e(t.get('length_offset'))}</td>"
        f"<td>D{_e(t.get('diameter_offset'))}</td></tr>"
        for t in seen.values()
    )

    run_steps = []
    run_steps.append(f"Load program: {', '.join(Path(f).name for f in nc_files) if nc_files else '(post the program first)'}")
    run_steps.append(
        "Load stock" + (f" ({' x '.join(_num(v, 3) for v in size)} {units} part envelope)" if size else "") + " and set work offset."
    )
    for t in seen.values():
        run_steps.append(
            f"Load T{t.get('number')} - {t.get('name') or t.get('type')} (dia {_num(t.get('diameter'))}); "
            f"measure length into H{t.get('length_offset')}."
        )
    for i, op in enumerate(operations, 1):
        tool = op.get("tool") or {}
        run_steps.append(
            f"Op {i}: {op.get('name') or op.get('type')} with T{tool.get('number')} "
            f"@ {_num(op.get('spindle_speed'))} RPM, F{_num(op.get('feed_rate'), 2)}"
            + (f" (~{_duration(times.get(op.get('id')))})" if times.get(op.get('id')) else "")
        )
    run_steps.append("Inspect first part before releasing the job.")
    run_html = "".join(f"<li><span class=box></span>{_e(s)}</li>" for s in run_steps)

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{_e(title)} - Setup Sheet</title>
<style>
 body{{font:13px/1.4 "Segoe UI",Arial,sans-serif;margin:24px;color:#111}}
 h1{{margin:0 0 4px;font-size:22px}} h2{{font-size:16px;border-bottom:2px solid #333;margin-top:28px}}
 table{{border-collapse:collapse;width:100%;margin-top:8px}} th,td{{border:1px solid #999;padding:4px 6px;text-align:left}}
 th{{background:#eee}} .meta td{{border:none;padding:2px 12px 2px 0}} .warn{{color:#b00}}
 .shot{{max-width:100%;max-height:420px;border:1px solid #999;margin-top:8px}}
 ol.run{{list-style:none;padding:0}} ol.run li{{padding:4px 0;border-bottom:1px dotted #bbb}}
 .box{{display:inline-block;width:12px;height:12px;border:1px solid #333;margin-right:8px;vertical-align:-1px}}
 @media print{{h2{{break-after:avoid}} .runsheet{{break-before:page}}}}
</style></head><body>
<h1>{_e(title)}</h1>
<table class="meta">
<tr><td><b>Part file</b></td><td>{_e(part.get('file'))}</td><td><b>Generated</b></td><td>{now}</td></tr>
<tr><td><b>Machine</b></td><td>{_e(mg.get('machine') or mg.get('name'))}</td><td><b>Units</b></td><td>{_e(units)}</td></tr>
<tr><td><b>Part size</b></td><td>{' x '.join(_num(v, 3) for v in size) if size else '-'}</td>
    <td><b>Est. cycle time</b></td><td>{_duration(total)}</td></tr>
<tr><td><b>NC file(s)</b></td><td colspan="3">{'<br>'.join(_e(f) for f in nc_files) if nc_files else '-'}</td></tr>
{f'<tr><td><b>Programmer</b></td><td colspan=3>{_e(programmer)}</td></tr>' if programmer else ''}
</table>
{img}
{f'<h2>Notes</h2><p>{_e(notes)}</p>' if notes else ''}
<h2>Operations ({len(operations)})</h2>
<table><tr><th>#</th><th>Operation</th><th>Type</th><th>Tool</th><th>Tool name</th><th>Dia</th><th>RPM</th>
<th>Feed</th><th>Plunge</th><th>Time</th><th>Status</th></tr>{op_rows}</table>
<h2>Tools ({len(seen)})</h2>
<table><tr><th>Tool</th><th>Name</th><th>Type</th><th>Dia</th><th>Corner R</th><th>Flute L</th><th>OAL</th>
<th>Flutes</th><th>Length ofs</th><th>Dia ofs</th></tr>{tool_rows}</table>
<div class="runsheet"><h2>Run sheet</h2><ol class="run">{run_html}</ol></div>
<p style="color:#777;margin-top:24px">Generated by Mastercam MCP. Verify all toolpaths in simulation before running.</p>
</body></html>"""
