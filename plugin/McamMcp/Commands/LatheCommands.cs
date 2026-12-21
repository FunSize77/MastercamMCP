using System;
using System.IO;
using System.Linq;
using System.Runtime.CompilerServices;
#if LATHE_BRIDGE
using McamMcp.Lathe;
#endif

namespace McamMcp.Commands
{
    /// <summary>
    /// Lathe commands, through the lathe bridge (McamMcp.Lathe.dll): the add-in API has no lathe operation or lathe
    /// tool classes. Each command checks the bridge first (LatheNotInstalled), then runs an Impl method; only the Impl
    /// methods use bridge types, so a missing bridge fails cleanly instead of when the command is compiled.
    /// </summary>
    internal static class LatheCommands
    {
        [Command("add_lathe_tool", Description = "Copy a lathe tool from a tool library into the part. Args: number or name (in the library), library (.tooldb; default Mastercam's lathe library for the part's units), as_number (number in the part).")]
        public static object? AddLatheTool(Args a)
        {
            LatheBridge.Require();
            return AddLatheToolImpl(a);
        }

        [Command("set_lathe_stock", Description = "Set the active lathe machine group's stock: a bar on the spindle axis. Args: od, length, z_face (front face Z, default 0), id (bore, default 0). Diameters in part units.")]
        public static object? SetLatheStock(Args a)
        {
            LatheBridge.Require();
            double od = a.Double("od"), length = a.Double("length"), id = a.OptDouble("id", 0), zFace = a.OptDouble("z_face", 0);
            if (od <= 0 || length <= 0) throw new CommandException("od and length must be greater than 0", "ArgumentError");
            if (id < 0 || id >= od) throw new CommandException("id must be at least 0 and smaller than od", "ArgumentError");
            return SetLatheStockImpl(od, id, zFace, length);
        }

        [Command("create_lathe_face", Description = "Add a lathe Face operation at the end of the active lathe machine group and regenerate it. Args: tool ({number} in the part, or {library?, number|name, as?}), z (finished face, default 0), from_diameter (default: stock OD), to_diameter (default 0), rough_step, finish_stock, spindle ({css|rpm, max_rpm}), feed (per rev), coolant (off|flood|mist|thru), name.")]
        public static object? CreateLatheFace(Args a)
        {
            LatheBridge.Require();
            RequireLatheLicense();
            return CreateLatheFaceImpl(a);
        }

        [Command("create_lathe_rough", Description = "Add a lathe Rough operation on a chained profile at the end of the active lathe machine group and regenerate it. Args: tool, chain ({entity_ids}), start (face|chuck|[diameter, z]), side (od|id), depth_of_cut, stock_x, stock_z, spindle, feed, coolant, name.")]
        public static object? CreateLatheRough(Args a)
        {
            LatheBridge.Require();
            RequireLatheLicense();
            return CreateLatheRoughImpl(a);
        }

        [Command("create_lathe_finish", Description = "Add a lathe Finish operation on a chained profile at the end of the active lathe machine group and regenerate it. Args: tool, chain ({entity_ids}), start (face|chuck|[diameter, z]), side (od|id), passes, stock_x, stock_z, comp (computer|control|wear), spindle, feed, coolant, name.")]
        public static object? CreateLatheFinish(Args a)
        {
            LatheBridge.Require();
            RequireLatheLicense();
            return CreateLatheFinishImpl(a);
        }

        [Command("create_lathe_drill", Description = "Add a lathe Drill operation on the spindle axis (X0) at the end of the active lathe machine group and regenerate it. Args: tool, depth (Z), depth_at (tip|full_diameter), cycle (drill|peck|chip_break|tap), peck, dwell, start_z (default 0), spindle, feed, coolant, name.")]
        public static object? CreateLatheDrill(Args a)
        {
            LatheBridge.Require();
            RequireLatheLicense();
            return CreateLatheDrillImpl(a);
        }

        internal static int DrillCycleCode(string? cycle) => cycle?.ToLowerInvariant() switch
        {
            null => 0,
            "drill" => 1,
            "peck" => 2,
            "chip_break" => 3,
            "tap" => 4,
            _ => throw new CommandException($"Unknown cycle '{cycle}' (drill, peck, chip_break or tap)", "ArgumentError"),
        };

        [Command("create_lathe_groove", Description = "Add a lathe Groove operation on the chained groove walls and bottom at the end of the active lathe machine group and regenerate it. Args: tool, chain ({entity_ids}), start (face|chuck|[diameter, z]), side (od|id|face), rough_step, finish (bool), stock_x, stock_z, spindle, feed, coolant, name.")]
        public static object? CreateLatheGroove(Args a)
        {
            LatheBridge.Require();
            RequireLatheLicense();
            return CreateLatheGrooveImpl(a);
        }

        /// <summary>A groove's side to the bridge's code: 1 = OD, 2 = ID, 3 = face.</summary>
        internal static int GrooveSideCode(string? side) => side?.ToLowerInvariant() switch
        {
            null or "od" => 1,
            "id" => 2,
            "face" => 3,
            _ => throw new CommandException($"Unknown side '{side}' (od, id or face)", "ArgumentError"),
        };

        /// <summary>side argument to the bridge's code: 1 = OD, 2 = ID.</summary>
        internal static int SideCode(string? side) => side?.ToLowerInvariant() switch
        {
            null or "od" => 1,
            "id" => 2,
            _ => throw new CommandException($"Unknown side '{side}' (od or id)", "ArgumentError"),
        };

        internal static int CompCode(string? comp) => comp?.ToLowerInvariant() switch
        {
            null => 0,
            "computer" => 1,
            "control" => 2,
            "wear" => 3,
            _ => throw new CommandException($"Unknown comp '{comp}' (computer, control or wear)", "ArgumentError"),
        };

        /// <summary>NotLathe when Mastercam's product level (it follows the active machine group and the license) has no
        /// lathe. Unknown levels pass: the native layer still refuses a non-lathe machine group.</summary>
        internal static void RequireLatheLicense()
        {
            var level = SystemCommands.Safe(() => Mastercam.Support.Configuration.GetProductLevel())?.ToString();
            if (level is { Length: > 0 }
                && level.IndexOf("Lathe", StringComparison.OrdinalIgnoreCase) < 0
                && level.IndexOf("Turn", StringComparison.OrdinalIgnoreCase) < 0)
                throw new CommandException($"Mastercam's active product is {level}, not lathe: activate a lathe machine group (create_machine_group product=lathe), with a Lathe license", "NotLathe");
        }

        /// <summary>Coolant argument to the bridge's code: 0 = default, 1 = off, 2 = flood, 3 = mist, 4 = through the tool.</summary>
        internal static int CoolantCode(string? coolant) => coolant?.ToLowerInvariant() switch
        {
            null => 0,
            "off" => 1,
            "flood" => 2,
            "mist" => 3,
            "thru" or "through" => 4,
            _ => throw new CommandException($"Unknown coolant '{coolant}' (off, flood, mist or thru)", "ArgumentError"),
        };

        /// <summary>The part's lathe tools, for list_tools (empty without the bridge).</summary>
        internal static Result[] ListLatheTools() => LatheBridge.Available ? ListLatheToolsImpl() : Array.Empty<Result>();

        /// <summary>
        /// The tool number for a create_lathe_* "tool" argument: {"number": n} = a tool already in the part;
        /// {"library"?, "number"|"name", "as"?} = copied from a library first (see add_lathe_tool).
        /// </summary>
        internal static Result ResolveTool(Args a)
        {
            LatheBridge.Require();
            var t = a.OptObject("tool") ?? throw new CommandException("Missing required argument 'tool' ({\"number\": n} for a tool in the part, or {\"library\", \"number\" or \"name\"})", "ArgumentError");
            return ResolveToolImpl(t);
        }

        /// <summary>Mastercam's own lathe tool library for the part's units, from its Shared folder.</summary>
        internal static string DefaultLibrary(string shared, bool metric)
        {
            var folder = Path.Combine(shared, "lathe", "Tools");
            var want = metric ? "lathe_mm.tooldb" : "lathe_inch.tooldb";
            var found = Directory.Exists(folder)
                ? Directory.EnumerateFiles(folder).FirstOrDefault(f => string.Equals(Path.GetFileName(f), want, StringComparison.OrdinalIgnoreCase))
                : null;
            return found ?? throw new CommandException($"Mastercam's lathe tool library ({want}) is not in {folder}; pass 'library'", "ToolFailed");
        }

#if LATHE_BRIDGE
        [MethodImpl(MethodImplOptions.NoInlining)]
        private static object? AddLatheToolImpl(Args a)
        {
            int number = a.OptInt("number", 0);
            string? name = a.OptString("name");
            if (number <= 0 && name is null) throw new CommandException("Give the library tool's number or name", "ArgumentError");
            string library = a.OptString("library") ?? LatheBridge.Call(() => DefaultLibrary(McamMcp.Lathe.Lathe.SharedDir(), McamMcp.Lathe.Lathe.IsMetric()));
            var added = LatheBridge.Call(() => McamMcp.Lathe.Lathe.AddLibraryTool(library, number, name ?? "", a.OptInt("as_number", 0)));
            var r = Describe(added.Tool);
            r["added"] = added.Added;
            r["renumbered"] = added.Renumbered;
            r["library"] = library;
            return r;
        }

        [MethodImpl(MethodImplOptions.NoInlining)]
        private static object? SetLatheStockImpl(double od, double id, double zFace, double length)
        {
            // Mastercam stores radii; the MCP speaks diameters.
            var r = LatheBridge.Call(() => McamMcp.Lathe.Lathe.SetStock(od / 2, id / 2, zFace, length));
            Mastercam.IO.GraphicsManager.Repaint(true);
            return new Result
            {
                ["od"] = od,
                ["id"] = id,
                ["length"] = length,
                ["z_face"] = zFace,
                ["z_back"] = zFace - length,
                ["boundary_id"] = r.BoundaryId,
                ["marked_dirty"] = r.MarkedDirty,
            };
        }

        [MethodImpl(MethodImplOptions.NoInlining)]
        private static Result[] ListLatheToolsImpl() =>
            LatheBridge.Call(() => McamMcp.Lathe.Lathe.ListTools()).OrderBy(t => t.Number).Select(Describe).ToArray();

        [MethodImpl(MethodImplOptions.NoInlining)]
        private static Result ResolveToolImpl(Args t)
        {
            bool fromLibrary = t.Has("library") || t.Has("name") || t.Has("as");
            if (!fromLibrary)
            {
                int n = t.Int("number");
                var inPart = LatheBridge.Call(() => McamMcp.Lathe.Lathe.ListTools()).Where(x => x.Number == n).ToArray();
                if (inPart.Length == 0)
                    throw new CommandException($"No lathe tool {n} in the part. Add one with add_lathe_tool, or pass {{\"library\": ..., \"number\": n}} to copy it from a library", "ToolFailed");
                return Describe(inPart[0]);
            }
            var args = new Result();
            if (t.Has("number")) args["number"] = t.Int("number");
            if (t.Has("name")) args["name"] = t.String("name");
            if (t.Has("library")) args["library"] = t.String("library");
            if (t.Has("as")) args["as_number"] = t.Int("as");
            return (Result)AddLatheToolImpl(new Args(System.Text.Json.JsonSerializer.SerializeToElement(args)))!;
        }

        [MethodImpl(MethodImplOptions.NoInlining)]
        private static object? CreateLatheFaceImpl(Args a)
        {
            var tool = ResolveTool(a);
            var common = Common(a, (int)tool["number"]!, "FACE");
            double z = a.OptDouble("z", 0), to = a.OptDouble("to_diameter", 0);
            double from = a.Has("from_diameter") ? a.Double("from_diameter") : StockOd();
            if (to < 0 || to >= from) throw new CommandException($"to_diameter ({to}) must be at least 0 and smaller than from_diameter ({from})", "ArgumentError");

            int id = LatheBridge.Call(() => McamMcp.Lathe.Lathe.CreateOperation(McamMcp.Lathe.Lathe.OpFace, common));
            Geometry(id, () =>
            {
                // Two points: the face's inner and outer diameters at its Z (radii; Mastercam adds its overcuts).
                McamMcp.Lathe.Lathe.SetPoints(id, new[] { to / 2, z, from / 2, z });
                var p = new FaceParams { RoughStep = a.OptDouble("rough_step", double.NaN), FinishStock = a.OptDouble("finish_stock", double.NaN) };
                if (!double.IsNaN(p.RoughStep) || !double.IsNaN(p.FinishStock)) McamMcp.Lathe.Lathe.SetFaceParams(id, p);
            });
            var r = Finish(id, "lathe_face");
            r["tool"] = tool;
            return r;
        }

        [MethodImpl(MethodImplOptions.NoInlining)]
        private static object? CreateLatheDrillImpl(Args a)
        {
            var tool = ResolveTool(a);
            var common = Common(a, (int)tool["number"]!, "DRILL");
            double startZ = a.OptDouble("start_z", 0), depth = a.Double("depth");
            if (depth >= startZ) throw new CommandException($"depth ({depth}) must be below start_z ({startZ})", "ArgumentError");
            string at = a.OptString("depth_at") ?? "tip";
            if (at != "tip" && at != "full_diameter") throw new CommandException($"Unknown depth_at '{at}' (tip or full_diameter)", "ArgumentError");
            var p = new DrillParams
            {
                StartZ = startZ,
                Depth = depth,
                DepthAtTip = at == "tip" ? 1 : 0,
                Cycle = DrillCycleCode(a.OptString("cycle")),
                Peck = a.OptDouble("peck", double.NaN),
                Dwell = a.OptDouble("dwell", double.NaN),
            };

            int id = LatheBridge.Call(() => McamMcp.Lathe.Lathe.CreateOperation(McamMcp.Lathe.Lathe.OpDrill, common));
            Geometry(id, () =>
            {
                // One point: the hole's start on the spindle axis.
                McamMcp.Lathe.Lathe.SetPoints(id, new[] { 0.0, startZ });
                McamMcp.Lathe.Lathe.SetDrillParams(id, p);
            });
            var r = Finish(id, "lathe_drill");
            r["tool"] = tool;
            return r;
        }

        [MethodImpl(MethodImplOptions.NoInlining)]
        private static object? CreateLatheRoughImpl(Args a)
        {
            int side = SideCode(a.OptString("side"));
            return ChainedOp(a, McamMcp.Lathe.Lathe.OpRough, "lathe_rough", "ROUGH", id =>
                McamMcp.Lathe.Lathe.SetRoughParams(id, new RoughParams
                {
                    Side = side,
                    DepthOfCut = a.OptDouble("depth_of_cut", double.NaN),
                    StockX = a.OptDouble("stock_x", double.NaN),
                    StockZ = a.OptDouble("stock_z", double.NaN),
                }));
        }

        [MethodImpl(MethodImplOptions.NoInlining)]
        private static object? CreateLatheFinishImpl(Args a)
        {
            int side = SideCode(a.OptString("side")), comp = CompCode(a.OptString("comp"));
            return ChainedOp(a, McamMcp.Lathe.Lathe.OpFinish, "lathe_finish", "FINISH", id =>
                McamMcp.Lathe.Lathe.SetFinishParams(id, new FinishParams
                {
                    Side = side,
                    Passes = a.OptInt("passes", 0),
                    StockX = a.OptDouble("stock_x", double.NaN),
                    StockZ = a.OptDouble("stock_z", double.NaN),
                    Comp = comp,
                }));
        }

        [MethodImpl(MethodImplOptions.NoInlining)]
        private static object? CreateLatheGrooveImpl(Args a)
        {
            int side = GrooveSideCode(a.OptString("side"));
            int finish = a.Has("finish") ? (a.Bool("finish") ? 1 : 0) : -1;
            return ChainedOp(a, McamMcp.Lathe.Lathe.OpGroove, "lathe_groove", "GROOVE", id =>
                McamMcp.Lathe.Lathe.SetGrooveParams(id, new GrooveParams
                {
                    Side = side,
                    RoughStep = a.OptDouble("rough_step", double.NaN),
                    Finish = finish,
                    StockX = a.OptDouble("stock_x", double.NaN),
                    StockZ = a.OptDouble("stock_z", double.NaN),
                }));
        }

        /// <summary>
        /// A chained lathe op: the chain is checked before the op is created (a bad chain adds nothing), then the op is
        /// created, chained from the asked-for end, given its parameters and regenerated.
        /// </summary>
        private static Result ChainedOp(Args a, int opCode, string kind, string defaultName, Action<int> setParams)
        {
            var chain = a.OptObject("chain") ?? throw new CommandException("Missing required argument 'chain' ({\"entity_ids\": [...]})", "ArgumentError");
            var ids = chain.OptIntArray("entity_ids");
            if (ids is not { Length: > 0 }) throw new CommandException("chain needs entity_ids, a non-empty list of entity ids", "ArgumentError");
            var ends = LatheBridge.Call(() => McamMcp.Lathe.Lathe.CheckChain(ids));
            var (startR, startZ) = StartPoint(a, ends);

            var tool = ResolveTool(a);
            var common = Common(a, (int)tool["number"]!, defaultName);
            int id = LatheBridge.Call(() => McamMcp.Lathe.Lathe.CreateOperation(opCode, common));
            Geometry(id, () =>
            {
                McamMcp.Lathe.Lathe.AttachChain(id, ids, startR, startZ);
                setParams(id);
            });
            var r = Finish(id, kind);
            r["tool"] = tool;
            r["start"] = new[] { startR * 2, startZ };
            return r;
        }

        /// <summary>The chain start as (radius, z): "face" = the end with the greatest Z, "chuck" = the least, or the
        /// end nearest [diameter, z].</summary>
        private static (double R, double Z) StartPoint(Args a, ChainEnds e)
        {
            (double, double) faceEnd = e.Z0 >= e.Z1 ? (e.R0, e.Z0) : (e.R1, e.Z1);
            (double, double) chuckEnd = e.Z0 >= e.Z1 ? (e.R1, e.Z1) : (e.R0, e.Z0);
            if (!a.Has("start")) return faceEnd;
            var v = a.Raw.GetProperty("start");
            if (v.ValueKind == System.Text.Json.JsonValueKind.String)
                return v.GetString()?.ToLowerInvariant() switch
                {
                    "face" => faceEnd,
                    "chuck" => chuckEnd,
                    var other => throw new CommandException($"Unknown start '{other}' (face, chuck or [diameter, z])", "ArgumentError"),
                };
            var p = a.Point("start");
            return (p[0] / 2, p[1]);
        }

        /// <summary>The shared create arguments (tool already resolved to its number in the part).</summary>
        private static OpCommon Common(Args a, int toolNumber, string defaultName)
        {
            var c = new OpCommon { ToolNumber = toolNumber, Name = a.OptString("name") ?? defaultName, Coolant = CoolantCode(a.OptString("coolant")) };
            if (a.OptObject("spindle") is { } s)
            {
                if (s.Has("css") == s.Has("rpm")) throw new CommandException("spindle needs exactly one of css or rpm", "ArgumentError");
                c.Css = s.OptDouble("css", 0);
                c.Rpm = s.OptDouble("rpm", 0);
                c.MaxRpm = s.OptDouble("max_rpm", 0);
            }
            c.FeedPerRev = a.OptDouble("feed", 0);
            return c;
        }

        /// <summary>The active lathe group's stock diameter, the default outer end of a face or cut.</summary>
        private static double StockOd()
        {
            var s = LatheBridge.Call(() => McamMcp.Lathe.Lathe.GetStock());
            if (!s.Defined || s.Od <= 0)
                throw new CommandException("The lathe machine group has no stock: set it with set_lathe_stock, or pass from_diameter", "NoStock");
            return s.Od;
        }

        /// <summary>Attaches an operation's geometry and parameters; when that fails the operation is useless, so it is deleted.</summary>
        private static void Geometry(int opId, Action attach)
        {
            try { LatheBridge.Call(() => { attach(); return 0; }); }
            catch (CommandException)
            {
                LatheBridge.Call(() => McamMcp.Lathe.Lathe.DeleteOperation(opId));
                throw;
            }
        }

        /// <summary>
        /// Regenerates a new lathe operation (after the dirty operations before it in its group, whose stock it cuts)
        /// and reports it. RegenFailed or EmptyToolpath when it has no toolpath; the operation is kept either way so
        /// it can be inspected or deleted. Mastercam's messages come with the response (DialogWatcher).
        /// </summary>
        [MethodImpl(MethodImplOptions.NoInlining)]
        internal static Result Finish(int opId, string kind)
        {
            var r = LatheBridge.Call(() => McamMcp.Lathe.Lathe.Regenerate(opId));
            const string kept = "It is kept: change it in Mastercam, or delete it with delete_operations.";
            if (!r.Ok)
                throw new CommandException($"Operation {opId} ({kind}) did not regenerate; see Mastercam's messages. {kept}" + (kind == "lathe_groove"
                    ? " A groove narrower than the tool plus twice the rough stock can't be roughed: for a groove the insert's width, use finish=false (the rough then cuts to size)."
                    : ""), "RegenFailed");
            if (r.NciMoves == 0)
                throw new CommandException($"Operation {opId} ({kind}) regenerated to an empty toolpath: there is nothing for it to cut (check the stock and the geometry). {kept}", "EmptyToolpath");
            var op = LatheBridge.Call(() => McamMcp.Lathe.Lathe.ListOperations()).FirstOrDefault(o => o.Id == opId);
            Mastercam.IO.GraphicsManager.Repaint(true);
            return new Result
            {
                ["id"] = opId,
                ["name"] = op.Comment,
                ["type"] = kind,
                ["regenerated"] = true,
                ["regenerated_before"] = r.Earlier,
                ["nci_moves"] = r.NciMoves,
                ["cycle_time"] = SystemCommands.Safe(() => Math.Round(Mastercam.Operations.OperationsManager.CalcCycleTime(opId), 1)),
            };
        }

        private static Result Describe(LatheToolInfo t) => new()
        {
            ["number"] = t.Number,
            ["slot"] = t.Slot,
            ["name"] = t.Name,
            ["type"] = "lathe",
            ["offset"] = t.Offset,
        };
#else
        private static object? CreateLatheFaceImpl(Args a) => null;
        private static object? CreateLatheRoughImpl(Args a) => null;
        private static object? CreateLatheFinishImpl(Args a) => null;
        private static object? CreateLatheGrooveImpl(Args a) => null;
        private static object? CreateLatheDrillImpl(Args a) => null;
        internal static Result Finish(int opId, string kind) => new();
        private static object? SetLatheStockImpl(double od, double id, double zFace, double length) => null;
        private static object? AddLatheToolImpl(Args a) => null;
        private static Result[] ListLatheToolsImpl() => Array.Empty<Result>();
        private static Result ResolveToolImpl(Args t) => new();
#endif
    }
}
