using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
using Mastercam.BasicGeometry;
using Mastercam.Curves;
using Mastercam.Database;
using Mastercam.IO;
using Mastercam.IO.Types;
using Mastercam.Math;
using Mastercam.Operations;
using Mastercam.Support;

namespace McamMcp.Commands
{
    /// <summary>State, wireframe, levels, planes/WCS/work offsets, toolpath groups and operation order.</summary>
    internal static class ModelCommands
    {
        private static double R(double v) => Math.Round(v, 6);
        private static double[] P(Point3D p) => new[] { R(p.x), R(p.y), R(p.z) };

        /// <summary>A world box in a plane's coordinates (rows are the plane's axes in world): the bounds of its 8 corners.</summary>
        internal static (double[] Lo, double[] Hi, bool Rotated) InWcs(MCView? wcs, Point3D min, Point3D max)
        {
            if (wcs is null) return (P(min), P(max), false);
            var m = wcs.ViewMatrix;
            var o = wcs.ViewOrigin;
            var rows = new[] { m.Row1, m.Row2, m.Row3 };
            var lo = new[] { double.MaxValue, double.MaxValue, double.MaxValue };
            var hi = new[] { double.MinValue, double.MinValue, double.MinValue };
            for (int i = 0; i < 8; i++)
            {
                double x = (i & 1) == 0 ? min.x : max.x, y = (i & 2) == 0 ? min.y : max.y, z = (i & 4) == 0 ? min.z : max.z;
                for (int k = 0; k < 3; k++)
                {
                    double c = (x - o.x) * rows[k].x + (y - o.y) * rows[k].y + (z - o.z) * rows[k].z;
                    lo[k] = Math.Min(lo[k], c);
                    hi[k] = Math.Max(hi[k], c);
                }
            }
            // Turned: some axis is not along a world axis.
            bool rotated = rows.Any(r => new[] { Math.Abs(r.x), Math.Abs(r.y), Math.Abs(r.z) }.Max() < 1 - 1e-9);
            return (lo.Select(R).ToArray(), hi.Select(R).ToArray(), rotated);
        }

        // ------------------------------------------------------------------ state

        [Command("get_state", Description = "What Mastercam is set to right now: file, units, active machine/toolpath group, WCS/tool/construction planes (with work offsets), active level, selection, counts of entities/operations/dirty operations/tools.")]
        public static object? GetState(Args a)
        {
            var geo = SearchManager.GetGeometry() ?? Array.Empty<Geometry>();
            var ops = OperationCommands.AllIds();
            var mg = Try(() => GroupManager.GetActiveMachineGroup());
            var g = Try(() => GroupManager.GetActiveGroup());
            return new Result
            {
                ["file"] = Paths.CurrentFile(),
                ["units"] = SettingsManager.Metric ? "mm" : "inch",
                ["machine_group"] = mg is null ? null : new Result
                {
                    ["id"] = mg.ID,
                    ["name"] = mg.Name,
                    ["machine"] = SystemCommands.Safe(() => GroupManager.GetMachineNameInGroup(mg)),
                },
                ["active_group"] = g is null ? null : new Result { ["id"] = g.ID, ["name"] = g.Name, ["toolpath_group"] = g.IsToolpathGroup() },
                ["wcs"] = PlaneBrief(ViewManager.WorkCoordinateSystem),
                ["tool_plane"] = PlaneBrief(ViewManager.TPlane),
                ["construction_plane"] = PlaneBrief(ViewManager.CPlane),
                ["construction_depth"] = R(ViewManager.ConstructionDepth),
                ["active_level"] = LevelsManager.GetActiveLevel(),
                ["entities"] = geo.Length,
                ["selected_entities"] = geo.Count(x => x.Selected),
                ["operations"] = ops.Length,
                ["dirty_operations"] = ops.Where(OperationCommands.IsDirty).ToList(),
                ["tools"] = (SearchManager.GetTools() ?? Array.Empty<Tool>()).Length,
            };
        }

        private static T? Try<T>(Func<T?> f) where T : class
        {
            try { return f(); } catch { return null; }
        }

        private static Result? PlaneBrief(MCView? v) => v is null ? null : new Result
        {
            ["id"] = v.ViewID,
            ["name"] = v.ViewName,
            ["work_offset"] = v.WorkOffsetNumber < 0 ? null : v.WorkOffsetNumber,
        };

        // ------------------------------------------------------------------ geometry

        [Command("create_geometry", Description = "Create wireframe. Args: entities [{type: point, at:[x,y,z]} | {type: line, from, to} | {type: arc, center, radius, start_angle, end_angle (degrees, CCW from plane X)} | {type: circle, center, radius or diameter} | {type: rectangle, corner:[x,y] or center:[x,y], width, height, corner_radius} | {type: polyline, points:[[x,y(,z)],...], closed}], plane (coordinates are in this plane; default top = world), z (depth in the plane for 2D shapes, default 0), level (default active), color. Returns the new entity ids.")]
        public static object? CreateGeometry(Args a)
        {
            if (!a.Has("entities") || a.Raw.GetProperty("entities").ValueKind != JsonValueKind.Array)
                throw new CommandException("entities must be a list", "ArgumentError");
            var plane = ToolpathCommands.Plane(a) ?? SearchManager.GetSystemView(SystemPlaneType.Top);
            double z0 = a.OptDouble("z", 0);
            int level = a.OptInt("level", LevelsManager.GetActiveLevel());
            int? color = a.Has("color") ? a.Int("color") : null;
            var made = new List<Result>();
            var created = new List<Geometry>();
            try
            {
                int i = 0;
                foreach (var raw in a.Raw.GetProperty("entities").EnumerateArray())
                {
                    var e = new Args(raw);
                    var ids = new List<int>();
                    foreach (var g in Build(e, plane, z0, i))
                    {
                        g.Level = level;
                        if (color is { } c) g.Color = c;
                        if (!g.Commit()) throw new CommandException($"entities[{i}]: Mastercam rejected the {e.String("type")}", "CommitFailed");
                        created.Add(g);
                        ids.Add(g.GetEntityID());
                    }
                    made.Add(new Result { ["type"] = e.String("type"), ["ids"] = ids });
                    i++;
                }
            }
            catch
            {
                foreach (var g in created) g.Delete(); // all or nothing
                throw;
            }
            GraphicsManager.Repaint(true);
            return new Result { ["created"] = made, ["ids"] = created.Select(g => g.GetEntityID()).ToList(), ["level"] = level, ["plane"] = plane.ViewName };
        }

        private static IEnumerable<Geometry> Build(Args e, MCView plane, double z0, int i)
        {
            string type = e.String("type").Trim().ToLowerInvariant();
            Point3D W(double[] p) => ToolpathCommands.ToWorld(plane, p[0], p[1], p.Length > 2 ? p[2] : z0);
            // Args.Point fills a missing z with 0, which would put every 2D shape at depth 0 instead of z.
            double[] Pt(string name)
            {
                if (!e.Has(name) || e.Raw.GetProperty(name).ValueKind != JsonValueKind.Array)
                    throw new CommandException($"entities[{i}]: {name} must be [x, y] or [x, y, z]", "ArgumentError");
                return Xy(e.Raw.GetProperty(name));
            }
            double[] Xy(JsonElement el)
            {
                var v = el.EnumerateArray().Select(x => x.GetDouble()).ToArray();
                if (v.Length is < 2 or > 3) throw new CommandException($"entities[{i}]: points are [x, y] or [x, y, z]", "ArgumentError");
                return v;
            }
            ArcGeometry Arc(double[] c, double r, double s, double t)
            {
                if (r <= 0) throw new CommandException($"entities[{i}]: radius must be > 0", "ArgumentError");
                // ArcGeometry takes its center in the view's axes (world point dotted with each matrix row, no origin),
                // not in world coordinates: passing the world point put arcs in side planes in the wrong place.
                var w = W(c);
                var m = plane.ViewMatrix;
                var v = new Point3D(
                    w.x * m.Row1.x + w.y * m.Row1.y + w.z * m.Row1.z,
                    w.x * m.Row2.x + w.y * m.Row2.y + w.z * m.Row2.z,
                    w.x * m.Row3.x + w.y * m.Row3.y + w.z * m.Row3.z);
                return new ArcGeometry(plane, v, r, s, t);
            }
            LineGeometry Line(double[] p, double[] q) => new(W(p), W(q));

            switch (type)
            {
                case "point":
                    yield return new PointGeometry(W(Pt("at")));
                    break;
                case "line":
                    yield return Line(Pt("from"), Pt("to"));
                    break;
                case "arc":
                    yield return Arc(Pt("center"), e.Double("radius"), e.Double("start_angle"), e.Double("end_angle"));
                    break;
                case "circle":
                    double rad = e.Has("radius") ? e.Double("radius") : e.Double("diameter") / 2;
                    yield return Arc(Pt("center"), rad, 0, 360);
                    break;
                case "rectangle":
                {
                    double w = e.Double("width"), h = e.Double("height"), cr = e.OptDouble("corner_radius", 0);
                    if (w <= 0 || h <= 0) throw new CommandException($"entities[{i}]: width and height must be > 0", "ArgumentError");
                    if (cr < 0 || 2 * cr > Math.Min(w, h) + 1e-9) throw new CommandException($"entities[{i}]: corner_radius must be between 0 and half the shorter side", "ArgumentError");
                    double[] o = e.Has("center") ? Pt("center") : Pt("corner");
                    double x0 = e.Has("center") ? o[0] - w / 2 : o[0], y0 = e.Has("center") ? o[1] - h / 2 : o[1];
                    double z = o.Length > 2 ? o[2] : z0;
                    double[] Q(double x, double y) => new[] { x, y, z };
                    double x1 = x0 + w, y1 = y0 + h;
                    yield return Line(Q(x0 + cr, y0), Q(x1 - cr, y0));
                    if (cr > 0) yield return Arc(Q(x1 - cr, y0 + cr), cr, 270, 360);
                    yield return Line(Q(x1, y0 + cr), Q(x1, y1 - cr));
                    if (cr > 0) yield return Arc(Q(x1 - cr, y1 - cr), cr, 0, 90);
                    yield return Line(Q(x1 - cr, y1), Q(x0 + cr, y1));
                    if (cr > 0) yield return Arc(Q(x0 + cr, y1 - cr), cr, 90, 180);
                    yield return Line(Q(x0, y1 - cr), Q(x0, y0 + cr));
                    if (cr > 0) yield return Arc(Q(x0 + cr, y0 + cr), cr, 180, 270);
                    break;
                }
                case "polyline":
                {
                    var pts = e.Raw.GetProperty("points").EnumerateArray().Select(Xy).ToList();
                    if (pts.Count < 2) throw new CommandException($"entities[{i}]: a polyline needs at least 2 points", "ArgumentError");
                    for (int k = 0; k + 1 < pts.Count; k++) yield return Line(pts[k], pts[k + 1]);
                    if (e.Bool("closed") && pts.Count > 2) yield return Line(pts[^1], pts[0]);
                    break;
                }
                default:
                    throw new CommandException($"entities[{i}]: unknown type '{type}' (point, line, arc, circle, rectangle, polyline)", "ArgumentError");
            }
        }

        [Command("delete_geometry", Description = "Delete entities from the part (not files). Args: ids, or level (every entity on that level). Operations chained to them keep their old toolpath until regenerated: check them.")]
        public static object? DeleteGeometry(Args a)
        {
            List<Geometry> list;
            if (a.OptIntArray("ids") is { } ids)
                list = ids.Select(id => Geometry.RetrieveEntity(id) ?? throw new CommandException($"Entity {id} not found", "NotFound")).ToList();
            else if (a.Has("level"))
                list = (SearchManager.GetGeometry() ?? Array.Empty<Geometry>()).Where(g => g.Level == a.Int("level")).ToList();
            else throw new CommandException("Pass ids or level", "ArgumentError");
            var deleted = new List<int>();
            foreach (var g in list)
            {
                int id = g.GetEntityID();
                if (g.Delete()) deleted.Add(id);
            }
            GraphicsManager.Repaint(true);
            return new Result { ["deleted"] = deleted };
        }

        [Command("set_level", Description = "Create or change a level. Args: number, name, active (make it the level new geometry goes on), visible.")]
        public static object? SetLevel(Args a)
        {
            int n = a.Int("number");
            if (n < 1) throw new CommandException("Level numbers start at 1", "ArgumentError");
            if (a.OptString("name") is { } name && !LevelsManager.SetLevelName(n, name))
                throw new CommandException($"Mastercam did not rename level {n}", "CommandFailed");
            if (a.Bool("active")) LevelsManager.AddOrSetActiveLevel(n);
            if (a.Has("visible")) LevelsManager.SetLevelVisible(n, a.Bool("visible"));
            LevelsManager.RefreshLevelsManager();
            GraphicsManager.Repaint(true);
            return PartCommands.Levels(onlyWithGeometry: false).FirstOrDefault(l => (int)l["number"]! == n)
                ?? new Result { ["number"] = n, ["name"] = LevelsManager.GetLevelName(n), ["active"] = LevelsManager.GetActiveLevel() == n };
        }

        // ------------------------------------------------------------------ planes

        [Command("list_planes", Description = "Planes (views) in the part with origin, axes and work offset; marks the current WCS, tool plane and construction plane.")]
        public static object? ListPlanes(Args a)
        {
            int wcs = ViewManager.WorkCoordinateSystem?.ViewID ?? -1, t = ViewManager.TPlane?.ViewID ?? -1, c = ViewManager.CPlane?.ViewID ?? -1;
            return (SearchManager.GetViews() ?? Array.Empty<MCView>()).Select(v =>
            {
                var r = DescribePlane(v);
                var roles = new List<string>();
                if (v.ViewID == wcs) roles.Add("wcs");
                if (v.ViewID == t) roles.Add("tool_plane");
                if (v.ViewID == c) roles.Add("construction_plane");
                r["current"] = roles;
                return r;
            }).ToList();
        }

        private static Result DescribePlane(MCView v)
        {
            var m = v.ViewMatrix;
            return new Result
            {
                ["id"] = v.ViewID,
                ["name"] = v.ViewName,
                ["origin"] = P(v.ViewOrigin),
                ["x_axis"] = P(m.Row1),
                ["y_axis"] = P(m.Row2),
                ["z_axis"] = P(m.Row3),
                ["work_offset"] = v.WorkOffsetNumber < 0 ? null : v.WorkOffsetNumber,
            };
        }

        [Command("create_plane", Description = "Create a named plane (tool/work plane). Args: name, base (top, front, back, bottom, left, right or a plane name; default top), origin [x,y,z] in world coordinates (default 0,0,0), rotate (degrees about the base plane's Z, default 0), work_offset (0 = G54, 1 = G55, ...; -1 or omitted = none), set (list of wcs, tool_plane, construction_plane to make it current). On a horizontal machine a B-axis face is usually base front rotated about world Y: use base right/left/back for B90/B270/B180.")]
        public static object? CreatePlane(Args a)
        {
            string name = a.String("name");
            if ((SearchManager.GetViews() ?? Array.Empty<MCView>()).Any(v => string.Equals(v.ViewName?.Trim(), name.Trim(), StringComparison.OrdinalIgnoreCase)))
                throw new CommandException($"A plane named '{name}' already exists (update_plane changes it)", "AlreadyExists");
            var basis = Named(a.OptString("base") ?? "top");
            var m = Rotated(basis.ViewMatrix, a.OptDouble("rotate", 0));
            var o = a.Has("origin") ? a.Point("origin") : new[] { 0.0, 0, 0 };

            // Measured: fields set before the first Commit are not reliably kept (a plane came back as "Plane" at the
            // origin), and re-committing a plane with its own name renames it "NETHOOK VIEW [n]". So: commit an empty
            // plane, set everything, commit again.
            var v = new MCView();
            if (!v.Commit()) throw new CommandException("Mastercam did not create the plane", "CommitFailed");
            v.ViewMatrix = m;
            v.ViewOrigin = new Point3D(o[0], o[1], o.Length > 2 ? o[2] : 0);
            v.ViewName = name;
            v.WorkOffsetNumber = (short)a.OptInt("work_offset", -1);
            if (!v.Commit()) { v.Delete(); throw new CommandException("Mastercam rejected the plane", "CommitFailed"); }
            var stored = (SearchManager.GetViews() ?? Array.Empty<MCView>()).FirstOrDefault(x => x.ViewID == v.ViewID) ?? v;
            if (stored.ViewName != name) throw new CommandException($"The plane was stored as '{stored.ViewName}', not '{name}'", "CommitFailed");
            ApplyRoles(stored, a.OptStringArray("set"));
            ViewManager.RefreshPlanesManager();
            return DescribePlane(stored);
        }

        [Command("update_plane", Description = "Change a plane in the part. Args: name, origin [x,y,z] (world), work_offset (-1 = none), new_name, set (list of wcs, tool_plane, construction_plane), update_operations (default true: the operations that use the plane get the change and are regenerated).")]
        public static object? UpdatePlane(Args a)
        {
            var v = Named(a.String("name"));
            if (v.ViewID <= 10 && (a.Has("origin") || a.Has("new_name")))
                throw new CommandException($"'{v.ViewName}' is a system plane; create_plane makes a copy you can move", "ArgumentError");
            bool changed = false;
            string oldName = v.ViewName;
            if (a.Has("origin")) { var o = a.Point("origin"); v.ViewOrigin = new Point3D(o[0], o[1], o.Length > 2 ? o[2] : 0); changed = true; }
            if (a.Has("work_offset")) { v.WorkOffsetNumber = (short)a.Int("work_offset"); changed = true; }
            if (a.OptString("new_name") is { } nn && nn != v.ViewName) { v.ViewName = nn; changed = true; } // never re-set the same name
            if (changed && !v.Commit()) throw new CommandException("Mastercam rejected the change", "CommitFailed");
            var stored = (SearchManager.GetViews() ?? Array.Empty<MCView>()).FirstOrDefault(x => x.ViewID == v.ViewID) ?? v;
            // Read back: a system plane can refuse a change and still report success.
            if (a.Has("work_offset") && stored.WorkOffsetNumber != (short)a.Int("work_offset"))
                throw new CommandException($"Mastercam kept work offset {stored.WorkOffsetNumber} on '{stored.ViewName}'. Make a copy with create_plane and use that.", "NotKept");
            ApplyRoles(stored, a.OptStringArray("set"));
            ViewManager.RefreshPlanesManager();
            var r = DescribePlane(stored);
            if (changed && a.Bool("update_operations", true)) r["operations"] = UpdateOperationsUsing(stored, oldName);
            return r;
        }

        /// <summary>
        /// Each operation keeps its own copy of its WCS, tool and construction planes: a new work offset on the plane posted
        /// the old one (E1 instead of E3) until every operation was changed too. Gives the operations that use the plane
        /// (by id, or by its old name) the changed plane and regenerates them.
        /// </summary>
        private static Result UpdateOperationsUsing(MCView plane, string oldName)
        {
            bool Uses(MCView? v) => v is not null && (v.ViewID == plane.ViewID || string.Equals(v.ViewName?.Trim(), oldName.Trim(), StringComparison.OrdinalIgnoreCase));
            var updated = new List<int>();
            var skipped = new List<Result>();
            foreach (var op in SearchManager.GetOperations() ?? Array.Empty<Operation>())
            {
                bool wcs = Uses(op.WCS), tp = Uses(op.ToolPlane), cp = Uses(op.ConstructionPlane);
                if (!wcs && !tp && !cp) continue;
                int id = op.GetOperationID();
                string? why = op.Locked ? "locked" : OperationCommands.GenericOp(op) ? "read-only through the API (3D high speed)" : null;
                if (why is not null) { skipped.Add(new Result { ["id"] = id, ["name"] = op.Name, ["reason"] = why }); continue; }
                if (wcs) op.WCS = plane;
                if (tp) op.ToolPlane = plane;
                if (cp) op.ConstructionPlane = plane;
                if (!ToolpathCommands.CommitOp(op)) { skipped.Add(new Result { ["id"] = id, ["name"] = op.Name, ["reason"] = "Mastercam rejected the change" }); continue; }
                op.Regenerate();
                updated.Add(id);
            }
            OperationsManager.RefreshOperationsManager(true);
            var r = new Result { ["updated"] = updated };
            if (skipped.Count > 0)
            {
                r["not_updated"] = skipped;
                r["warning"] = $"{skipped.Count} operation(s) using this plane still have the old plane and post its old values. Change them in Mastercam.";
            }
            return r;
        }

        [Command("set_planes", Description = "Set the current planes. Args: wcs, tool_plane, construction_plane (plane names, incl. top/front/...), or all (one name for all three). New operations take the tool plane; the WCS decides the coordinates posted.")]
        public static object? SetPlanes(Args a)
        {
            if (a.OptString("all") is { } all)
            {
                var v = Named(all);
                ViewManager.WorkCoordinateSystem = v;
                ViewManager.TPlane = v;
                ViewManager.CPlane = v;
            }
            if (a.OptString("wcs") is { } w) ViewManager.WorkCoordinateSystem = Named(w);
            if (a.OptString("tool_plane") is { } t) ViewManager.TPlane = Named(t);
            if (a.OptString("construction_plane") is { } c) ViewManager.CPlane = Named(c);
            ViewManager.RefreshPlanesManager();
            GraphicsManager.Repaint(true);
            return new Result
            {
                ["wcs"] = PlaneBrief(ViewManager.WorkCoordinateSystem),
                ["tool_plane"] = PlaneBrief(ViewManager.TPlane),
                ["construction_plane"] = PlaneBrief(ViewManager.CPlane),
            };
        }

        private static void ApplyRoles(MCView v, string[]? roles)
        {
            foreach (var role in roles ?? Array.Empty<string>())
            {
                switch (role.Trim().ToLowerInvariant())
                {
                    case "wcs": ViewManager.WorkCoordinateSystem = v; break;
                    case "tool_plane": case "tplane": ViewManager.TPlane = v; break;
                    case "construction_plane": case "cplane": ViewManager.CPlane = v; break;
                    default: throw new CommandException($"set: '{role}' is not wcs, tool_plane or construction_plane", "ArgumentError");
                }
            }
        }

        private static MCView Named(string name)
        {
            using var doc = JsonDocument.Parse(JsonSerializer.Serialize(new { plane = name }));
            return ToolpathCommands.Plane(new Args(doc.RootElement.Clone()))!;
        }

        /// <summary>The base plane turned about its own Z by deg (rows are the plane's X/Y/Z axes in world).</summary>
        private static Matrix3D Rotated(Matrix3D m, double deg)
        {
            if (Math.Abs(deg) < 1e-12) return m;
            double c = Math.Cos(deg * Math.PI / 180), s = Math.Sin(deg * Math.PI / 180);
            Point3D x = m.Row1, y = m.Row2;
            var nx = new Point3D(c * x.x + s * y.x, c * x.y + s * y.y, c * x.z + s * y.z);
            var ny = new Point3D(-s * x.x + c * y.x, -s * x.y + c * y.y, -s * x.z + c * y.z);
            return new Matrix3D(nx, ny, m.Row3);
        }

        // ------------------------------------------------------------------ groups and operation order

        [Command("create_toolpath_group", Description = "Create a toolpath group (e.g. one per setup) in a machine group and make it active, so new operations go there. Args: name, machine_group_id (default active).")]
        public static object? CreateToolpathGroup(Args a)
        {
            var mg = MachineCommands.ResolveMachineGroup(new Args(a.Has("machine_group_id")
                ? JsonDocument.Parse($"{{\"group_id\":{a.Int("machine_group_id")}}}").RootElement.Clone() : default));
            var g = GroupManager.NewGroup(mg, a.String("name")) ?? throw new CommandException("Mastercam did not create the group", "CommandFailed");
            GroupManager.MakeGroupCurrent(g);
            OperationsManager.RefreshOperationsManager(true);
            return new Result { ["id"] = g.ID, ["name"] = g.Name, ["machine_group_id"] = mg.ID, ["active"] = GroupManager.GetActiveGroup()?.ID == g.ID };
        }

        [Command("set_active_group", Description = "Make a toolpath (or machine) group active: new operations are added to it. Args: group_id.")]
        public static object? SetActiveGroup(Args a)
        {
            var g = GroupManager.FindGroupByID(a.Int("group_id")) ?? throw new CommandException($"Group {a.Int("group_id")} not found (list_machine_groups)", "NotFound");
            if (!GroupManager.MakeGroupCurrent(g)) throw new CommandException("Mastercam did not activate the group", "CommandFailed");
            OperationsManager.RefreshOperationsManager(true);
            return new Result { ["id"] = g.ID, ["name"] = g.Name };
        }

        private static Operation Op(int id) => SearchManager.GetOperation(id) ?? throw new CommandException($"Operation {id} not found", "NotFound");

        [Command("move_operations", Description = "Reorder operations (keeps their order among themselves). Args: ids, and one of after (operation id), before (operation id), group_id (to the end of that toolpath group; the operation is copied there and the original deleted, so it gets a new id: see new_ids).")]
        public static object? MoveOperations(Args a)
        {
            var ids = a.OptIntArray("ids") ?? throw new CommandException("Missing ids", "ArgumentError");
            var ops = ids.Select(Op).ToList();
            if (a.Has("after"))
            {
                var anchor = Op(a.Int("after"));
                foreach (var op in ops)
                {
                    if (!OperationsManager.MoveOperation(op, anchor, OperationsManager.MoveLocation.After)) throw new CommandException($"Could not move operation {op.GetOperationID()}", "CommandFailed");
                    anchor = op;
                }
            }
            else if (a.Has("before"))
            {
                var anchor = Op(a.Int("before"));
                foreach (var op in ops)
                    if (!OperationsManager.MoveOperation(op, anchor, OperationsManager.MoveLocation.Before)) throw new CommandException($"Could not move operation {op.GetOperationID()}", "CommandFailed");
            }
            else if (a.Has("group_id"))
            {
                var g = GroupManager.FindGroupByID(a.Int("group_id"));
                if (g is null || !g.IsToolpathGroup()) throw new CommandException($"Group {a.Int("group_id")} is not a toolpath group", "ArgumentError");
                // The API cannot move an operation into another group: MoveOperation(op, group) and moving after one of
                // the group's operations both report success and leave it where it was (checked after save and reopen).
                // So it is copied into the group and the original deleted; the operation gets a new id.
                var moved = new Result();
                foreach (var op in ops)
                {
                    int old = op.GetOperationID();
                    if (op.GroupNumber == g.ID) { moved[old.ToString()] = old; continue; }
                    int id = OperationsManager.CopyOperation(op, g);
                    var copy = id > 0 ? SearchManager.GetOperation(id) : null;
                    if (copy is null || copy.GroupNumber != g.ID) throw new CommandException($"Could not move operation {old} to group {g.ID}", "CommandFailed");
                    // A generic-class operation (3D high speed) loses its own settings on commit; its copy keeps the name anyway.
                    if (!OperationCommands.GenericOp(copy)) { copy.Name = op.Name; copy.Commit(); }
                    copy.Regenerate();
                    if (!op.Delete()) throw new CommandException($"Operation {old} was copied to group {g.ID} as {id} but the original could not be deleted", "CommandFailed");
                    moved[old.ToString()] = id;
                }
                OperationsManager.RefreshOperationsManager(true);
                return new Result { ["new_ids"] = moved, ["order"] = Order() };
            }
            else throw new CommandException("Pass after, before or group_id", "ArgumentError");
            OperationsManager.RefreshOperationsManager(true);
            return new Result { ["order"] = Order() };
        }

        private static List<Result> Order() => (SearchManager.GetOperations() ?? Array.Empty<Operation>())
            .Select(o => new Result { ["id"] = o.GetOperationID(), ["name"] = o.Name, ["group_id"] = o.GroupNumber }).ToList();

        [Command("copy_operations", Description = "Duplicate operations (with their geometry links). Args: ids, group_id (default: each one's own group), name_suffix (default \" COPY\"). Returns the new ids.")]
        public static object? CopyOperations(Args a)
        {
            var ids = a.OptIntArray("ids") ?? throw new CommandException("Missing ids", "ArgumentError");
            string suffix = a.Has("name_suffix") ? a.Raw.GetProperty("name_suffix").GetString() ?? "" : " COPY";
            var made = new List<int>();
            foreach (var op in ids.Select(Op))
            {
                var g = a.Has("group_id") ? GroupManager.FindGroupByID(a.Int("group_id")) : GroupManager.FindGroupByID(op.GroupNumber);
                if (g is null || !g.IsToolpathGroup()) throw new CommandException("group_id must be a toolpath group", "ArgumentError");
                int id = OperationsManager.CopyOperation(op, g);
                var copy = id > 0 ? SearchManager.GetOperation(id) : null;
                if (copy is null) throw new CommandException($"Mastercam did not copy operation {op.GetOperationID()}", "CommandFailed");
                // Renaming means a commit, which loses a generic-class (3D high speed) operation's own settings: keep its name.
                if (suffix.Length > 0 && !OperationCommands.GenericOp(copy)) { copy.Name = op.Name + suffix; copy.Commit(); }
                copy.Regenerate(); // copies come out dirty
                made.Add(id);
            }
            OperationsManager.RefreshOperationsManager(true);
            return new Result { ["new_ids"] = made };
        }

        [Command("operation_stats", Description = "Per-operation toolpath extents (WCS and world min/max) and cycle time. Args: ids (default all).")]
        public static object? OperationStats(Args a)
        {
            var ops = a.OptIntArray("ids") is { } ids ? ids.Select(Op).ToArray() : SearchManager.GetOperations() ?? Array.Empty<Operation>();
            return ops.Select(op =>
            {
                int id = op.GetOperationID();
                var r = new Result { ["id"] = id, ["name"] = op.Name, ["dirty"] = op.Dirty };
                try
                {
                    var e = OperationsManager.GetOperationExtents(id);
                    if (e.IsDataValid)
                    {
                        // Mastercam's WcsMin/WcsMax came back equal to the world values with the WCS at Z2.875, so the WCS
                        // extents are worked out here: the world box's corners in the operation's WCS.
                        var (lo, hi, rotated) = InWcs(op.WCS, e.WorldMin, e.WorldMax);
                        r["wcs"] = op.WCS?.ViewName;
                        r["wcs_min"] = lo;
                        r["wcs_max"] = hi;
                        if (rotated) r["wcs_note"] = "The WCS is turned against the world axes: these are the bounds of the world box's corners in the WCS, so they can be larger than the toolpath.";
                        r["world_min"] = P(e.WorldMin);
                        r["world_max"] = P(e.WorldMax);
                    }
                }
                catch (Exception ex) { r["extents_error"] = ex.Message; }
                r["cycle_seconds"] = SystemCommands.Safe(() => Math.Round(OperationsManager.CalcCycleTime(id), 1));
                return r;
            }).ToList();
        }
    }
}
