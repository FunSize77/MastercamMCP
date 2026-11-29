using System;
using System.Linq;
using Mastercam.IO;

namespace McamMcp.Commands
{
    internal static class SystemCommands
    {
        [Command("ping", Description = "Health check. Returns bridge and Mastercam version info.")]
        public static object? Ping(Args a) => new Result
        {
            ["bridge_version"] = Bridge.Version,
            ["protocol_version"] = Protocol.Version,
            ["mastercam_version"] = Safe(() => FileManager.MastercamExeVersionName()),
            ["mastercam_product"] = Safe(() => FileManager.MastercamExeProductVersionName()),
            ["pid"] = Environment.ProcessId,
            ["process_pipe"] = Bridge.ProcessPipeName,
            ["shared_pipe"] = Bridge.PipeName,
            ["owns_shared_pipe"] = Bridge.OwnsSharedPipe,
            ["current_file"] = Safe(() => Paths.CurrentFile()),
            ["metric"] = Safe(() => (object)SettingsManager.Metric),
            ["log_file"] = Log.FilePath,
            ["scripts_enabled"] = ScriptCommands.Allowed,
        };

        [Command("list_commands", Description = "Lists every command the bridge understands.", UiThread = false)]
        public static object? ListCommands(Args a) =>
            CommandRouter.List().Select(c => new Result { ["name"] = c.Name, ["description"] = c.Description }).ToList();

        internal static object? Safe(Func<object?> f)
        {
            try { return f(); }
            catch (Exception ex) { return $"<error: {ex.Message}>"; }
        }
    }
}
