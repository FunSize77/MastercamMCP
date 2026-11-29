using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Reflection;
using System.Text.Json;
using System.Threading;

namespace McamMcp
{
    /// <summary>Marks a static method <c>object? Name(Args a)</c> as a pipe command.</summary>
    [AttributeUsage(AttributeTargets.Method)]
    public sealed class CommandAttribute : Attribute
    {
        public string Name { get; }
        public string Description { get; set; } = "";
        /// <summary>False for commands that are safe to run off the UI thread (no Mastercam API calls).</summary>
        public bool UiThread { get; set; } = true;
        public CommandAttribute(string name) => Name = name;
    }

    internal static class CommandRouter
    {
        private sealed record Entry(string Name, string Description, bool OnUiThread, Func<Args, object?> Fn);

        private static readonly Lazy<Dictionary<string, Entry>> Commands = new(Discover, LazyThreadSafetyMode.ExecutionAndPublication);

        private static Dictionary<string, Entry> Discover()
        {
            var map = new Dictionary<string, Entry>(StringComparer.OrdinalIgnoreCase);
            foreach (var type in typeof(CommandRouter).Assembly.GetTypes())
            {
                foreach (var m in type.GetMethods(BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static))
                {
                    var attr = m.GetCustomAttribute<CommandAttribute>();
                    if (attr == null) continue;
                    var fn = (Func<Args, object?>)Delegate.CreateDelegate(typeof(Func<Args, object?>), m);
                    map[attr.Name] = new Entry(attr.Name, attr.Description, attr.UiThread, fn);
                }
            }
            return map;
        }

        public static IEnumerable<(string Name, string Description)> List() =>
            Commands.Value.Values.OrderBy(e => e.Name).Select(e => (e.Name, e.Description));

        /// <summary>Parses one request line, runs it, and returns one response line. Never throws.</summary>
        public static string Dispatch(string line)
        {
            string? id = null;
            string command = "?";
            var sw = Stopwatch.StartNew();
            DialogWatcher? watcher = null;
            List<Result>? Messages() => watcher?.Stop();
            try
            {
                using var doc = JsonDocument.Parse(line);
                var root = doc.RootElement;
                if (root.ValueKind != JsonValueKind.Object)
                    return Protocol.ErrorResponse(null, "ProtocolError", "Request must be a JSON object");

                if (root.TryGetProperty("id", out var idEl))
                    id = idEl.ValueKind == JsonValueKind.String ? idEl.GetString() : idEl.GetRawText();

                if (!root.TryGetProperty("command", out var cmdEl)
                    || cmdEl.ValueKind != JsonValueKind.String || string.IsNullOrWhiteSpace(cmdEl.GetString()))
                    return Protocol.ErrorResponse(id, "ProtocolError", "Missing 'command'");
                command = cmdEl.GetString()!;

                if (!Commands.Value.TryGetValue(command, out var entry))
                    return Protocol.ErrorResponse(id, "UnknownCommand", $"Unknown command '{command}'. Use 'list_commands' to see what is available.");

                var args = new Args(root.TryGetProperty("args", out var argsEl) && argsEl.ValueKind == JsonValueKind.Object ? argsEl.Clone() : default);

                string? policy = root.TryGetProperty("dialogs", out var pol) && pol.ValueKind == JsonValueKind.String ? pol.GetString() : null;
                watcher = DialogWatcher.Start(policy);
                object? result = entry.OnUiThread ? UiThread.Invoke(() => entry.Fn(args)) : entry.Fn(args);
                Interlocked.Increment(ref Bridge.CommandsHandled);
                Log.Info($"{command} ok ({sw.ElapsedMilliseconds} ms)");
                return Protocol.OkResponse(id, result, Messages());
            }
            catch (JsonException ex)
            {
                return Protocol.ErrorResponse(id, "ProtocolError", "Invalid JSON: " + ex.Message);
            }
            catch (CommandException ex)
            {
                Log.Warn($"{command} failed: {ex.Message}");
                return Protocol.ErrorResponse(id, ex.Type, ex.Message, null, Messages());
            }
            catch (Exception ex)
            {
                var inner = ex is TargetInvocationException { InnerException: { } ie } ? ie : ex;
                Log.Error($"{command} threw", inner);
                return Protocol.ErrorResponse(id, inner.GetType().Name, inner.Message, inner.StackTrace, Messages());
            }
            finally
            {
                watcher?.Dispose();
            }
        }
    }
}
