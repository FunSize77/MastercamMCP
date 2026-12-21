using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;

namespace McamMcp
{
    /// <summary>
    /// Wire format (UTF-8, one JSON object per line):
    ///   request : {"id": "42", "command": "open_file", "args": {"path": "C:\\parts\\a.sldprt"}}
    ///   success : {"id": "42", "ok": true,  "result": {...}}
    ///   failure : {"id": "42", "ok": false, "error": {"type": "ArgumentError", "message": "..."}}
    /// </summary>
    internal static class Protocol
    {
        public const int Version = 1;

        public static readonly JsonSerializerOptions Json = new()
        {
            PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
            DictionaryKeyPolicy = null,
            DefaultIgnoreCondition = JsonIgnoreCondition.Never,
            NumberHandling = JsonNumberHandling.AllowNamedFloatingPointLiterals,
            WriteIndented = false,
            ReferenceHandler = ReferenceHandler.IgnoreCycles,
            MaxDepth = 64,
        };

        public static string OkResponse(string? id, object? result, List<Result>? messages = null)
        {
            var node = new JsonObject
            {
                ["id"] = id,
                ["ok"] = true,
                ["result"] = result is null ? null : JsonSerializer.SerializeToNode(result, result.GetType(), Json),
            };
            AddMessages(node, messages);
            return node.ToJsonString(Json);
        }

        /// <summary>Mastercam dialogs seen while the command ran (see DialogWatcher).</summary>
        private static void AddMessages(JsonObject node, List<Result>? messages)
        {
            if (messages is { Count: > 0 }) node["messages"] = JsonSerializer.SerializeToNode(messages, Json);
        }

        public static string ErrorResponse(string? id, string type, string message, string? detail = null, List<Result>? messages = null)
        {
            var err = new JsonObject { ["type"] = type, ["message"] = message };
            if (detail != null) err["detail"] = detail;
            var node = new JsonObject { ["id"] = id, ["ok"] = false, ["error"] = err };
            AddMessages(node, messages);
            return node.ToJsonString(Json);
        }
    }

    /// <summary>A user-facing error with a clean message (no stack trace sent back).</summary>
    public class CommandException : Exception
    {
        public string Type { get; }
        public CommandException(string message, string type = "CommandError") : base(message) => Type = type;
    }

    /// <summary>Typed accessors over the "args" object of a request.</summary>
    public sealed class Args
    {
        private readonly JsonElement _e;
        public Args(JsonElement e) => _e = e.ValueKind == JsonValueKind.Object ? e : default;

        public bool Has(string name) =>
            _e.ValueKind == JsonValueKind.Object && _e.TryGetProperty(name, out var v) && v.ValueKind != JsonValueKind.Null;

        private JsonElement Get(string name) => Has(name) ? _e.GetProperty(name)
            : throw new CommandException($"Missing required argument '{name}'", "ArgumentError");

        public string String(string name) =>
            Get(name) is { ValueKind: JsonValueKind.String } v && v.GetString() is { Length: > 0 } s ? s
            : throw new CommandException($"Argument '{name}' must be a non-empty string", "ArgumentError");

        public string? OptString(string name) => Has(name) ? String(name) : null;

        public int Int(string name)
        {
            var v = Get(name);
            if (v.ValueKind == JsonValueKind.Number && v.TryGetInt32(out var i)) return i;
            if (v.ValueKind == JsonValueKind.String && int.TryParse(v.GetString(), NumberStyles.Integer, CultureInfo.InvariantCulture, out i)) return i;
            throw new CommandException($"Argument '{name}' must be an integer", "ArgumentError");
        }

        public int OptInt(string name, int fallback) => Has(name) ? Int(name) : fallback;

        public double Double(string name)
        {
            var v = Get(name);
            if (v.ValueKind == JsonValueKind.Number) return v.GetDouble();
            if (v.ValueKind == JsonValueKind.String && double.TryParse(v.GetString(), NumberStyles.Float, CultureInfo.InvariantCulture, out var d)) return d;
            throw new CommandException($"Argument '{name}' must be a number", "ArgumentError");
        }

        public double OptDouble(string name, double fallback) => Has(name) ? Double(name) : fallback;

        public bool Bool(string name, bool fallback = false)
        {
            if (!Has(name)) return fallback;
            var v = _e.GetProperty(name);
            return v.ValueKind switch
            {
                JsonValueKind.True => true,
                JsonValueKind.False => false,
                JsonValueKind.String => bool.TryParse(v.GetString(), out var b) ? b
                    : throw new CommandException($"Argument '{name}' must be a boolean", "ArgumentError"),
                _ => throw new CommandException($"Argument '{name}' must be a boolean", "ArgumentError"),
            };
        }

        public int[]? OptIntArray(string name)
        {
            if (!Has(name)) return null;
            var v = _e.GetProperty(name);
            if (v.ValueKind != JsonValueKind.Array)
                throw new CommandException($"Argument '{name}' must be an array of integers", "ArgumentError");
            return v.EnumerateArray().Select(x => x.ValueKind == JsonValueKind.Number && x.TryGetInt32(out var i) ? i
                : throw new CommandException($"Argument '{name}' must contain only integers", "ArgumentError")).ToArray();
        }

        public string[]? OptStringArray(string name)
        {
            if (!Has(name)) return null;
            var v = _e.GetProperty(name);
            if (v.ValueKind != JsonValueKind.Array)
                throw new CommandException($"Argument '{name}' must be an array of strings", "ArgumentError");
            return v.EnumerateArray().Select(x => x.ValueKind == JsonValueKind.String ? x.GetString()!
                : throw new CommandException($"Argument '{name}' must contain only strings", "ArgumentError")).ToArray();
        }

        /// <summary>A point as [x, y, z] (z optional).</summary>
        public double[] Point(string name)
        {
            var v = Get(name);
            if (v.ValueKind != JsonValueKind.Array)
                throw new CommandException($"Argument '{name}' must be [x, y, z]", "ArgumentError");
            var xs = v.EnumerateArray().Select(x => x.GetDouble()).ToArray();
            if (xs.Length is < 2 or > 3) throw new CommandException($"Argument '{name}' must be [x, y] or [x, y, z]", "ArgumentError");
            return xs.Length == 2 ? new[] { xs[0], xs[1], 0.0 } : xs;
        }

        public JsonElement Raw => _e;

        /// <summary>A nested object argument as Args (null when absent); an error when it is not an object.</summary>
        public Args? OptObject(string name)
        {
            if (!Has(name)) return null;
            var v = _e.GetProperty(name);
            if (v.ValueKind != JsonValueKind.Object)
                throw new CommandException($"Argument '{name}' must be an object", "ArgumentError");
            return new Args(v);
        }
    }

    /// <summary>Simple serializable bag used by the commands to build results.</summary>
    public sealed class Result : Dictionary<string, object?>
    {
    }
}
