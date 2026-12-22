using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using Mastercam.Database;
using Mastercam.IO;
using Mastercam.Math;
using Mastercam.Support;

namespace McamMcp.Commands
{
    /// <summary>
    /// Hands a job to KarlEdit's simulation: posts the operations, writes a CIMCO-format setup file beside the NC file
    /// (stock, part and fixture STL models, tools with holders, work offset) and opens both in KarlEdit.
    /// Everything is written in the NC program's coordinates: the tool plane of the first posted operation.
    /// </summary>
    internal static class KarlEditCommands
    {
        private const int LinkPort = 47820;
        private static readonly string[] FixtureWords = { "FIXTURE", "VISE", "VICE", "CLAMP", "JAW", "TOMBSTONE", "PALLET" };
        private static readonly CultureInfo Inv = CultureInfo.InvariantCulture;

        [Command("send_to_karledit", Description = "Post and open the job in KarlEdit's solid simulation with its stock, part, fixtures and tools. " +
            "Writes <program>.setup (CIMCO format) and STL models beside the NC file. Args: ids (operations; default all), output_dir (default the " +
            "machine group's NC folder), fixture_levels / part_levels (level numbers; default: visible solids on levels named FIXTURE, VISE, VICE, " +
            "CLAMP, JAW, TOMBSTONE or PALLET are fixtures, other visible solids the part), open (default true), karledit (path of KarlEdit.exe).")]
        public static object? SendToKarlEdit(Args a)
        {
            // 1. post
            var post = new Dictionary<string, object?>();
            if (a.OptIntArray("ids") is { } ids) post["ids"] = ids;
            if (a.OptString("output_dir") is { } od) post["output_dir"] = od;
            var posted = (Result)OperationCommands.PostOperations(new Args(JsonDocument.Parse(JsonSerializer.Serialize(post)).RootElement))!;
            var files = ((List<Result>)posted["files"]!).Select(f => (string)f["path"]!)
                .Where(p => !p.EndsWith(".nci", StringComparison.OrdinalIgnoreCase)).ToList();
            string nc = files.FirstOrDefault() ?? throw new CommandException("Posting wrote no NC file", "PostFailed");

            int[] opIds = a.OptIntArray("ids") ?? OperationCommands.AllIds();
            var ops = opIds.Select(SearchManager.GetOperation).OfType<Operation>().ToList();
            if (ops.Count == 0) throw new CommandException("The posted operations are not milling operations; KarlEdit's simulation is for milling.", "NotMill");

            // 2. the NC program's coordinates: the first operation's tool plane
            var frame = Frame.Of(ops[0].ToolPlane);
            bool metric = SettingsManager.Metric;
            string unit = metric ? "UM" : "UI";
            string dir = Path.GetDirectoryName(nc)!;
            string stem = Path.GetFileNameWithoutExtension(nc);
            string setupPath = Path.Combine(dir, stem + ".setup");
            var lines = new List<string>
            {
                $"; Written by Mastercam (Send to KarlEdit) {DateTime.Now:yyyy-MM-dd HH:mm}",
                $"; {Paths.CurrentFile()}",
                $"; NC coordinates: tool plane '{ops[0].ToolPlane?.ViewName}' of operation {ops[0].GetOperationID()}",
            };
            var notes = new List<string>();
            var written = new List<string>();
            if (ops.Select(o => o.ToolPlane?.ViewID).Distinct().Count() > 1)
                notes.Add("The operations use more than one tool plane; models are placed for the first one.");

            // 3. stock
            var group = GroupManager.GetActiveMachineGroup();
            int stockEnt = 0;
            if (group is not null)
            {
                try
                {
                    var d = MillStock.GetStockData(group.ID);
                    stockEnt = d.SolidOrMeshEntID;
                    lines.AddRange(StockLines(d, frame, unit, dir, stem, written, notes));
                }
                catch (Exception ex) { notes.Add("Stock not read: " + ex.Message); }
            }
            else notes.Add("No active machine group: no stock written.");

            // 4. part and fixture models: visible solids by level
            var fixLevels = a.OptIntArray("fixture_levels")?.ToHashSet();
            var partLevels = a.OptIntArray("part_levels")?.ToHashSet();
            var solids = (SearchManager.GetGeometry() ?? Array.Empty<Geometry>())
                .Where(g => g is SolidGeometry && !g.Blanked && g.GetEntityID() != stockEnt && LevelsManager.IsLevelVisible(g.Level)).ToList();
            bool IsFixture(Geometry g) => fixLevels?.Contains(g.Level)
                ?? FixtureWords.Any(w => (LevelsManager.GetLevelName(g.Level) ?? "").ToUpperInvariant().Contains(w));
            bool IsStockLevel(Geometry g) => (LevelsManager.GetLevelName(g.Level) ?? "").Trim().ToUpperInvariant().StartsWith("STOCK");
            var fixtures = solids.Where(IsFixture).ToList();
            var parts = solids.Where(g => !IsFixture(g) && (partLevels?.Contains(g.Level) ?? !IsStockLevel(g))).ToList();
            if (parts.Count > 0)
            {
                string f = stem + "_part.stl";
                if (ExportSolids(parts, Path.Combine(dir, f), frame)) { lines.Add($"WORKPIECE ID1 \"{f}\" X0 Y0 Z0 A0 B0 C0 {unit} RGB=96,170,110"); written.Add(f); }
                else notes.Add("The part solids could not be written as STL.");
            }
            else notes.Add("No visible part solid found.");
            if (fixtures.Count > 0)
            {
                string f = stem + "_fixture.stl";
                if (ExportSolids(fixtures, Path.Combine(dir, f), frame)) { lines.Add($"FIXTURE ID1 \"{f}\" X0 Y0 Z0 A0 B0 C0 {unit}"); written.Add(f); }
                else notes.Add("The fixture solids could not be written as STL.");
            }

            // 5. tools and holders, once per tool number
            var tools = new List<Result>();
            var holders = new List<string>();
            var noHolder = new List<int>();
            foreach (var op in ops)
            {
                var t = op.OperationTool;
                if (t is null || tools.Any(x => (int)x["number"]! == t.Number)) continue;
                int opId = op.GetOperationID();
                string? holderRef = null;
                var segs = HolderSegments(opId);
                if (segs.Count > 0)
                {
                    holderRef = t.Number.ToString(Inv);
                    holders.Add($"HOLDER BEGIN {holderRef} \"{Clean(HolderName(opId))}\" {(t.IsMetric ? "UM" : "UI")}");
                    holders.AddRange(segs.Select(s => $"{N(s.Upper)}, {N(s.Lower)}, {N(s.Length)}"));
                    holders.Add("HOLDER END");
                }
                lines.Add(ToolLine(t, holderRef));
                // Mastercam's placeholder "Default Holder" (one 2 x 1 segment) is not the real holder either.
                bool realHolder = segs.Count > 0 && !HolderName(opId).Equals("Default Holder", StringComparison.OrdinalIgnoreCase);
                tools.Add(new Result { ["number"] = t.Number, ["name"] = t.Name, ["holder_segments"] = segs.Count, ["holder"] = realHolder ? HolderName(opId) : null });
                if (!realHolder) noHolder.Add(t.Number);
            }
            if (noHolder.Count > 0)
                notes.Add($"No real holder for T{string.Join(", T", noHolder)}: KarlEdit cannot check holder collisions for {(noHolder.Count == 1 ? "it" : "them")}, " +
                    "so a clean simulation does not prove the holder clears. Assign the holder in Mastercam and send again.");
            if (tools.Count > noHolder.Count)
                notes.Add("Tool lengths are Mastercam's overall length (BL), not the measured stick-out from the holder: check the gauge length before trusting holder clearance.");
            lines.AddRange(holders);
            lines.Add($"WCS ID1 X0 Y0 Z0 {unit}");
            File.WriteAllLines(setupPath, lines, new UTF8Encoding(false));

            // 6. open in KarlEdit
            string? opened = null, missing = null;
            if (a.Bool("open", true)) opened = OpenInKarlEdit(nc, setupPath, a.OptString("karledit"), out missing);

            var r = new Result
            {
                ["nc_file"] = nc,
                ["setup_file"] = setupPath,
                ["models"] = written,
                ["tools"] = tools,
                ["fixture_solids"] = fixtures.Count,
                ["part_solids"] = parts.Count,
                ["karledit"] = opened,
                ["posted"] = posted,
                ["holder_check"] = noHolder.Count == 0 ? "all tools have holders" : $"incomplete: no holder for T{string.Join(", T", noHolder)}",
            };
            if (missing is not null) r["karledit_missing"] = missing;
            if (notes.Count > 0) r["notes"] = notes;
            return r;
        }

        // ------------------------------------------------------------------ stock

        private static IEnumerable<string> StockLines(MillStockData d, Frame nc, string unit, string dir, string stem, List<string> written, List<string> notes)
        {
            string shape = d.StockShape.ToString();
            string f = stem + "_stock.stl";
            string path = Path.Combine(dir, f);
            if (shape.Contains("Solid") || shape.Contains("Mesh"))
            {
                var e = Geometry.RetrieveEntity(d.SolidOrMeshEntID);
                if (e is not null && ExportSolids(new List<Geometry> { e }, path, nc))
                {
                    written.Add(f);
                    return new[] { $"STOCK STL X0 Y0 Z0 A0 B0 C0 {unit} PATH=\"{f}\"" };
                }
                notes.Add($"The stock solid {d.SolidOrMeshEntID} could not be written as STL.");
                return Array.Empty<string>();
            }
            if ((shape.Contains("File") || shape.Contains("Stl") || shape.Contains("STL")) && File.Exists(d.StlFilename))
            {
                TransformStl(d.StlFilename, path, nc);
                written.Add(f);
                return new[] { $"STOCK STL X0 Y0 Z0 A0 B0 C0 {unit} PATH=\"{f}\"" };
            }
            var plane = PlaneByName(d.StockPlaneName);
            var size = new[] { d.StockSize.x, d.StockSize.y, d.StockSize.z };
            var o = new[] { d.StockOrigin.x, d.StockOrigin.y, d.StockOrigin.z };
            string loc = d.StockOriginLocation.ToString().ToUpperInvariant();
            double fz = loc.Contains("TOP") ? 1 : loc.Contains("BOTTOM") ? 0 : 0.5;
            if (shape.Contains("Cyl"))
            {
                double r = d.CylinderDiameter / 2, h = d.CylinderHeight;
                string ax = d.CylinderAxis.ToString().ToUpperInvariant();
                int k = ax.EndsWith("X") ? 0 : ax.EndsWith("Y") ? 1 : 2;
                var base0 = (double[])o.Clone();
                base0[k] -= fz * h;
                var tris = CylinderTris(base0, k, r, h, 72).Select(t => t.Select(p => nc.ToNc(plane.ToWorld(p))).ToArray()).ToList();
                WriteStl(path, tris);
                written.Add(f);
                return new[] { $"STOCK STL X0 Y0 Z0 A0 B0 C0 {unit} PATH=\"{f}\"" };
            }
            // a box: the origin location says which point of it the origin is
            double fx = loc.Contains("LEFT") ? 0 : loc.Contains("RIGHT") ? 1 : 0.5;
            double fy = loc.Contains("LOWER") ? 0 : loc.Contains("UPPER") ? 1 : 0.5;
            var min = new[] { o[0] - fx * size[0], o[1] - fy * size[1], o[2] - fz * size[2] };
            var corners = new List<double[]>();
            for (int i = 0; i < 8; i++)
                corners.Add(nc.ToNc(plane.ToWorld(new[] { min[0] + (i & 1) * size[0], min[1] + ((i >> 1) & 1) * size[1], min[2] + ((i >> 2) & 1) * size[2] })));
            var lo = Enumerable.Range(0, 3).Select(k => corners.Min(c => c[k])).ToArray();
            var hi = Enumerable.Range(0, 3).Select(k => corners.Max(c => c[k])).ToArray();
            // turned against the NC axes: the box as a model, not its bounds
            double vol = (hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2]);
            if (Math.Abs(vol - size[0] * size[1] * size[2]) > 1e-6 * Math.Max(1, vol))
            {
                WriteStl(path, BoxTris(corners));
                written.Add(f);
                return new[] { $"STOCK STL X0 Y0 Z0 A0 B0 C0 {unit} PATH=\"{f}\"" };
            }
            return new[] { $"STOCK MIN X{N(lo[0])} Y{N(lo[1])} Z{N(lo[2])} {unit}", $"STOCK MAX X{N(hi[0])} Y{N(hi[1])} Z{N(hi[2])} {unit}" };
        }

        private static List<double[][]> BoxTris(List<double[]> c)
        {
            int[][] f = { new[] { 0, 2, 1 }, new[] { 1, 2, 3 }, new[] { 4, 5, 6 }, new[] { 5, 7, 6 }, new[] { 0, 1, 4 }, new[] { 1, 5, 4 },
                          new[] { 2, 6, 3 }, new[] { 3, 6, 7 }, new[] { 0, 4, 2 }, new[] { 2, 4, 6 }, new[] { 1, 3, 5 }, new[] { 3, 7, 5 } };
            return f.Select(t => t.Select(i => c[i]).ToArray()).ToList();
        }

        private static List<double[][]> CylinderTris(double[] b, int k, double r, double h, int n)
        {
            int u = (k + 1) % 3, v = (k + 2) % 3;
            double[] P(double ang, double t) { var p = (double[])b.Clone(); p[u] += r * Math.Cos(ang); p[v] += r * Math.Sin(ang); p[k] += t; return p; }
            var c0 = (double[])b.Clone();
            var c1 = (double[])b.Clone(); c1[k] += h;
            var tris = new List<double[][]>();
            for (int i = 0; i < n; i++)
            {
                double a0 = 2 * Math.PI * i / n, a1 = 2 * Math.PI * (i + 1) / n;
                tris.Add(new[] { P(a0, 0), P(a1, 0), P(a1, h) });
                tris.Add(new[] { P(a0, 0), P(a1, h), P(a0, h) });
                tris.Add(new[] { c0, P(a1, 0), P(a0, 0) });
                tris.Add(new[] { c1, P(a0, h), P(a1, h) });
            }
            return tris;
        }

        // ------------------------------------------------------------------ models

        /// <summary>Write solids as one STL in NC coordinates: select only them, write the selection, put the user's selection back.</summary>
        private static bool ExportSolids(List<Geometry> solids, string path, Frame nc)
        {
            var all = SearchManager.GetGeometry() ?? Array.Empty<Geometry>();
            var was = all.Where(g => g.Selected).Select(g => g.GetEntityID()).ToHashSet();
            string tmp = Path.Combine(Paths.TempDir(), "karledit_" + Guid.NewGuid().ToString("N") + ".stl");
            try
            {
                foreach (var g in all) if (g.Selected) { g.Selected = false; g.Commit(); }
                foreach (var g in solids) { g.Selected = true; g.Commit(); }
                if (!FileManager.WriteSTL(tmp, -1, 0, false, true, false, true, false) || !File.Exists(tmp) || new FileInfo(tmp).Length <= 84)
                    return false;
                TransformStl(tmp, path, nc);
                return true;
            }
            catch (Exception ex)
            {
                Log.Warn($"STL export to {path}: {ex.Message}");
                return false;
            }
            finally
            {
                foreach (var g in SearchManager.GetGeometry() ?? Array.Empty<Geometry>())
                {
                    bool want = was.Contains(g.GetEntityID());
                    if (g.Selected != want) { try { g.Selected = want; g.Commit(); } catch { /* ignore */ } }
                }
                try { File.Delete(tmp); } catch { /* ignore */ }
            }
        }

        /// <summary>Read a binary or text STL in world coordinates and write it as binary STL in NC coordinates.</summary>
        private static void TransformStl(string src, string dst, Frame nc)
        {
            WriteStl(dst, ReadStl(src).Select(t => t.Select(nc.ToNc).ToArray()).ToList());
        }

        private static List<double[][]> ReadStl(string path)
        {
            var b = File.ReadAllBytes(path);
            var tris = new List<double[][]>();
            if (b.Length >= 84)
            {
                long n = BitConverter.ToUInt32(b, 80);
                if (84 + n * 50 == b.Length)
                {
                    for (long i = 0; i < n; i++)
                    {
                        int o = (int)(84 + i * 50 + 12);
                        tris.Add(Enumerable.Range(0, 3).Select(k => new double[] { BitConverter.ToSingle(b, o + k * 12), BitConverter.ToSingle(b, o + k * 12 + 4), BitConverter.ToSingle(b, o + k * 12 + 8) }).ToArray());
                    }
                    return tris;
                }
            }
            var vs = new List<double[]>();
            foreach (var raw in Encoding.ASCII.GetString(b).Split('\n'))
            {
                var l = raw.Trim();
                if (!l.StartsWith("vertex", StringComparison.OrdinalIgnoreCase)) continue;
                var p = l.Substring(6).Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries).Select(x => double.Parse(x, Inv)).ToArray();
                if (p.Length != 3) continue;
                vs.Add(p);
                if (vs.Count == 3) { tris.Add(vs.ToArray()); vs.Clear(); }
            }
            return tris;
        }

        private static void WriteStl(string path, List<double[][]> tris)
        {
            using var w = new BinaryWriter(File.Create(path));
            var head = new byte[80];
            Encoding.ASCII.GetBytes("Mastercam - Send to KarlEdit").CopyTo(head, 0);
            w.Write(head);
            w.Write((uint)tris.Count);
            foreach (var t in tris)
            {
                var e1 = Sub(t[1], t[0]); var e2 = Sub(t[2], t[0]);
                var n = new[] { e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0] };
                double l = Math.Sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]);
                if (l < 1e-300) l = 1;
                foreach (var x in n) w.Write((float)(x / l));
                foreach (var p in t) foreach (var x in p) w.Write((float)x);
                w.Write((ushort)0);
            }
        }

        private static double[] Sub(double[] a, double[] b) => new[] { a[0] - b[0], a[1] - b[1], a[2] - b[2] };

        // ------------------------------------------------------------------ tools

        private static string ToolLine(Tool t, string? holder)
        {
            double d = t.Diameter, cr = t.CornerRadius;
            string kind, shape = "";
            string type = t.GetType().Name.ToUpperInvariant();
            double tip = t.TipAngle;
            if (t.IsDrillTool)
            {
                kind = type.Contains("SPOT") ? "SPOT DRILL" : type.Contains("CENTER") ? "CENTER DRILL" : type.Contains("REAM") ? "REAMER"
                    : type.Contains("TAP") ? "RH TAP" : type.Contains("BORE") ? "COUNTER BORE" : "DRILL";
                if (kind is "RH TAP" or "REAMER" or "COUNTER BORE") tip = 0;
                else if (tip <= 0) tip = kind == "DRILL" ? 118 : 90;
            }
            else if (type.Contains("CHAMFER"))
            {
                kind = "CHAMFER MILL";
                tip = t.TipAngle * 2; // Mastercam keeps the half angle
            }
            else if (type.Contains("FACE")) { kind = "FACE MILL"; tip = 0; }
            else
            {
                kind = "END MILL";
                tip = 0;
                shape = cr <= 1e-9 ? "FEM" : Math.Abs(2 * cr - d) < 1e-6 ? "BEM" : "BNEM";
            }
            var sb = new StringBuilder($"TOOL {t.Number} \"{kind}\"");
            if (holder is not null) sb.Append($" HOLDER={holder}");
            sb.Append($" D{N(d)}");
            if (t.FluteLength > 0) sb.Append($" FL{N(t.FluteLength)}");
            if (cr > 0 && kind != "CHAMFER MILL") sb.Append($" CR{N(cr)}");
            if (t.Length > 0) sb.Append($" BL{N(t.Length)}");
            try { if (t.ShankDia > 0) sb.Append($" AD{N(t.ShankDia)}"); } catch { /* not all tools have one */ }
            if (tip > 0) sb.Append($" AT{N(tip)}");
            if (shape.Length > 0) sb.Append($" EMCT={shape}");
            sb.Append($" US={(t.IsMetric ? "UM" : "UI")}");
            if (!string.IsNullOrWhiteSpace(t.Name)) sb.Append($" COMMENT=\"{Clean(t.Name)}\"");
            return sb.ToString();
        }

        private record struct Seg(double Upper, double Lower, double Length);

        /// <summary>The operation's holder from the spindle down (the widest end, the flange, first).</summary>
        private static List<Seg> HolderSegments(int opId)
        {
            var list = new List<Seg>();
            try
            {
                var h = new ToolHolder.Holder();
                if (!ToolHolder.GetMillHolderFromOperation(opId, ref h) || h.HolderSegments is null) return list;
                foreach (var s in h.HolderSegments)
                    if (s.Height > 0) list.Add(new Seg(s.DiaUpper, s.DiaLower, s.Height));
            }
            catch (Exception ex) { Log.Warn($"Holder of operation {opId}: {ex.Message}"); return list; }
            if (list.Count > 1)
            {
                int widest = list.Select((s, i) => (w: Math.Max(s.Upper, s.Lower), i)).OrderByDescending(x => x.w).First().i;
                if (widest >= list.Count / 2.0) { list.Reverse(); list = list.Select(s => new Seg(s.Lower, s.Upper, s.Length)).ToList(); }
            }
            return list;
        }

        private static string HolderName(int opId)
        {
            try
            {
                var h = new ToolHolder.Holder();
                return ToolHolder.GetMillHolderFromOperation(opId, ref h) && !string.IsNullOrWhiteSpace(h.HolderName) ? h.HolderName : "Holder";
            }
            catch { return "Holder"; }
        }

        // ------------------------------------------------------------------ KarlEdit

        /// <summary>Hands the program to a running KarlEdit or starts it. KarlEdit not installed is not an error: the NC and
        /// setup files are written already, so it returns null and <paramref name="missing"/> says how to get KarlEdit.</summary>
        private static string? OpenInKarlEdit(string nc, string setup, string? exe, out string? missing)
        {
            missing = null;
            try
            {
                using var c = new TcpClient();
                if (c.ConnectAsync("127.0.0.1", LinkPort).Wait(1500))
                {
                    var msg = Encoding.UTF8.GetBytes($"simulate\t{nc}\t{setup}\n");
                    c.GetStream().Write(msg, 0, msg.Length);
                    c.GetStream().Flush();
                    System.Threading.Thread.Sleep(150);
                    return "sent to the running KarlEdit";
                }
            }
            catch { /* not running: start it */ }
            var candidates = new List<string>();
            if (!string.IsNullOrWhiteSpace(exe)) candidates.Add(exe!);
            string? editors = null;
            try { editors = Path.Combine(SettingsManager.SharedDirectory ?? "", "Editors"); candidates.Add(Path.Combine(editors, "KarlEdit.exe")); } catch { /* ignore */ }
            candidates.Add(@"M:\Mastercam 2027\common\Editors\KarlEdit.exe");
            var path = candidates.FirstOrDefault(File.Exists);
            if (path is null)
            {
                missing = (!string.IsNullOrWhiteSpace(exe) ? $"KarlEdit.exe is not at {exe}." : "KarlEdit is not installed.") +
                    " The program and its setup file are written, but nothing was opened.\n\n" +
                    "Install KarlEdit with its installer (KarlEdit-Setup), or copy KarlEdit.exe into Mastercam's Editors folder" +
                    (editors is not null ? $" ({editors})" : "") + ", then send again. Looked in: " + string.Join(", ", candidates.Distinct()) + ".";
                return null;
            }
            var psi = new System.Diagnostics.ProcessStartInfo(path) { UseShellExecute = false, WorkingDirectory = Path.GetDirectoryName(nc)! };
            psi.ArgumentList.Add(nc);
            psi.ArgumentList.Add("/sf");
            psi.ArgumentList.Add(setup);
            System.Diagnostics.Process.Start(psi);
            return "started " + path;
        }

        // ------------------------------------------------------------------ helpers

        private static string N(double v) => Math.Round(v, 6).ToString("0.######", Inv);
        private static string Clean(string s) => s.Replace("\"", "'").Replace("\r", " ").Replace("\n", " ");

        private static Frame PlaneByName(string? name)
        {
            if (!string.IsNullOrWhiteSpace(name))
                foreach (var v in SearchManager.GetViews() ?? Array.Empty<MCView>())
                    if (string.Equals(v.ViewName, name, StringComparison.OrdinalIgnoreCase)) return Frame.Of(v);
            return Frame.World;
        }

        /// <summary>A plane: its origin and axes in world coordinates.</summary>
        private sealed class Frame
        {
            public double[] O = new double[3];
            public double[][] R = { new double[] { 1, 0, 0 }, new double[] { 0, 1, 0 }, new double[] { 0, 0, 1 } };
            public static readonly Frame World = new();

            public static Frame Of(MCView? v)
            {
                if (v is null) return World;
                var m = v.ViewMatrix;
                return new Frame
                {
                    O = new[] { v.ViewOrigin.x, v.ViewOrigin.y, v.ViewOrigin.z },
                    R = new[] { V(m.Row1), V(m.Row2), V(m.Row3) },
                };
            }

            private static double[] V(Point3D r) => new[] { r.x, r.y, r.z };

            public double[] ToNc(double[] w)
            {
                var d = Sub(w, O);
                return R.Select(r => r[0] * d[0] + r[1] * d[1] + r[2] * d[2]).ToArray();
            }

            public double[] ToWorld(double[] p) =>
                Enumerable.Range(0, 3).Select(k => O[k] + p[0] * R[0][k] + p[1] * R[1][k] + p[2] * R[2][k]).ToArray();
        }
    }
}
