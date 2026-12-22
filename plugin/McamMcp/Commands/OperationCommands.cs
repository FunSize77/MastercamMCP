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
            int? group = a.Has("group_id") ? a.Int("group_id") : null;
            var list = new List<Result>();
            int index = 0;
            foreach (var id in AllIds())
            {
                index++; // position in the Toolpaths Manager (the posting order), counted over all groups
                Result? r = null;
                if (SearchManager.GetOperation(id) is { } op)
                {
                    if (group is null || op.GroupNumber == group) r = Describe(op);
                }
                else if (Data(id) is { } d && (group is null || d.ToolpathGroupID == group)) r = DescribeData(d);
                if (r is null) continue;
                r["index"] = index;
                list.Add(r);
            }
            return list;
        }

        // The API's Operation class only covers mill operations: SearchManager.GetOperations() skips lathe operations
        // and GetOperation(id) returns null for them. GetOperationIDs and OpData see every operation in the tree.
        internal static int[] AllIds() => SearchManager.GetOperationIDs(true) ?? Array.Empty<int>();

        internal static OpData? Data(int id)
        {
            try { return SearchManager.GetOperationData(id) is { IsValid: true } d ? d : null; }
            catch { return null; }
        }

        internal static bool IsDirty(int id) => SearchManager.GetOperation(id)?.Dirty ?? Data(id)?.Dirty ?? false;

        internal static string NameOf(int id) => SearchManager.GetOperation(id)?.Name ?? Data(id)?.Comment ?? "";

        /// <summary>An operation the API has no class for (lathe and others): what OpData and the tree description give.</summary>
        internal static Result DescribeData(OpData d)
        {
            // "1 - Lathe Face - [WCS: ...] - [Tplane: ...] - FACE": the second field is the operation type.
            string desc = SystemCommands.Safe(() => SearchManager.GetOperationDescription(d.OpId))?.ToString() ?? "";
            var parts = desc.Split(new[] { " - " }, StringSplitOptions.None);
            bool perRev = d.FeedRate < 0;
            return new Result
            {
                ["id"] = d.OpId,
                ["name"] = d.Comment,
                ["type"] = parts.Length > 1 ? parts[1].Trim() : $"OpCode {d.OpCode}",
                ["product"] = d.ProductType.ToString(),
                ["group_id"] = d.ToolpathGroupID,
                ["dirty"] = d.Dirty,
                ["locked"] = d.Locked,
                ["selected"] = d.Selected,
                ["spindle_speed"] = d.SpindleSpeed,
                ["css"] = d.IsSpindleCSS,
                ["max_spindle_speed"] = d.MaxSpindleSpeed,
                ["feed_rate"] = Math.Abs(d.FeedRate),
                ["plunge_rate"] = Math.Abs(d.PlungeRate),
                ["feed_per_rev"] = perRev,
                ["retract_rate"] = d.RetractRate,
                ["length_offset"] = d.ToolLengthOffsetNumber,
                ["nci_name"] = d.NCIName,
                ["tool"] = d.ToolNumber == 0 ? null : new Result { ["number"] = d.ToolNumber, ["slot"] = d.ToolSlot, ["offset"] = d.ToolLengthOffsetNumber },
                ["api_access"] = "limited: list, regenerate, post and cycle time only. Change its parameters in Mastercam.",
            };
        }

        internal static Result Describe(Operation op)
        {
            var t = op.OperationTool;
            var r = new Result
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
            if (GenericOp(op))
                r["api_access"] = "read-only: list, read parameters, regenerate, post and cycle time. Change its parameters in Mastercam.";
            return r;
        }

        [Command("list_tools", Description = "Tools defined in the part. Args: group_id (machine group, optional).")]
        public static object? ListTools(Args a)
        {
            var tools = a.Has("group_id") ? SearchManager.GetTools(a.Int("group_id")) : SearchManager.GetTools();
            // Lathe tools are not in the API's list; the lathe bridge reports them (type "lathe").
            return (tools ?? Array.Empty<Tool>()).Select(DescribeTool).Concat(LatheCommands.ListLatheTools()).ToList();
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

        internal static Result DescribeTool(Tool t)
        {
            var r = DescribeToolBase(t);
            if (t is Mastercam.Tools.ChamferMillTool) r["tip_diameter"] = SystemCommands.Safe(() => Math.Round(t.MillToolAttributes.TipDia, 6));
            return r;
        }

        private static Result DescribeToolBase(Tool t) => new()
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

        [Command("regenerate_operations", Description = "Start Mastercam's own regenerate (the Toolpaths Manager's 'regenerate all dirty operations') and return at once; it runs in the background. The 3D operations after the first dirty one go in the same pass (they may use it as rest material). Poll operation_status (all operations) until nothing is dirty. Args: ids (optional; default all), only_dirty (bool, default false).")]
        public static object? RegenerateOperations(Args a)
        {
            // Operation.Regenerate() wipes rest-material 3D operations and does not exist for lathe operations. Mastercam's
            // own command handles both. It runs on background threads and finishes after this call returns to Mastercam's
            // message loop, so the caller waits by polling operation_status.
            var all = AllIds();
            var ids = a.OptIntArray("ids") ?? all;
            bool onlyDirty = a.Bool("only_dirty");
            var notFound = ids.Where(id => !all.Contains(id)).ToList();
            var locked = new List<int>();
            var pending = new List<int>();
            foreach (var id in ids.Where(all.Contains).Distinct())
            {
                var d = Data(id);
                if (d is null) { notFound.Add(id); continue; }
                if (d.Locked) { locked.Add(id); continue; }
                // A stock preview waits for Enter in the prompt area and the regenerate never finishes (see NoStockPreview).
                if (SearchManager.GetOperation(id) is { } op && !GenericOp(op) && ToolpathCommands.NoStockPreview(op)) ToolpathCommands.CommitOp(op);
                if (!onlyDirty) d.Dirty = true;
                if (IsDirty(id)) pending.Add(id);
            }
            // Mastercam's command does not say when an operation fails (it shows a box and leaves it dirty), so a caller
            // waiting for it to come clean waits for nothing. The 2D types regenerate safely and synchronously here, and
            // say so when they fail (e.g. their geometry was deleted). Only up to the first dirty operation that needs
            // Mastercam's command, so rest-material stock is still built in order.
            var errors = new List<Result>();
            var failed = new HashSet<int>();
            foreach (var id in all)
            {
                if (locked.Contains(id) || !IsDirty(id)) continue;
                var op = SearchManager.GetOperation(id);
                if (op is null || !DirectRegenSafe(op)) break;
                if (op.Locked) continue;
                string? why = null;
                bool ok;
                try { ok = op.Regenerate(); }
                catch (Exception ex) { ok = false; why = ex.Message; }
                UiThread.Pump();
                if (ok && !IsDirty(id)) continue;
                failed.Add(id);
                errors.Add(new Result { ["id"] = id, ["name"] = op.Name, ["error"] = why ?? "Mastercam could not regenerate it (its geometry may be missing or changed)" });
            }
            if (failed.Count > 0) OperationsManager.RefreshOperationsManager(true);
            bool Waiting(int id) => !locked.Contains(id) && !failed.Contains(id) && IsDirty(id);
            // One pass of Mastercam's command rebuilds only what is dirty when it starts. Rebuilding a source operation
            // dirties the rest-material operations after it partway through, and that pass leaves them (an empty or
            // wrong toolpath). So mark the 3D operations after the first one being regenerated now, and one pass does all.
            var sources = all.Select((id, i) => (id, i)).Where(t => Waiting(t.id)).ToList();
            if (sources.Count > 0)
            {
                int first = sources.Min(t => t.i);
                foreach (var id in all.Skip(first + 1))
                    if (!pending.Contains(id) && SearchManager.GetOperation(id) is { } later && !later.Locked && !DirectRegenSafe(later))
                    {
                        later.MarkDirty();
                        if (Data(id) is { } ld) ld.Dirty = true;
                    }
            }
            var also = all.Where(id => !pending.Contains(id) && Waiting(id)).ToList();
            bool work = all.Any(Waiting);
            // The command checks each operation's sources against the selection: with a dirty source left unselected it
            // fails the rest-material operation ("Source operation requires regeneration"). Select exactly the dirty ones
            // still to do (not the ones that failed above: the command would only fail them again).
            if (work)
                foreach (var id in all)
                    if (Data(id) is { } sd && !sd.Locked) sd.Selected = Waiting(id);
            // The regenerate finishes after this call returns, so a "regeneration failed" box would otherwise sit
            // unanswered (and unreported) until a person clicks it. operation_status reports what this watcher saw.
            if (work) DialogWatcher.StartBackground(TimeSpan.FromMinutes(60));
            bool started = !work || ExternalAppsManager.RunFTCommand("OMregenDirtyOperations");
            return new Result
            {
                ["started"] = started,
                ["pending"] = pending,
                ["also_regenerating"] = also,
                ["failed"] = failed.ToList(),
                ["errors"] = errors,
                ["locked_skipped"] = locked,
                ["not_found"] = notFound,
            };
        }

        [Command("operation_status", Description = "Dirty/locked state of operations (all kinds, lathe included), plus the Mastercam dialogs answered since the last call while a regenerate ran in the background. Args: ids (optional), finish (bool: stop watching for dialogs).")]
        public static object? OperationStatus(Args a)
        {
            var all = AllIds();
            var ids = a.OptIntArray("ids") ?? all;
            var ops = ids.Where(all.Contains).Select(id => Data(id)).OfType<OpData>().Select(d => new Result
            {
                ["id"] = d.OpId,
                ["name"] = NameOf(d.OpId),
                ["dirty"] = d.Dirty,
                ["locked"] = d.Locked,
            }).ToList();
            // Stop watching once the caller is done, or once nothing in the file is left to regenerate.
            bool stop = a.Bool("finish") || !all.Any(IsDirty);
            return new Result
            {
                ["operations"] = ops,
                ["dialogs"] = DialogWatcher.DrainBackground(stop),
            };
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
                    if (!op.Locked && !GenericOp(op) && ToolpathCommands.NoStockPreview(op)) ToolpathCommands.CommitOp(op);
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
                if (op != null) { if (op.Delete()) deleted.Add(id); }
                // The API has no class for lathe operations (GetOperation returns null): delete those through the bridge.
                else if (LatheBridge.Available && LatheBridge.DeleteOperation(id)) deleted.Add(id);
            }
            OperationsManager.RefreshOperationsManager(true);
            return new Result { ["deleted"] = deleted };
        }

        // Operation.Regenerate() is safe for the 2D types the add-in creates (test 01 covers them, remachining included).
        // It wipes 3D OptiRough ops that use rest material, so every other type goes through Mastercam's own command.
        private static readonly HashSet<OperationType> DirectRegen = new()
        {
            OperationType.Contour, OperationType.Pocket, OperationType.Facing, OperationType.Drill, OperationType.CircleMill,
            OperationType.HelixBore, OperationType.SlotMill, OperationType.ThreadMill, OperationType.Engrave, OperationType.BlockDrill,
        };

        internal static bool DirectRegenSafe(Operation op) => DirectRegen.Contains(op.Type);

        /// <summary>
        /// Regenerates an edited operation: directly for the 2D types, else it is left dirty and the result says
        /// regenerate_pending, so the server runs Mastercam's own regenerate and waits for it.
        /// </summary>
        internal static void RegenerateEdited(Operation op, Result r)
        {
            int id = op.GetOperationID();
            if (!DirectRegenSafe(op))
            {
                op.MarkDirty();
                if (Data(id) is { } d) d.Dirty = true;
                OperationsManager.RefreshOperationsManager(true);
                r["regenerated"] = false;
                r["regenerate_pending"] = true;
                return;
            }
            op.MarkDirty();
            bool regenerated = op.Regenerate();
            OperationsManager.RefreshOperationsManager(true);
            var fresh = SearchManager.GetOperation(id) ?? op; // 'op' still reports pre-regeneration Dirty
            foreach (var kv in Describe(fresh)) r[kv.Key] = kv.Value;
            r["regenerated"] = regenerated && !fresh.Dirty;
            if (!regenerated || fresh.Dirty)
                r["warning"] = "The parameters were saved but the toolpath did not regenerate; see messages for Mastercam's reason.";
            // Rest-material operations that use this one as a source are now dirty: the server regenerates them.
            else if (AllIds().Any(o => o != id && IsDirty(o)))
                r["regenerate_pending"] = true;
        }

        /// <summary>
        /// The API has no class for some operation types (3D high speed and others) and hands them out as the generic base
        /// class. Committing one writes back only the base parameters and loses the rest: an OptiRest operation committed
        /// unchanged regenerated as a different toolpath (08: FINISH DOME 855 s to 2010 s, the pocket after it 889 s to 7 s).
        /// </summary>
        internal static bool GenericOp(Operation op) => op.GetType() == typeof(Operation) || op.GetType() == typeof(ChainBasedOperation);

        /// <summary>An operation the API can edit, or an error that says why not (lathe ops have no API class; for 3D
        /// high-speed ops it has only the generic base class, which loses their settings on commit).</summary>
        internal static Operation EditableOp(int id, bool write = true)
        {
            if (SearchManager.GetOperation(id) is { } op)
            {
                if (write && GenericOp(op))
                    throw new CommandException($"Operation {id} ('{op.Name}', {op.Type}) cannot be changed through the API: it has no API class for this "
                        + "type, and saving it through the generic one loses the toolpath's own settings (rest material among them). "
                        + "Change its parameters in Mastercam; get_operation_parameters, regenerate_operations, post_process and get_cycle_time work on it.", "NotEditable");
                return op;
            }
            if (Data(id) is { } d)
                throw new CommandException($"Operation {id} ('{d.Comment}') cannot be edited through the API (lathe operations have no API class). "
                    + "Change its parameters in Mastercam; regenerate_operations, post_process and get_cycle_time work on it.", "NotEditable");
            throw new CommandException($"Operation {id} not found", "NotFound");
        }

        [Command("update_operation", Description = "Change basic operation parameters. Args: id, name, spindle_speed, feed_rate, plunge_rate, retract_rate, locked, length_offset, diameter_offset (all optional). A locked operation is refused unless the call unlocks it (locked: false).")]
        public static object? UpdateOperation(Args a)
        {
            var op = EditableOp(a.Int("id"));
            var order = AllIds();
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
            var r = Describe(op);
            // Renaming or (un)locking alone changes no toolpath.
            if (a.Raw.EnumerateObject().Any(p => p.Name is not ("id" or "name" or "locked"))) RegenerateEdited(op, r);
            NoteOrderChange(order, r);
            return r;
        }

        /// <summary>
        /// Adds order_changed when the Toolpaths Manager order is not what it was before an edit. After editing five
        /// operations the post put T8 before T7, and nothing had said the order changed.
        /// </summary>
        internal static void NoteOrderChange(int[] before, Result r)
        {
            var after = AllIds();
            if (before.SequenceEqual(after)) return;
            r["order_changed"] = after.Select((id, i) => new Result { ["index"] = i + 1, ["id"] = id, ["name"] = NameOf(id) }).ToList();
            string note = "The order of the operations changed (order_changed); it is the posting order. Use move_operations to put it back.";
            r["warning"] = r.TryGetValue("warning", out var w) ? $"{w} {note}" : note;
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
            var all = AllIds();
            var per = (a.OptIntArray("ids") ?? all).Where(all.Contains).Select(id => new Result
            {
                ["id"] = id,
                ["name"] = NameOf(id),
                ["seconds"] = Math.Round(OperationsManager.CalcCycleTime(id), 2),
            }).ToList();
            return new Result { ["operations"] = per, ["total_seconds"] = Math.Round(per.Sum(p => (double)p["seconds"]!), 2) };
        }

        [Command("post_operations", Description = "Post-process to NC. Args: output_dir (folder for .nc), ids (optional; default all), also_nci (bool: the NCI, which Mastercam writes to its own NCI folder, is copied to output_dir). Returns the NC (and NCI) files written.")]
        public static object? PostOperations(Args a)
        {
            var all = AllIds();
            if (all.Length == 0) throw new CommandException("There are no operations to post", "NothingToPost");

            int[] opIds = a.OptIntArray("ids") is { } ids
                ? ids.Select(id => all.Contains(id) ? id : throw new CommandException($"Operation {id} not found", "NotFound")).Distinct().ToArray()
                : all;
            // Mill operations as API objects; lathe operations have none and are handled by id.
            var ops = opIds.Select(SearchManager.GetOperation).OfType<Operation>().ToArray();
            bool allMill = ops.Length == opIds.Length;

            // The server regenerates dirty operations with Mastercam's own command before posting; this is the fallback.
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
                if (allMill) OperationsManager.PostOperations(ops, dest, false, nci, false);
                else
                {
                    var was = all.Where(id => Data(id)?.Selected == true).ToList();
                    foreach (var id in all) if (Data(id) is { } sd) sd.Selected = opIds.Contains(id);
                    try { OperationsManager.PostSelectedOperations(dest, false, nci, false); }
                    finally { foreach (var id in all) if (Data(id) is { } sd) sd.Selected = was.Contains(id); }
                }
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
                foreach (var src in opIds.Select(id => Data(id)?.NCIName).OfType<string>().Distinct(StringComparer.OrdinalIgnoreCase))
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
            var r = new Result { ["output_dir"] = outDir, ["files"] = written, ["operations_posted"] = opIds.Length };
            // The "errors were detected" dialog is answered No; the reasons are in the post's log (<NC name>.err).
            if (PostLogMessages(written.Select(w => (string)w["path"]!), started) is { Count: > 0 } postMessages)
                r["post_messages"] = postMessages;
            // One job, two NCI names (operations made before and after a Save As): the post writes one NC file per name,
            // each with only part of the job.
            var nciNames = opIds.Select(id => SystemCommands.Safe(() => SearchManager.GetOperation(id)?.NCIName ?? Data(id)?.NCIName) as string)
                .Where(n => !string.IsNullOrEmpty(n)).Select(n => Path.GetFileNameWithoutExtension(n!)).Distinct(StringComparer.OrdinalIgnoreCase).ToList();
            if (nciNames.Count > 1)
            {
                r["nci_names"] = nciNames;
                r["warning"] = $"The operations write {nciNames.Count} NCI files ({string.Join(", ", nciNames)}), so each NC file holds only part of the job. " +
                    "Save As under the job's name renames them (save_file path), or rename the NCI file in Mastercam, then post again.";
            }
            var stale = opIds.Where(IsDirty).ToList();
            if (stale.Count > 0)
            {
                r["dirty_operations"] = stale;
                string note = $"Operations {string.Join(", ", stale)} failed to regenerate and posted no motion. Fix them (see messages) and post again before running this program.";
                r["warning"] = r.TryGetValue("warning", out var w1) ? $"{w1} {note}" : note;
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

        /// <summary>
        /// The post processor logs to &lt;NC name&gt;.err next to the NC file: start/finish lines, then one line per runtime
        /// error ("RUN TIME -OPID(10)- Only single-axis rotation is allowed!"). Returns those lines, without the timestamps
        /// and the routine status lines.
        /// </summary>
        private static List<string> PostLogMessages(IEnumerable<string> files, DateTime since)
        {
            var routine = new[] { "post processor execution initialized", "unencrypted input file", "encrypted input file",
                "loading input files was successful", "was successful", "successful completion of post processor execution" };
            var logs = files.Where(f => !f.EndsWith(".err", StringComparison.OrdinalIgnoreCase))
                .Select(f => Path.ChangeExtension(f, ".err"))
                .Concat(files.Where(f => f.EndsWith(".err", StringComparison.OrdinalIgnoreCase)))
                .Distinct(StringComparer.OrdinalIgnoreCase)
                .Where(f => File.Exists(f) && File.GetLastWriteTime(f) >= since);
            var lines = new List<string>();
            foreach (var log in logs)
            {
                string[] text;
                try { text = File.ReadAllLines(log); } catch { continue; }
                for (int i = 0; i < text.Length; i++)
                {
                    // "16 Dec 2026 01:47:47 PM - message"
                    string line = text[i];
                    int dash = line.IndexOf(" - ", StringComparison.Ordinal);
                    string msg = (dash >= 0 && dash < 30 ? line.Substring(dash + 3) : line).Trim();
                    if (msg.Length == 0) continue;
                    if (routine.Any(s => msg.IndexOf(s, StringComparison.OrdinalIgnoreCase) >= 0)) continue;
                    if (msg.EndsWith(".pst", StringComparison.OrdinalIgnoreCase) || msg.EndsWith(".psm", StringComparison.OrdinalIgnoreCase)) continue;
                    if (!lines.Contains(msg)) lines.Add(msg);
                    if (lines.Count >= 200) return lines;
                }
            }
            return lines;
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
