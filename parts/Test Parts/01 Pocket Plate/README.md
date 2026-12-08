# 01 Pocket Plate

A 6 x 4 x 1.5 plate: facing, pockets with islands, remachining, an open slot, 2D chamfer, and the other contour subtypes.

Machine: `VMC-3X-IN` (inch). See [Test Machines](../../Test%20Machines/README.md).

## What it proves

* Wireframe from `create_geometry` (rounded rectangles, circles, lines, arcs) chains into every pocket and contour subtype.
* Facing, standard / remachining / island-facing / open pockets, contour basic / chamfer_2d / ramp_2d / remachining_2d / oscillate_2d.
* The posted NC removes exactly the modeled material in the independent Z-map (no gouge, nothing left).

## Findings

* `chamfer_mill` `tip_angle` was stored as the half angle: 90 failed to regenerate, 45 gave a 90-degree tool. `tip_angle`
  is now the included angle (90 = a 90-degree tool). Fixed in the add-in and confirmed by the live run of 2026-12-01.
* `oscillate_2d` cut `Oscillate.MaximumDepth` (default .5) below the requested depth. The requested depth is now the
  deepest Z (the contour runs that much higher), and `oscillate: {distance, depth}` sets the wave. Confirmed by the live
  run of 2026-12-01.
* The `remachining` pocket (.25 after .5) did not return in 30 minutes, and afterwards that Mastercam calculated no milling
  toolpaths until restarted. Cause: new remachining operations have `Remachining.DisplayStock` on, so regenerating shows
  "Machinable area for rough tool" and "Remaining stock" in Mastercam's prompt area and waits for Enter. The add-in now
  turns the stock preview off when it creates, changes or regenerates an operation. Fixed in the add-in and confirmed
  by the live run of 2026-11-30.
* An open-chain `remachining_2d` contour with `comp_side: left` cut outside the slot: Mastercam had chained the slot
  backwards. Open chains now run in the drawn direction of their curves. Fixed in the add-in and confirmed by the live
  run of 2026-12-01.

## Results

`results/verification.html` is the report: verdict, machine and simulation environment, verification layers, NC by tool, videos (`timelapse.gif`, `material_removal.gif`), screenshots and every check. `results/REPORT.md` lists the checks, `results/transcript.jsonl` every tool call.

Run it with Mastercam open and the MCP Bridge add-in loaded:

```
python "parts/Test Parts/run_tests.py" 01
```

Nothing here is proven on a machine.
