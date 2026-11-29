using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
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
    /// A new operation copies the last operation of its type in the machine group: cycle, cutter side, depth cuts, heights...
    /// (a plain drill after a tap was a tap). So every operation created here starts from the machine's defaults instead,
    /// read from operations constructed (never committed) while an empty machine group is active.
    /// Operations must be constructed in the group they belong to: one constructed in the temporary group and committed
    /// after it was deleted leaves "ERROR IN OPERATION GROUP ASSIGNMENT" in the Toolpaths manager. Hence the value copy.
    /// </summary>
    internal static class OperationBaseline
    {
        private sealed record Snapshot(List<(MemberInfo Member, object Value)> Values, Dictionary<PropertyInfo, object?> Linking,
            CoolantMode Coolant, bool CoolantFromPost);

        private static readonly Dictionary<(string Machine, bool Metric), Dictionary<Type, Snapshot>> Cache = new();

        /// <summary>Identity, display state, and what create_* always sets itself.</summary>
        private static readonly HashSet<string> Skip = new()
        {
            "NCIName", "DisplayToolpath", "OperationTool", "ProgramNumber", "Name", "Selected", "GroupNumber", "Type",
            "RetractRate", "PlungeRate", "FeedRate", "SpindleSpeed", "DiameterOffset", "LengthOffset",
            "ToolPlane", "ConstructionPlane", "WCS", "UseWCS", "UseConstructionPlane", "UseToolPlane", "Linking", "Coolant",
        };

        /// <summary>What Finish must know: why defaults could not be applied, and whether the insert point was moved.</summary>
        internal readonly record struct Note(string? Warning, bool MoveToEnd);

        /// <summary>
        /// Puts the machine's defaults on a new, uncommitted operation. Only operations of the same type are copied, so a
        /// type with no operation in the machine group is read in place. Otherwise (once per session, machine and units)
        /// a temporary machine group is needed, which leaves Mastercam's insert point at the top of the toolpath group:
        /// note.MoveToEnd then asks Finish to move the new operation to the end, which takes the insert point with it.
        /// </summary>
        public static T Apply<T>(T op, out Note note) where T : Operation
        {
            note = default;
            var group = GroupManager.GetActiveMachineGroup()
                ?? throw new CommandException("The part has no machine group. create_machine_group first.", "NoMachineGroup");
            string machine = GroupManager.GetMachineNameInGroup(group) ?? "";
            var key = (machine, SettingsManager.Metric);
            if (!Cache.TryGetValue(key, out var known)) Cache[key] = known = new();
            if (OperationCount(group, null) == 0) foreach (var (t, s) in ReadAll()) known[t] = s;
            else if (OperationCount(group, op) == 0) known[op.GetType()] = Read(op); // nothing to copy from
            else if (!known.ContainsKey(op.GetType()))
            {
                if (ReadFromTemporaryGroup(machine) is { } read)
                {
                    foreach (var (t, s) in read) known[t] = s;
                    note = new Note(null, true);
                }
                else
                {
                    note = new Note($"Settings not given may be copied from an earlier {op.GetType().Name.Replace("Operation", "").ToLowerInvariant()} operation: no defaults could be read for machine '{machine}'. Check get_operation_parameters.", false);
                    return op;
                }
            }
            var snap = known[op.GetType()];
            foreach (var (m, v) in snap.Values)
            {
                if (m is FieldInfo f) f.SetValue(op, v);
                else ((PropertyInfo)m).SetValue(op, v);
            }
            var l = op.Linking;
            foreach (var (p, v) in snap.Linking) p.SetValue(l, v);
            op.Linking = l;
            var c = op.Coolant ?? new CoolantParams();
            c.UseValuesFromPost = snap.CoolantFromPost;
            c.OperationCoolant = snap.Coolant;
            op.Coolant = c;
            return op;
        }

        /// <summary>Operations in the machine group; with like, only those of its type (by class or by OperationType).</summary>
        private static int OperationCount(Group machineGroup, Operation? like)
        {
            int n = 0;
            foreach (var g in SearchManager.GetGroups() ?? Array.Empty<Group>())
                if (g.ID == machineGroup.ID || MachineCommands.IsDescendant(g, machineGroup))
                    n += (SearchManager.GetOperations(g.ID) ?? Array.Empty<Operation>())
                        .Count(o => like is null || o.GetType() == like.GetType() || o.Type == like.Type);
            return n;
        }

        /// <summary>
        /// Constructs one of each type with Top as tool and construction plane: with a Front construction plane and a Top
        /// tool plane, new PocketOperation() pops "Pocket toolpaths require the tool and construction planes to match" and throws.
        /// </summary>
        private static Dictionary<Type, Snapshot> ReadAll()
        {
            var (cplane, tplane) = (ViewManager.CPlane, ViewManager.TPlane);
            try
            {
                var top = SearchManager.GetSystemView(SystemPlaneType.Top);
                ViewManager.TPlane = top;
                ViewManager.CPlane = top;
                return new Operation[]
                {
                    new ContourOperation(), new PocketOperation(), new FacingOperation(),
                    new DrillOperation(), new CircleMillOperation(), new HelixBoreOperation(),
                }.ToDictionary(o => o.GetType(), Read);
            }
            finally
            {
                ViewManager.CPlane = cplane;
                ViewManager.TPlane = tplane;
            }
        }

        private static Snapshot Read(Operation op)
        {
            const BindingFlags flags = BindingFlags.Public | BindingFlags.Instance;
            var values = new List<(MemberInfo, object)>();
            foreach (var f in op.GetType().GetFields(flags))
                if (f.FieldType.IsValueType && !f.IsInitOnly && !Skip.Contains(f.Name)) values.Add((f, f.GetValue(op)!));
            foreach (var p in op.GetType().GetProperties(flags))
                if (p.PropertyType.IsValueType && p.GetSetMethod() is not null && p.GetGetMethod() is not null
                    && p.GetIndexParameters().Length == 0 && !Skip.Contains(p.Name))
                    values.Add((p, p.GetValue(op)!));
            var linking = new Dictionary<PropertyInfo, object?>();
            foreach (var p in typeof(LinkingParams).GetProperties(flags))
                if (p.GetSetMethod() is not null && p.GetGetMethod() is not null)
                    linking[p] = p.PropertyType.IsValueType ? p.GetValue(op.Linking) : null;
            return new Snapshot(values, linking, op.Coolant?.OperationCoolant ?? default, op.Coolant?.UseValuesFromPost ?? true);
        }

        /// <summary>Adds a machine group of the same machine, reads its defaults, and removes it again.</summary>
        private static Dictionary<Type, Snapshot>? ReadFromTemporaryGroup(string machine)
        {
            ProductType? product = Path.GetExtension(machine).ToLowerInvariant() switch
            {
                ".mcam-mmd" => ProductType.Mill,
                ".mcam-rmd" => ProductType.Router,
                _ => null,
            };
            if (product is null || !File.Exists(machine)) return null;

            var before = GroupIds();
            var group = GroupManager.GetActiveGroup();
            var (cplane, tplane) = (ViewManager.CPlane, ViewManager.TPlane);
            try
            {
                if (!MachineDefManager.CreateMachineGroup(product.Value, machine)) return null;
                var tmp = GroupManager.GetActiveMachineGroup();
                if (tmp is null || before.Contains(tmp.ID)) return null;
                // Do not list operations here: with this group active their tools are not found (IDNotFoundException).
                return ReadAll();
            }
            finally
            {
                if (group is not null) GroupManager.MakeGroupCurrent(group);
                foreach (var g in (SearchManager.GetGroups() ?? Array.Empty<Group>()).Where(g => g.IsMachineGroup() && !before.Contains(g.ID)).ToList())
                {
                    var added = g;
                    GroupManager.DeleteGroup(ref added);
                }
                ViewManager.CPlane = cplane;
                ViewManager.TPlane = tplane;
                if (!GroupIds().SetEquals(before) || GroupManager.GetActiveGroup()?.ID != group?.ID)
                    throw new CommandException("Could not put the machine groups back after reading the machine's defaults. Nothing was created; check the Toolpaths manager for an extra empty machine group.", "BaselineRestore");
                OperationsManager.RefreshOperationsManager(true);
            }
        }

        private static HashSet<int> GroupIds()
        {
            var all = new List<Group>();
            GroupManager.GetAllGroups(all, false);
            return all.Select(g => g.ID).ToHashSet();
        }
    }
}
