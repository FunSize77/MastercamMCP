# 03 HMC Cube

A 3 in cube on a horizontal's B table: four faces, one plane, work offset and toolpath group each.

Machine: `HMC-4X-B-IN` (inch). See [Test Machines](../../Test%20Machines/README.md).

## What it proves

* `create_plane` per face (origin on the face, Z0 on the face, G54 to G57), `update_plane`, `move_operations` between groups.
* Measured B mapping on Mastercam's generic HMC: front B0, right B-90, back B-180, left B90, each face in its own coordinates.
* An independent reachability check from the plane normals catches the unreachable top face.

## Findings

* Arcs drawn by `create_geometry` in any plane other than Top landed in the wrong place (Mastercam takes the arc center
  in the plane's axes). The add-in now converts the center, and `list_geometry` reports arc centers in world
  coordinates. The test now chains real corner arcs on the side faces. Fixed in the add-in and confirmed by the live run of 2026-11-30.
* The generic HMC post outputs the Top face as B-90 with no post error. `post_process` now flags tool planes that one
  rotary axis cannot all reach (`unreachable_planes`, `post_errors`), but a job on the Top plane alone cannot be checked. Fixed in the add-in and confirmed by the live run of 2026-11-30.
* Mastercam's pocket smoothing radius (default .1) leaves material in corners smaller than tool radius + .1; the test sets it by parameter path.

## Results

`results/verification.html` is the report: verdict, machine and simulation environment, verification layers, NC by tool, videos (`timelapse.gif`, `material_removal.gif`), screenshots and every check. `results/REPORT.md` lists the checks, `results/transcript.jsonl` every tool call.

Run it with Mastercam open and the MCP Bridge add-in loaded:

```
python "parts/Test Parts/run_tests.py" 03
```

Nothing here is proven on a machine.
