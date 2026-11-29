using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Mastercam.Database.Types;
using Mastercam.Math;
using Mastercam.Support;

namespace McamMcp.Commands
{
    internal static class MachineCommands
    {
        [Command("list_machine_groups", Description = "Machine groups (with machine definition, output folder, stock) and their toolpath groups.")]
        public static object? ListMachineGroups(Args a) => DescribeMachineGroups();

        internal static List<Result> DescribeMachineGroups()
        {
            var all = SearchManager.GetGroups() ?? Array.Empty<Group>();
            var active = SafeGroup(() => GroupManager.GetActiveMachineGroup());
            var list = new List<Result>();
            foreach (var g in all.Where(g => g.IsMachineGroup()))
            {
                list.Add(new Result
                {
                    ["id"] = g.ID,
                    ["name"] = g.Name,
                    ["active"] = active != null && active.ID == g.ID,
                    ["machine"] = SystemCommands.Safe(() => MachineDefManager.GetMachineName(g)),
                    ["description"] = SystemCommands.Safe(() => MachineDefManager.GetMachineDescription(g)),
                    ["output_folder"] = SystemCommands.Safe(() => MachineDefManager.GetToolpathOutputFolder(g)),
                    ["toolpath_groups"] = all.Where(t => t.IsToolpathGroup() && IsDescendant(t, g))
                        .Select(t => new Result
                        {
                            ["id"] = t.ID,
                            ["name"] = t.Name,
                            ["operation_count"] = (SearchManager.GetOperations(t.ID) ?? Array.Empty<Mastercam.Database.Operation>()).Length,
                        }).ToList(),
                });
            }
            return list;
        }

        internal static bool IsDescendant(Group child, Group ancestor)
        {
            for (var p = child.GetParentGroup(); p != null; p = p.GetParentGroup())
            {
                if (p.ID == ancestor.ID) return true;
                if (p.ID == 0) break;
            }
            return false;
        }

        private static Group? SafeGroup(Func<Group?> f)
        {
            try { return f(); } catch { return null; }
        }

        [Command("create_machine_group", Description = "Create a machine group. Args: product (mill|lathe|router|wire|millturn, default mill), machine_definition (full path to .mcam-mmd/.mcam-lmd/..., optional).")]
        public static object? CreateMachineGroup(Args a)
        {
            var product = ParseProduct(a.OptString("product") ?? "mill");
            string? mdPath = a.OptString("machine_definition");
            bool ok = mdPath is null
                ? MachineDefManager.CreateMachineGroup(product)
                : MachineDefManager.CreateMachineGroup(product, Paths.RequireExistingFile(mdPath));
            if (!ok) throw new CommandException("Mastercam could not create the machine group" +
                (mdPath is null ? "" : $" from '{mdPath}'"), "MachineGroupFailed");
            Mastercam.Operations.OperationsManager.RefreshOperationsManager(true);
            var active = GroupManager.GetActiveMachineGroup();
            return new Result
            {
                ["id"] = active?.ID,
                ["name"] = active?.Name,
                ["machine"] = active is null ? null : MachineDefManager.GetMachineName(active),
            };
        }

        [Command("set_machine_group_output_folder", Description = "Set where NC files for a machine group are written. Args: folder, group_id (default active).")]
        public static object? SetOutputFolder(Args a)
        {
            string folder = Paths.Normalize(a.String("folder"));
            Directory.CreateDirectory(folder);
            var g = ResolveMachineGroup(a);
            MachineDefManager.SetToolpathOutputFolder(g, folder);
            return new Result { ["group_id"] = g.ID, ["output_folder"] = folder };
        }

        [Command("set_stock", Description = "Define mill stock. Args: mode (all_solids|all_entities|box), min/max ([x,y,z]) for box, group_id (default active).")]
        public static object? SetStock(Args a)
        {
            var g = ResolveMachineGroup(a);
            string mode = (a.OptString("mode") ?? "all_solids").ToLowerInvariant();
            bool ok = mode switch
            {
                "all_solids" or "solids" => MillStock.SetToAllSolids(g.ID),
                "all_entities" or "all" => MillStock.SetToAllEntities(g.ID),
                "box" or "points" or "two_points" => SetBox(a, g.ID),
                _ => throw new CommandException($"Unknown stock mode '{mode}' (all_solids, all_entities, box)", "ArgumentError"),
            };
            if (!ok) throw new CommandException($"Mastercam rejected the stock definition (mode {mode})", "StockFailed");
            return new Result { ["group_id"] = g.ID, ["mode"] = mode };
        }

        private static bool SetBox(Args a, int groupId)
        {
            var lo = a.Point("min");
            var hi = a.Point("max");
            for (int i = 0; i < 3; i++)
                if (hi[i] <= lo[i]) throw new CommandException("'max' must be greater than 'min' on every axis", "ArgumentError");
            return MillStock.SetToTwoPoints(new Point3D(lo[0], lo[1], lo[2]), new Point3D(hi[0], hi[1], hi[2]), groupId);
        }

        internal static Group ResolveMachineGroup(Args a)
        {
            Group? g = a.Has("group_id") ? GroupManager.FindGroupByID(a.Int("group_id")) : GroupManager.GetActiveMachineGroup();
            if (g == null || !g.IsMachineGroup())
                throw new CommandException(a.Has("group_id")
                    ? $"Group {a.Int("group_id")} is not a machine group"
                    : "There is no active machine group. Call create_machine_group first.", "NoMachineGroup");
            return g;
        }

        internal static ProductType ParseProduct(string s) => s.Trim().ToLowerInvariant() switch
        {
            "mill" => ProductType.Mill,
            "lathe" => ProductType.Lathe,
            "router" => ProductType.Router,
            "wire" => ProductType.Wire,
            "millturn" or "mill_turn" or "mill-turn" => ProductType.MillTurn,
            _ => throw new CommandException($"Unknown product '{s}' (mill, lathe, router, wire, millturn)", "ArgumentError"),
        };
    }
}
