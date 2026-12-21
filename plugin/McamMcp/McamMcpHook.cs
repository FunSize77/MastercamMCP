using System;
using System.Windows.Forms;
using Mastercam.App;
using Mastercam.App.Types;

namespace McamMcp
{
    /// <summary>
    /// NET-Hook entry point. Mastercam creates this class when the add-in is loaded
    /// (from the Add-Ins menu, or automatically when configured as the startup add-in).
    /// It starts the <see cref="Bridge"/>, a named-pipe server that executes JSON commands
    /// from the out-of-process MCP server on Mastercam's UI thread.
    /// </summary>
    public class McamMcpHook : NetHook3App
    {
        public override MCamReturn Init(int param)
        {
            // Init runs on Mastercam's UI thread: the right place to capture it.
            try
            {
                Bridge.Start();
            }
            catch (Exception ex)
            {
                Log.Error("Bridge failed to start in Init", ex);
            }
            return MCamReturn.NoErrors;
        }

        /// <summary>"MCP Bridge" in the Add-Ins menu: start the bridge, or show its status if running.</summary>
        public override MCamReturn Run(int param)
        {
            try
            {
                bool alreadyRunning = Bridge.IsRunning;
                if (!alreadyRunning)
                {
                    Bridge.Start();
                }

                // When launched as the startup add-in Mastercam calls Run right after Init;
                // stay silent then. Report status when the user explicitly runs it again.
                if (alreadyRunning && Bridge.StartedFromRunCount++ > 0)
                {
                    MessageBox.Show(Bridge.StatusText(), "Mastercam MCP Bridge",
                        MessageBoxButtons.OK, MessageBoxIcon.Information);
                }
            }
            catch (Exception ex)
            {
                Log.Error("Run failed", ex);
                MessageBox.Show("The MCP bridge failed to start:\n\n" + ex.Message, "Mastercam MCP Bridge",
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
                return MCamReturn.ErrorOccurred;
            }
            return MCamReturn.NoErrors;
        }

        /// <summary>"Send to KarlEdit" in the Add-Ins menu: post all operations and open them in KarlEdit's simulation.</summary>
        public MCamReturn SendToKarlEdit(int param)
        {
            try
            {
                var empty = System.Text.Json.JsonDocument.Parse("{}").RootElement;
                var r = (Result)Commands.KarlEditCommands.SendToKarlEdit(new Args(empty))!;
                if (r.TryGetValue("karledit_missing", out var m) && m is string missing)
                {
                    MessageBox.Show(missing + "\n\nNC file: " + r["nc_file"] + "\nSetup file: " + r["setup_file"], "Send to KarlEdit",
                        MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    return MCamReturn.NoErrors;
                }
                if (r.TryGetValue("notes", out var n) && n is System.Collections.Generic.List<string> notes && notes.Count > 0)
                    MessageBox.Show("Sent " + r["nc_file"] + " to KarlEdit.\n\n" + string.Join("\n", notes), "Send to KarlEdit",
                        MessageBoxButtons.OK, MessageBoxIcon.Information);
            }
            catch (Exception ex)
            {
                Log.Error("Send to KarlEdit failed", ex);
                MessageBox.Show("Send to KarlEdit failed:\n\n" + ex.Message, "Send to KarlEdit", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return MCamReturn.ErrorOccurred;
            }
            return MCamReturn.NoErrors;
        }

        /// <summary>"MCP Bridge - Stop" in the Add-Ins menu.</summary>
        public MCamReturn Stop(int param)
        {
            Bridge.Stop();
            MessageBox.Show("The MCP bridge has been stopped. Run \"MCP Bridge\" to start it again.",
                "Mastercam MCP Bridge", MessageBoxButtons.OK, MessageBoxIcon.Information);
            return MCamReturn.NoErrors;
        }

        public override MCamReturn Close(int param)
        {
            Bridge.Stop();
            return MCamReturn.NoErrors;
        }
    }
}
