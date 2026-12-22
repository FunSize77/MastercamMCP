using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using Mastercam.Database;
using Mastercam.IO;
using Mastercam.Operations;
using Mastercam.Support;

namespace McamMcp.Commands
{
    internal static class FileCommands
    {
        [Command("open_file", Description = "Open a Mastercam or CAD file (mcam, sldprt, step, x_t, igs, stl, dxf, ...). merge=true merges into the current file.")]
        public static object? OpenFile(Args a)
        {
            string path = Paths.RequireExistingFile(a.String("path"));
            bool merge = a.Bool("merge");
            bool ok = merge
                ? FileManager.Open(false, path, true)
                : FileManager.Open(false, path);
            if (!ok)
                throw new CommandException($"Mastercam could not {(merge ? "merge" : "open")} '{path}'. " +
                    "Check the file version is supported (e.g. a CAD file saved by a newer release than this Mastercam can read) and that the translator is licensed.",
                    "OpenFailed");
            GraphicsManager.FitScreen();
            GraphicsManager.Repaint(true);
            return new Result
            {
                ["opened"] = path,
                ["merged"] = merge,
                ["current_file"] = Paths.CurrentFile(),
                ["summary"] = PartCommands.Summary(),
            };
        }

        [Command("new_file", Description = "Close the current file without saving and start a new empty part. units: inch or metric (mm) switches the configuration first, so a CAD file opened next comes in in those units (a .mcam keeps its own).")]
        public static object? NewFile(Args a)
        {
            bool? metric = null;
            if (a.OptString("units") is { } u)
                metric = u.Trim().ToLowerInvariant() switch
                {
                    "inch" or "in" or "english" => false,
                    "metric" or "mm" => true,
                    _ => throw new CommandException($"units must be inch or metric, not '{u}'", "ArgumentError"),
                };
            if (!FileManager.New(false))
                throw new CommandException("Mastercam could not create a new file", "NewFailed");
            if (metric is { } m && m != Mastercam.IO.SettingsManager.Metric)
            {
                Mastercam.Support.Configuration.ChangeConfiguration(m, Mastercam.Support.Types.ConfigurationChangeType.AllSettings, true);
                if (Mastercam.IO.SettingsManager.Metric != m)
                    throw new CommandException($"Mastercam did not switch to {(m ? "metric" : "inch")}", "UnitsFailed");
            }
            return new Result { ["current_file"] = Paths.CurrentFile(), ["units"] = Mastercam.IO.SettingsManager.Metric ? "mm" : "inch" };
        }

        [Command("save_file", Description = "Save the current file. With 'path', Save As (.mcam); an existing file is only replaced with overwrite=true.")]
        public static object? SaveFile(Args a)
        {
            string? path = a.OptString("path");
            bool ok;
            if (path is null)
            {
                if (string.IsNullOrWhiteSpace(FileManager.CurrentFileName) ||
                    !Path.IsPathRooted(FileManager.CurrentFileName))
                    throw new CommandException("The current file has never been saved; pass 'path'.", "ArgumentError");
                ok = FileManager.Save(true);
                path = FileManager.CurrentFileName;
            }
            else
            {
                path = Paths.PrepareOutputFile(path, ".mcam");
                if (File.Exists(path) && !a.Bool("overwrite", false))
                    throw new CommandException($"'{path}' exists; pass overwrite=true to replace it, or use another name", "FileExists");
                string oldBase = Path.GetFileNameWithoutExtension(FileManager.CurrentFileName ?? "");
                ok = FileManager.SaveAs(path, true);
                // After importing (e.g. a STEP) Mastercam keeps the import as the current file name, so a later plain
                // save (and the post's MCAM FILE header) would go to the import. Point the session at the saved .mcam.
                if (ok && !string.Equals(FileManager.CurrentFileName, path, StringComparison.OrdinalIgnoreCase))
                    FileManager.CurrentFileName = path;
                if (ok)
                {
                    var nci = RenameNci(oldBase, Path.GetFileNameWithoutExtension(path));
                    if (nci.TryGetValue("renamed", out var n) && n is int count && count > 0) ok = FileManager.Save(true);
                    if (!ok) throw new CommandException($"Save failed for '{path}'", "SaveFailed");
                    var saved = new Result { ["saved"] = path, ["bytes"] = new FileInfo(path).Length };
                    if (nci.Count > 0) saved["nci"] = nci;
                    if (nci.TryGetValue("warning", out var w)) saved["warning"] = w;
                    return saved;
                }
            }
            if (!ok) throw new CommandException($"Save failed for '{path}'", "SaveFailed");
            return new Result { ["saved"] = path, ["bytes"] = new FileInfo(path).Length };
        }

        /// <summary>
        /// Save As leaves each operation's NCI name on the old file name, while new operations take the new one, and the
        /// post then wrote two NC files from one job. Operations whose NCI file is named after the old file follow the new name.
        /// </summary>
        private static Result RenameNci(string oldBase, string newBase)
        {
            var r = new Result();
            if (oldBase.Length == 0 || string.Equals(oldBase, newBase, StringComparison.OrdinalIgnoreCase)) return r;
            int renamed = 0;
            var notRenamed = new List<Result>();
            foreach (var op in SearchManager.GetOperations() ?? Array.Empty<Operation>())
            {
                string? nci = SystemCommands.Safe(() => op.NCIName) as string;
                if (string.IsNullOrEmpty(nci) || !string.Equals(Path.GetFileNameWithoutExtension(nci), oldBase, StringComparison.OrdinalIgnoreCase)) continue;
                string? why = op.Locked ? "locked" : OperationCommands.GenericOp(op) ? "read-only through the API (3D high speed)" : null;
                if (why is null)
                {
                    op.NCIName = Path.Combine(Path.GetDirectoryName(nci) ?? "", newBase + Path.GetExtension(nci));
                    if (ToolpathCommands.CommitOp(op)) { renamed++; continue; }
                    why = "Mastercam rejected the change";
                }
                notRenamed.Add(new Result { ["id"] = op.GetOperationID(), ["name"] = op.Name, ["nci_name"] = nci, ["reason"] = why });
            }
            if (renamed > 0)
            {
                r["renamed"] = renamed;
                // A new NCI name has no NCI file yet, so Mastercam marks the operations dirty. Regenerating here could take
                // minutes on a big job; post_process / regenerate_operations do it.
                r["note"] = "The renamed operations show as dirty until they are regenerated (post_process does that first).";
            }
            if (notRenamed.Count > 0)
            {
                r["not_renamed"] = notRenamed;
                r["warning"] = $"{notRenamed.Count} operation(s) still write '{oldBase}.nci', so posting writes a second NC file under the old name. Rename their NCI file in Mastercam.";
            }
            return r;
        }

        /// <summary>
        /// Formats Save As writes as real files (checked by their headers). IGES opens an options dialog and blocks;
        /// native CAD part formats get a .mcam written under that name, so neither is offered.
        /// </summary>
        private static readonly Dictionary<string, string> ExportFormats = new(StringComparer.OrdinalIgnoreCase)
        {
            [".step"] = "STEP", [".stp"] = "STEP", [".x_t"] = "Parasolid text", [".x_b"] = "Parasolid binary",
            [".sat"] = "ACIS", [".stl"] = "STL", [".dxf"] = "DXF",
        };

        [Command("export_file", Description = "Export the part to CAD (STEP .step/.stp, Parasolid .x_t/.x_b, ACIS .sat, STL .stl, DXF .dxf). The open .mcam stays the current file. Args: path, overwrite (default false), visible_only (default true: entities on hidden levels or blanked are left out), levels (only these levels).")]
        public static object? ExportFile(Args a)
        {
            string path = Paths.Normalize(a.String("path"));
            string ext = Path.GetExtension(path);
            if (!ExportFormats.TryGetValue(ext, out var format))
                throw new CommandException($"Cannot export '{ext}'. Use one of: {string.Join(", ", ExportFormats.Keys)} (save_file writes .mcam)", "ArgumentError");
            if (File.Exists(path) && !a.Bool("overwrite", false))
                throw new CommandException($"'{path}' exists; pass overwrite=true to replace it, or use another name", "FileExists");
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);

            // Save As writes every entity: a stock solid on a hidden level went into the customer's STEP. Unless asked for
            // everything, only what is on screen (or on the given levels) is written, through Save Some on a selection.
            var all = SearchManager.GetGeometry() ?? Array.Empty<Geometry>();
            int[]? levels = a.OptIntArray("levels");
            bool everything = !a.Bool("visible_only", true) && levels is null;
            bool Wanted(Geometry g) => levels is not null ? levels.Contains(g.Level) : !g.Blanked && LevelsManager.IsLevelVisible(g.Level);
            var keep = everything ? all : all.Where(Wanted).ToArray();
            if (keep.Length == 0) throw new CommandException(levels is not null ? $"Nothing on level(s) {string.Join(", ", levels)}" : "Nothing visible to export", "NothingToExport");
            var left = all.Length - keep.Length;

            string current = FileManager.CurrentFileName;
            bool ok;
            if (left == 0) ok = FileManager.SaveAs(path, false);
            else
            {
                var was = all.Where(g => g.Selected).Select(g => g.GetEntityID()).ToHashSet();
                try
                {
                    ToolpathCommands.ClearChaining();
                    foreach (var g in keep) { g.Selected = true; g.Commit(); }
                    ok = FileManager.SaveSome(path, false);
                }
                finally
                {
                    foreach (var g in SearchManager.GetGeometry() ?? Array.Empty<Geometry>())
                    {
                        bool want = was.Contains(g.GetEntityID());
                        if (g.Selected != want) { try { g.Selected = want; g.Commit(); } catch { /* ignore */ } }
                    }
                }
                if (!ok || !File.Exists(path) || new FileInfo(path).Length == 0)
                    throw new CommandException($"Mastercam did not write '{path}' from the {keep.Length} entities to export. {left} entities on hidden levels " +
                        "(or blanked) would be included by a full export: pass visible_only=false only if they belong in the file.", "ExportFailed");
            }
            if (!string.Equals(FileManager.CurrentFileName, current, StringComparison.OrdinalIgnoreCase))
                FileManager.CurrentFileName = current; // an export must not redirect later saves
            if (!ok || !File.Exists(path) || new FileInfo(path).Length == 0)
                throw new CommandException($"Mastercam did not write '{path}'", "ExportFailed");
            var r = new Result { ["exported"] = path, ["format"] = format, ["bytes"] = new FileInfo(path).Length, ["entities"] = keep.Length };
            if (left > 0) r["left_out"] = levels is not null ? $"{left} entities on other levels" : $"{left} entities on hidden levels or blanked";
            return r;
        }

        [Command("screenshot", Description = "Capture the graphics window to a PNG. Args: path (optional), view (top, front, back, bottom, left, right, iso, trimetric, iso_reverse; default: current), fit (bool, default true).")]
        public static object? Screenshot(Args a)
        {
            string png = a.OptString("path") is { } p
                ? Paths.PrepareOutputFile(p, ".png")
                : Path.Combine(Paths.TempDir(), $"screenshot_{DateTime.Now:yyyyMMdd_HHmmss_fff}.png");
            if (a.OptString("view") is { } view)
            {
                var key = view.Replace("_", "").Replace(" ", "");
                if (key.Equals("isometric", StringComparison.OrdinalIgnoreCase)) key = "Iso";
                if (!Enum.TryParse<Mastercam.IO.Types.SystemPlaneType>(key, true, out var sys))
                    throw new CommandException($"Unknown view '{view}' (top, front, back, bottom, left, right, iso, trimetric, iso_reverse)", "ArgumentError");
                Mastercam.IO.ViewManager.GraphicsView = Mastercam.Support.SearchManager.GetSystemView(sys);
            }
            if (a.Bool("fit", true)) GraphicsManager.FitScreen();
            GraphicsManager.Repaint(true);
            UiThread.Pump();

            string bmp = Path.ChangeExtension(png, ".bmp");
            if (!FileManager.SaveGraphicScreenToBitmap(bmp, true, a.Bool("show_view_axes", false), a.Bool("show_wcs_axes", true)))
                throw new CommandException("Mastercam could not capture the graphics window", "ScreenshotFailed");
            using (var img = Image.FromFile(bmp))
            {
                img.Save(png, ImageFormat.Png);
            }
            TryDelete(bmp);
            var info = new FileInfo(png);
            return new Result { ["path"] = png, ["bytes"] = info.Length };
        }

        private static void TryDelete(string path)
        {
            try { File.Delete(path); } catch { /* ignore */ }
        }
    }

    /// <summary>Path validation shared by commands.</summary>
    internal static class Paths
    {
        /// <summary>The open file's full path, or null for a never-saved part (Mastercam reports a bare name then).</summary>
        internal static string? CurrentFile()
        {
            string? f = FileManager.CurrentFileName;
            return !string.IsNullOrWhiteSpace(f) && Path.IsPathRooted(f) ? f : null;
        }

        public static string RequireExistingFile(string path)
        {
            path = Normalize(path);
            if (!File.Exists(path)) throw new CommandException($"File not found: {path}", "FileNotFound");
            return path;
        }

        /// <summary>Normalizes an output file path, forces the extension and creates the parent folder.</summary>
        public static string PrepareOutputFile(string path, string extension)
        {
            path = Normalize(path);
            if (!path.EndsWith(extension, StringComparison.OrdinalIgnoreCase))
                path = Path.ChangeExtension(path, extension);
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            return path;
        }

        public static string Normalize(string path)
        {
            if (path.IndexOf('\0') >= 0) throw new CommandException("Invalid path", "ArgumentError");
            path = Environment.ExpandEnvironmentVariables(path.Trim().Trim('"'));
            if (!Path.IsPathRooted(path)) throw new CommandException($"Path must be absolute: {path}", "ArgumentError");
            return Path.GetFullPath(path);
        }

        public static string TempDir()
        {
            var d = Path.Combine(Path.GetTempPath(), "McamMcp");
            Directory.CreateDirectory(d);
            return d;
        }
    }
}
