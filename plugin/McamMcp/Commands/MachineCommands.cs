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

        [Command("set_stock", Description = "Define mill stock. Args: mode (all_solids|all_entities|box|entity), min/max ([x,y,z]) for box, entity_id (a solid/mesh, e.g. a modeled blank) for entity, display (bool), group_id (default active).")]
        public static object? SetStock(Args a)
        {
            var g = ResolveMachineGroup(a);
            string mode = (a.OptString("mode") ?? "all_solids").ToLowerInvariant();
            bool ok = mode switch
            {
                "all_solids" or "solids" => MillStock.SetToAllSolids(g.ID),
                "all_entities" or "all" => MillStock.SetToAllEntities(g.ID),
                "box" or "points" or "two_points" => SetBox(a, g.ID),
                "entity" or "solid" or "mesh" => SetEntity(a, g.ID),
                _ => throw new CommandException($"Unknown stock mode '{mode}' (all_solids, all_entities, box, entity)", "ArgumentError"),
            };
            if (!ok) throw new CommandException($"Mastercam rejected the stock definition (mode {mode})", "StockFailed");
            if (a.Has("display"))
            {
                var d = MillStock.GetStockData(g.ID);
                d.DisplayStock = a.Bool("display");
                if (!MillStock.SetStockData(d, g.ID)) throw new CommandException("Mastercam rejected the stock display setting", "StockFailed");
            }
            return new Result { ["group_id"] = g.ID, ["mode"] = mode, ["stock"] = DescribeStock(g.ID) };
        }

        [Command("get_stock", Description = "Read a machine group's mill stock: shape, size, origin, plane, the stock solid/mesh id. Args: group_id (default active).")]
        public static object? GetStock(Args a)
        {
            var g = ResolveMachineGroup(a);
            return new Result { ["group_id"] = g.ID, ["stock"] = DescribeStock(g.ID) };
        }

        internal static Result DescribeStock(int groupId)
        {
            var d = MillStock.GetStockData(groupId);
            var r = new Result
            {
                ["shape"] = d.StockShape.ToString(),
                ["size"] = new[] { d.StockSize.x, d.StockSize.y, d.StockSize.z },
                ["origin"] = new[] { d.StockOrigin.x, d.StockOrigin.y, d.StockOrigin.z },
                ["origin_location"] = d.StockOriginLocation.ToString(),
                ["plane"] = d.StockPlaneName,
                ["displayed"] = d.DisplayStock,
            };
            if (d.SolidOrMeshEntID > 0)
            {
                r["entity_id"] = d.SolidOrMeshEntID;
                var e = (SearchManager.GetGeometry() ?? Array.Empty<Mastercam.Database.Geometry>()).FirstOrDefault(x => x.GetEntityID() == d.SolidOrMeshEntID);
                r["entity_exists"] = e is not null;
                if (e is not null) r["entity_level"] = e.Level;
            }
            if (d.CylinderDiameter > 0) { r["cylinder_diameter"] = d.CylinderDiameter; r["cylinder_height"] = d.CylinderHeight; r["cylinder_axis"] = d.CylinderAxis.ToString(); }
            return r;
        }

        private static bool SetEntity(Args a, int groupId)
        {
            int id = a.Int("entity_id");
            var e = (SearchManager.GetGeometry() ?? Array.Empty<Mastercam.Database.Geometry>()).FirstOrDefault(x => x.GetEntityID() == id)
                ?? throw new CommandException($"No entity {id}", "NotFound");
            if (e is not Mastercam.Database.SolidGeometry && !e.GetType().Name.Contains("Mesh"))
                throw new CommandException($"Entity {id} is a {e.GetType().Name}; stock must be a solid or mesh", "ArgumentError");
            return MillStock.SetToEntity(e, groupId);
        }

        private static bool SetBox(Args a, int groupId)
        {
            var lo = a.Point("min");
            var hi = a.Point("max");
            for (int i = 0; i < 3; i++)
                if (hi[i] <= lo[i]) throw new CommandException("'max' must be greater than 'min' on every axis", "ArgumentError");
            // SetToTwoPoints reads the corners in the active construction plane (e.g. Front on an HMC job turns the box
            // on its side), so take them in world Top coordinates and put the user's Cplane back afterwards.
            var cplane = Mastercam.IO.ViewManager.CPlane;
            try
            {
                Mastercam.IO.ViewManager.CPlane = SearchManager.GetSystemView(Mastercam.IO.Types.SystemPlaneType.Top);
                if (!MillStock.SetToTwoPoints(new Point3D(lo[0], lo[1], lo[2]), new Point3D(hi[0], hi[1], hi[2]), groupId)) return false;
            }
            finally { Mastercam.IO.ViewManager.CPlane = cplane; }
            // It sets the size but can leave a stale origin from the previous stock (verified live), so set the origin:
            // the top center of the box.
            var d = MillStock.GetStockData(groupId);
            d.StockOriginLocation = (dynamic)Enum.Parse(d.StockOriginLocation.GetType(), "Top_Center");
            d.StockOrigin = new Point3D((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, hi[2]);
            return MillStock.SetStockData(d, groupId);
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
