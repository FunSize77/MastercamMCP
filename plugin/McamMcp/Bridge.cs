using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.Loader;
using System.Text;

namespace McamMcp
{
    /// <summary>Process-wide state of the MCP bridge inside Mastercam.</summary>
    public static class Bridge
    {
        public const string DefaultPipeName = "mastercam_mcp";
        public static readonly string Version =
            typeof(Bridge).Assembly.GetCustomAttribute<AssemblyInformationalVersionAttribute>()?.InformationalVersion
            ?? typeof(Bridge).Assembly.GetName().Version?.ToString() ?? "unknown";

        private static readonly object Gate = new();
        private static PipeServer? _shared;   // \.\pipe\mastercam_mcp, owned by one Mastercam at a time
        private static PipeServer? _process;  // \.\pipe\mastercam_mcp_<pid>, always this process
        private static bool _resolverInstalled;

        internal static int StartedFromRunCount;
        public static DateTime StartedUtc { get; private set; }
        public static long CommandsHandled;

        public static string PipeName =>
            Environment.GetEnvironmentVariable("MCAM_MCP_PIPE") is { Length: > 0 } p ? p : DefaultPipeName;

        /// <summary>Per-process pipe, so clients can address one specific Mastercam when several run.</summary>
        public static string ProcessPipeName => $"{PipeName}_{Environment.ProcessId}";

        /// <summary>True while this Mastercam answers on the shared pipe name.</summary>
        public static bool OwnsSharedPipe
        {
            get { lock (Gate) return _shared is { IsRunning: true, OwnsName: true }; }
        }

        public static bool IsRunning
        {
            get { lock (Gate) return _process is { IsRunning: true }; }
        }

        /// <summary>Starts the pipe servers. Must be called on Mastercam's UI thread.</summary>
        private static bool _unobservedHooked;

        public static void Start()
        {
            lock (Gate)
            {
                if (_process is { IsRunning: true }) return;
                InstallAssemblyResolver();
                if (!_unobservedHooked)
                {
                    // Log only (Mastercam's crash reporter still sees them): names the Task's source next time.
                    System.Threading.Tasks.TaskScheduler.UnobservedTaskException += (_, e) => Log.Error("Unobserved Task exception", e.Exception);
                    _unobservedHooked = true;
                }
                UiThread.Initialize();
                _process = new PipeServer(ProcessPipeName, CommandRouter.Dispatch);
                _shared = new PipeServer(PipeName, CommandRouter.Dispatch, exclusive: true);
                _process.Start();
                _shared.Start();
                StartedUtc = DateTime.UtcNow;
                Log.Info($"MCP bridge {Version} started (pid {Environment.ProcessId}): {PipeServer.PipePath(ProcessPipeName)}, shared {PipeServer.PipePath(PipeName)} if free");
            }
        }

        public static void Stop()
        {
            lock (Gate)
            {
                _shared?.Dispose();
                _process?.Dispose();
                _shared = _process = null;
                Log.Info("MCP bridge stopped");
            }
        }

        public static string StatusText()
        {
            var sb = new StringBuilder();
            sb.AppendLine($"Mastercam MCP Bridge {Version}");
            if (IsRunning)
            {
                sb.AppendLine($"Listening on {PipeServer.PipePath(ProcessPipeName)}");
                sb.AppendLine(OwnsSharedPipe
                    ? $"and on {PipeServer.PipePath(PipeName)} (the default for MCP clients)"
                    : $"{PipeServer.PipePath(PipeName)} belongs to another Mastercam; clients must select pid {Environment.ProcessId}");
            }
            else sb.AppendLine("Not running");
            if (IsRunning) sb.AppendLine($"Started {StartedUtc.ToLocalTime():g}, {CommandsHandled} command(s) handled");
            sb.AppendLine($"Log: {Log.FilePath}");
            return sb.ToString();
        }

        /// <summary>
        /// Roslyn (used by execute_csharp) ships in Mastercam's chooks\MCNetScripting folder rather than
        /// next to this add-in, so teach the load contexts to find it there.
        /// </summary>
        private static void InstallAssemblyResolver()
        {
            if (_resolverInstalled) return;
            _resolverInstalled = true;

            string? exeDir = Path.GetDirectoryName(Environment.ProcessPath ?? Process.GetCurrentProcess().MainModule?.FileName);
            string ownDir = Path.GetDirectoryName(typeof(Bridge).Assembly.Location) ?? "";
            var probeDirs = new[]
            {
                ownDir,
                exeDir is null ? "" : Path.Combine(exeDir, "chooks", "MCNetScripting"),
                exeDir is null ? "" : Path.Combine(exeDir, "chooks", "MCCopilot"),
                exeDir ?? "",
            };

            Assembly? Resolve(AssemblyLoadContext ctx, AssemblyName name)
            {
                foreach (var dir in probeDirs)
                {
                    if (string.IsNullOrEmpty(dir)) continue;
                    var candidate = Path.Combine(dir, name.Name + ".dll");
                    if (File.Exists(candidate))
                    {
                        try { return ctx.LoadFromAssemblyPath(candidate); }
                        catch (Exception ex) { Log.Warn($"Could not load {candidate}: {ex.Message}"); }
                    }
                }
                return null;
            }

            AssemblyLoadContext.Default.Resolving += Resolve;
            var own = AssemblyLoadContext.GetLoadContext(typeof(Bridge).Assembly);
            if (own != null && own != AssemblyLoadContext.Default) own.Resolving += Resolve;
        }
    }

    /// <summary>Minimal thread-safe file logger: %LOCALAPPDATA%\McamMcp\bridge.log</summary>
    public static class Log
    {
        private static readonly object Gate = new();
        public static readonly string FilePath = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "McamMcp", "bridge.log");

        public static void Info(string msg) => Write("INFO", msg);
        public static void Warn(string msg) => Write("WARN", msg);
        public static void Error(string msg, Exception? ex = null) => Write("ERROR", ex is null ? msg : $"{msg}: {ex}");

        private static void Write(string level, string msg)
        {
            try
            {
                lock (Gate)
                {
                    Directory.CreateDirectory(Path.GetDirectoryName(FilePath)!);
                    var info = new FileInfo(FilePath);
                    if (info.Exists && info.Length > 5_000_000)
                    {
                        File.Copy(FilePath, FilePath + ".1", overwrite: true);
                        File.WriteAllText(FilePath, "");
                    }
                    File.AppendAllText(FilePath, $"{DateTime.Now:yyyy-MM-dd HH:mm:ss.fff} [{level}] {msg}{Environment.NewLine}");
                }
            }
            catch
            {
                // Logging must never take Mastercam down.
            }
        }
    }
}
