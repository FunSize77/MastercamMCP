# 02 Hole Block

A stepped block with holes at two levels: every drill cycle and every way of picking holes.

Machine: `VMC-3X-IN` (inch). See [Test Machines](../../Test%20Machines/README.md).

## What it proves

* drill+dwell G82, peck G83, chip break G73, tap G84, LH tap G74, bore1 G85, bore2 G86, misc1, misc2 (rigid tap with M29).
* Holes picked by arc diameter, entity ids, positions with a Z, and bolt circle.
* Each hole posts at the right X/Y, bottom Z and R plane; tap feed = rpm / TPI.

## Findings

* `feed_plane_incremental` was dropped on drill operations, so the R plane stayed absolute. Cause: Mastercam keeps one
  absolute/incremental setting for retract and R plane on drills. The add-in now sets both to the R plane's mode and
  converts or refuses a retract in the other mode. Fixed in the add-in and confirmed by the live run of 2026-11-30.
* A `tap_lh` tool posted G84 / M3 instead of G74 / M4 (the tool's spindle direction is read-only). Its operations now
  get a negative (counterclockwise) spindle speed, which posts M4 and G74 (measured). Fixed in the add-in and confirmed by the live run of 2026-11-30.
* `run_native_setup_sheet` passes no .rpx template (Mastercam needs one per machine group), and its PDF writer stops on every screenshot bitmap deleted earlier in the session.
* Fixed during the run: `check_nc_file` flagged rigid tapping (M29 S.. then G84, no M3) as a canned cycle with the spindle off.

## Results

`results/verification.html` is the report: verdict, machine and simulation environment, verification layers, NC by tool, videos (`timelapse.gif`, `material_removal.gif`), screenshots and every check. `results/REPORT.md` lists the checks, `results/transcript.jsonl` every tool call.

Run it with Mastercam open and the MCP Bridge add-in loaded:

```
python "parts/Test Parts/run_tests.py" 02
```

Nothing here is proven on a machine.
