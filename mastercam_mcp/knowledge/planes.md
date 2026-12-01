# Planes, WCS and work offsets

* **WCS** decides which coordinates are posted (X0 Y0 Z0 of the program).
* **Tool plane** is the direction the tool points along; new operations take the current tool plane (or `plane`).
* **Construction plane** is where new geometry is drawn and where chains are oriented.
* A plane's **work offset** (0 = G54, 1 = G55, ...) is what the post outputs for operations in that plane.

`get_state` and `list_planes` show what is current. `set_planes {all: "top"}` resets everything to Top.

## Fixture faces and multiple setups

1. `create_plane {name, base, origin, work_offset, set: [wcs, tool_plane, construction_plane]}` for each face.
2. `create_toolpath_group` per setup, so each setup's operations are together and can be posted separately.
3. Create the operations with `plane` = that plane's name.

`create_plane base` is the orientation to start from (top, front, back, bottom, left, right or a plane name), `rotate`
turns it about its own Z, `origin` is in world coordinates.

## Horizontal machines (B axis)

On a horizontal machining center the spindle points along world Y. The face toward the spindle at B0 is usually the
**front** plane; B90 / B180 / B270 are usually right / back / left, but the direction of B rotation depends on the
machine. Confirm with the machine definition and the user before posting. A post error on a plane usually means the
machine cannot reach that orientation (see `posting`).

Measured on Mastercam's generic "MILL 4 - AXIS HMC" (inch and MM): front B0, right **B-90**, back **B-180**, left
**B90**, each face posted in its own coordinates and work offset. The same post outputs a Top tool plane (normal along
the B axis, so unreachable) as **B-90 with no post error**. `post_process` flags it (`post_errors`,
`unreachable_planes`) when it is posted together with other planes that only one rotary axis cannot all reach. A job on
a single plane cannot be checked that way: before posting, check that every tool plane's Z axis (`list_planes`) is
perpendicular to the rotary axis.

## Things that bite

* Geometry for a side face must be drawn in that face's plane (`create_geometry plane: "FIXTURE B90"`) or it will not
  chain there.
* Changing the WCS after creating operations changes what they post. Regenerate and re-post.
