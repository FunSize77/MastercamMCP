using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Text.Json;
using Mastercam.BasicGeometry;
using Mastercam.Curves;
using Mastercam.Database;
using Mastercam.Database.Types;
using Mastercam.IO;
using Mastercam.IO.Types;
using Mastercam.Operations;
using Mastercam.Operations.Types;
using Mastercam.Support;

namespace McamMcp.Commands
{
    /// <summary>
    /// Structured creation of tools and 2D toolpaths, plus generic get/set of any operation parameter.
    /// Everything is created in the active machine group / toolpath group, exactly as the UI would.
    /// </summary>
    internal static class ToolpathCommands
    {
        // ------------------------------------------------------------------ tools

        private static readonly Dictionary<string, Type> ToolTypes = new(StringComparer.OrdinalIgnoreCase)
        {
            ["flat_endmill"] = typeof(Mastercam.Tools.EndMillFlatTool),
            ["endmill"] = typeof(Mastercam.Tools.EndMillFlatTool),
            ["bull_endmill"] = typeof(Mastercam.Tools.EndMillBullnoseTool),
            ["ball_endmill"] = typeof(Mastercam.Tools.EndMillSphericalTool),
            ["drill"] = typeof(Mastercam.Tools.DrillTool),
            ["spot_drill"] = typeof(Mastercam.Tools.SpotDrillTool),
            ["center_drill"] = typeof(Mastercam.Tools.CenterDrillTool),
            ["tap_rh"] = typeof(Mastercam.Tools.TapRHTool),
            ["tap_lh"] = typeof(Mastercam.Tools.TapLHTool),
            ["reamer"] = typeof(Mastercam.Tools.ReamerTool),
            ["bore_bar"] = typeof(Mastercam.Tools.BoreTool),
            ["counterbore"] = typeof(Mastercam.Tools.CounterBoreTool),
            ["countersink"] = typeof(Mastercam.Tools.CounterSinkTool),
            ["chamfer_mill"] = typeof(Mastercam.Tools.ChamferMillTool),
            ["face_mill"] = typeof(Mastercam.Tools.FaceMillTool),
            ["slot_mill"] = typeof(Mastercam.Tools.SlotMillTool),
            ["thread_mill"] = typeof(Mastercam.Tools.ThreadMillTool),
            ["high_feed_mill"] = typeof(Mastercam.Tools.HighFeedMillTool),
            ["engrave"] = typeof(Mastercam.Tools.EngraveTool),
            ["taper_mill"] = typeof(Mastercam.Tools.TaperedMillTool),
            ["lollipop"] = typeof(Mastercam.Tools.LollipopMillTool),
            ["dovetail"] = typeof(Mastercam.Tools.DoveMillTool),
            ["radius_mill"] = typeof(Mastercam.Tools.RadiusMillTool),
        };

        [Command("create_tool", Description = "Create a tool in the part. Args: type (flat_endmill, bull_endmill, ball_endmill, drill, spot_drill, center_drill, tap_rh, tap_lh, reamer, bore_bar, counterbore, countersink, chamfer_mill, face_mill, slot_mill, thread_mill, high_feed_mill, engrave, taper_mill, lollipop, dovetail, radius_mill), diameter, number (default next free), corner_radius, length_offset/diameter_offset (default number), length, flute_length, shoulder_length, flutes, tip_angle (included angle, e.g. 90 for a 90-degree chamfer mill or spot drill), threads (taps: threads per inch, or pitch in mm for metric parts - without it taps post F0), name, rpm, feed, plunge_feed, retract_feed.")]
        public static object? CreateTool(Args a)
        {
            string type = a.String("type");
            if (!ToolTypes.TryGetValue(type, out var cls))
                throw new CommandException($"Unknown tool type '{type}'. Use one of: {string.Join(", ", ToolTypes.Keys)}", "ArgumentError");
            double dia = a.Double("diameter");
            if (dia <= 0) throw new CommandException("diameter must be > 0", "ArgumentError");

            var existing = SearchManager.GetTools() ?? Array.Empty<Tool>();
            int number = a.OptInt("number", existing.Length == 0 ? 1 : existing.Max(t => t.Number) + 1);
            // Mastercam takes a second tool with a number already used, and from then on tool_number picks the first one:
            // a new T4 chamfer mill was created, and the contour asked for T4 got the old 1/32 ball.
            if (existing.FirstOrDefault(t => t.Number == number) is { } taken)
                throw new CommandException($"Tool number {number} is already used by '{taken.Name}' ({taken.GetType().Name}, diameter {taken.Diameter:0.####}). " +
                    "Use another number, or that tool (list_tools).", "AlreadyExists");
            if (a.Has("flute_length") && a.Has("length") && a.Double("flute_length") > a.Double("length"))
                throw new CommandException($"flute_length {a.Double("flute_length")} is longer than the overall length {a.Double("length")}", "ArgumentError");
            if (a.Has("tip_diameter") && cls != typeof(Mastercam.Tools.ChamferMillTool))
                throw new CommandException($"tip_diameter applies to chamfer mills, not {type}", "ArgumentError");
            if (a.Has("tip_diameter") && (a.Double("tip_diameter") < 0 || a.Double("tip_diameter") >= dia))
                throw new CommandException($"tip_diameter must be at least 0 and smaller than the diameter {dia}", "ArgumentError");

            var tool = (Tool)Activator.CreateInstance(cls)!;
            tool.Diameter = dia;
            tool.Number = number;
            tool.LengthOffset = a.OptInt("length_offset", number);
            tool.DiameterOffset = a.OptInt("diameter_offset", number);
            if (a.Has("corner_radius")) tool.CornerRadius = a.Double("corner_radius");
            if (a.Has("length")) tool.Length = a.Double("length");
            if (a.Has("flute_length")) tool.FluteLength = a.Double("flute_length");
            if (a.Has("shoulder_length")) tool.ShoulderLength = a.Double("shoulder_length");
            if (a.Has("flutes")) tool.Flutes = (short)a.Int("flutes");
            // tip_angle is the included angle. A chamfer mill stores the half angle (90 failed to regenerate; 45 gave a 90-degree tool).
            if (a.Has("tip_angle")) tool.TipAngle = tool is Mastercam.Tools.ChamferMillTool ? a.Double("tip_angle") / 2 : a.Double("tip_angle");
            if (a.Has("rpm")) tool.RPM = a.Int("rpm");
            if (a.Has("feed")) tool.Feed = a.Double("feed");
            if (a.Has("plunge_feed")) tool.PlungeFeed = a.Double("plunge_feed");
            if (a.Has("retract_feed")) tool.RetractFeed = a.Double("retract_feed");
            if (a.Has("threads"))
            {
                var tp = tool.GetType().GetProperty("Threads")
                    ?? throw new CommandException($"'threads' applies to taps, not {type}", "ArgumentError");
                tp.SetValue(tool, Convert.ChangeType(a.Double("threads"), tp.PropertyType));
            }
            // A chamfer mill's flat tip moves the toolpath: Mastercam's default (.100 in an inch part) was applied silently
            // and put an engraved line outside its keyway.
            if (a.Has("tip_diameter"))
            {
                var m = tool.MillToolAttributes;
                m.TipDia = a.Double("tip_diameter");
                tool.MillToolAttributes = m;
            }
            tool.Name = a.OptString("name") ?? DefaultToolName(type, dia);
            if (!tool.Commit()) throw new CommandException("Mastercam rejected the tool", "CommitFailed");
            var r = OperationCommands.DescribeTool(tool);
            if (tool is Mastercam.Tools.ChamferMillTool && !a.Has("tip_diameter"))
                r["warning"] = $"tip_diameter was not given: Mastercam's default tip diameter {r["tip_diameter"]} is used, and it moves the toolpath. " +
                    "Pass the tool's real tip diameter.";
            return r;
        }

        private static string DefaultToolName(string type, double dia)
        {
            string size = SettingsManager.Metric ? $"{dia:0.###}MM" : $"{dia:0.####}";
            return $"{size} {type.Replace('_', ' ').ToUpperInvariant()}";
        }

        internal static Tool FindTool(int number)
        {
            var hits = (SearchManager.GetTools() ?? Array.Empty<Tool>()).Where(t => t.Number == number).ToList();
            if (hits.Count == 0) throw new CommandException($"No tool number {number} in the part. create_tool first (or list_tools).", "NotFound");
            // Two tools with one number (made in Mastercam or by an older version): picking either could cut with the wrong one.
            if (hits.Count > 1)
                throw new CommandException($"The part has {hits.Count} tools numbered {number}: {string.Join("; ", hits.Select(t => $"'{t.Name}' ({t.GetType().Name}, diameter {t.Diameter:0.####})"))}. " +
                    "Renumber one in Mastercam's Tool Manager first.", "AmbiguousTool");
            return hits[0];
        }

        // ------------------------------------------------------------------ toolpaths

        [Command("create_contour", Description = "2D contour. Args: tool_number, depth, chain (see below), subtype (basic, chamfer_2d, ramp_2d, remachining_2d, oscillate_2d), comp_type (computer, control, wear, reverse_wear, off), comp_side (left, right), leave_stock (walls, default 0), leave_stock_floor (default 0), lead {line, arc_radius} (default 100% of the tool) or false, depth_cuts {max_rough_step, finish_cuts, finish_step}, oscillate {distance, depth} (oscillate_2d: the tool moves up and down by depth over each distance; the deepest point is the requested depth), linking, feeds, name, parameters. " + ChainHelp)]
        public static object? CreateContour(Args a)
        {
            var op = OperationBaseline.Apply(new ContourOperation(), out var baseline);
            var cut = op.CutParams;
            if (a.Has("subtype")) cut.ContourSubtype = ParseEnum<ContourSubtypeType>(a.String("subtype"), new() { ["basic"] = "Basic", ["chamfer_2d"] = "Chamfer2D", ["ramp_2d"] = "Ramp2D", ["remachining_2d"] = "Remachining2D", ["oscillate_2d"] = "Oscillate2D" });
            // New operations can come up with .05 (1 mm) stock to leave: a pocket asked for at Z-.3 was cut to Z-.25.
            var ls = cut.LeaveStock;
            ls.OnWalls = a.OptDouble("leave_stock", 0);
            ls.OnFloors = a.OptDouble("leave_stock_floor", 0);
            cut.LeaveStock = ls;
            op.CutParams = cut;

            var comp = op.CutterComp;
            if (a.Has("comp_type")) comp.Type = ParseEnum<CutterCompType>(a.String("comp_type"), new() { ["computer"] = "CutterCompComputer", ["control"] = "CutterCompControl", ["wear"] = "CutterCompWear", ["reverse_wear"] = "CutterCompReverseWear", ["off"] = "CutterCompOff" });
            if (a.Has("comp_side")) comp.Direction = ParseEnum<CutterCompDir>(a.String("comp_side"), new() { ["left"] = "CutterCompLeft", ["right"] = "CutterCompRight" });
            op.CutterComp = comp;

            // New contours come up with a fixed .5 lead line and .5 arc (100% of a .5 reference tool), so a .25 endmill
            // swings 1" off the part. Scale them to this tool, as Mastercam's own percentages would.
            var toolDia = FindTool(a.Int("tool_number")).Diameter;
            var lio = op.LeadInOut;
            var leadRaw = a.Has("lead") ? a.Raw.GetProperty("lead") : default;
            if (a.Has("lead") && leadRaw.ValueKind == System.Text.Json.JsonValueKind.False)
                lio.Enabled = false;
            else
            {
                var lArgs = leadRaw.ValueKind == System.Text.Json.JsonValueKind.Object ? new Args(leadRaw) : null;
                double line = lArgs?.OptDouble("line", toolDia) ?? toolDia;
                double radius = lArgs?.OptDouble("arc_radius", toolDia) ?? toolDia;
                if (line < 0 || radius < 0) throw new CommandException("lead line and arc_radius must be >= 0", "ArgumentError");
                var entry = lio.Entry; entry.LineLength = line; entry.ArcRadius = radius; lio.Entry = entry;
                var exit = lio.Exit; exit.LineLength = line; exit.ArcRadius = radius; lio.Exit = exit;
            }
            op.LeadInOut = lio;

            if (DepthCutArgs(a) is { } d)
            {
                var dc = op.DepthCuts;
                dc.Enabled = true;
                dc.MaxRoughStep = d.Rough;
                if (d.FinishCuts is { } fc) dc.FinishNumberCuts = fc;
                if (d.FinishStep is { } fs) dc.FinishStep = fs;
                op.DepthCuts = dc;
            }
            if (a.Has("oscillate"))
            {
                var oArgs = new Args(a.Raw.GetProperty("oscillate"));
                var osc = op.Oscillate;
                if (oArgs.Has("distance")) osc.OscillationDistance = oArgs.Double("distance");
                if (oArgs.Has("depth")) osc.MaximumDepth = oArgs.Double("depth");
                if (osc.OscillationDistance <= 0 || osc.MaximumDepth < 0) throw new CommandException("oscillate distance must be > 0 and depth >= 0", "ArgumentError");
                op.Oscillate = osc;
            }
            op.SetChainArray(Chains(op, a, closedOnly: false));
            return Finish(op, a, "Contour", baseline);
        }

        [Command("create_pocket", Description = "2D pocket. Args: tool_number, depth, chain (closed boundaries; inner chains are islands), subtype (standard, facing, island_facing, remachining, open), stepover (distance; default 50% of the tool), leave_stock (walls, default 0), leave_stock_floor (default 0), depth_cuts {max_rough_step, finish_cuts, finish_step}, finish {passes, spacing} or false, linking, feeds, name, parameters. " + ChainHelp)]
        public static object? CreatePocket(Args a)
        {
            var op = OperationBaseline.Apply(new PocketOperation(), out var baseline);
            var cut = op.CutParams;
            if (a.Has("subtype")) cut.PocketSubtype = ParseEnum<PocketSubtypeType>(a.String("subtype"), new() { ["standard"] = "Standard", ["facing"] = "Facing", ["island_facing"] = "IslandFacing", ["remachining"] = "Remachining", ["open"] = "Open" });
            // New operations can come up with .05 (1 mm) stock to leave: a pocket asked for at Z-.3 was cut to Z-.25.
            var ls = cut.LeaveStock;
            ls.OnWalls = a.OptDouble("leave_stock", 0);
            ls.OnFloors = a.OptDouble("leave_stock_floor", 0);
            cut.LeaveStock = ls;
            op.CutParams = cut;

            var rough = op.Roughing;
            rough.Enabled = true;
            // Mastercam's default distance does not follow the tool (100% of a 1/4" endmill).
            rough.StepOverDistance = a.OptDouble("stepover", FindTool(a.Int("tool_number")).Diameter * 0.5);
            op.Roughing = rough;

            if (a.Has("finish"))
            {
                var raw = a.Raw.GetProperty("finish");
                var fin = op.Finishing;
                if (raw.ValueKind == JsonValueKind.False) fin.Enabled = false;
                else if (raw.ValueKind == JsonValueKind.Object)
                {
                    var f = new Args(raw);
                    fin.Enabled = true;
                    if (f.Has("passes")) fin.FinishNumberPasses = (short)f.Int("passes");
                    if (f.Has("spacing")) fin.FinishPassSpacing = f.Double("spacing");
                }
                op.Finishing = fin;
            }

            if (DepthCutArgs(a) is { } d)
            {
                var dc = op.DepthCuts;
                dc.Enabled = true;
                dc.MaxRoughStep = d.Rough;
                if (d.FinishCuts is { } fc) dc.FinishNumberCuts = fc;
                if (d.FinishStep is { } fs) dc.FinishStep = fs;
                op.DepthCuts = dc;
            }
            var chains = Chains(op, a, closedOnly: true);
            op.SetChainArray(chains);
            double toolDia = FindTool(a.Int("tool_number")).Diameter;
            Result? entry = null;
            // After the caller's parameters (an EntryMode set there would undo a switch to ramp), before the commit.
            var r = Finish(op, a, "Pocket", baseline, () => entry = FitHelixEntry((PocketOperation)op, chains, toolDia));
            if (entry is not null)
            {
                r["entry"] = entry;
                if (entry.TryGetValue("warning", out var ew)) r["warning"] = r.TryGetValue("warning", out var w) ? $"{w} {ew}" : ew;
            }
            return r;
        }

        /// <summary>
        /// Sizes the pocket's helix entry to the narrowest boundary. Mastercam's defaults (.25 minimum radius in an inch part)
        /// did not fit a keyway, and Mastercam then plunged straight into 4140 without saying so. Returns what was set.
        /// </summary>
        private static Result? FitHelixEntry(PocketOperation op, Chain[] chains, double toolDia)
        {
            var e = op.PocketRoughEntry;
            if (e.EntryMode != PocketRoughEntryMode.Helix) return null;
            var outer = OuterChains(chains);
            var widths = outer.Select(ch => NarrowestWidth(Math.Abs(ch.Area), Math.Abs(ch.Perimeter))).Where(w => w > 0).ToList();
            if (widths.Count == 0) return null;
            double width = widths.Min();
            var h = e.Helix;
            double room = (width - toolDia) / 2 - Math.Max(0, h.ClearanceXY);
            var r = new Result { ["narrowest_width"] = Math.Round(width, 4) };
            if (room < 0.05 * toolDia)
            {
                // No helix fits: a ramp along the pocket still enters at an angle; a plunge would not.
                e.EntryMode = PocketRoughEntryMode.Ramp;
                op.PocketRoughEntry = e;
                r["mode"] = "ramp";
                r["warning"] = $"No helix fits the {width:0.####} wide pocket with a {toolDia:0.####} tool, so the entry is a ramp. " +
                    "Check the entry in the backplot; pre-drill if the tool cannot ramp.";
                return r;
            }
            if (h.MaxRadius > room) h.MaxRadius = room;
            if (h.MinRadius > h.MaxRadius) h.MinRadius = Math.Round(h.MaxRadius * 0.5, 6);
            e.Helix = h;
            op.PocketRoughEntry = e;
            r["mode"] = "helix";
            r["min_radius"] = Math.Round(h.MinRadius, 6);
            r["max_radius"] = Math.Round(h.MaxRadius, 6);
            return r;
        }

        /// <summary>
        /// The width of a rectangle with this area and perimeter (exact for rectangles, slots and keyways); when there is
        /// none (a round pocket), the width of a circle: 4A/P.
        /// </summary>
        internal static double NarrowestWidth(double area, double perimeter)
        {
            if (area <= 0 || perimeter <= 0) return 0;
            double disc = perimeter * perimeter - 16 * area;
            return disc >= 0 ? (perimeter - Math.Sqrt(disc)) / 4 : 4 * area / perimeter;
        }

        /// <summary>Closed chains that are not inside another chain's bounding box (the islands are).</summary>
        private static List<Chain> OuterChains(Chain[] chains)
        {
            static (double[] Lo, double[] Hi) Box(Chain ch)
            {
                var pts = (ChainManager.GetGeometryInChain(ch) ?? Array.Empty<CurveGeometry>())
                    .SelectMany(g => new[] { g.EndPoint1, g.EndPoint2 }).ToList();
                if (pts.Count == 0) return (new double[3], new double[3]);
                return (new[] { pts.Min(p => p.x), pts.Min(p => p.y), pts.Min(p => p.z) }, new[] { pts.Max(p => p.x), pts.Max(p => p.y), pts.Max(p => p.z) });
            }
            var closed = chains.Where(c => c.IsClosed).Select(c => (Chain: c, Box: Box(c))).ToList();
            bool Inside((double[] Lo, double[] Hi) a, (double[] Lo, double[] Hi) b) =>
                Enumerable.Range(0, 3).All(k => a.Lo[k] >= b.Lo[k] - 1e-6 && a.Hi[k] <= b.Hi[k] + 1e-6) &&
                Enumerable.Range(0, 3).Any(k => a.Lo[k] > b.Lo[k] + 1e-6 || a.Hi[k] < b.Hi[k] - 1e-6);
            return closed.Where(x => !closed.Any(y => !ReferenceEquals(x.Chain, y.Chain) && Inside(x.Box, y.Box))).Select(x => x.Chain).ToList();
        }

        [Command("create_facing", Description = "Face mill. Args: tool_number, depth (final Z), chain (boundary to face; usually the part outline), style (zigzag, one_way, one_pass, dynamic), stepover (max stepover distance; default 75% of the tool), across_overlap (default 50), along_overlap (default 110) (percent of tool diameter; stored by Mastercam as a distance), leave_stock_floor (default 0), depth_cuts {max_rough_step, finish_cuts, finish_step}, linking, feeds, name, parameters. " + ChainHelp)]
        public static object? CreateFacing(Args a)
        {
            var op = OperationBaseline.Apply(new FacingOperation(), out var baseline);
            var cut = op.CutParams;
            if (a.Has("style")) cut.CutStyle = ParseEnum<FacingCutStyle>(a.String("style"), new() { ["zigzag"] = "ZigZag", ["one_way"] = "OneWay", ["one_pass"] = "OnePass", ["dynamic"] = "Dynamic" });
            // The API stores overlaps as distances; agents give percent of the tool diameter, like the dialog.
            // (Passing 50 straight through meant 50 inches: a 2" face mill swept a 98" circle.)
            double dia = FindTool(a.Int("tool_number")).Diameter;
            // New operations carry distances for a 2" tool (a 1/4" endmill stepped over 1.5") and .05 floor stock.
            cut.MaxStepover = a.OptDouble("stepover", 0.75 * dia);
            cut.AcrossOverlap = a.OptDouble("across_overlap", 50) / 100.0 * dia;
            cut.AlongOverlap = a.OptDouble("along_overlap", 110) / 100.0 * dia;
            var ls = cut.LeaveStock;
            ls.OnFloors = a.OptDouble("leave_stock_floor", 0);
            cut.LeaveStock = ls;
            op.CutParams = cut;
            if (DepthCutArgs(a) is { } d)
            {
                var dc = op.DepthCuts;
                dc.Enabled = true;
                dc.MaxRoughStep = d.Rough;
                if (d.FinishCuts is { } fc) dc.FinishNumberCuts = fc;
                if (d.FinishStep is { } fs) dc.FinishStep = fs;
                op.DepthCuts = dc;
            }
            op.SetChainArray(Chains(op, a, closedOnly: false));
            return Finish(op, a, "Facing", baseline);
        }

        [Command("create_drill", Description = "Drill/peck/tap/bore cycle. Args: tool_number, depth (hole bottom Z, or incremental with linking.depth_incremental), points (any combination): entity_ids (arcs or points) | arc_diameter (+ tolerance, default 0.001) to drill every circle of that size | positions [[x,y,z],...] | bolt_circle {diameter, count, start_angle, center, z} (or a list); cycle (drill, peck, chip_break, tap, bore1, bore2, misc1, misc2), peck (first peck), peck2, dwell (default 0), shift (bore shift; default 0 except bore/misc cycles), linking, feeds, name, parameters. " + OpHelp)]
        public static object? CreateDrill(Args a)
        {
            var op = OperationBaseline.Apply(new DrillOperation(), out var baseline);
            var points = DrillPoints(a);
            if (points.Count == 0) throw new CommandException("No drill points: pass entity_ids, arc_diameter, positions or bolt_circle", "ArgumentError");
            var list = new ArrayList();
            foreach (var p in points) list.Add(p);
            op.DrillPoints = list;
            if (a.Has("cycle")) op.DrillCycle = ParseEnum<DrillCycleType>(a.String("cycle"), new() { ["drill"] = "Drill", ["peck"] = "PeckDrill", ["chip_break"] = "ChipBreak", ["tap"] = "Tap", ["bore1"] = "Bore1", ["bore2"] = "Bore2", ["misc1"] = "Misc1", ["misc2"] = "Misc2" });
            if (a.Has("peck")) op.Peck1 = a.Double("peck");
            if (a.Has("peck2")) op.Peck2 = a.Double("peck2");
            op.Dwell = a.OptDouble("dwell", 0);
            // New ops carry a stale 0.1 shift (a boring-cycle setting) that some posts output as P on G83.
            bool bore = op.DrillCycle is DrillCycleType.Bore1 or DrillCycleType.Bore2 or DrillCycleType.Misc1 or DrillCycleType.Misc2;
            op.ShiftDistance = a.OptDouble("shift", bore ? op.ShiftDistance : 0);
            var r = Finish(op, a, "Drill", baseline);
            r["drill_points"] = points.Count;
            return r;
        }

        [Command("create_circle_mill", Description = "Circle mill (helical interpolation) of round holes/counterbores at drill points: mills a circle of circle_diameter down to depth with an end mill. Args: tool_number, circle_diameter, depth (bottom Z), points as in create_drill (entity_ids | arc_diameter | positions | bolt_circle), leave_stock (walls), leave_stock_floor, start_angle, helical_entry {min_radius, max_radius, plunge_angle} (default on), roughing {stepover} (spiral out from the center; for holes not pre-drilled), finish {passes, spacing}, depth_cuts {max_rough_step, finish_cuts, finish_step}, comp_type (computer, control, wear, reverse_wear, off), linking, feeds, name, parameters. " + OpHelp)]
        public static object? CreateCircleMill(Args a)
        {
            var op = OperationBaseline.Apply(new CircleMillOperation(), out var baseline);
            var points = DrillPoints(a);
            if (points.Count == 0) throw new CommandException("No points: pass entity_ids, arc_diameter, positions or bolt_circle", "ArgumentError");
            var list = new ArrayList();
            foreach (var p in points) list.Add(p);
            op.DrillPoints = list;

            var tool = FindTool(a.Int("tool_number"));
            double dia = a.Double("circle_diameter");
            if (dia <= tool.Diameter)
                throw new CommandException($"circle_diameter {dia} must be larger than the tool diameter {tool.Diameter}", "ArgumentError");

            var cut = op.CutParams;
            cut.CircleDiameter = dia;
            if (a.Has("start_angle")) cut.StartAngle = a.Double("start_angle");
            var ls = cut.LeaveStock;
            ls.OnWalls = a.OptDouble("leave_stock", 0);
            ls.OnFloors = a.OptDouble("leave_stock_floor", 0);
            cut.LeaveStock = ls;
            op.CutParams = cut;

            if (a.Has("comp_type"))
            {
                var cc = op.CutterComp;
                cc.Type = ParseEnum<CutterCompType>(a.String("comp_type"), new() { ["computer"] = "CutterCompComputer", ["control"] = "CutterCompControl", ["wear"] = "CutterCompWear", ["reverse_wear"] = "CutterCompReverseWear", ["off"] = "CutterCompOff" });
                op.CutterComp = cc;
            }

            // Helical entry: on by default, sized to fit inside the circle (Mastercam's defaults assume big holes).
            var he = op.HelicalEntry;
            var hArgs = a.Has("helical_entry") && a.Raw.GetProperty("helical_entry").ValueKind == System.Text.Json.JsonValueKind.Object
                ? new Args(a.Raw.GetProperty("helical_entry")) : new Args(default);
            he.Enabled = !(a.Has("helical_entry") && a.Raw.GetProperty("helical_entry").ValueKind == System.Text.Json.JsonValueKind.False);
            double room = (dia - tool.Diameter) / 2;
            he.MaxRadius = hArgs.OptDouble("max_radius", room * 0.9);
            he.MinRadius = hArgs.OptDouble("min_radius", Math.Min(he.MaxRadius, room * 0.5));
            he.PlungeAngle = hArgs.OptDouble("plunge_angle", he.PlungeAngle > 0 ? he.PlungeAngle : 3);
            he.OutputArcMoves = true;
            op.HelicalEntry = he;

            if (a.Has("roughing"))
            {
                var rArgs = new Args(a.Raw.GetProperty("roughing"));
                var rough = op.Roughing;
                rough.Enabled = true;
                rough.StepOverDistance = rArgs.OptDouble("stepover", tool.Diameter * 0.4);
                op.Roughing = rough;
            }
            if (a.Has("finish") && a.Raw.GetProperty("finish").ValueKind == System.Text.Json.JsonValueKind.Object)
            {
                var fArgs = new Args(a.Raw.GetProperty("finish"));
                var fin = op.Finishing;
                fin.Enabled = true;
                var f = fin.Finish;
                f.Enabled = true;
                f.NumberPasses = fArgs.OptInt("passes", 1);
                f.PassSpacing = fArgs.OptDouble("spacing", SettingsManager.Metric ? 0.12 : 0.005); // .005 in a metric part was 0.005 mm
                fin.Finish = f;
                op.Finishing = fin;
            }
            if (DepthCutArgs(a) is { } d)
            {
                var dc = op.DepthCuts;
                dc.Enabled = true;
                dc.MaxRoughStep = d.Rough;
                if (d.FinishCuts is { } fc) dc.FinishNumberCuts = fc;
                if (d.FinishStep is { } fs) dc.FinishStep = fs;
                op.DepthCuts = dc;
            }
            var r = Finish(op, a, "CircleMill", baseline);
            r["points"] = points.Count;
            return r;
        }

        [Command("create_helix_bore", Description = "Helix bore round holes/counterbores from solid at drill points: helixes down at the given pitch inside circle_diameter, then (default) a finish circle at the bottom. Args: tool_number, circle_diameter, depth (bottom Z), points as in create_drill (entity_ids | arc_diameter | positions | bolt_circle), pitch (rough Z per rev, default 0.1 x tool diameter), start_at_center (default true), finish {stepover (default .005), method circle|helix_down|helix_up, pitch, rpm, feed} or false, leave_stock, leave_stock_floor, comp_type (computer, control, wear, reverse_wear, off), linking, feeds, coolant, plane, name, parameters. " + OpHelp)]
        public static object? CreateHelixBore(Args a)
        {
            var op = OperationBaseline.Apply(new HelixBoreOperation(), out var baseline);
            var points = DrillPoints(a);
            if (points.Count == 0) throw new CommandException("No points: pass entity_ids, arc_diameter, positions or bolt_circle", "ArgumentError");
            var list = new ArrayList();
            foreach (var p in points) list.Add(p);
            op.DrillPoints = list;

            var tool = FindTool(a.Int("tool_number"));
            double dia = a.Double("circle_diameter");
            if (dia <= tool.Diameter)
                throw new CommandException($"circle_diameter {dia} must be larger than the tool diameter {tool.Diameter}", "ArgumentError");

            var cut = op.CutParams;
            cut.CircleDiameter = dia;
            cut.StartAtCenter = a.Bool("start_at_center", true);
            cut.PerpendicularEntry = false;
            cut.EntryExitArcSweepAngle = 90;
            cut.Overlap = 0;                                  // new operations come up with garbage here
            var ls = cut.LeaveStock;                          // ... and .05 stock, which fails any tight counterbore
            ls.OnWalls = a.OptDouble("leave_stock", 0);
            ls.OnFloors = a.OptDouble("leave_stock_floor", 0);
            cut.LeaveStock = ls;
            op.CutParams = cut;

            if (a.Has("comp_type"))
            {
                var cc = op.CutterComp;
                cc.Type = ParseEnum<CutterCompType>(a.String("comp_type"), new() { ["computer"] = "CutterCompComputer", ["control"] = "CutterCompControl", ["wear"] = "CutterCompWear", ["reverse_wear"] = "CutterCompReverseWear", ["off"] = "CutterCompOff" });
                op.CutterComp = cc;
            }

            var rf = op.RoughFinish;
            rf.RoughPitch = a.OptDouble("pitch", Math.Round(tool.Diameter * 0.1, 4));
            rf.RoughNumberPasses = 1;
            rf.RoughStepover = Math.Max(0.001, Math.Min(tool.Diameter * 0.1, (dia - tool.Diameter) / 2));
            rf.Tolerance = SettingsManager.Metric ? 0.01 : 0.0005;
            rf.OutputArcMoves = true;
            var f = rf.Finish;
            bool finishOff = a.Has("finish") && a.Raw.GetProperty("finish").ValueKind == System.Text.Json.JsonValueKind.False;
            var fArgs = a.Has("finish") && a.Raw.GetProperty("finish").ValueKind == System.Text.Json.JsonValueKind.Object
                ? new Args(a.Raw.GetProperty("finish")) : new Args(default);
            f.Enabled = !finishOff;
            f.FinishStepover = fArgs.OptDouble("stepover", SettingsManager.Metric ? 0.12 : 0.005);
            f.FinishMethod = ParseEnum<HelixBoreFinishMethod>(fArgs.OptString("method") ?? "circle", new() { ["circle"] = "Circle", ["helix_down"] = "HelixDownwardly", ["helix_up"] = "HelixUpwardly" });
            if (fArgs.Has("pitch")) f.FinishPitch = fArgs.Double("pitch");
            f.SpindleSpeed = fArgs.OptInt("rpm", a.OptInt("spindle_speed", Convert.ToInt32(tool.RPM)));
            f.Feedrate = fArgs.OptDouble("feed", a.OptDouble("feed_rate", tool.Feed));
            rf.Finish = f;
            op.RoughFinish = rf;

            var r = Finish(op, a, "HelixBore", baseline);
            r["points"] = points.Count;
            return r;
        }

        private const string ChainHelp =
            "chain: {entity_ids:[..]} chains exactly those curves; {level?, depth?, closed_only?} chains the curves lying flat in the tool plane (omit for all levels). If they are at several depths, depth (plane Z, or 'all') is required. Closed chains run clockwise seen from the plane; open chains run in the drawn direction of their curves, starting at the first one drawn. " + OpHelp;

        private const string OpHelp =
            "linking: {clearance, retract, feed_plane, top_stock, *_incremental, clearance_on, retract_on, rapid_retract}: heights given are absolute unless *_incremental; depth too (depth_incremental). For drilling, feed_plane is the R plane. " +
            "length_offset/diameter_offset: H/D numbers (default: the tool's). " +
            "plane: tool/construction plane (top, front, back, bottom, left, right or a plane name; on a horizontal machine front is usually B0); positions and bolt circles are in that plane's coordinates. " +
            "coolant: flood, mist, thru or off. feeds: spindle_speed, feed_rate, plunge_rate, retract_rate (default from the tool). parameters: {\"Struct.Field\": value} for anything else (see get_operation_parameters).";

        private static (double Rough, int? FinishCuts, double? FinishStep)? DepthCutArgs(Args a)
        {
            if (!a.Has("depth_cuts")) return null;
            var d = new Args(a.Raw.GetProperty("depth_cuts"));
            return (d.Double("max_rough_step"),
                d.Has("finish_cuts") ? d.Int("finish_cuts") : null,
                d.Has("finish_step") ? d.Double("finish_step") : null);
        }

        /// <summary>
        /// Chains curves that lie flat in the operation's tool plane; closed chains run clockwise seen from that plane.
        /// Why not ChainManager.ChainAll(view): with a view it only sees geometry at Z0 of that view (curves below the top
        /// of the part are silently skipped), and without one it fails on branching wireframe. ChainGeometry stays on the
        /// curves it is given, so filtering them first also keeps vertical edges from creating branches.
        /// </summary>
        private static Chain[] Chains(Operation op, Args a, bool closedOnly)
        {
            var plane = Plane(a) ?? op.ToolPlane ?? SearchManager.GetSystemView(SystemPlaneType.Top);
            Args c = a.Has("chain") ? new Args(a.Raw.GetProperty("chain")) : new Args(default);
            bool byId = c.Has("entity_ids");
            Geometry[] geo;
            if (byId)
            {
                geo = c.OptIntArray("entity_ids")!.Select(id =>
                    Geometry.RetrieveEntity(id) ?? throw new CommandException($"Entity {id} not found (list_geometry shows ids)", "NotFound")).ToArray();
            }
            else
            {
                int level = c.OptInt("level", 0);
                double tol = SettingsManager.Metric ? 0.01 : 0.0005;
                var candidates = (SearchManager.GetGeometry() ?? Array.Empty<Geometry>()).OfType<CurveGeometry>()
                    .Where(g => !g.Blanked && (level <= 0 || g.Level == level)).ToList();
                // Without a level, hidden levels are left out (imported models keep wireframe on hidden levels); a level
                // asked for by number is used even when it is hidden.
                var curves = level > 0 ? candidates : candidates.Where(g => LevelsManager.IsLevelVisible(g.Level)).ToList();
                var flat = curves.Select(g => (Curve: g, Depth: FlatDepth(g, plane, tol))).Where(x => x.Depth is not null).ToList();
                if (flat.Count == 0)
                {
                    var hidden = candidates.Except(curves).Select(g => g.Level).Distinct().OrderBy(l => l).ToList();
                    throw new CommandException(curves.Count == 0
                        ? hidden.Count > 0
                            ? $"No curves on visible levels. {candidates.Count - curves.Count} curves are on hidden level(s) {string.Join(", ", hidden)}: pass chain.level to chain them."
                            : "Chaining found no curves. Check the level (list_levels, list_geometry)."
                        : $"None of the {curves.Count} curves lie flat in plane {plane.ViewName}. Pass plane, or chain.entity_ids.", "NoChains");
                }
                if (c.Has("depth"))
                {
                    var raw = c.Raw.GetProperty("depth");
                    bool all = raw.ValueKind == JsonValueKind.String && string.Equals(raw.GetString(), "all", StringComparison.OrdinalIgnoreCase);
                    if (!all)
                    {
                        double z = c.Double("depth");
                        flat = flat.Where(x => Math.Abs(x.Depth!.Value - z) <= 2 * tol).ToList();
                        if (flat.Count == 0) throw new CommandException($"No curves at depth {z} in plane {plane.ViewName}", "NoChains");
                    }
                }
                else
                {
                    // The same outline often exists at several depths (top and bottom edges): cutting it twice, or cutting
                    // only the top one, must be the caller's decision.
                    var depths = new List<double>();
                    foreach (double z in flat.Select(x => x.Depth!.Value).OrderByDescending(z => z))
                        if (depths.Count == 0 || depths[^1] - z > 2 * tol) depths.Add(z);
                    if (depths.Count > 1)
                        throw new CommandException($"Curves at {depths.Count} depths in plane {plane.ViewName}: {string.Join(", ", depths.Take(20).Select(z => z.ToString("0.####")))}. " +
                            "Pass chain.depth (one of these, or \"all\"), or chain.entity_ids.", "AmbiguousDepth");
                }
                geo = flat.Select(x => (Geometry)x.Curve).ToArray();
            }

            // Chain directions are computed in the construction plane: in any other plane Direction reads Undefined,
            // setting it is ignored, and the cutter side comes out arbitrary.
            // ChainGeometry also chains whatever is already selected and leaves its own curves selected for the next call,
            // so it must start from an empty selection; the user's selection is put back afterwards.
            var cplane = ViewManager.CPlane;
            var selected = (SearchManager.GetGeometry() ?? Array.Empty<Geometry>()).Where(g => g.Selected).Select(g => g.GetEntityID()).ToList();
            try
            {
                ViewManager.CPlane = plane;
                ClearChaining();
                IEnumerable<Chain> chains;
                using (new LevelsShown(geo)) chains = ChainManager.ChainGeometry(geo) ?? Array.Empty<Chain>();
                if (!byId && c.Bool("closed_only", closedOnly)) chains = chains.Where(x => x.IsClosed);
                var result = chains.ToArray();
                if (result.Length == 0)
                    throw new CommandException("Chaining found nothing. Check entity ids / level (list_geometry, list_levels); pockets need closed boundaries.", "NoChains");
                ChainManager.RelinkChains(ref result); // a filtered array still links to the chains left out
                // ChainGeometry picks either end of an open chain: a slot drawn top -> left end -> bottom came back reversed,
                // so comp_side left cut outside it. Database order makes the cutter side follow the drawn curves.
                if (result.Any(x => !x.IsClosed)) ChainManager.OrientOpenChainsInDatabaseOrder(ref result);

                var wanted = geo.Select(g => g.GetEntityID()).ToHashSet();
                foreach (var ch in result)
                {
                    foreach (var g in ChainManager.GetGeometryInChain(ch) ?? Array.Empty<CurveGeometry>())
                        if (!wanted.Contains(g.GetEntityID()))
                            throw new CommandException($"Mastercam chained entity {g.GetEntityID()}, which was not asked for. Nothing was created.", "ChainMismatch");
                    // A closed chain of one curve (a circle) is already clockwise here, but Direction always reads
                    // CounterClockwise for it, so "setting" Clockwise would reverse it.
                    if (!ch.IsClosed || ch.CurvesCount < 2) continue;
                    ch.Direction = ChainDirectionType.Clockwise;
                    if (ch.Direction != ChainDirectionType.Clockwise)
                        throw new CommandException($"Could not orient the chain starting at entity {ch.FirstEntityId} in plane {plane.ViewName}; the cutter side would be unknown. Does the geometry lie flat in that plane?", "ChainDirection");
                }
                if (byId)
                {
                    double tol = SettingsManager.Metric ? 0.01 : 0.0005;
                    foreach (var ch in result.Where(x => x.IsClosed && x.CurvesCount == 1))
                        if (ChainManager.GetGeometryInChain(ch) is { Length: > 0 } one && FlatDepth(one[0], plane, tol) is null)
                            throw new CommandException($"Entity {ch.FirstEntityId} does not lie flat in plane {plane.ViewName}; the cutter side would be unknown.", "ChainDirection");
                }
                return result;
            }
            finally
            {
                ClearChaining();
                foreach (int id in selected)
                    if (Geometry.RetrieveEntity(id) is { } g) { g.Selected = true; g.Commit(); }
                ViewManager.CPlane = cplane;
            }
        }

        /// <summary>
        /// Makes the hidden levels of <paramref name="geo"/> visible until disposed. ChainGeometry finds nothing on a hidden
        /// level ("NoChains" for curves that were given by id), so their levels are shown while chaining.
        /// </summary>
        internal sealed class LevelsShown : IDisposable
        {
            private readonly List<int> _levels;

            public LevelsShown(IEnumerable<Geometry> geo)
            {
                _levels = geo.Select(g => g.Level).Distinct().Where(l => !LevelsManager.IsLevelVisible(l)).ToList();
                foreach (int l in _levels) LevelsManager.SetLevelVisible(l, true);
            }

            public IReadOnlyList<int> Levels => _levels;

            public void Dispose()
            {
                foreach (int l in _levels) LevelsManager.SetLevelVisible(l, false);
                if (_levels.Count > 0) GraphicsManager.Repaint(true);
            }
        }

        private static readonly MethodInfo? ClearChainingFlags =
            typeof(SelectionManager).GetMethod("UnselectAllGeometryForChaining", BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic, Type.EmptyTypes);

        internal static void ClearChaining()
        {
            SelectionManager.UnselectAllGeometry();
            ClearChainingFlags?.Invoke(null, null);
        }

        /// <summary>Depth of a curve along the plane's Z axis (from the plane origin), or null when it is not flat in the plane.</summary>
        private static double? FlatDepth(CurveGeometry g, MCView plane, double tol)
        {
            var n = plane.ViewMatrix.Row3;
            var o = plane.ViewOrigin;
            double Z(Mastercam.Math.Point3D p) => (p.x - o.x) * n.x + (p.y - o.y) * n.y + (p.z - o.z) * n.z;

            IEnumerable<Mastercam.Math.Point3D> points = new[] { g.EndPoint1, g.EndPoint2 };
            switch (g)
            {
                case LineGeometry:
                    break;
                case ArcGeometry arc:
                    var an = arc.View.ViewMatrix.Row3;
                    if (Math.Abs(Math.Abs(an.x * n.x + an.y * n.y + an.z * n.z) - 1) > 1e-6) return null;
                    break;
                case SplineGeometry s:
                    points = points.Concat(s.NodePoints ?? Array.Empty<Mastercam.Math.Point3D>());
                    break;
                case NURBSCurveGeometry nurbs:
                    points = points.Concat(nurbs.NodePoints ?? Array.Empty<Mastercam.Math.Point3D>());
                    break;
                default:
                    return null;
            }
            var zs = points.Select(Z).ToList();
            return zs.Max() - zs.Min() <= tol ? zs.Average() : null;
        }

        private static List<DrillPoint> DrillPoints(Args a)
        {
            var result = new List<DrillPoint>();
            var plane = Plane(a); // positions / bolt circles are given in the operation's plane
            if (a.OptIntArray("entity_ids") is { } ids)
            {
                foreach (int id in ids)
                {
                    switch (Geometry.RetrieveEntity(id))
                    {
                        case ArcGeometry arc: result.Add(new DrillPoint(arc)); break;
                        case PointGeometry pt: result.Add(new DrillPoint(pt)); break;
                        case null: throw new CommandException($"Entity {id} not found", "NotFound");
                        default: throw new CommandException($"Entity {id} is not an arc or point", "ArgumentError");
                    }
                }
            }
            if (a.Has("arc_diameter"))
            {
                double d = a.Double("arc_diameter"), tol = a.OptDouble("tolerance", 0.001);
                var mask = new GeometryMask(false) { Arcs = true };
                foreach (var g in SearchManager.GetGeometry(mask) ?? Array.Empty<Geometry>())
                {
                    if (g is ArcGeometry arc && Math.Abs(arc.Data.Radius * 2 - d) <= tol &&
                        Math.Abs(Math.Abs(arc.Data.EndAngleDegrees - arc.Data.StartAngleDegrees) - 360) < 0.01)
                        result.Add(new DrillPoint(arc));
                }
            }
            if (a.Has("positions"))
            {
                foreach (var p in a.Raw.GetProperty("positions").EnumerateArray())
                {
                    var v = p.EnumerateArray().Select(x => x.GetDouble()).ToArray();
                    if (v.Length is < 2 or > 3) throw new CommandException("positions are [x,y] or [x,y,z]", "ArgumentError");
                    result.Add(new DrillPoint(ToWorld(plane, v[0], v[1], v.Length == 3 ? v[2] : 0)));
                }
            }
            if (a.Has("bolt_circle"))
            {
                // One object or a list: {diameter, count, start_angle (deg, from +X, CCW), center [x,y], z}
                var raw = a.Raw.GetProperty("bolt_circle");
                var circles = raw.ValueKind == System.Text.Json.JsonValueKind.Array ? raw.EnumerateArray().ToList() : new() { raw };
                foreach (var c in circles.Select(x => new Args(x)))
                {
                    double r = c.Double("diameter") / 2, start = c.OptDouble("start_angle", 0), z = c.OptDouble("z", 0);
                    int n = c.Int("count");
                    if (n < 1) throw new CommandException("bolt_circle.count must be >= 1", "ArgumentError");
                    var ctr = c.Has("center") ? c.Raw.GetProperty("center").EnumerateArray().Select(x => x.GetDouble()).ToArray() : new[] { 0.0, 0.0 };
                    if (ctr.Length < 2) throw new CommandException("bolt_circle.center must be [x, y]", "ArgumentError");
                    for (int i = 0; i < n; i++)
                    {
                        double ang = (start + 360.0 * i / n) * Math.PI / 180;
                        result.Add(new DrillPoint(ToWorld(plane, ctr[0] + r * Math.Cos(ang), ctr[1] + r * Math.Sin(ang), z)));
                    }
                }
            }
            return result;
        }

        /// <summary>
        /// The tool/construction plane named by 'plane': top, front, back, bottom, left, right (system planes) or the
        /// name of a plane in the part. Null when not given (Mastercam's current planes are used).
        /// </summary>
        internal static MCView? Plane(Args a)
        {
            if (a.OptString("plane") is not { } name) return null;
            if (Enum.TryParse<SystemPlaneType>(name.Trim(), true, out var sys) &&
                sys is SystemPlaneType.Top or SystemPlaneType.Front or SystemPlaneType.Back or SystemPlaneType.Bottom or SystemPlaneType.Left or SystemPlaneType.Right)
                return SearchManager.GetSystemView(sys);
            var named = (SearchManager.GetViews() ?? Array.Empty<MCView>())
                .FirstOrDefault(v => string.Equals(v.ViewName?.Trim(), name.Trim(), StringComparison.OrdinalIgnoreCase));
            return named ?? throw new CommandException($"Plane '{name}' not found (top, front, back, bottom, left, right, or a plane name in the part)", "NotFound");
        }

        /// <summary>Plane coordinates -> world coordinates (Matrix rows are the plane's X/Y/Z axes in world).</summary>
        internal static Mastercam.Math.Point3D ToWorld(MCView? view, double x, double y, double z)
        {
            if (view is null) return new Mastercam.Math.Point3D(x, y, z);
            var m = view.ViewMatrix;
            var o = view.ViewOrigin;
            return new Mastercam.Math.Point3D(
                o.x + x * m.Row1.x + y * m.Row2.x + z * m.Row3.x,
                o.y + x * m.Row1.y + y * m.Row2.y + z * m.Row3.y,
                o.z + x * m.Row1.z + y * m.Row2.z + z * m.Row3.z);
        }

        /// <summary>Coolant 1-3 are flood / mist / through-tool in Mastercam's default machine definitions.</summary>
        internal static void SetCoolant(Operation op, string coolant)
        {
            int index = coolant.Trim().ToLowerInvariant() switch
            {
                "off" => 0,
                "flood" => 1,
                "mist" => 2,
                "thru" => 3,
                _ => throw new CommandException($"coolant must be flood, mist, thru or off (got '{coolant}')", "ArgumentError"),
            };
            var c = op.Coolant ?? new CoolantParams();
            // Classic single value only: 0 off / 1 flood / 2 mist / 3 through-tool (M9/M8/M7/M88 in the generic Fanuc posts).
            // Also writing the per-coolant States makes those posts emit "M8 M8 M9" (the Off states post M9).
            c.UseValuesFromPost = true;
            c.OperationCoolant = (CoolantMode)index;
            op.Coolant = c;
        }

        /// <summary>Tool, feeds, linking, extra parameters, commit, regenerate.</summary>
        private static Result Finish(Operation op, Args a, string kind, OperationBaseline.Note baseline, Action? beforeCommit = null)
        {
            if (GroupManager.GetActiveMachineGroup() is null)
                throw new CommandException("The part has no machine group. create_machine_group first.", "NoMachineGroup");

            var tool = FindTool(a.Int("tool_number"));
            op.OperationTool = tool;
            op.Name = a.OptString("name") ?? $"{kind} - {tool.Name}";
            op.SpindleSpeed = a.Has("spindle_speed") ? a.Int("spindle_speed") : Convert.ToInt32(tool.RPM);
            // A left-hand tap's spindle direction is read-only on the tool; a negative (CCW) speed posts M4 and G74.
            if (tool is Mastercam.Tools.TapLHTool) op.SpindleSpeed = -Math.Abs(op.SpindleSpeed);
            op.FeedRate = a.Has("feed_rate") ? a.Double("feed_rate") : tool.Feed;
            op.PlungeRate = a.Has("plunge_rate") ? a.Double("plunge_rate") : tool.PlungeFeed > 0 ? tool.PlungeFeed : op.FeedRate;
            // The operation has its own H/D numbers; new operations come up with stale ones, so copy the tool's.
            op.LengthOffset = a.OptInt("length_offset", tool.LengthOffset);
            op.DiameterOffset = a.OptInt("diameter_offset", tool.DiameterOffset);
            op.RetractRate = a.Has("retract_rate") ? a.Double("retract_rate") : tool.RetractFeed > 0 ? tool.RetractFeed : op.FeedRate;

            // New operations default every height to *incremental*. A height given here is absolute unless
            // the matching *_incremental flag says otherwise; heights not given keep the machine's defaults (OperationBaseline).
            var l = op.Linking;
            var k = a.Has("linking") ? new Args(a.Raw.GetProperty("linking")) : new Args(default);
            l.Depth = a.Double("depth");
            l.DepthIncremental = k.Bool("depth_incremental", false);
            if (k.Has("clearance")) { l.Clearance = k.Double("clearance"); l.ClearanceOn = true; l.ClearanceIncremental = k.Bool("clearance_incremental", false); }
            if (k.Has("retract")) { l.Retract = k.Double("retract"); l.RetractOn = true; l.RetractIncremental = k.Bool("retract_incremental", false); }
            if (k.Has("feed_plane"))
            {
                bool inc = k.Bool("feed_plane_incremental", false);
                l.FeedPlane = k.Double("feed_plane");
                l.FeedPlaneIncremental = inc;
                // Drill cycles have one absolute/incremental setting for the retract and the R plane (feed plane):
                // Mastercam keeps FeedPlaneIncremental equal to RetractIncremental and drops a different value. New
                // operations default the retract to incremental, so an "absolute" R plane posted above each hole top
                // (R-.225 over a Z-.325 face posted R-.55). The R plane's mode wins; a retract given in the other mode is
                // converted through an absolute top of stock, or refused.
                if (op is DrillBasedOperation && op is not CircleMillOperation && op is not HelixBoreOperation)
                {
                    if (k.Has("retract") && k.Bool("retract_incremental", false) != inc)
                    {
                        if (!k.Has("top_stock") || k.Bool("top_stock_incremental", false))
                            throw new CommandException("Drill cycles use one absolute/incremental setting for retract and feed_plane (the R plane). " +
                                "Give both the same *_incremental, or an absolute top_stock to convert the retract.", "ArgumentError");
                        l.Retract = k.Double("retract") + (inc ? -k.Double("top_stock") : k.Double("top_stock"));
                    }
                    l.RetractIncremental = inc;
                }
            }
            if (k.Has("top_stock")) { l.TopStock = k.Double("top_stock"); l.TopStockIncremental = k.Bool("top_stock_incremental", false); }
            if (k.Has("clearance_on")) l.ClearanceOn = k.Bool("clearance_on");
            if (k.Has("retract_on")) l.RetractOn = k.Bool("retract_on");
            if (k.Has("rapid_retract")) l.RapidRetractOn = k.Bool("rapid_retract");
            op.Linking = l;

            if (a.OptString("coolant") is { } coolant) SetCoolant(op, coolant);
            if (Plane(a) is { } plane)
            {
                op.ToolPlane = plane;
                op.ConstructionPlane = plane;
            }

            NoStockPreview(op);
            var applied = a.Has("parameters") ? ParameterPaths.Apply(op, a.Raw.GetProperty("parameters")) : new List<string>();
            beforeCommit?.Invoke();
            // Oscillate contours go Oscillate.MaximumDepth (default .5) *below* the contour depth: asked for Z-.75, the tool
            // reached Z-1.25. Keep the requested depth as the deepest point by raising the contour depth.
            double oscillateRaise = 0;
            if (op is ContourOperation oc && oc.CutParams.ContourSubtype == ContourSubtypeType.Oscillate2D && oc.Oscillate.MaximumDepth > 0)
            {
                oscillateRaise = oc.Oscillate.MaximumDepth;
                var ol = op.Linking; ol.Depth += oscillateRaise; op.Linking = ol;
            }

            // CircleMillOperation derives from DrillBasedOperation, but DrillBasedOperation.Commit(bool) on a circle mill
            // kills Mastercam (fail-fast in MCCore.dll); it has its own Commit().
            bool committed = op switch
            {
                CircleMillOperation circle => circle.Commit(),
                HelixBoreOperation helix => helix.Commit(),
                DrillBasedOperation drill => drill.Commit(true),
                _ => op.Commit(),
            };
            if (!committed) throw new CommandException($"Mastercam rejected the {kind.ToLowerInvariant()} operation", "CommitFailed");
            if (baseline.MoveToEnd) MoveToEnd(op);
            bool regenerated = op.Regenerate();
            OperationsManager.RefreshOperationsManager(true);
            GraphicsManager.Repaint(true);

            // Re-read: the object we built still carries pre-regeneration state (e.g. Dirty).
            var fresh = SearchManager.GetOperation(op.GetOperationID()) ?? op;
            var r = OperationCommands.Describe(fresh);
            r["regenerated"] = regenerated && !fresh.Dirty;
            if (!regenerated || fresh.Dirty)
                r["warning"] = "The operation was created but did not regenerate; see messages for Mastercam's reason, fix parameters with set_operation_parameters, then regenerate_operations.";
            if (baseline.Warning is { } bw) r["warning"] = r.TryGetValue("warning", out var w) ? $"{w} {bw}" : bw;
            if (baseline.MoveToEnd) r["note"] = "Added at the end of its toolpath group.";
            if (applied.Count > 0) r["parameters_set"] = applied;
            if (oscillateRaise > 0) r["oscillate"] = $"The contour runs at depth {a.Double("depth") + oscillateRaise:0.####} and oscillates {oscillateRaise:0.####} down to the requested {a.Double("depth"):0.####}.";
            if (op is ChainBasedOperation cbo) r["chains"] = SystemCommands.Safe(() => cbo.GetChainArray()?.Length);
            return r;
        }

        /// <summary>
        /// Remachining comes up with Remachining.DisplayStock on: regenerating then shows "Machinable area for rough tool" and
        /// "Remaining stock" and waits for Enter in Mastercam's prompt area, which is not a dialog, so the call never returned
        /// (and that Mastercam calculated no toolpaths afterwards). Turn every such preview off.
        /// </summary>
        internal static bool NoStockPreview(Operation op)
        {
            bool changed = false;
            // Groups are properties (Roughing) or public fields (Remachining) holding value types.
            var groups = op.GetType().GetProperties(BindingFlags.Public | BindingFlags.Instance)
                .Where(p => p.CanRead && p.CanWrite && p.GetIndexParameters().Length == 0)
                .Select(p => (type: p.PropertyType, get: (Func<object?>)(() => p.GetValue(op)), set: (Action<object?>)(v => p.SetValue(op, v))))
                .Concat(op.GetType().GetFields(BindingFlags.Public | BindingFlags.Instance).Where(f => !f.IsInitOnly)
                .Select(f => (type: f.FieldType, get: (Func<object?>)(() => f.GetValue(op)), set: (Action<object?>)(v => f.SetValue(op, v)))));
            foreach (var g in groups)
            {
                var flag = (MemberInfo?)g.type.GetProperty("DisplayStock") ?? g.type.GetField("DisplayStock");
                if (flag is null) continue;
                try
                {
                    object? group = g.get();
                    if (group is null) continue;
                    if (flag is PropertyInfo pi && pi.CanWrite && pi.PropertyType == typeof(bool))
                    {
                        if (!(bool)pi.GetValue(group)!) continue;
                        pi.SetValue(group, false);
                    }
                    else if (flag is FieldInfo fi && fi.FieldType == typeof(bool))
                    {
                        if (!(bool)fi.GetValue(group)!) continue;
                        fi.SetValue(group, false);
                    }
                    else continue;
                    g.set(group); // value types: write the changed (boxed) copy back
                    changed = true;
                }
                catch { /* a group that cannot be changed keeps Mastercam's setting */ }
            }
            return changed;
        }

        /// <summary>Commit with the call each operation type needs (DrillBasedOperation.Commit(bool) kills Mastercam on a circle mill).</summary>
        internal static bool CommitOp(Operation op) =>
            op switch { CircleMillOperation c => c.Commit(), HelixBoreOperation h => h.Commit(), DrillBasedOperation d => d.Commit(false), _ => op.Commit() };

        /// <summary>
        /// Reading defaults through a temporary machine group leaves the insert point at the top of the toolpath group, so
        /// the operation lands first. Moving it after the last one puts it, and the insert point, at the end.
        /// </summary>
        private static void MoveToEnd(Operation op)
        {
            int id = op.GetOperationID();
            var fresh = SearchManager.GetOperation(id);
            if (fresh is null) return;
            var others = (SearchManager.GetOperations(fresh.GroupNumber) ?? Array.Empty<Operation>()).Where(o => o.GetOperationID() != id).ToList();
            if (others.Count > 0) OperationsManager.MoveOperation(fresh, others[^1], OperationsManager.MoveLocation.After);
        }

        // ------------------------------------------------------------------ generic parameters

        [Command("get_operation_parameters", Description = "Every parameter group of an operation (linking, cut params, depth cuts, cutter comp, lead in/out, ...) with current values. Args: id, path (optional, e.g. 'DepthCuts').")]
        public static object? GetOperationParameters(Args a)
        {
            var op = OperationCommands.EditableOp(a.Int("id"), write: false);
            object target = op;
            if (a.OptString("path") is { } path) target = ParameterPaths.Get(op, path) ?? throw new CommandException($"'{path}' is null", "NotFound");
            return new Result
            {
                ["id"] = op.GetOperationID(),
                ["class"] = op.GetType().Name,
                ["parameters"] = ParameterPaths.Dump(target, 3),
            };
        }

        [Command("set_operation_parameters", Description = "Set any operation parameters by path, then regenerate. Args: id, parameters {\"Linking.Depth\": -0.5, \"DepthCuts.Enabled\": true, \"CutterComp.Type\": \"CutterCompControl\", ...} (names as in get_operation_parameters; case/underscores ignored; enums by name). A locked operation is refused.")]
        public static object? SetOperationParameters(Args a)
        {
            var op = OperationCommands.EditableOp(a.Int("id"));
            if (!a.Has("parameters")) throw new CommandException("Missing 'parameters'", "ArgumentError");
            OperationCommands.RequireUnlocked(op);
            var order = OperationCommands.AllIds();
            var applied = ParameterPaths.Apply(op, a.Raw.GetProperty("parameters"));
            NoStockPreview(op);
            if (!CommitOp(op))
                throw new CommandException("Mastercam rejected the changes", "CommitFailed");
            var r = OperationCommands.Describe(op);
            r["parameters_set"] = applied;
            OperationCommands.RegenerateEdited(op, r);
            OperationCommands.NoteOrderChange(order, r);
            return r;
        }

        private static T ParseEnum<T>(string value, Dictionary<string, string> aliases) where T : struct, Enum
        {
            if (aliases.TryGetValue(value.Trim().ToLowerInvariant(), out var name)) value = name;
            if (Enum.TryParse<T>(value.Replace("_", ""), true, out var e)) return e;
            throw new CommandException($"'{value}' is not valid; use {string.Join(", ", aliases.Keys)}", "ArgumentError");
        }
    }

    /// <summary>Reflection over the operation's parameter objects: "Struct.Field" paths, value-type safe.</summary>
    internal static class ParameterPaths
    {
        private const BindingFlags Flags = BindingFlags.Public | BindingFlags.Instance;

        private static string Norm(string s) => s.Replace("_", "").ToLowerInvariant();

        private static MemberInfo Find(Type t, string name)
        {
            string n = Norm(name);
            return (MemberInfo?)t.GetProperties(Flags).FirstOrDefault(p => p.GetIndexParameters().Length == 0 && Norm(p.Name) == n)
                ?? (MemberInfo?)t.GetFields(Flags).FirstOrDefault(f => Norm(f.Name) == n)
                ?? throw new CommandException($"{t.Name} has no parameter '{name}'", "ArgumentError");
        }

        private static Type TypeOf(MemberInfo m) => m is PropertyInfo p ? p.PropertyType : ((FieldInfo)m).FieldType;
        private static object? GetValue(MemberInfo m, object o) => m is PropertyInfo p ? p.GetValue(o) : ((FieldInfo)m).GetValue(o);

        private static void SetValue(MemberInfo m, object o, object? v)
        {
            if (m is PropertyInfo p)
            {
                if (!p.CanWrite) throw new CommandException($"'{p.Name}' is read-only", "ArgumentError");
                p.SetValue(o, v);
            }
            else ((FieldInfo)m).SetValue(o, v);
        }

        public static object? Get(object root, string path)
        {
            object? cur = root;
            foreach (var part in path.Split('.'))
            {
                if (cur is null) return null;
                cur = GetValue(Find(cur.GetType(), part), cur);
            }
            return cur;
        }

        public static List<string> Apply(object root, JsonElement parameters)
        {
            if (parameters.ValueKind != JsonValueKind.Object) throw new CommandException("'parameters' must be an object of path: value", "ArgumentError");
            var applied = new List<string>();
            foreach (var prop in parameters.EnumerateObject())
            {
                Set(root, prop.Name.Split('.'), 0, prop.Value);
                applied.Add(prop.Name);
            }
            return applied;
        }

        /// <summary>Sets parts[i..] on obj and returns obj (boxed value types are modified in place and written back by the caller).</summary>
        private static object Set(object obj, string[] parts, int i, JsonElement value)
        {
            var m = Find(obj.GetType(), parts[i]);
            if (i == parts.Length - 1)
            {
                SetValue(m, obj, Convert(value, TypeOf(m), string.Join('.', parts)));
                return obj;
            }
            object child = GetValue(m, obj) ?? throw new CommandException($"'{string.Join('.', parts.Take(i + 1))}' is null", "ArgumentError");
            child = Set(child, parts, i + 1, value);
            if (TypeOf(m).IsValueType || m is PropertyInfo { CanWrite: true }) SetValue(m, obj, child);
            return obj;
        }

        private static object? Convert(JsonElement v, Type t, string path)
        {
            var u = Nullable.GetUnderlyingType(t) ?? t;
            try
            {
                if (v.ValueKind == JsonValueKind.Null) return null;
                if (u.IsEnum)
                {
                    if (v.ValueKind == JsonValueKind.Number) return Enum.ToObject(u, v.GetInt32());
                    string s = v.GetString()!;
                    return Enum.Parse(u, MatchEnum(Enum.GetNames(u), s, path));
                }
                if (u == typeof(bool)) return v.ValueKind == JsonValueKind.String ? bool.Parse(v.GetString()!) : v.GetBoolean();
                if (u == typeof(string)) return v.ValueKind == JsonValueKind.String ? v.GetString() : v.GetRawText();
                if (u == typeof(double)) return v.GetDouble();
                if (u == typeof(float)) return (float)v.GetDouble();
                if (u == typeof(int)) return (int)Math.Round(v.GetDouble());
                if (u == typeof(short)) return (short)Math.Round(v.GetDouble());
                if (u == typeof(long)) return (long)Math.Round(v.GetDouble());
                if (u == typeof(byte)) return (byte)Math.Round(v.GetDouble());
            }
            catch (CommandException) { throw; }
            catch (Exception ex) { throw new CommandException($"{path}: cannot use {v.GetRawText()} as {u.Name} ({ex.Message})", "ArgumentError"); }
            throw new CommandException($"{path} is a {u.Name}; only numbers, booleans, strings and enums can be set", "ArgumentError");
        }

        /// <summary>
        /// Exact name, else the name without the prefix all members share (wear -> CutterCompWear), else the only member
        /// ending with it. Never a guess: "wear" must not land on CutterCompReverseWear.
        /// </summary>
        private static string MatchEnum(string[] names, string value, string path)
        {
            string want = Norm(value);
            string prefix = names.Length < 2 ? "" : Norm(names.Aggregate((x, y) => new string(x.TakeWhile((ch, k) => k < y.Length && y[k] == ch).ToArray())));
            var hits = names.Where(n => Norm(n) == want).ToList();
            if (hits.Count == 0) hits = names.Where(n => Norm(n) == prefix + want).ToList();
            if (hits.Count == 0 && want.Length > 0) hits = names.Where(n => Norm(n).EndsWith(want, StringComparison.Ordinal)).ToList();
            if (hits.Count == 1) return hits[0];
            throw new CommandException(hits.Count == 0
                ? $"{path}: '{value}' is not one of {string.Join(", ", names)}"
                : $"{path}: '{value}' is ambiguous; use one of {string.Join(", ", hits)}", "ArgumentError");
        }

        /// <summary>Nested dump of public members (depth-limited), skipping noisy/huge members.</summary>
        public static object? Dump(object? o, int depth)
        {
            if (o is null) return null;
            var t = o.GetType();
            if (o is string or bool || t.IsPrimitive || o is decimal) return o is double d ? Math.Round(d, 6) : o;
            if (o is Enum e) return e.ToString();
            if (depth <= 0 || o is IEnumerable || t.Namespace?.StartsWith("System") == true) return o.ToString();
            var r = new Result();
            foreach (var p in t.GetProperties(Flags).Where(p => p.CanRead && p.GetIndexParameters().Length == 0))
            {
                if (p.Name is "OperationTool" or "DrillPoints") continue;
                try { r[p.Name] = Dump(p.GetValue(o), depth - 1); } catch { /* skip */ }
            }
            foreach (var f in t.GetFields(Flags))
            {
                if (f.Name.StartsWith("m_", StringComparison.Ordinal) || f.Name is "DrillPointsArray") continue;
                try { r[f.Name] = Dump(f.GetValue(o), depth - 1); } catch { /* skip */ }
            }
            return r;
        }
    }
}
