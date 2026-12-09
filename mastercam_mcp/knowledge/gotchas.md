# Measured Mastercam API behaviour

Facts measured live on Mastercam 2027 Update 1 that the structured tools work around. They matter when you use
`execute_csharp`.

## Operations

* A new operation (`new ContourOperation()`, ...) copies the last operation of the **same type** in the active machine
  group: cycle, cutter comp side and type, depth cuts, heights, anything set by parameter. A new machine group starts
  clean. The structured tools reset every new operation to the machine's defaults.
* An operation constructed while another machine group is active stays tied to it; committing it after that group is
  deleted leaves "ERROR IN OPERATION GROUP ASSIGNMENT" in the Toolpaths manager.
* With construction plane Front and tool plane Top, `new PocketOperation()` throws ("Pocket toolpaths require the tool
  and construction planes to match").
* `new Operation()` takes the active tool plane as its tool plane.
* New pockets and facings leave .05 (1 mm) stock; pocket stepover is a fixed .25; facing distances are for a 2" tool;
  contour lead in/out is a fixed .5 line and .5 arc (100% / 50% of a .5 reference tool).
* Facing `AcrossOverlap` / `AlongOverlap` are distances, not percent (50 means 50 inches).
* `CircleMillOperation` must use its own `Commit()`: `DrillBasedOperation.Commit(bool)` on it kills Mastercam.
* `OperationsManager.MoveOperation(op, group)` and moving after an operation in another group report success and do
  nothing; copy into the group and delete the original instead.
* Copied operations come out dirty: regenerate them.
* The API's `Operation` class only covers mill operations. `SearchManager.GetOperations()` skips lathe operations and
  `GetOperation(id)` returns null for them; `SearchManager.GetOperationIDs(true)` and `GetOperationData(id)` (`OpData`)
  see every operation. `list_operations`, `regenerate_operations`, `post_process` and `get_cycle_time` use those, so
  lathe operations are listed (`api_access: limited`), regenerated and posted, but their parameters can only be changed
  in Mastercam. Lathe feeds are per revolution (`feed_per_rev`).
* `Operation.Regenerate()` wipes OptiRough operations that use rest material. `regenerate_operations` runs Mastercam's
  own "regenerate all dirty operations" command instead: it finishes on background threads after the add-in call
  returns, so the server polls until the operations are clean, and any other dirty operation is regenerated too.
  A dialog it raises (e.g. a regeneration error) comes up when no command is running, so the add-in keeps a
  background dialog watcher on until the regenerate is done and returns those dialogs as `mastercam_messages`. An
  operation can come back clean after such an error: read the messages, not only `still_dirty`.
* One pass of that command rebuilds only what is dirty when it starts. Rebuilding a source dirties the rest-material
  operations that use it, and that pass leaves them; with a dirty source left unselected it fails them ("Source operation
  requires regeneration"). So `regenerate_operations` also marks dirty the 3D operations after the first dirty one,
  selects exactly the dirty operations, and the server waits on every operation in the file.
* Mastercam's command does not report a failed operation: it shows a box and leaves the operation dirty. So
  `regenerate_operations` regenerates dirty 2D operations itself first (up to the first dirty 3D or lathe operation)
  and returns their failures at once in `errors`/`still_dirty`; for the rest the server stops waiting 60 s after a
  failure box (`mastercam_messages`).
* The API has no class for 3D high-speed operations (OptiRough, OptiRest...) and hands them out as the generic
  `ChainBasedOperation`. Committing one, even unchanged, loses its own settings: an OptiRest op regenerated as a different
  toolpath and the rest op after it came out almost empty. They are read-only (`api_access: read-only`):
  `update_operation` and `set_operation_parameters` refuse them with `NotEditable`, and copies are not renamed.
  Change them in Mastercam. Editing a 2D operation regenerates it and then the rest-material operations that use it.
* Lathe operations need a Lathe license: without one Mastercam opens a lathe file as Design and regenerates nothing.

## Chaining

* `ChainManager.ChainAll(view)` only sees curves at Z0 of that view; with no view it fails on branching wireframe.
* Chain direction is computed in the **construction plane**; in any other plane it reads `Undefined` and cannot be set.
* `ChainGeometry` also chains whatever is already selected and leaves its curves selected.
* A filtered chain array still links to the chains left out until `ChainManager.RelinkChains`.
* A one-curve closed chain (a circle) always reads `CounterClockwise`; "setting" Clockwise reverses it.

## Planes

* Fields set on a `new MCView()` before its first `Commit()` are not reliably kept. Commit an empty view, set origin,
  matrix, name and work offset, commit again.
* Re-committing a view with its own (unchanged) name renames it "NETHOOK VIEW [n]": only set `ViewName` when it changes.

## Files

* `FileManager.SaveAs` writes STEP, Parasolid, ACIS, STL and DXF by extension. IGES opens a blocking options dialog. A
  `.sldprt` name gets a .mcam written under that name.
* After opening a STEP, Mastercam keeps the STEP as the current file name, so a plain Save would target it.

## Groups

* `GroupManager.NewGroup(null, name)` fails; toolpath groups need their machine group as parent.
* `SearchManager.GetOperations(groupId)` lists the group's direct members only.
