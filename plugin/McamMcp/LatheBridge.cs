using System;
using System.IO;
using System.Runtime.CompilerServices;

namespace McamMcp
{
    /// <summary>
    /// The lathe bridge (McamMcp.Lathe.dll, C++/CLI over the Mastercam C++ SDK): the only way to create lathe
    /// operations, which the add-in API has no classes for. It is optional: an add-in built without the SDK, or one
    /// whose bridge fails to load, still runs, and the lathe commands answer LatheNotInstalled.
    /// Calls into the bridge sit in NoInlining methods so that a missing DLL fails at the call, not when the calling
    /// method is compiled.
    /// </summary>
    internal static class LatheBridge
    {
        private static bool? _available;

        /// <summary>Why the bridge is unavailable (not built, or failed to load); null when it is available.</summary>
        public static string? LoadError { get; private set; }

        public static bool Available
        {
            get
            {
                if (_available is null)
                {
#if LATHE_BRIDGE
                    try { Version = ProbeVersion(); _available = true; }
                    catch (Exception ex) when (ex is FileNotFoundException or FileLoadException or BadImageFormatException or TypeLoadException or DllNotFoundException)
                    {
                        LoadError = $"The lathe bridge (McamMcp.Lathe.dll) could not be loaded: {ex.Message}";
                        _available = false;
                    }
#else
                    LoadError = "This add-in was built without the Mastercam SDK, so it has no lathe bridge.";
                    _available = false;
#endif
                }
                return _available.Value;
            }
        }

        public static string? Version { get; private set; }

        /// <summary>LatheNotInstalled unless the bridge is loaded. Commands call this before any method that uses bridge types.</summary>
        public static void Require()
        {
            if (!Available)
                throw new CommandException($"Lathe operation support is not installed. {LoadError}", "LatheNotInstalled");
        }

        /// <summary>Runs a bridge call: LatheNotInstalled when there is no bridge, and the bridge's error code for its failures.</summary>
        public static T Call<T>(Func<T> f)
        {
            Require();
#if LATHE_BRIDGE
            try { return f(); }
            catch (McamMcp.Lathe.LatheException ex) { throw new CommandException(ex.Message, ex.Code); }
#else
            return f();
#endif
        }

        /// <summary>{available, version, error, operations} for part_info. operations ([id, opcode] pairs from the
        /// bridge's own list) shows the bridge really talks to Mastercam, not only that it loaded.</summary>
        public static Result Info()
        {
            var r = new Result { ["available"] = Available, ["version"] = Version, ["error"] = LoadError };
#if LATHE_BRIDGE
            if (Available)
            {
                try
                {
                    var ops = ListOperations();
                    r["operations"] = Array.ConvertAll(ops, o => new[] { o.Id, o.OpCode });
                }
                catch (CommandException ex) { r["error"] = ex.Message; }
            }
#endif
            return r;
        }

#if LATHE_BRIDGE
        [MethodImpl(MethodImplOptions.NoInlining)]
        private static string ProbeVersion() => McamMcp.Lathe.Lathe.Version();

        /// <summary>Every operation in the part's operation list, lathe ones included (the add-in API skips those).</summary>
        [MethodImpl(MethodImplOptions.NoInlining)]
        public static McamMcp.Lathe.LatheOpInfo[] ListOperations() => Call(() => McamMcp.Lathe.Lathe.ListOperations());
#endif

        /// <summary>Deletes an operation through Mastercam's operation manager; false when there is no such operation.</summary>
        public static bool DeleteOperation(int id)
        {
#if LATHE_BRIDGE
            return DeleteNative(id);
#else
            return Call(() => false);
#endif
        }

#if LATHE_BRIDGE
        [MethodImpl(MethodImplOptions.NoInlining)]
        private static bool DeleteNative(int id) => Call(() => McamMcp.Lathe.Lathe.DeleteOperation(id));
#endif
    }
}
