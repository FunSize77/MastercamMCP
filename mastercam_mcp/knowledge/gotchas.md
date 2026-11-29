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
