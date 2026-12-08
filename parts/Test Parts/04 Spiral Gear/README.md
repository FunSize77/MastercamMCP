# 04 Spiral Gear

The example print's spiral gear (teeth out of scope): keyway through the bore and a radial M8 x 1.25, metric.

Machine: `HMC-4X-B-MM` (mm). See [Test Machines](../../Test%20Machines/README.md).

## What it proves

* A metric job: metric configuration, mm STEP, metric machine, tools, feeds and G21 NC.
* Stock from the modeled turned blank (merged STOCK STEP, `set_stock` entity).
* Keyway by an open-chain contour with depth cuts, verified in the Z-map; spot / 6.8 drill / M8 tap from a plane on the taper, tap feed = pitch x rpm.

## Findings

* There was no server tool for units: a mm STEP opens as inch in an inch session, and the test switched to metric with
  `execute_csharp`. `new_file` now takes `units` (inch or metric). Confirmed by the live run of 2026-12-01.
* The keyway contour with `comp_side: left` (the slot side of the drawn direction) put the cutter outside the slot: Mastercam had chained it backwards. Open chains now run in the drawn direction of
  their curves. Fixed in the add-in and confirmed by the live run of 2026-12-01. The test still detects a wrong side with `operation_stats`.
* `create_circle_mill` defaulted its finish spacing to 0.005 in any units: 0.005 mm in a metric part. The default is now
  0.12 mm in a metric part. Fixed in the add-in and confirmed by the live run of 2026-12-01.

## Results

`results/verification.html` is the report: verdict, machine and simulation environment, verification layers, NC by tool, videos (`timelapse.gif`, `material_removal.gif`), screenshots and every check. `results/REPORT.md` lists the checks, `results/transcript.jsonl` every tool call.

Run it with Mastercam open and the MCP Bridge add-in loaded:

```
python "parts/Test Parts/run_tests.py" 04
```

Nothing here is proven on a machine.
