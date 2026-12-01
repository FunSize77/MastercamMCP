using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using Mastercam.IO;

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
                ok = FileManager.SaveAs(path, true);
                // After importing (e.g. a STEP) Mastercam keeps the import as the current file name, so a later plain
                // save (and the post's MCAM FILE header) would go to the import. Point the session at the saved .mcam.
                if (ok && !string.Equals(FileManager.CurrentFileName, path, StringComparison.OrdinalIgnoreCase))
                    FileManager.CurrentFileName = path;
            }
            if (!ok) throw new CommandException($"Save failed for '{path}'", "SaveFailed");
            return new Result { ["saved"] = path, ["bytes"] = new FileInfo(path).Length };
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

        [Command("export_file", Description = "Export the part to CAD (STEP .step/.stp, Parasolid .x_t/.x_b, ACIS .sat, STL .stl, DXF .dxf). The open .mcam stays the current file. Args: path, overwrite (default false).")]
        public static object? ExportFile(Args a)
        {
            string path = Paths.Normalize(a.String("path"));
            string ext = Path.GetExtension(path);
            if (!ExportFormats.TryGetValue(ext, out var format))
                throw new CommandException($"Cannot export '{ext}'. Use one of: {string.Join(", ", ExportFormats.Keys)} (save_file writes .mcam)", "ArgumentError");
            if (File.Exists(path) && !a.Bool("overwrite", false))
                throw new CommandException($"'{path}' exists; pass overwrite=true to replace it, or use another name", "FileExists");
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            string current = FileManager.CurrentFileName;
            bool ok = FileManager.SaveAs(path, false);
            if (!string.Equals(FileManager.CurrentFileName, current, StringComparison.OrdinalIgnoreCase))
                FileManager.CurrentFileName = current; // an export must not redirect later saves
            if (!ok || !File.Exists(path) || new FileInfo(path).Length == 0)
                throw new CommandException($"Mastercam did not write '{path}'", "ExportFailed");
            return new Result { ["exported"] = path, ["format"] = format, ["bytes"] = new FileInfo(path).Length };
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
