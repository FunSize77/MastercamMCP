# Live test results

Last valid run of each part on Mastercam 2027 Update 1: all eight together on 2026-12-09 08:57 (1.2.0 plus the 2D
regenerate fix below). Details in each part's `results/REPORT.md` and `results/verification.html`.

| Part | Machine | Passed | Failed | Known limits | Failures are |
|---|---|---|---|---|---|
| 01 Pocket Plate | VMC-3X-IN | 54 | 0 | 1 | |
| 02 Hole Block | VMC-3X-IN | 64 | 0 | 1 | |
| 03 HMC Cube | HMC-4X-B-IN | 46 | 0 | 2 | |
| 04 Spiral Gear | HMC-4X-B-MM | 33 | 0 | 1 | |
| 05 Edit and Safety | VMC-3X-IN | 60 | 0 | 0 | |
| 06 Run Job | 4-machine matrix | 46 | 0 | 2 | |
| 07 Turned Shaft | none yet (lathe) | 53 | 0 | 2 | |
| 08 Dome and Pocket | VMC-3X-IN | 52 | 0 | 4 | |

All parts ran on 2026-11-30 with the add-in fixes for the R plane, the LH tap, side-plane arcs, unreachable planes, the
operation lock and `run_job`; each of those now passes. Known limits: the native setup sheet, a Top-plane-only job on a
horizontal, and an inch part on a metric machine definition.

01 ran the same evening with the add-in that turns off the remachining stock preview: the remachining pocket now
regenerates in under a second (before, it waited for Enter in Mastercam's prompt area and never returned).

01, 04 and 05 ran again on 2026-12-01. These fixes are now confirmed live:
- the chamfer mill `tip_angle` is the included angle;
- `oscillate_2d` keeps the requested depth as the deepest Z;
- the metric circle mill finish spacing;
- `also_nci` copies the NCI to `output_dir`;
- `list_library_tools` reads a .tooldb (05 had been reading a holder-only library).

The native setup sheet stays a known limit. Its error ("size of rpxFiles array must equal number of selected machines")
goes away when one template per machine group is passed (`common/reports/SST/Setup Sheet (MILL).rpx` in the shared
folder). But the report then runs in a separate viewer process that stops on its own warning dialogs (one per screen
capture image it cannot find). The add-in's dialog watcher does not see that process, and Mastercam waited 14 minutes
until the dialogs were closed by hand, with no PDF written. `run_native_setup_sheet` keeps failing fast; use the HTML
setup sheet.

01 and 04 ran again later on 2026-12-01 with the open-chain fix (open chains run in the drawn direction of their
curves) and `new_file(units=metric)`. Both pass with no failures.

Mastercam's crash reporter came up during these runs while Mastercam kept running. The cause was in the add-in: when a
client hung up during a long call, flushing the unsent reply threw inside a background Task that nobody observed, and
the .NET finalizer handed it to Mastercam's crash service. Reproduced on demand (slow call, hang up, force a GC). Fixed
in the add-in and confirmed: the same reproduction no longer opens the crash reporter, and 01 and 05 pass in full with
no crash report.

Two things to avoid, found the same day:
- Giving the add-in its own function-table icons (`RES_DLL "SAME"` with embedded resources): Mastercam showed
  "Exception has been thrown by the target of an invocation" when it loaded them and crashed. It was reverted; the two
  "Unable to open resource module" lines it was meant to remove from Mastercam's Event Log are harmless.
- Moving a test Mastercam to another virtual desktop by calling the Windows desktop COM interface from inside
  Mastercam: the call blocked Mastercam's UI thread and ended in a crash report.

The full run on 2026-12-01 had no crash report, error box or crash dump. The dialog watcher fix is confirmed: the
oscillate flute-length warning (owner-drawn OK button, text in a read-only box) was read and closed by the watcher.
Mastercam's Event Log showed an internal assertion warning (`Plane::ValidPlaneType`, while fitting the view) during 03
and 04, the parts with custom tool planes; both parts pass and nothing else was logged.

07 and 08 are new on 2026-12-01: they model the part and its stock in Mastercam through the new solid tools and check
the model against the design and an independent reference model. Both pass in full. Their toolpaths come next.
Fixed in the add-in during their runs:
- face tags were read from the wrong side of Mastercam's tag map, so every face came back with no type;
- face sizes are in meters inside Mastercam and are now converted to the part's units;
- a ring-shaped flat face has no normal in Mastercam's face query; it now comes from the face's outer loop;
- a boolean remove left the used-up tool body listed;
- a profile that misses itself by a few millionths now fails with `ProfileGap` naming the gap, instead of Mastercam's "disjoint body".

The 07 and 08 toolpath templates were built on 2026-12-01 by driving Mastercam's UI, following each part's
TEMPLATE.md (what was built is noted there). Both post clean. The tests do not use them yet. Found while building them:
- **Lathe operations are invisible to the add-in.** Mastercam's operation search returns nothing for lathe ops, so
  `list_operations`, `list_tools` and `regenerate_operations` come back empty and `post_process` fails with
  `NothingToPost`. Mastercam's "post all" call does post them (checked from `execute_csharp`). Testing 07 needs an
  add-in fallback for this.
- `nc_check` does not understand lathe NC (`T0101` with no M6, X as diameter, G76): it finds no tools. `set_stock` covers
  mill stock only; the lathe bar stock and chuck were set in the UI.
- `regenerate_operations` broke the two 3D OptiRough ops that use rest material: Mastercam reported a failed regenerate
  and the toolpath was wiped. Regenerating them from Mastercam's own toolbar works. (Both fixed since: see below.)
- An op added after the file was saved under a new name got its own NCI file, so the post wrote two NC programs. Setting
  its NCI name to match the others fixed it.
- This seat's license runs 3D Dynamic OptiRough but not Raster, Waterline, Horizontal Area or Surface Rough Parallel.
  08 is finished with OptiRough passes on rest material.

08's posted program checked with a Z-map against the design (0.01 grid, 115,900 cells, the wall and fillet bands
skipped): no gouges. The flats, the pocket floor and the outside are on size (the pocket floor within .0011). The dome is
within .005 out to r .6; the stock left rises toward its base, up to .102 at r .87, where the .25 ball cannot reach into the
sharp corner between the dome and the flat top. That comes from the design, not the toolpath. One rapid (`G0 Z.0351`,
T2's approach before the dome top) passes about .011 through the uncut dome top in the Z-map; check it in simulation.
Given the stock top, `check_nc_file` reports the 3D ops' rapids as plunges below it (157 on 08). It knows only the
stock box: they go beside the block or down to levels already cut. The Z-map checks every rapid against the stock left.

## 01–08 on 1.2.0 (2026-12-09)

All eight parts pass: 408 checks, 0 failures, 14 known limits, under 5 minutes.

Found on the way: on the 1.2.0 release, 05 waited 15 minutes at one step. It deletes the chain under a contour and
regenerates. Mastercam's regenerate command does not say when an operation fails (it shows a box and leaves the op
dirty), so the server waited out its 900 s timeout before reporting it. Fixed: the add-in regenerates 2D operations
itself again (up to the first dirty 3D or lathe operation, so rest stock is built in order) and reports a failed one at
once; the server does not wait for those, and stops waiting 60 s after a failure box for the rest. 05 now takes 14 s.

## 07 and 08 toolpaths (2026-12-09)

| Part | Machine | Passed | Failed | Known limits |
|---|---|---|---|---|
| 07 Turned Shaft | none yet (lathe) | 53 | 0 | 2 |
| 08 Dome and Pocket | VMC-3X-IN | 52 | 0 | 4 |

Both tests now open their toolpath template, regenerate it, post it and check the program independently of Mastercam.

07 (lathe, needs the Lathe license; the test says so and stops if `get_part_info` shows another level):
- Lathe ops are listed, regenerated and posted through `OpData` (the API has no lathe classes). Editing one is
  refused with `NotEditable`. A regenerate leaves the program unchanged line for line.
- The program is read by the harness's lathe reader. Tools, offsets, G96 with a G50 clamp, feed per rev, the drill depth,
  the G76 thread, the groove and the cutoff all match. A turned-profile model finds no gouge and nothing left on any
  finished diameter.
- Known: the first G76 block's P word ends in 29 where a Fanuc control reads the tool angle (60 for this thread); check
  the post before running it. The Ø.6 thread relief ramps in from Ø.75 to Z-1.15 instead of stepping down at Z-1.0
  (the 35° insert's approach); the thread ends at Z-1.0, so the part is not affected.

08 (mill, rest material):
- Two add-in bugs found and fixed. (1) One pass of Mastercam's regenerate left the rest-material ops that a rebuilt
  source made dirty, and failed them when a dirty source was unselected: `regenerate_operations` now covers them in the
  same pass and waits on every op. (2) Saving a 3D high-speed op through the API, even unchanged, lost its rest-material
  settings: FINISH DOME went from 855 s to 2010 s and FINISH POCKET from 889 s to 7 s. These ops are now read-only
  through the MCP (`NotEditable`).
- The test edits CONTOUR OD's depth step. The edit regenerates CONTOUR OD and the two rest-material ops after it,
  their cycle times stay within 2% of the template's, and the program has the four depth passes.
- Known: the dome base (up to .086 left from r .7, the containment and the sharp corner), T2's first rapid (.011 into
  stock), `check_nc_file`'s stock-box plunges, and the native setup sheet.

Run all parts:

```
python "tests/live/parts/run_tests.py"
```
