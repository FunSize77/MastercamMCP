# 07 Turned Shaft

A turned shaft (inch), modeled in Mastercam through the MCP, then its lathe toolpath template (built in Mastercam, see
[TEMPLATE.md](TEMPLATE.md)) regenerated, posted and checked against the design.

Machine: none yet. The lathe test machine is still to come.

## The part

Turned about Z, Z0 at the front face, Ø1.75 x 2.75 long:
* a Ø.375 drilled hole .75 deep with a 118 degree point;
* a Ø.75 section for a 3/4-10 thread, .05 x 45 degree chamfer at the front;
* a Ø.6 thread relief;
* Ø1.25 with an R.125 fillet up to the shoulder;
* Ø1.75 with a .03 chamfer and a Ø1.55 x .125 groove.

Stock: Ø2.0 bar from Z+.05 to Z-3.5. Design volume 3.18625 in³.

`07 Turned Shaft.step` is the same design modeled independently in another CAD program. The test compares against it;
nothing is imported from it into the model.

## What it proves

* `create_geometry` draws the half profile in the front plane (x = radius, y = Z); `create_solid` revolves it about Z.
* The drill is its own revolved body, subtracted with `boolean_solids remove`.
* `list_solids edges=true` finds the Ø1.75 edge at Z-2.0 by position, and `chamfer_solid` chamfers it .03.
* Every face reads back with its type and size: the seven cylinder radii, three 45 degree chamfer cones, the
  59 degree half-angle drill point, the R.125 torus, and which way each of the seven flat faces points.
* The bar stock is a second body on a PART STOCK level.
* 19 faces; the box and the volume match the design and the reference model.

## Findings

Fixed in the add-in and confirmed by the live run of 2026-12-01:
* A ring-shaped flat face (a turned shoulder) has no normal in Mastercam's face query (it returned 0,0,0).
  `list_solids` now takes the normal from the face's outer boundary loop.
* After a boolean remove, Mastercam still listed the used-up drill body, with no faces. It is now left out.

Still open: lathe stock (`set_stock` sets mill stock only; the template's bar and chuck were set in Mastercam).

## Toolpaths

Needs the Lathe license: the test reads the license level from `get_part_info` and stops with a note without it.

* The API has no lathe operation classes. `list_operations`, `regenerate_operations`, `post_process` and
  `get_cycle_time` work on lathe ops through `OpData` (`api_access: limited`); changing one is refused with
  `NotEditable`. Regenerating all seven leaves the posted program unchanged line for line.
* The posted program is read by the harness's own lathe reader (`_harness/lathe.py`): tools and offsets, G96 with a G50
  clamp, feed per rev, the drill depth with its tip, the G76 thread, the groove and the cutoff. A turned-profile model
  (blade widths, facing passes, rapids into stock) finds no gouge and nothing left on any finished diameter.
* Known: the first G76 block's P word ends in 29. A Fanuc control reads that as the tool angle (60 here), so check the
  post before running it. The Ø.6 relief ramps in from Ø.75 to Z-1.15 (the 35° insert's approach) instead of stepping
  down at Z-1.0; the thread ends at Z-1.0.

## Results

`results/REPORT.md` lists the checks, `results/transcript.jsonl` every tool call, `results/timelapse.gif` the build.

Run it with Mastercam open and the MCP Bridge add-in loaded:

```
python "parts/Test Parts/run_tests.py" 07
```
