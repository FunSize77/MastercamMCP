using System;
using System.Collections.Generic;
using System.Linq;
using Mastercam.BasicGeometry;
using Mastercam.Curves;
using Mastercam.Database;
using Mastercam.Database.Types;
using Mastercam.GeometryUtility;
using Mastercam.IO;
using Mastercam.Math;
using Mastercam.Support;

namespace McamMcp.Commands
{
    internal static class PartCommands
    {
        [Command("part_info", Description = "Summary of the open part: file, units, geometry counts by type, extents, levels, machine groups, operations.")]
        public static object? PartInfo(Args a)
        {
            var r = Summary();
            r["levels"] = Levels(onlyWithGeometry: true);
            r["machine_groups"] = MachineCommands.DescribeMachineGroups();
            // The license level this file opened under: a lathe file opened without a Lathe license reads as Design,
            // and Mastercam then regenerates none of its lathe operations.
            r["license_level"] = SystemCommands.Safe(() => Configuration.GetProductLevel())?.ToString();
            r["lathe_support"] = LatheBridge.Info();
            return r;
        }

        internal static Result Summary()
        {
            var geo = SearchManager.GetGeometry() ?? Array.Empty<Geometry>();
            var counts = geo.GroupBy(g => GeometryKind(g)).OrderBy(g => g.Key)
                .ToDictionary(g => g.Key, g => (object?)g.Count());
            var ops = OperationCommands.AllIds();
            return new Result
            {
                ["file"] = Paths.CurrentFile(),
                ["units"] = SettingsManager.Metric ? "mm" : "inch",
                ["entity_count"] = geo.Length,
                ["entities_by_type"] = counts,
                ["extents"] = Extents(),
                ["operation_count"] = ops.Length,
                ["dirty_operation_count"] = ops.Count(OperationCommands.IsDirty),
            };
        }

        [Command("get_extents", Description = "Bounding box of all geometry: {min:[x,y,z], max:[x,y,z], size:[dx,dy,dz]}.")]
        public static object? GetExtents(Args a) => Extents() ?? throw new CommandException("The part has no geometry", "NoGeometry");

        /// <summary>
        /// World bounding box of all geometry. CalculateBoundingBox only measures selected entities, so all
        /// geometry is selected for the call and the user's selection is restored afterwards. If that fails,
        /// a wireframe-only estimate is returned (method says which).
        /// Note: RectangularBoundingBox with every "create" flag off returns garbage corners and leaves the
        /// entities' cached Selected flags wrong, so it is not used.
        /// </summary>
        internal static Result? Extents()
        {
            var geo = SearchManager.GetGeometry() ?? Array.Empty<Geometry>();
            if (geo.Length == 0) return null;
            if (TryCalculateBox(out var min, out var max))
                return Box(min, max, "calculate_bounding_box");
            if (TryWireframeBox(geo, out min, out max))
                return Box(min, max, "wireframe_estimate");
            return null;
        }

        private static Result Box(double[] min, double[] max, string method) => new()
        {
            ["min"] = min.Select(R).ToArray(),
            ["max"] = max.Select(R).ToArray(),
            ["size"] = max.Zip(min, (hi, lo) => R(hi - lo)).ToArray(),
            ["method"] = method,
        };

        private static bool Valid(double[] min, double[] max) =>
            min.Length == 3 && max.Length == 3 &&
            min.Concat(max).All(double.IsFinite) && min.Zip(max).All(p => p.First <= p.Second) &&
            min.Zip(max).Any(p => p.Second - p.First > 1e-9);

        private static bool TryCalculateBox(out double[] min, out double[] max)
        {
            min = max = Array.Empty<double>();
            var wasSelected = (SearchManager.GetGeometry() ?? Array.Empty<Geometry>())
                .Where(g => g.Selected).Select(g => g.GetEntityID()).ToHashSet();
            try
            {
                foreach (var g in SearchManager.GetGeometry() ?? Array.Empty<Geometry>()) { g.Selected = true; g.Commit(); }
                var bb = new double[6];
                if (!GeometryCreationManager.CalculateBoundingBox(bb)) return false;
                // Documented order: (minX, maxX, minY, maxY, minZ, maxZ).
                min = new[] { bb[0], bb[2], bb[4] };
                max = new[] { bb[1], bb[3], bb[5] };
                return Valid(min, max);
            }
            catch (Exception ex)
            {
                Log.Warn($"CalculateBoundingBox failed: {ex.Message}");
                return false;
            }
            finally
            {
                foreach (var g in SearchManager.GetGeometry() ?? Array.Empty<Geometry>())
                {
                    if (!wasSelected.Contains(g.GetEntityID())) { try { g.Selected = false; g.Commit(); } catch { /* ignore */ } }
                }
            }
        }

        /// <summary>Lines, points and arcs only (arcs bounded by their full circle): a conservative estimate.</summary>
        private static bool TryWireframeBox(Geometry[] geo, out double[] min, out double[] max)
        {
            double[] lo = { double.MaxValue, double.MaxValue, double.MaxValue };
            double[] hi = { double.MinValue, double.MinValue, double.MinValue };
            void Add(double x, double y, double z)
            {
                lo[0] = Math.Min(lo[0], x); lo[1] = Math.Min(lo[1], y); lo[2] = Math.Min(lo[2], z);
                hi[0] = Math.Max(hi[0], x); hi[1] = Math.Max(hi[1], y); hi[2] = Math.Max(hi[2], z);
            }
            foreach (var g in geo)
            {
                switch (g)
                {
                    case LineGeometry l: Add(l.Data.Point1.x, l.Data.Point1.y, l.Data.Point1.z); Add(l.Data.Point2.x, l.Data.Point2.y, l.Data.Point2.z); break;
                    case PointGeometry p: Add(p.Data.x, p.Data.y, p.Data.z); break;
                    case ArcGeometry a:
                        var c = ArcCenterWorld(a); double r = a.Data.Radius;
                        // Arcs drawn in Top lie flat at their center Z; for other planes bound the full sphere.
                        double rz = string.Equals(a.View?.ViewName, "Top", StringComparison.OrdinalIgnoreCase) ? 0 : r;
                        Add(c.x - r, c.y - r, c.z - rz); Add(c.x + r, c.y + r, c.z + rz); break;
                }
            }
            min = lo; max = hi;
            return Valid(min, max);
        }

        [Command("list_levels", Description = "Levels with names and entity counts. Args: all (bool) to include empty levels.")]
        public static object? ListLevels(Args a) => Levels(onlyWithGeometry: !a.Bool("all"));

        internal static List<Result> Levels(bool onlyWithGeometry)
        {
            var list = new List<Result>();
            int active = LevelsManager.GetActiveLevel();
            var numbers = onlyWithGeometry ? LevelsManager.GetLevelNumbersWithGeometry() : LevelsManager.GetLevelNumbersWithNames();
            foreach (int n in (numbers ?? Array.Empty<int>()).Distinct().OrderBy(x => x))
            {
                list.Add(new Result
                {
                    ["number"] = n,
                    ["name"] = LevelsManager.GetLevelName(n),
                    ["entities"] = LevelsManager.GetLevelEntityCount(n, true),
                    ["visible"] = LevelsManager.IsLevelVisible(n),
                    ["active"] = n == active,
                });
            }
            return list;
        }

        [Command("list_geometry", Description = "List entities. Args: level (int), types ([lines, arcs, points, splines, surfaces, solids, meshes]), selected_only (bool), limit (default 500).")]
        public static object? ListGeometry(Args a)
        {
            int level = a.OptInt("level", -1);
            int limit = Math.Clamp(a.OptInt("limit", 500), 1, 20000);
            var mask = MaskFrom(a.OptStringArray("types"));
            var sel = new SelectionMask(a.Bool("selected_only") ? false : true);
            if (a.Bool("selected_only")) sel.Selected = true;

            var geo = SearchManager.GetGeometry(mask, sel, level) ?? Array.Empty<Geometry>();
            return new Result
            {
                ["total"] = geo.Length,
                ["returned"] = Math.Min(limit, geo.Length),
                ["entities"] = geo.Take(limit).Select(Describe).ToList(),
            };
        }

        internal static GeometryMask MaskFrom(string[]? types)
        {
            if (types is null || types.Length == 0) return new GeometryMask(true);
            var m = new GeometryMask(false);
            foreach (var raw in types)
            {
                switch (raw.Trim().ToLowerInvariant().TrimEnd('s'))
                {
                    case "line": m.Lines = true; break;
                    case "arc": case "circle": m.Arcs = true; break;
                    case "point": m.Points = true; break;
                    case "spline": m.NBSplines = true; m.PSplines = true; break;
                    case "surface": case "surf": m.Surfs = true; break;
                    case "solid": m.Solids = true; break;
                    case "mesh": case "pmeshe": case "pmesh": m.PMeshes = true; break;
                    default: throw new CommandException($"Unknown geometry type '{raw}'", "ArgumentError");
                }
            }
            return m;
        }

        internal static Result Describe(Geometry g)
        {
            var r = new Result
            {
                ["id"] = g.GetEntityID(),
                ["type"] = GeometryKind(g),
                ["level"] = g.Level,
                ["color"] = g.Color,
                ["selected"] = g.Selected,
                ["blanked"] = g.Blanked,
            };
            switch (g)
            {
                case ArcGeometry arc:
                    var wc = ArcCenterWorld(arc);
                    r["center"] = new[] { R(wc.x), R(wc.y), R(wc.z) };
                    r["plane"] = arc.View?.ViewName;
                    r["radius"] = R(arc.Data.Radius);
                    r["start_angle"] = R(arc.Data.StartAngleDegrees);
                    r["end_angle"] = R(arc.Data.EndAngleDegrees);
                    break;
                case LineGeometry line:
                    r["start"] = new[] { R(line.Data.Point1.x), R(line.Data.Point1.y), R(line.Data.Point1.z) };
                    r["end"] = new[] { R(line.Data.Point2.x), R(line.Data.Point2.y), R(line.Data.Point2.z) };
                    break;
                case PointGeometry pt:
                    r["position"] = new[] { R(pt.Data.x), R(pt.Data.y), R(pt.Data.z) };
                    break;
            }
            return r;
        }

        /// <summary>An arc's center is stored in its view's axes (view = world dotted with each matrix row); this is world.</summary>
        internal static Point3D ArcCenterWorld(ArcGeometry a)
        {
            var c = a.Data.CenterPoint;
            if (a.View is not { } v) return c;
            var m = v.ViewMatrix;
            return new Point3D(
                c.x * m.Row1.x + c.y * m.Row2.x + c.z * m.Row3.x,
                c.x * m.Row1.y + c.y * m.Row2.y + c.z * m.Row3.y,
                c.x * m.Row1.z + c.y * m.Row2.z + c.z * m.Row3.z);
        }

        internal static string GeometryKind(Geometry g) => g switch
        {
            LineGeometry => "line",
            ArcGeometry => "arc",
            PointGeometry => "point",
            SplineGeometry => "spline",
            NURBSCurveGeometry => "nurbs_curve",
            SurfaceGeometry => "surface",
            SolidGeometry => "solid",
            _ => g.GetType().Name.Replace("Geometry", "").ToLowerInvariant(),
        };

        internal static double R(double v) => Math.Round(v, 6);
    }
}
