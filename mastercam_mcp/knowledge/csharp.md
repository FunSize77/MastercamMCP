# execute_csharp cookbook

`execute_csharp` runs C# inside Mastercam on its UI thread. It is off unless the user set `MCAM_MCP_ALLOW_SCRIPTS=1` for
both the MCP server and Mastercam. Prefer the structured tools: they handle the traps in `gotchas`. `Print(x)` writes
output; the last expression is returned; `Args` holds the JSON you pass as `args`.

Imported namespaces: System, System.IO, System.Linq, System.Text, System.Collections.Generic, Mastercam.App,
Mastercam.Database, Mastercam.Database.Types, Mastercam.IO, Mastercam.IO.Types, Mastercam.Math, Mastercam.Operations,
Mastercam.Support, Mastercam.Support.Types, Mastercam.Tools, Mastercam.Curves, Mastercam.Surfaces, Mastercam.Solids,
Mastercam.GeometryUtility.

## Lines and arcs (world coordinates, Top)

```csharp
var top = SearchManager.GetSystemView(SystemPlaneType.Top);
var l = new LineGeometry(new Point3D(0, 0, 0), new Point3D(4, 0, 0)); l.Level = 2; l.Commit();
var a = new ArcGeometry(top, new Point3D(2, 1, 0), 0.25, 0, 360); a.Level = 2; a.Commit();
Print(l.GetEntityID() + " " + a.GetEntityID());
```

## Operations and their parameters

```csharp
foreach (var op in SearchManager.GetOperations())
    Print($"{op.GetOperationID()} {op.Name} {op.GetType().Name} T{op.OperationTool?.Number} dirty={op.Dirty}");
```

Value-type parameter groups must be copied, changed and written back:

```csharp
var c = (ContourOperation)SearchManager.GetOperation(3);
var dc = c.DepthCuts; dc.Enabled = true; dc.MaxRoughStep = 0.1; c.DepthCuts = dc;
c.Commit(); c.MarkDirty(); c.Regenerate();
```

(`set_operation_parameters {"DepthCuts.Enabled": true, ...}` does the same without a script.)

## Planes

```csharp
Print(ViewManager.WorkCoordinateSystem.ViewName + " / " + ViewManager.TPlane.ViewName);
foreach (var v in SearchManager.GetViews()) Print($"{v.ViewID} {v.ViewName} G5x={v.WorkOffsetNumber}");
```

## Safe habits

* Read before you write; never delete what the user made unless asked.
* Keep scripts short and synchronous; long loops freeze Mastercam's window.
* After changing operations: `OperationsManager.RefreshOperationsManager(true); GraphicsManager.Repaint(true);`
