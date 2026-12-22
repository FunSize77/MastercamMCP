using System;
using System.Collections.Generic;
using System.Linq;
using Mastercam.Chaining;
using Mastercam.Chaining.Types;
using Mastercam.Curves;
using Mastercam.Database;
using Mastercam.Database.Types;
using Mastercam.IO;
using Mastercam.IO.Types;
using Mastercam.Math;
using Mastercam.Solids;
using Mastercam.Support;
using Mastercam.Support.Types;

namespace McamMcp.Commands
{
    /// <summary>
    /// Solid modeling: extrude and revolve (new body, cut, boss), fillet, chamfer, booleans, and a face/edge listing
    /// that gives every face a position, so later features can be aimed at it.
    /// Measured facts behind this file (Mastercam 2027):
    /// * SolidExtrudeParams.creationType is 0 new body, 1 cut, 2 boss. Revolve and draft angles are radians.
    /// * A draft only applies with SolidDraftParams.add = true.
    /// * After a revolve, the next boolean on that body fails ("would result in a disjoint body") unless the solid list is
    ///   read first: every command here reads it after it changes a solid.
    /// * Plane faces report only their normal; their position comes from chaining the face (ChainCollectionService).
    /// </summary>
    internal static class SolidCommands
    {
        private static double R(double v) => Math.Round(v, 6);
        private static double[] P(Point3D p) => new[] { R(p.x), R(p.y), R(p.z) };
        private static double Rad(double deg) => deg * Math.PI / 180;

        // Face parameters (GetFaceTypeAndParameters) come back in meters whatever the file's units (measured in an inch
        // file: a 1.06 in sphere read 0.026924); positions and radii are converted to the file's units.
        private static double PerMeter => SettingsManager.Metric ? 1000.0 : 1 / 0.0254;
        private static double L(double meters) => R(meters * PerMeter);
        private static double[] L(Point3D p) => new[] { L(p.x), L(p.y), L(p.z) };

        // ------------------------------------------------------------------ create

        [Command("create_solid", Description = "Extrude or revolve a closed chain into a solid. Args: type (extrude|revolve), entity_ids (curves of one closed chain), plane (the plane the curves lie in: top, front, ... or a plane name; default top), operation (new|cut|add; default new), body (target body id for cut/add; default the only body), name. Extrude: distance (along the plane's +Z; negative goes the other way), both_directions (bool), draft_angle (degrees; positive flares out along the extrusion, negative narrows). Revolve: axis_id (a line) or axis {from:[x,y,z], to:[x,y,z]} (world), start_angle, end_angle (degrees, default 0..360). Returns the bodies and the new faces.")]
        public static object? CreateSolid(Args a)
        {
            string type = a.String("type").Trim().ToLowerInvariant();
            int creation = (a.OptString("operation") ?? "new").Trim().ToLowerInvariant() switch
            {
                "new" => 0,
                "cut" => 1,
                "add" or "boss" => 2,
                var o => throw new CommandException($"operation '{o}': new, cut or add", "ArgumentError"),
            };
            var before = Snapshot();
            int target = creation == 0 ? 0 : TargetBody(a, before.Bodies);
            var plane = ToolpathCommands.Plane(a) ?? SearchManager.GetSystemView(SystemPlaneType.Top);
            var ids = a.OptIntArray("entity_ids") ?? throw new CommandException("entity_ids: the curves of one closed chain (list_geometry shows ids)", "ArgumentError");
            string name = a.OptString("name") ?? (type == "revolve" ? "Revolve" : "Extrude");
            var extra = new Result();
            bool ok;
            switch (type)
            {
                case "extrude":
                {
                    var chain = OneClosedChain(ids, plane);
                    double d = a.Double("distance");
                    if (d == 0) throw new CommandException("distance must not be 0", "ArgumentError");
                    var n = plane.ViewMatrix.Row3;
                    double s = d > 0 ? 1 : -1;
                    var p = new SolidExtrudeParams
                    {
                        distance = Math.Abs(d),
                        creationType = creation,
                        direction = new Point3D(s * n.x, s * n.y, s * n.z),
                        entityID = target,
                        bothDir = a.Bool("both_directions"),
                    };
                    double draft = a.OptDouble("draft_angle", 0);
                    if (Math.Abs(draft) >= 90) throw new CommandException("draft_angle must be between -90 and 90 degrees", "ArgumentError");
                    if (draft != 0) p.draft = new SolidDraftParams { angle = Rad(Math.Abs(draft)), outward = draft > 0, add = true };
                    ok = SolidOperations.SolidExtrudeFromChain(chain, p, name);
                    break;
                }
                case "revolve":
                {
                    var chain = OneClosedChain(ids, plane);
                    int axisId;
                    if (a.Has("axis_id"))
                    {
                        axisId = a.Int("axis_id");
                        if (Geometry.RetrieveEntity(axisId) is not LineGeometry)
                            throw new CommandException($"axis_id {axisId} is not a line", "ArgumentError");
                    }
                    else if (a.Has("axis"))
                    {
                        var ax = new Args(a.Raw.GetProperty("axis"));
                        var f = ax.Point("from");
                        var t = ax.Point("to");
                        var line = new LineGeometry(new Point3D(f[0], f[1], f.Length > 2 ? f[2] : 0), new Point3D(t[0], t[1], t.Length > 2 ? t[2] : 0));
                        if (!line.Commit()) throw new CommandException("Could not create the axis line", "CreateFailed");
                        axisId = line.GetEntityID();
                        extra["axis_line"] = axisId;
                    }
                    else throw new CommandException("Pass axis_id (a line) or axis {from, to}", "ArgumentError");
                    double a0 = a.OptDouble("start_angle", 0), a1 = a.OptDouble("end_angle", 360);
                    if (a1 <= a0 || a1 - a0 > 360) throw new CommandException("end_angle must be above start_angle, at most 360 degrees apart", "ArgumentError");
                    var rp = new SolidRevolveParams
                    {
                        axisEntityID = axisId,
                        startAngle = Rad(a0),
                        endAngle = Rad(a1),
                        creationType = creation,
                        entityID = target,
                    };
                    ok = SolidOperations.SolidRevolveFromChain(chain, rp, name);
                    break;
                }
                default:
                    throw new CommandException($"type '{type}': extrude or revolve", "ArgumentError");
            }
            if (!ok && ProfileGap(ids) is var gap && gap > 1e-7)
            {
                // Measured: an arc ending 4e-6 off its line still chains closed, but the boss then fails as
                // "would result in a disjoint body". Say what is really wrong.
                Snapshot();
                GraphicsManager.Repaint(true);
                throw new CommandException($"Mastercam could not build '{name}': the profile's curves miss each other by up to {gap:G3} " +
                    "(they chain within tolerance, but a solid needs them to meet exactly). Compute end angles and points instead of rounding them.", "ProfileGap");
            }
            return Finish(ok, name, before, extra);
        }

        // ------------------------------------------------------------------ modify

        [Command("fillet_solid", Description = "Constant-radius fillet on solid edges. Args: radius, edges (edge tags) and/or faces (face tags: every edge of those faces), propagate (follow tangent edges, default true), name. list_solids shows the tags.")]
        public static object? FilletSolid(Args a)
        {
            double r = a.Double("radius");
            if (r <= 0) throw new CommandException("radius must be > 0", "ArgumentError");
            var edges = (a.OptIntArray("edges") ?? Array.Empty<int>()).ToList();
            var faces = (a.OptIntArray("faces") ?? Array.Empty<int>()).ToList();
            if (edges.Count + faces.Count == 0) throw new CommandException("Pass edges and/or faces (tags from list_solids)", "ArgumentError");
            var before = Snapshot();
            CheckTags(faces, edges, before);
            string name = a.OptString("name") ?? "Fillet";
            var p = new SolidFilletParams { radius = r, propagate = a.Bool("propagate", true), filletType = FilletType.Constant };
            bool ok = SolidOperations.ConstantFillet(new List<int>(), faces, edges, p, name);
            return Finish(ok, name, before, new Result());
        }

        [Command("chamfer_solid", Description = "Chamfer solid edges. Args: distance, distance2 (unequal chamfer, optional), edges (edge tags) and/or faces (face tags), propagate (default true), name.")]
        public static object? ChamferSolid(Args a)
        {
            double d1 = a.Double("distance");
            double d2 = a.OptDouble("distance2", d1);
            if (d1 <= 0 || d2 <= 0) throw new CommandException("distances must be > 0", "ArgumentError");
            var edges = a.OptIntArray("edges") ?? Array.Empty<int>();
            var faces = a.OptIntArray("faces") ?? Array.Empty<int>();
            if (edges.Length + faces.Length == 0) throw new CommandException("Pass edges and/or faces (tags from list_solids)", "ArgumentError");
            var before = Snapshot();
            CheckTags(faces, edges, before);
            int bodyId = before.FaceBody.TryGetValue(faces.FirstOrDefault(), out var fb) ? fb
                : before.EdgeBody.TryGetValue(edges.FirstOrDefault(), out var eb) ? eb : 0;
            if (Geometry.RetrieveEntity(bodyId) is not SolidGeometry body) throw new CommandException("Could not find the solid those tags belong to", "NotFound");
            string name = a.OptString("name") ?? "Chamfer";
            var method = a.Has("distance2") ? SolidChamferMethod.TwoDistances : SolidChamferMethod.OneDistance;
            bool ok = SearchManager.CreateSolidChamfer(method, body, edges, new bool[edges.Length], faces, d1, d2, a.Bool("propagate", true), false, name);
            return Finish(ok, name, before, new Result());
        }

        [Command("boolean_solids", Description = "Combine solids. Args: operation (add|remove|common), target (body id), tools (body ids), name. remove subtracts the tools from the target.")]
        public static object? BooleanSolids(Args a)
        {
            var before = Snapshot();
            int target = a.Int("target");
            var tools = a.OptIntArray("tools") ?? throw new CommandException("tools: body ids", "ArgumentError");
            var all = new[] { target }.Concat(tools).ToArray();
            foreach (int id in all)
                if (!before.Bodies.Contains(id)) throw new CommandException($"{id} is not a solid body (list_solids)", "NotFound");
            string name = a.OptString("name") ?? "Boolean";
            var geo = all.Select(id => Geometry.RetrieveEntity(id)!).ToArray();
            Geometry? res = (a.OptString("operation") ?? "").Trim().ToLowerInvariant() switch
            {
                "add" => SearchManager.CreateSolidBooleanAdd(geo, name),
                "remove" => SearchManager.CreateSolidBooleanRemove(geo, name),
                "common" => SearchManager.CreateSolidBooleanCommon(geo, name),
                var o => throw new CommandException($"operation '{o}': add, remove or common", "ArgumentError"),
            };
            return Finish(res != null, name, before, new Result { ["result_body"] = res?.GetEntityID() });
        }

        // ------------------------------------------------------------------ query

        [Command("list_solids", Description = "Solid bodies with their faces: tag, type (plane, cylinder, cone, sphere, torus, ...), normal of planes, axis/radius of round faces, the box around the face boundary (min/max), and the face's edge tags. Args: body (id; default all), type (only faces of this type), normal ([x,y,z]: only plane faces facing that way), boundaries (default true), edges (default false: true adds every edge's start/end/mid points).")]
        public static object? ListSolids(Args a)
        {
            var bodies = Refresh();
            if (a.Has("body")) bodies = bodies.Where(b => b == a.Int("body")).ToArray();
            string? type = a.OptString("type")?.Trim().ToLowerInvariant();
            double[]? normal = a.Has("normal") ? a.Point("normal") : null;
            bool boundaries = a.Bool("boundaries", true), withEdges = a.Bool("edges", false);
            var list = new List<Result>();
            foreach (int b in bodies)
            {
                var g = Geometry.RetrieveEntity(b);
                var faces = new List<Result>();
                var edgeTags = new SortedSet<int>();
                double[] lo = { double.MaxValue, double.MaxValue, double.MaxValue }, hi = { double.MinValue, double.MinValue, double.MinValue };
                foreach (int f in FaceTags(b))
                {
                    var info = FaceInfo(f, true); // the body box needs every boundary
                    if (info.TryGetValue("min", out var mn) && mn is double[] fmin && info.TryGetValue("max", out var mx) && mx is double[] fmax)
                        for (int k = 0; k < 3; k++) { lo[k] = Math.Min(lo[k], fmin[k]); hi[k] = Math.Max(hi[k], fmax[k]); }
                    foreach (int e in (int[])info["edges"]!) edgeTags.Add(e);
                    if (type != null && (string)info["type"]! != type) continue;
                    if (normal != null && !(info.TryGetValue("normal", out var nobj) && nobj is double[] nv &&Dot(nv, Unit(normal)) > 0.9999)) continue;
                    if (!boundaries) { info.Remove("min"); info.Remove("max"); }
                    faces.Add(info);
                }
                var box = BodyBox(b); // face boundaries miss a dome's top: they are only the loops around each face
                var body = new Result
                {
                    ["id"] = b,
                    ["name"] = (g as SolidGeometry)?.Name,
                    ["level"] = g?.Level,
                    ["face_count"] = FaceTags(b).Count,
                    ["edge_count"] = edgeTags.Count,
                    ["min"] = box?.Min ?? (lo[0] <= hi[0] ? lo.Select(R).ToArray() : null),
                    ["max"] = box?.Max ?? (lo[0] <= hi[0] ? hi.Select(R).ToArray() : null),
                    ["faces"] = faces,
                };
                if (withEdges) body["edges"] = edgeTags.Select(EdgeInfo).ToList();
                list.Add(body);
            }
            return new Result { ["bodies"] = list };
        }

        // ------------------------------------------------------------------ helpers

        private sealed record State(int[] Bodies, Dictionary<int, int> FaceBody, Dictionary<int, int> EdgeBody);

        /// <summary>Reads the solid list (which also brings a just-revolved body up to date) and maps faces/edges to bodies.</summary>
        private static State Snapshot()
        {
            var bodies = Refresh();
            var faces = new Dictionary<int, int>();
            var edges = new Dictionary<int, int>();
            foreach (int b in bodies)
                foreach (int f in FaceTags(b))
                {
                    faces[f] = b;
                    foreach (int e in SearchManager.GetEdgeTagsFromFace(f) ?? Array.Empty<int>()) edges[e] = b;
                }
            return new State(bodies, faces, edges);
        }

        // Measured: after a boolean remove, GetSolidBodyEntities still lists the tool body (kept in the boolean's
        // history) with no faces left. Only bodies with faces are real.
        private static int[] Refresh() => (SearchManager.GetSolidBodyEntities() ?? Array.Empty<int>()).Where(b => FaceTags(b).Count > 0).ToArray();

        // The map runs persistent id -> face tag (measured): the tags are its values.
        private static List<int> FaceTags(int body) =>
            SearchManager.GetFaceTagsAndPidMapFromBodyEntity(body)?.Values.ToList() ?? new List<int>();

        private static int TargetBody(Args a, int[] bodies)
        {
            if (a.Has("body"))
            {
                int b = a.Int("body");
                if (!bodies.Contains(b)) throw new CommandException($"{b} is not a solid body (list_solids)", "NotFound");
                return b;
            }
            return bodies.Length switch
            {
                0 => throw new CommandException("There is no solid to cut or add to: create one with operation new first", "NotFound"),
                1 => bodies[0],
                _ => throw new CommandException($"Several solids ({string.Join(", ", bodies)}): pass body", "AmbiguousBody"),
            };
        }

        private static void CheckTags(IEnumerable<int> faces, IEnumerable<int> edges, State s)
        {
            foreach (int f in faces) if (!s.FaceBody.ContainsKey(f)) throw new CommandException($"Face {f} is not on any solid (list_solids)", "NotFound");
            foreach (int e in edges) if (!s.EdgeBody.ContainsKey(e)) throw new CommandException($"Edge {e} is not on any solid (list_solids edges: true)", "NotFound");
        }

        /// <summary>One closed chain of exactly the given curves, chained in their own plane from an empty selection.</summary>
        private static Chain OneClosedChain(int[] ids, MCView plane)
        {
            var geo = ids.Select(id => Geometry.RetrieveEntity(id) as CurveGeometry
                ?? throw new CommandException($"Entity {id} is not a curve (list_geometry shows ids)", "NotFound")).Cast<Geometry>().ToArray();
            var wanted = ids.ToHashSet();
            var cplane = ViewManager.CPlane;
            try
            {
                ViewManager.CPlane = plane;
                ToolpathCommands.ClearChaining();
                // ChainGeometry can also return chains of curves chained earlier: keep the ones made of these curves only.
                // Curves on a hidden level gave "0 chains"; their levels are shown while chaining.
                Chain[] raw;
                using (new ToolpathCommands.LevelsShown(geo)) raw = ChainManager.ChainGeometry(geo) ?? Array.Empty<Chain>();
                var chains = raw
                    .Where(c => (ChainManager.GetGeometryInChain(c) ?? Array.Empty<CurveGeometry>()).All(g => wanted.Contains(g.GetEntityID())))
                    .ToArray();
                if (chains.Length != 1)
                    throw new CommandException($"The curves form {chains.Length} chains; pass the curves of one closed profile", "NoChains");
                var ch = chains[0];
                if (!ch.IsClosed) throw new CommandException("The profile is open: close it (a revolve profile closes along its axis too)", "OpenChain");
                int used = (ChainManager.GetGeometryInChain(ch) ?? Array.Empty<CurveGeometry>()).Length;
                if (used != ids.Length) throw new CommandException($"Only {used} of the {ids.Length} curves are in the closed chain", "ChainMismatch");
                return ch;
            }
            finally
            {
                ToolpathCommands.ClearChaining();
                ViewManager.CPlane = cplane;
            }
        }

        /// <summary>Largest distance from a curve end to the nearest end of another curve in the profile.</summary>
        private static double ProfileGap(int[] ids)
        {
            var curves = ids.Select(id => Geometry.RetrieveEntity(id) as CurveGeometry).Where(c => c != null).ToList();
            double worst = 0;
            for (int i = 0; i < curves.Count; i++)
                foreach (var p in new[] { curves[i]!.EndPoint1, curves[i]!.EndPoint2 })
                {
                    double best = double.MaxValue;
                    for (int j = 0; j < curves.Count; j++)
                        if (j != i)
                            foreach (var q in new[] { curves[j]!.EndPoint1, curves[j]!.EndPoint2 })
                                best = Math.Min(best, Math.Sqrt((p.x - q.x) * (p.x - q.x) + (p.y - q.y) * (p.y - q.y) + (p.z - q.z) * (p.z - q.z)));
                    if (best < double.MaxValue) worst = Math.Max(worst, best);
                }
            return worst;
        }

        private static Result Finish(bool ok, string name, State before, Result extra)
        {
            var after = Snapshot();
            GraphicsManager.Repaint(true);
            if (!ok)
                throw new CommandException($"Mastercam could not build '{name}'. Nothing changed; see mastercam_messages for its reason.", "SolidFailed");
            var newFaces = after.FaceBody.Keys.Where(f => !before.FaceBody.ContainsKey(f)).ToList();
            extra["ok"] = true;
            extra["name"] = name;
            extra["bodies"] = after.Bodies;
            extra["created_bodies"] = after.Bodies.Except(before.Bodies).ToArray();
            extra["removed_bodies"] = before.Bodies.Except(after.Bodies).ToArray();
            extra["face_count"] = after.FaceBody.Count;
            extra["new_faces"] = newFaces.Take(60).Select(f => FaceInfo(f, true)).ToList();
            if (newFaces.Count > 60) extra["new_faces_omitted"] = newFaces.Count - 60;
            return extra;
        }

        /// <summary>Mastercam's box around one body: CalculateBoundingBox measures the selection, so select only the body
        /// and put the user's selection back.</summary>
        private static (double[] Min, double[] Max)? BodyBox(int id)
        {
            var all = SearchManager.GetGeometry() ?? Array.Empty<Geometry>();
            var was = all.Where(g => g.Selected).Select(g => g.GetEntityID()).ToHashSet();
            try
            {
                foreach (var g in all) if (g.Selected) { g.Selected = false; g.Commit(); }
                if (Geometry.RetrieveEntity(id) is not { } body) return null;
                body.Selected = true; body.Commit();
                var bb = new double[6];
                if (!Mastercam.GeometryUtility.GeometryCreationManager.CalculateBoundingBox(bb)) return null;
                // (minX, maxX, minY, maxY, minZ, maxZ)
                var min = new[] { R(bb[0]), R(bb[2]), R(bb[4]) };
                var max = new[] { R(bb[1]), R(bb[3]), R(bb[5]) };
                return min.Concat(max).All(double.IsFinite) && min.Zip(max).All(p => p.First <= p.Second) ? (min, max) : null;
            }
            catch (Exception ex)
            {
                Log.Warn($"Box of body {id}: {ex.Message}");
                return null;
            }
            finally
            {
                foreach (var g in SearchManager.GetGeometry() ?? Array.Empty<Geometry>())
                {
                    bool want = was.Contains(g.GetEntityID());
                    if (g.Selected != want) { try { g.Selected = want; g.Commit(); } catch { /* ignore */ } }
                }
            }
        }

        private static Result FaceInfo(int tag, bool boundary)
        {
            var r = new Result { ["tag"] = tag };
            var f = SearchManager.GetFaceTypeAndParameters(tag);
            string kind = (f?.ResultType?.ToString() ?? "unknown").ToLowerInvariant();
            r["type"] = kind;
            switch (kind)
            {
                case "plane":
                {
                    var n = SearchManager.GetFaceNormal(tag);
                    // Measured: GetFaceNormal returns 0,0,0 for a ring-shaped face (a turned shoulder). The largest
                    // boundary loop runs counterclockwise about the outward normal on every face checked, so use it.
                    r["normal"] = n.x * n.x + n.y * n.y + n.z * n.z > 0.25 ? P(n) : OuterLoopNormal(tag);
                    break;
                }
                case "cylinder" when f!.Cylinder is { } c:
                    r["axis_point"] = L(c.Axis.BodyLoc); r["axis"] = P(c.Axis.NormalVec); r["radius"] = L(c.Radius);
                    break;
                case "cone" when f!.Cone is { } c:
                    r["axis_point"] = L(c.Axis.BodyLoc); r["axis"] = P(c.Axis.NormalVec); r["radius"] = L(c.Radius);
                    r["half_angle"] = R(c.SemiAngle * 180 / Math.PI);
                    break;
                case "sphere" when f!.Sphere is { } c:
                    r["center"] = L(c.Axis.BodyLoc); r["radius"] = L(c.Radius);
                    break;
                case "torus" when f!.Torus is { } c:
                    r["center"] = L(c.Axis.BodyLoc); r["axis"] = P(c.Axis.NormalVec); r["major_radius"] = L(c.MajRadius); r["minor_radius"] = L(c.MinRadius);
                    break;
            }
            r["edges"] = SearchManager.GetEdgeTagsFromFace(tag) ?? Array.Empty<int>();
            if (boundary && Loops(tag, false)?.SelectMany(l => l).ToList() is { Count: > 0 } pts)
            {
                r["min"] = new[] { R(pts.Min(p => p.x)), R(pts.Min(p => p.y)), R(pts.Min(p => p.z)) };
                r["max"] = new[] { R(pts.Max(p => p.x)), R(pts.Max(p => p.y)), R(pts.Max(p => p.z)) };
            }
            return r;
        }

        private static Result EdgeInfo(int tag)
        {
            var r = new Result { ["tag"] = tag };
            if (Loops(tag, true)?.SelectMany(l => l).ToList() is { Count: > 0 } pts)
            {
                r["start"] = P(pts[0]);
                r["mid"] = P(pts[pts.Count / 2]);
                r["end"] = P(pts[^1]);
            }
            return r;
        }

        /// <summary>Newell normal of a face's largest boundary loop (the outer loop), or null.</summary>
        private static double[]? OuterLoopNormal(int tag)
        {
            double[]? best = null;
            double bestArea = 0;
            foreach (var l in Loops(tag, false) ?? new List<List<Point3D>>())
            {
                double nx = 0, ny = 0, nz = 0;
                for (int i = 0; i < l.Count; i++)
                {
                    var a = l[i];
                    var b = l[(i + 1) % l.Count];
                    nx += (a.y - b.y) * (a.z + b.z); ny += (a.z - b.z) * (a.x + b.x); nz += (a.x - b.x) * (a.y + b.y);
                }
                double n = Math.Sqrt(nx * nx + ny * ny + nz * nz);
                if (n > bestArea) { bestArea = n; best = new[] { R(nx / n), R(ny / n), R(nz / n) }; }
            }
            return best;
        }

        /// <summary>Point loops around a face (one per boundary loop) or along one edge, from a chain of that face or edge.</summary>
        private static List<List<Point3D>>? Loops(int tag, bool edge)
        {
            ChainCollectionService? svc = null;
            ChainProcessContext? ctx = null;
            try
            {
                svc = new ChainCollectionService();
                ChainUse use = ChainUseType.Machining;
                ctx = svc.LoadProcessContext(use);
                if (edge) ctx.AddSolidEdgeChainSingle(tag, 0.5);
                else ctx.AddFaceChain(tag, true);
                return (svc.ExpandedCurvesAsPoints(use) ?? new List<List<VecBase<double>>>())
                    .Select(l => l.Select(v => new Point3D(v[0], v[1], v[2])).ToList()).ToList();
            }
            catch (Exception ex)
            {
                Log.Warn($"Boundary of {(edge ? "edge" : "face")} {tag}: {ex.Message}");
                return null;
            }
            finally
            {
                ctx?.Dispose();
                svc?.Dispose();
            }
        }

        private static double[] Unit(double[] v)
        {
            double n = Math.Sqrt(v.Sum(x => x * x));
            if (n == 0) throw new CommandException("normal must not be zero", "ArgumentError");
            return v.Select(x => x / n).ToArray();
        }

        private static double Dot(double[] p, double[] q) => p[0] * q[0] + p[1] * q[1] + p[2] * q[2];
    }
}
