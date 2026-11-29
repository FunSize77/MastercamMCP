using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.Json;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp.Scripting;
using Microsoft.CodeAnalysis.Scripting;

namespace McamMcp.Commands
{
    /// <summary>Globals visible to execute_csharp scripts.</summary>
    public sealed class ScriptGlobals
    {
        private readonly StringBuilder _out = new();
        internal string Output => _out.ToString();

        /// <summary>Write a line to the script's output (returned to the caller).</summary>
        public void Print(object? value) => _out.AppendLine(value?.ToString() ?? "null");

        /// <summary>Arbitrary JSON arguments passed by the caller.</summary>
        public JsonElement Args { get; internal set; }
    }

    internal static class ScriptCommands
    {
        private static readonly string[] DefaultImports =
        {
            "System", "System.IO", "System.Linq", "System.Text", "System.Collections.Generic",
            "Mastercam.App", "Mastercam.Database", "Mastercam.Database.Types", "Mastercam.IO",
            "Mastercam.IO.Types", "Mastercam.Math", "Mastercam.Operations", "Mastercam.Support",
            "Mastercam.Support.Types", "Mastercam.Tools", "Mastercam.Curves", "Mastercam.Surfaces",
            "Mastercam.Solids", "Mastercam.GeometryUtility",
        };

        private static ScriptOptions? _options;

        /// <summary>
        /// On only when Mastercam itself runs with MCAM_MCP_ALLOW_SCRIPTS=1 (a user environment variable, read at every call).
        /// The pipe accepts any program of the same Windows user, so the MCP server hiding the tool is not enough.
        /// </summary>
        internal static bool Allowed =>
            Environment.GetEnvironmentVariable("MCAM_MCP_ALLOW_SCRIPTS")?.Trim() is "1" or "true" or "yes" or "on";

        /// <summary>
        /// Compiles and runs C# script code inside Mastercam with the full NET-Hook API.
        /// Exposed by the MCP server, and accepted here, only when MCAM_MCP_ALLOW_SCRIPTS=1.
        /// Compilation happens on the pipe thread; execution on the UI thread.
        /// </summary>
        [Command("execute_csharp", UiThread = false,
            Description = "Compile and run C# script code inside Mastercam (full NET-Hook API). Args: code, args (any JSON). Use Print(x) for output; the last expression is returned.")]
        public static object? ExecuteCSharp(Args a)
        {
            if (!Allowed)
                throw new CommandException("execute_csharp is turned off in the Mastercam add-in. To allow it, set the user environment variable " +
                    "MCAM_MCP_ALLOW_SCRIPTS=1 and restart Mastercam (it runs arbitrary code inside Mastercam).", "ScriptsDisabled");
            string code = a.String("code");
            var sw = Stopwatch.StartNew();
            var options = _options ??= BuildOptions();

            var script = CSharpScript.Create<object>(code, options, typeof(ScriptGlobals));
            var diags = script.Compile();
            var errors = diags.Where(d => d.Severity == DiagnosticSeverity.Error).ToList();
            if (errors.Count > 0)
            {
                return new Result
                {
                    ["success"] = false,
                    ["phase"] = "compile",
                    ["errors"] = errors.Select(d => d.ToString()).ToList(),
                };
            }
            long compileMs = sw.ElapsedMilliseconds;

            var globals = new ScriptGlobals { Args = a.Has("args") ? a.Raw.GetProperty("args").Clone() : default };
            try
            {
                var state = UiThread.Invoke(() => script.RunAsync(globals).GetAwaiter().GetResult());
                return new Result
                {
                    ["success"] = true,
                    ["return_value"] = ToJsonSafe(state.ReturnValue),
                    ["output"] = globals.Output,
                    ["compile_ms"] = compileMs,
                    ["run_ms"] = sw.ElapsedMilliseconds - compileMs,
                };
            }
            catch (Exception ex)
            {
                var inner = ex.InnerException ?? ex;
                return new Result
                {
                    ["success"] = false,
                    ["phase"] = "runtime",
                    ["error"] = $"{inner.GetType().Name}: {inner.Message}",
                    ["stack"] = inner.StackTrace,
                    ["output"] = globals.Output,
                };
            }
        }

        private static ScriptOptions BuildOptions()
        {
            var refs = new List<System.Reflection.Assembly>
            {
                typeof(object).Assembly,
                typeof(Enumerable).Assembly,
                typeof(JsonElement).Assembly,
                typeof(Mastercam.App.NetHook3App).Assembly,
                typeof(ScriptCommands).Assembly,
                typeof(System.Windows.Forms.Control).Assembly,
                typeof(System.Drawing.Point).Assembly,
            };
            // Make the rest of the already-loaded framework/Mastercam assemblies available too.
            foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
            {
                if (asm.IsDynamic || string.IsNullOrEmpty(asm.Location)) continue;
                var n = asm.GetName().Name ?? "";
                if (n.StartsWith("System", StringComparison.Ordinal) || n.StartsWith("Mastercam", StringComparison.OrdinalIgnoreCase)
                    || n.StartsWith("Cnc.", StringComparison.Ordinal) || n == "netstandard")
                    refs.Add(asm);
            }
            var opts = ScriptOptions.Default
                .WithReferences(refs.Distinct())
                .WithImports(DefaultImports.Where(ns => refs.Any(r => SafeHasNamespace(r, ns))))
                .WithEmitDebugInformation(false)
                .WithAllowUnsafe(false);
            return opts;
        }

        private static bool SafeHasNamespace(System.Reflection.Assembly asm, string ns)
        {
            try { return asm.GetExportedTypes().Any(t => t.Namespace == ns); }
            catch { return false; }
        }

        private static object? ToJsonSafe(object? v)
        {
            if (v is null) return null;
            try
            {
                return JsonSerializer.SerializeToNode(v, v.GetType(), Protocol.Json);
            }
            catch
            {
                return v.ToString();
            }
        }
    }
}
