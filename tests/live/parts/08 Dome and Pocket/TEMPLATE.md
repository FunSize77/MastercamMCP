# 08 Dome and Pocket: building the toolpath template

The test models the part and its stock. You program it once in Mastercam, the normal way. Afterwards the test opens
your file, changes one 2D operation through the MCP (the 3D ones are read-only), regenerates, posts and checks the NC with a Z-map against the design.
About 20–30 minutes.

## Start

1. Run the test once (`python "tests/live/parts/run_tests.py" 08`). It saves
   `08 Dome and Pocket/results/08 Dome and Pocket.mcam` with:
   * the model on level 1;
   * the stock solid on level 2 (4.25 x 3.25, Z-1.5 to Z+.05), already set as the stock;
   * the `MILL DEFAULT` machine group.
2. Material: 6061 aluminum. Choose your own feeds and speeds. Z0 is the top of the dome, XY0 the center of the block.

## Operations

Use these exact names and tool numbers: the test finds the operations by name. The toolpath type in brackets is a
suggestion; any equivalent Mastercam toolpath is fine. Use only flat end mills and ball mills, which are the shapes the
Z-map knows.

| # | Name | Tool | What |
|---|---|---|---|
| 1 | `ROUGH` | T1 .5 flat end mill, 3 flute | Rough the whole part out of the stock, containment around the stock. Leave .02; stepdown about .25 [3D Dynamic OptiRough or Area Roughing] |
| 2 | `CONTOUR OD` | T1 | Finish the 4 x 3 outside walls down to Z-1.5 [2D Contour] |
| 3 | `FINISH FLATS` | T1 | The flat top at Z-.5 around the dome and the pocket, and the pocket floor at Z-1 [3D Area / Horizontal Area] |
| 4 | `FINISH DOME` | T2 .25 ball mill, 2 flute | The dome, stepover about .01 [3D Raster or Scallop, contained to the dome] |
| 5 | `FINISH POCKET` | T2 | The drafted walls and the R.125 floor fillet (the ball fits it exactly), stepdown about .01 [3D Waterline, contained to the pocket] |

Make sure all five regenerate and post with no errors.

## Save

Save as `08 Dome and Pocket/template/08 Dome and Pocket template.mcam`. That folder is committed; `results/` is not.

## As built (2026-12-01)

This seat's license has no Raster, Waterline or Horizontal Area, so every 3D pass is Dynamic OptiRough. The template
has six ops:

| Op | Settings |
|---|---|
| `ROUGH` | T1, leaves .02, .25 stepdown, flood |
| `CONTOUR OD` | 2D contour, comp left, to Z-1.5 |
| `FINISH FLATS` | OptiRough at the flat depths only, leaves 0 |
| `FINISH DOME` | T2, contained to the r.9 circle on level 3 `CONTAINMENT`, .015 stepdown with .005 step-up, rest material |
| `FINISH POCKET` | T2, contained inside the pocket outline, .01 stepdown with .005 step-up, rest material |
| `FINISH DOME TOP` | T2, pocket at Z0 inside the r.25 circle, .02 stepover. A Z-level pass leaves the near-flat top of the dome, so this op was added |

`regenerate_operations` regenerates all six with Mastercam's own command, rest material included. The four OptiRough ops
are read-only through the MCP: change them in Mastercam (see RESULTS.md). All six ops post to one program.
