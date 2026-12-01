using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Mastercam.Database;
using Mastercam.Database.Types;
using Mastercam.Operations;
using Mastercam.Support;
using Mastercam.Support.Types;

namespace McamMcp.Commands
{
    internal static class OperationCommands
    {
        [Command("list_operations", Description = "Operations in the Toolpaths Manager with type, tool, feeds/speeds and status. Args: group_id (optional).")]
        public static object? ListOperations(Args a)
        {
            var ops = a.Has("group_id") ? SearchManager.GetOperations(a.Int("group_id")) : SearchManager.GetOperations();
            return (ops ?? Array.Empty<Operation>()).Select(Describe).ToList();
        }

        internal static Result Describe(Operation op)
        {
            var t = op.OperationTool;
            return new Result
            {
                ["id"] = op.GetOperationID(),
                ["name"] = op.Name,
                ["type"] = op.Type.ToString(),
                ["group_id"] = op.GroupNumber,
                ["dirty"] = op.Dirty,
                ["locked"] = op.Locked,
                ["selected"] = op.Selected,
                ["spindle_speed"] = op.SpindleSpeed,
                ["feed_rate"] = op.FeedRate,
                ["plunge_rate"] = op.PlungeRate,
                ["retract_rate"] = op.RetractRate,
                ["length_offset"] = op.LengthOffset,
                ["diameter_offset"] = op.DiameterOffset,
                ["nci_name"] = SystemCommands.Safe(() => op.NCIName),
                ["tool"] = t is null ? null : DescribeTool(t),
            };
        }

        [Command("list_tools", Description = "Tools defined in the part. Args: group_id (machine group, optional).")]
        public static object? ListTools(Args a)
        {
            var tools = a.Has("group_id") ? SearchManager.GetTools(a.Int("group_id")) : SearchManager.GetTools();
            return (tools ?? Array.Empty<Tool>()).Select(DescribeTool).ToList();
        }

        [Command("list_library_tools", Description = "Tools in an external file or tool library (.mcam, .tooldb). Args: path.")]
        public static object? ListLibraryTools(Args a)
        {
            string path = Paths.RequireExistingFile(a.String("path"));
            Tool[] tools = Array.Empty<Tool>();
            if (!SearchManager.GetToolsInExternalFile(path, ref tools))
                throw new CommandException($"Could not read tools from '{path}'", "LibraryReadFailed");
            return (tools ?? Array.Empty<Tool>()).Select(DescribeTool).ToList();
        }

        internal static Result DescribeTool(Tool t) => new()
        {
            ["number"] = t.Number,
            ["slot"] = t.Slot,
            ["name"] = t.Name,
            ["type"] = t.GetType().Name,
            ["diameter"] = t.Diameter,
            ["corner_radius"] = t.CornerRadius,
            ["flute_length"] = t.FluteLength,
            ["length"] = t.Length,
            ["flutes"] = t.Flutes,
            ["length_offset"] = t.LengthOffset,
            ["diameter_offset"] = t.DiameterOffset,
            ["rpm"] = t.RPM,
            ["feed"] = t.Feed,
            ["tip_angle"] = t is Mastercam.Tools.ChamferMillTool ? t.TipAngle * 2 : t.TipAngle, // included angle
            ["is_drill"] = t.IsDrillTool,
            ["metric"] = t.IsMetric,
        };

        [Command("list_library_operations", Description = "Operations stored in an operation library or other .mcam file (for import_operations). Args: path.")]
        public static object? ListLibraryOperations(Args a)
        {
            string path = Paths.RequireExistingFile(a.String("path"));
            ExternalGroupsFileData[] groups = Array.Empty<ExternalGroupsFileData>();
            ExternalOpsFileData[] ops = Array.Empty<ExternalOpsFileData>();
            if (!SearchManager.GetOpGroupDataInExternalFile(path, ref groups, ref ops))
                throw new CommandException($"Could not read operations from '{path}'", "LibraryReadFailed");
            return new Result
            {
                ["groups"] = (groups ?? Array.Empty<ExternalGroupsFileData>()).Select(x => ObjectDump.Of(x)).ToList(),
                ["operations"] = (ops ?? Array.Empty<ExternalOpsFileData>()).Select(x => ObjectDump.Of(x)).ToList(),
            };
        }

        [Command("import_operations", Description = "Import operations from an operation library / .mcam into the active machine group. Args: path, names ([..]) or ids ([..]) (omit both = all), import_geometry (bool), use_current_views (bool, default true), regenerate (bool, default true).")]
        public static object? ImportOperations(Args a)
        {
            string path = Paths.RequireExistingFile(a.String("path"));
            var names = a.OptStringArray("names");
            var ids = a.OptIntArray("ids");
            bool geometry = a.Bool("import_geometry");
            bool currentViews = a.Bool("use_current_views", true);

            OperationsManager.ImportOptions Opts(OperationsManager.ImportOptions o)
            {
                o.FilePath = path;
                o.ImportOperationGeometry = geometry;
                o.SetOpViewsToCurrentSystemViews = currentViews;
                o.ImportOperationGroups = a.Bool("import_groups");
                return o;
            }

            var imported = new List<int>();
            var failed = new List<string>();
            if (names is null && ids is null)
            {
                var res = OperationsManager.ImportAllOperations(Opts(new OperationsManager.ImportOptions()));
                if (res != null) imported.AddRange(res);
            }
            else
            {
                foreach (var n in names ?? Array.Empty<string>())
                {
                    var op = OperationsManager.ImportOperation(Opts(new OperationsManager.ImportOptions(path, n)));
                    if (op != null) imported.Add(op.GetOperationID()); else failed.Add(n);
                }
                foreach (var id in ids ?? Array.Empty<int>())
                {
                    var op = OperationsManager.ImportOperation(Opts(new OperationsManager.ImportOptions(path, id)));
                    if (op != null) imported.Add(op.GetOperationID()); else failed.Add(id.ToString());
                }
            }

            if (imported.Count > 0 && a.Bool("regenerate", true)) Regenerate(imported, onlyDirty: false);
            OperationsManager.RefreshOperationsManager(true);
            return new Result
            {
                ["imported"] = imported.Select(id => SearchManager.GetOperation(id)).Where(o => o != null).Select(o => Describe(o!)).ToList(),
                ["not_found"] = failed,
            };
        }

        [Command("regenerate_operations", Description = "Regenerate toolpaths. Args: ids (optional; default all), only_dirty (bool, default false).")]
        public static object? RegenerateOperations(Args a)
        {
            var ids = a.OptIntArray("ids") ?? (SearchManager.GetOperations() ?? Array.Empty<Operation>()).Select(o => o.GetOperationID()).ToArray();
            return Regenerate(ids, a.Bool("only_dirty"));
        }

        internal static Result Regenerate(IEnumerable<int> ids, bool onlyDirty)
        {
            var done = new List<int>();
            var errors = new List<Result>();
            foreach (var id in ids)
            {
                var op = SearchManager.GetOperation(id);
                if (op == null) { errors.Add(new Result { ["id"] = id, ["error"] = "not found" }); continue; }
                if (onlyDirty && !op.Dirty) continue;
                try
                {
                    // A stock preview waits for Enter in the prompt area and the call never returns (see NoStockPreview).
                    if (!op.Locked && ToolpathCommands.NoStockPreview(op)) ToolpathCommands.CommitOp(op);
                    if (op.Regenerate()) done.Add(id);
                    else errors.Add(new Result { ["id"] = id, ["name"] = op.Name, ["error"] = "regenerate returned false" });
                }
                catch (Exception ex)
                {
                    errors.Add(new Result { ["id"] = id, ["name"] = op.Name, ["error"] = ex.Message });
                }
                UiThread.Pump();
            }
            OperationsManager.RefreshOperationsManager(true);
            var still = (SearchManager.GetOperations() ?? Array.Empty<Operation>()).Where(o => o.Dirty).Select(o => o.GetOperationID()).ToList();
            return new Result { ["regenerated"] = done, ["errors"] = errors, ["still_dirty"] = still };
        }

        [Command("delete_operations", Description = "Delete operations. Args: ids.")]
        public static object? DeleteOperations(Args a)
        {
            var ids = a.OptIntArray("ids") ?? throw new CommandException("Missing required argument 'ids'", "ArgumentError");
            var deleted = new List<int>();
            foreach (var id in ids)
            {
                var op = SearchManager.GetOperation(id);
                if (op != null && op.Delete()) deleted.Add(id);
            }
            OperationsManager.RefreshOperationsManager(true);
            return new Result { ["deleted"] = deleted };
        }

        [Command("update_operation", Description = "Change basic operation parameters. Args: id, name, spindle_speed, feed_rate, plunge_rate, retract_rate, locked, length_offset, diameter_offset (all optional). A locked operation is refused unless the call unlocks it (locked: false).")]
        public static object? UpdateOperation(Args a)
        {
            var op = SearchManager.GetOperation(a.Int("id")) ?? throw new CommandException($"Operation {a.Int("id")} not found", "NotFound");
            // A locked operation only accepts unlocking (alone or together with other changes).
            bool unlocking = a.Has("locked") && !a.Bool("locked");
            if (!unlocking && a.Raw.EnumerateObject().Any(p => p.Name is not ("id" or "locked"))) RequireUnlocked(op);
            if (a.Has("name")) op.Name = a.String("name");
            if (a.Has("spindle_speed")) op.SpindleSpeed = op.OperationTool is Mastercam.Tools.TapLHTool ? -Math.Abs(a.Int("spindle_speed")) : a.Int("spindle_speed");
            if (a.Has("feed_rate")) op.FeedRate = a.Double("feed_rate");
            if (a.Has("plunge_rate")) op.PlungeRate = a.Double("plunge_rate");
            if (a.Has("retract_rate")) op.RetractRate = a.Double("retract_rate");
            if (a.Has("locked")) op.Locked = a.Bool("locked");
            if (a.Has("length_offset")) op.LengthOffset = a.Int("length_offset");
            if (a.Has("diameter_offset")) op.DiameterOffset = a.Int("diameter_offset");
            if (!op.Commit()) throw new CommandException("Mastercam rejected the changes", "CommitFailed");
            op.Regenerate();
            OperationsManager.RefreshOperationsManager(true);
            return Describe(op);
        }

        /// <summary>Mastercam's lock protects an operation in the Toolpaths Manager, but the API changes it anyway.</summary>
        internal static void RequireUnlocked(Operation op)
        {
            if (op.Locked)
                throw new CommandException($"Operation {op.GetOperationID()} ('{op.Name}') is locked. Unlock it first (update_operation locked: false).", "Locked");
        }

        [Command("cycle_time", Description = "Estimated cycle time in seconds, per operation and total. Args: ids (optional).")]
        public static object? CycleTime(Args a)
        {
            var ops = (a.OptIntArray("ids") is { } ids
                ? ids.Select(SearchManager.GetOperation).Where(o => o != null).Select(o => o!)
                : SearchManager.GetOperations() ?? Array.Empty<Operation>()).ToList();
            var per = ops.Select(o => new Result
            {
                ["id"] = o.GetOperationID(),
                ["name"] = o.Name,
                ["seconds"] = Math.Round(OperationsManager.CalcCycleTime(o.GetOperationID()), 2),
            }).ToList();
            return new Result { ["operations"] = per, ["total_seconds"] = Math.Round(per.Sum(p => (double)p["seconds"]!), 2) };
        }

        [Command("post_operations", Description = "Post-process to NC. Args: output_dir (folder for .nc), ids (optional; default all), also_nci (bool: the NCI, which Mastercam writes to its own NCI folder, is copied to output_dir). Returns the NC (and NCI) files written.")]
        public static object? PostOperations(Args a)
        {
            var all = SearchManager.GetOperations() ?? Array.Empty<Operation>();
            if (all.Length == 0) throw new CommandException("There are no operations to post", "NothingToPost");

            Operation[] ops = a.OptIntArray("ids") is { } ids
                ? ids.Select(id => SearchManager.GetOperation(id) ?? throw new CommandException($"Operation {id} not found", "NotFound")).ToArray()
                : all;

            var dirty = ops.Where(o => o.Dirty).ToList();
            if (dirty.Count > 0) Regenerate(dirty.Select(o => o.GetOperationID()), onlyDirty: true);

            string outDir = a.OptString("output_dir") is { } d ? Paths.Normalize(d)
                : MachineDefManager.GetToolpathOutputFolder(GroupManager.GetActiveMachineGroup()) is { Length: > 0 } f ? f
                : Paths.TempDir();
            Directory.CreateDirectory(outDir);
            string dest = outDir.EndsWith("\\") ? outDir : outDir + "\\";

            var before = Snapshot(outDir);
            var started = DateTime.Now.AddSeconds(-2);
            bool nci = a.Bool("also_nci");
            if (a.Has("ids"))
            {
                // Mastercam asks "Not all operations ... have been selected for posting. Post all?": No = only these.
                DialogWatcher.Answer("selected for posting", "No");
                OperationsManager.PostOperations(ops, dest, false, nci, false);
            }
            else OperationsManager.PostAllOperations(dest, false, nci, false);
            UiThread.Pump();

            var written = Directory.EnumerateFiles(outDir)
                .Select(p => new FileInfo(p))
                .Where(fi => fi.LastWriteTime >= started && (!before.TryGetValue(fi.FullName, out var t) || t != fi.LastWriteTimeUtc))
                .Where(fi => !fi.Extension.Equals(".nci", StringComparison.OrdinalIgnoreCase) || nci)
                .Select(fi => new Result { ["path"] = fi.FullName, ["bytes"] = fi.Length })
                .ToList();
            if (nci)
            {
                foreach (var src in ops.Select(o => SystemCommands.Safe(() => o.NCIName)).OfType<string>().Distinct(StringComparer.OrdinalIgnoreCase))
                {
                    if (!File.Exists(src)) continue;
                    var to = Path.Combine(outDir, Path.GetFileName(src));
                    if (string.Equals(Path.GetFullPath(src), Path.GetFullPath(to), StringComparison.OrdinalIgnoreCase)) continue;
                    File.Copy(src, to, overwrite: true);
                    if (!written.Any(w => string.Equals((string)w["path"]!, to, StringComparison.OrdinalIgnoreCase)))
                        written.Add(new Result { ["path"] = to, ["bytes"] = new FileInfo(to).Length, ["copied_from"] = src });
                }
            }
            if (written.Count == 0)
                throw new CommandException($"Posting finished but no NC file appeared in '{outDir}'. Check the machine definition has a post processor and see the Mastercam event log.", "PostFailed");
            var r = new Result { ["output_dir"] = outDir, ["files"] = written, ["operations_posted"] = ops.Length };
            var stale = ops.Select(o => SearchManager.GetOperation(o.GetOperationID()) ?? o).Where(o => o.Dirty).Select(o => o.GetOperationID()).ToList();
            if (stale.Count > 0)
            {
                r["dirty_operations"] = stale;
                r["warning"] = $"Operations {string.Join(", ", stale)} failed to regenerate and posted no motion. Fix them (see messages) and post again before running this program.";
            }
            if (UnreachablePlanes(ops, written.Select(w => (string)w["path"]!)) is { } planes)
            {
                r["unreachable_planes"] = planes;
                string note = "The program uses one rotary axis, but no single axis can turn the tool to every one of these tool planes " +
                    "(their normals make different angles with every machine axis). At least one plane is unreachable; the post output a " +
                    "rotary position for it anyway. Do not run this program until each plane is checked against the machine.";
                r["warning"] = r.TryGetValue("warning", out var w0) ? $"{w0} {note}" : note;
            }
            return r;
        }

        /// <summary>
        /// A 4-axis machine turns the part about one axis, so every tool plane it can reach makes the same angle with that axis.
        /// When the NC uses exactly one rotary letter and no world axis has that property, some plane is unreachable. The post
        /// does not report it (the generic HMC post outputs B-90 for a Top plane). A job that only uses one plane is not checked.
        /// </summary>
        private static List<Result>? UnreachablePlanes(IEnumerable<Operation> ops, IEnumerable<string> files)
        {
            var planes = ops.Select(o => { try { return o.ToolPlane; } catch { return null; } }).OfType<MCView>()
                .GroupBy(v => v.ViewID).Select(g => g.First()).ToList();
            if (planes.Count < 2) return null;
            var letters = new HashSet<char>();
            foreach (var f in files.Where(f => !f.EndsWith(".nci", StringComparison.OrdinalIgnoreCase)))
            {
                string text;
                try { text = File.ReadAllText(f); } catch { continue; }
                text = System.Text.RegularExpressions.Regex.Replace(text, @"\([^)]*\)|;.*", "");
                foreach (System.Text.RegularExpressions.Match m in System.Text.RegularExpressions.Regex.Matches(text, @"(?<![A-Z])([ABC])\s*[-+]?(\d|\.\d)"))
                    letters.Add(m.Groups[1].Value[0]);
            }
            if (letters.Count != 1) return null;
            var normals = planes.Select(v => (v, n: v.ViewMatrix.Row3)).ToList();
            double[][] axes = { new[] { 1.0, 0, 0 }, new[] { 0, 1.0, 0 }, new[] { 0, 0, 1.0 } };
            foreach (var ax in axes)
            {
                var dots = normals.Select(p => Math.Abs(p.n.x * ax[0] + p.n.y * ax[1] + p.n.z * ax[2])).ToList();
                if (dots.Max() - dots.Min() < 1e-3) return null;
            }
            return normals.Select(p => new Result
            {
                ["plane"] = p.v.ViewName,
                ["normal"] = new[] { Math.Round(p.n.x, 6), Math.Round(p.n.y, 6), Math.Round(p.n.z, 6) },
                ["rotary_axis_letter"] = letters.First().ToString(),
            }).ToList();
        }

        private static Dictionary<string, DateTime> Snapshot(string dir) =>
            Directory.EnumerateFiles(dir).ToDictionary(p => Path.GetFullPath(p), p => File.GetLastWriteTimeUtc(p), StringComparer.OrdinalIgnoreCase);

        [Command("run_setup_sheet", Description = "Run Mastercam's native setup sheet for all operations without the dialog. Args: pdf (bool, default true), images (bool, default true). Returns generated files.")]
        public static object? RunSetupSheet(Args a)
        {
            var dlgItems = new List<string>();
            var rpx = new List<string>();
            var xml = new List<string>();
            OperationsManager.SelectAllOperations();
            bool images = a.Bool("images", true);
            bool ok = ReportManager.RunSetupSheetNoDialog(ref dlgItems, ref rpx, images, images, true, 3, false, a.Bool("pdf", true), ref xml);
            if (!ok) throw new CommandException("Mastercam's setup sheet generator failed. Use the generate_setup_sheet tool (HTML) instead.", "SetupSheetFailed");
            return new Result { ["xml_files"] = xml, ["templates"] = rpx };
        }
    }

    /// <summary>Reflection-based dump of simple public properties/fields, for API data types we don't model explicitly.</summary>
    internal static class ObjectDump
    {
        public static Result Of(object? o)
        {
            var r = new Result();
            if (o is null) return r;
            foreach (var p in o.GetType().GetProperties().Where(p => p.CanRead && p.GetIndexParameters().Length == 0))
            {
                try { r[ToSnake(p.Name)] = Simple(p.GetValue(o)); } catch { /* skip */ }
            }
            foreach (var f in o.GetType().GetFields())
            {
                try { r[ToSnake(f.Name)] = Simple(f.GetValue(o)); } catch { /* skip */ }
            }
            return r;
        }

        private static object? Simple(object? v) => v switch
        {
            null => null,
            string or bool or int or long or double or float or short or byte or decimal => v,
            Enum e => e.ToString(),
            _ => v.ToString(),
        };

        private static string ToSnake(string s)
        {
            if (s.StartsWith("m_", StringComparison.Ordinal)) s = s[2..];
            return string.Concat(s.Select((c, i) => i > 0 && char.IsUpper(c) && !char.IsUpper(s[i - 1])
                ? "_" + char.ToLowerInvariant(c)
                : char.ToLowerInvariant(c).ToString())).TrimStart('_');
        }
    }
}
