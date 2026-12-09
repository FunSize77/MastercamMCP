# 08 Dome and Pocket

A block with a spherical dome and a drafted pocket (inch), modeled in Mastercam through the MCP, then its 3D
toolpath template (built in Mastercam, see [TEMPLATE.md](TEMPLATE.md)) edited, regenerated, posted and Z-mapped.

Machine: `VMC-3X-IN` (inch). See [Test Machines](../../Test%20Machines/README.md).

## The part

* Block 4 x 3 from Z-1.5 to Z-.5.
* Dome: a spherical cap R1.06 centred at (-1, 0, -1.06), base Ø1.8 at Z-.5, top at Z0.
* Pocket at (1, 0): 1.25 x 1.0 with R.25 corners at its floor (Z-1), walls drafted 10 degrees, R.125 fillet around the
  floor.

Stock: 4.25 x 3.25 from Z-1.5 to Z+.05. Design volume 12.01845 in³.

`08 Dome and Pocket.step` is the same design modeled independently in another CAD program. The test compares against
it; nothing is imported from it into the model.

## What it proves

* `create_solid`:
  * extrudes the block;
  * revolves the dome profile (front plane) onto it as a boss;
  * cuts the pocket with a -10 degree draft.
* `list_solids normal=[0,0,1]` finds the block top (Z-.5) and the pocket floor (Z-1). `fillet_solid` fillets the floor by
  its face tag.
* The new faces read back with their sizes:
  * the R1.06 sphere and its centre;
  * four walls leaning 10 degrees and four 10 degree corner cones;
  * four R.125 fillet cylinders and four tori.
* A dome profile whose arc end angle was rounded (it misses its line by 4 millionths) fails with `ProfileGap` naming the
  gap, and leaves the block as it was.
* The stock is a second body on a PART STOCK level and becomes the machine group's stock (`set_stock mode=entity`).
* 24 faces; the box and the volume match the design and the reference model.

## Findings

Fixed in the add-in and confirmed by the live run of 2026-12-01:
* Face tags were read from the wrong side of Mastercam's tag map, so faces came back with no type or edges.
* Mastercam gives face sizes in meters; `list_solids` now converts them to the part's units.
* The body box came from the face boundaries, which miss the top of a dome. It now comes from Mastercam's bounding box.
* An arc ending a few millionths off its line still chains closed, but the boss fails with "would result in a disjoint
  body". `create_solid` now says what is wrong (`ProfileGap`).

## Toolpaths

* `regenerate_operations` used to leave the rest-material ops (FINISH DOME, FINISH POCKET) dirty or failed: one pass of
  Mastercam's regenerate skips the ops a rebuilt source makes dirty, and fails them when a dirty source is unselected.
  It now marks the 3D ops after the first dirty one, selects exactly the dirty ops, and waits on every op.
* Saving a 3D high-speed op through the API, even unchanged, lost its rest-material settings (FINISH DOME 855 s to
  2010 s, FINISH POCKET 889 s to 7 s). The API has only a generic class for these ops, so they are read-only through the
  MCP: `update_operation` and `set_operation_parameters` refuse them with `NotEditable`, reading still works.
* The test changes CONTOUR OD's depth step. That regenerates CONTOUR OD and the two rest-material ops after it, their
  cycle times stay within 2% of the template's, and the program has the four depth passes.
* The posted program is Z-mapped with the .5 flat and the .25 ball: no gouges, nothing left outside the skipped bands.
* Known: up to .086 left at the dome base from r .7 (FINISH DOME's containment and the sharp corner); T2's first rapid
  clips .011 of stock above the dome; `check_nc_file` (stock box only) reads the 3D rapids as plunges below the stock
  top, which the Z-map clears; the native setup sheet.

## Results

`results/REPORT.md` lists the checks, `results/transcript.jsonl` every tool call, `results/timelapse.gif` the build.

Run it with Mastercam open and the MCP Bridge add-in loaded:

```
python "parts/Test Parts/run_tests.py" 08
```
