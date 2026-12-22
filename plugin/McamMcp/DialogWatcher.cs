using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace McamMcp
{
    /// <summary>
    /// Watches for modal dialogs (message boxes, warnings) that Mastercam opens on its UI thread while a bridge
    /// command runs. Without this, a "Toolpath regeneration failed" box blocks the command until a human clicks it.
    /// Policy "auto" (default): OK-only boxes are acknowledged; boxes asking a question are answered Cancel, else No.
    /// Policy "leave": dialogs are only reported (use when a command is meant to open a dialog for the user).
    /// Every dialog seen is returned to the client as a message (title, text, buttons, action taken).
    /// </summary>
    internal sealed class DialogWatcher : IDisposable
    {
        private const int PollMs = 200;
        private const int SettleMs = 300;

        private readonly uint _threadId;
        private readonly bool _auto;
        private readonly HashSet<IntPtr> _preexisting;
        private readonly Dictionary<IntPtr, DateTime> _firstSeen = new();
        private readonly HashSet<IntPtr> _handled = new();
        private readonly List<Result> _messages = new();
        private readonly object _gate = new();
        private readonly Timer _timer;
        private volatile bool _stopped;
        private readonly List<(string Match, string Button)> _rules = new();

        /// <summary>The watcher of the command now running (commands run one at a time on the UI thread).</summary>
        public static DialogWatcher? Current { get; private set; }

        /// <summary>
        /// Lets the running command decide how a known dialog is answered: a dialog whose title or text contains
        /// <paramref name="match"/> gets <paramref name="button"/> instead of the default (Cancel/No/...).
        /// </summary>
        public static void Answer(string match, string button)
        {
            if (Current is { } w) lock (w._gate) w._rules.Add((match, button));
        }

        private DialogWatcher(uint threadId, bool auto, bool background = false)
        {
            _threadId = threadId;
            _auto = auto;
            _background = background;
            _preexisting = Dialogs(threadId).ToHashSet();
            _timer = new Timer(_ => Poll(), null, PollMs, PollMs);
            if (!background) Current = this;
        }

        /// <summary>Starts watching Mastercam's UI thread, or returns null if it is unknown.</summary>
        public static DialogWatcher? Start(string? policy) =>
            UiThread.NativeThreadId == 0 ? null : new DialogWatcher(UiThread.NativeThreadId, !string.Equals(policy, "leave", StringComparison.OrdinalIgnoreCase));

        // Work that Mastercam finishes after a command returns (the toolbar regenerate) can open dialogs when no command
        // is running. The background watcher answers those like a command's watcher would and keeps them until
        // DrainBackground collects them. While a command runs, that command's own watcher handles dialogs instead.
        private readonly bool _background;
        private DateTime _expires = DateTime.MaxValue;
        private static DialogWatcher? _bg;
        private static readonly object BgGate = new();

        /// <summary>Starts (or extends) the background watcher; it stops by itself after <paramref name="lifetime"/>.</summary>
        public static void StartBackground(TimeSpan lifetime)
        {
            if (UiThread.NativeThreadId == 0) return;
            lock (BgGate)
            {
                if (_bg is null || _bg._stopped) _bg = new DialogWatcher(UiThread.NativeThreadId, auto: true, background: true);
                _bg._expires = DateTime.UtcNow + lifetime;
            }
        }

        public static bool BackgroundActive { get { lock (BgGate) return _bg is { _stopped: false }; } }

        /// <summary>Returns the dialogs the background watcher has seen since the last call; <paramref name="stop"/> ends it.</summary>
        public static List<Result> DrainBackground(bool stop)
        {
            lock (BgGate)
            {
                if (_bg is null) return new List<Result>();
                List<Result> taken;
                lock (_bg._gate) { taken = _bg._messages.ToList(); _bg._messages.Clear(); }
                if (stop || _bg._stopped) { if (!_bg._stopped) { _bg._stopped = true; _bg._timer.Dispose(); } _bg = null; }
                return taken;
            }
        }

        /// <summary>Stops watching and returns the dialogs seen (empty list if none).</summary>
        public List<Result> Stop()
        {
            _stopped = true;
            _timer.Dispose();
            if (Current == this) Current = null;
            lock (_gate)
            {
                // Report dialogs still open (policy "leave", or opened at the very end).
                foreach (var h in Dialogs(_threadId).Where(h => !_preexisting.Contains(h) && !_handled.Contains(h)))
                {
                    if (Buttons(h).Count == 0) continue; // progress/status window, not a question
                    var m = Describe(h);
                    m["action"] = "left_open";
                    Record(m);
                    _handled.Add(h);
                }
                return _messages.ToList();
            }
        }

        public void Dispose() { if (!_stopped) Stop(); }

        private void Poll()
        {
            if (_stopped) return;
            if (_background)
            {
                if (DateTime.UtcNow > _expires) { _stopped = true; _timer.Dispose(); return; }
                if (Current != null) return; // a command is running; its own watcher answers dialogs
            }
            try
            {
                lock (_gate)
                {
                    foreach (var h in Dialogs(_threadId))
                    {
                        if (_preexisting.Contains(h) || _handled.Contains(h)) continue;
                        if (!_firstSeen.TryGetValue(h, out var seen)) { _firstSeen[h] = DateTime.UtcNow; continue; }
                        if (!_auto || (DateTime.UtcNow - seen).TotalMilliseconds < SettleMs) continue;

                        var buttons = Buttons(h);
                        // No buttons: a progress/status window (e.g. while posting). Cancelling it could abort the
                        // work, so leave it alone; it closes by itself.
                        if (buttons.Count == 0) continue;
                        var m = Describe(h);
                        var pick = Rule(m, buttons) ?? Choose(buttons);
                        if (pick is { } b)
                        {
                            PostMessage(b.Handle, BM_CLICK, IntPtr.Zero, IntPtr.Zero);
                            m["action"] = "clicked " + b.Text;
                        }
                        else
                        {
                            PostMessage(h, WM_COMMAND, (IntPtr)IDCANCEL, IntPtr.Zero);
                            m["action"] = "sent cancel";
                        }
                        Record(m);
                        _handled.Add(h);
                        Log.Warn($"Dialog [{m["title"]}] \"{m["text"]}\" -> {m["action"]}");
                    }
                }
            }
            catch (Exception ex)
            {
                Log.Error("Dialog watcher poll failed", ex);
            }
        }

        /// <summary>Adds a message, folding repeats of the same dialog (e.g. one warning per regeneration) into a count.</summary>
        private void Record(Result m)
        {
            var same = _messages.FirstOrDefault(x => Equals(x["title"], m["title"]) && Equals(x["text"], m["text"]) && Equals(x["action"], m["action"]));
            if (same is null) { _messages.Add(m); return; }
            same["count"] = (same.TryGetValue("count", out var c) && c is int n ? n : 1) + 1;
        }

        private (IntPtr Handle, string Text)? Rule(Result m, List<(IntPtr Handle, string Text)> buttons)
        {
            string haystack = m["title"] + " " + m["text"];
            foreach (var (match, button) in _rules)
            {
                if (haystack.IndexOf(match, StringComparison.OrdinalIgnoreCase) < 0) continue;
                var hit = buttons.FirstOrDefault(b => string.Equals(b.Text, button, StringComparison.OrdinalIgnoreCase));
                if (hit.Handle != IntPtr.Zero) return hit;
            }
            return null;
        }

        private static (IntPtr Handle, string Text)? Choose(List<(IntPtr Handle, string Text)> buttons)
        {
            string[] order = buttons.Count == 1 ? new[] { buttons[0].Text } : new[] { "Cancel", "No", "Abort", "Close", "OK" };
            foreach (var want in order)
            {
                var hit = buttons.FirstOrDefault(b => string.Equals(b.Text, want, StringComparison.OrdinalIgnoreCase));
                if (hit.Handle != IntPtr.Zero) return hit;
            }
            return null;
        }

        private static Result Describe(IntPtr h)
        {
            var texts = new List<string>();
            EnumChildWindows(h, (c, _) =>
            {
                // The message is in a Static, or (Mastercam's own warnings) a read-only Edit. Message lists (the post
                // processor's errors) are in a multi-line Edit, a rich edit or a list box.
                string cls = ClassOf(c);
                if (!IsWindowVisible(c)) return true;
                long style = GetWindowLongPtr(c, GWL_STYLE).ToInt64();
                bool edit = cls == "Edit" && (style & (ES_READONLY | ES_MULTILINE)) != 0;
                bool rich = cls.StartsWith("RichEdit", StringComparison.OrdinalIgnoreCase);
                if ((cls == "Static" || edit || rich) && TextOf(c) is { Length: > 0 } t) texts.Add(t);
                else if (cls == "ListBox") texts.AddRange(ListItems(c));
                return true;
            }, IntPtr.Zero);
            return new Result
            {
                ["title"] = TextOf(h),
                ["text"] = string.Join("\n", texts).Trim(),
                ["buttons"] = Buttons(h).Select(b => b.Text).ToList(),
            };
        }

        private static List<(IntPtr Handle, string Text)> Buttons(IntPtr h)
        {
            var list = new List<(IntPtr, string)>();
            EnumChildWindows(h, (c, _) =>
            {
                if (ClassOf(c) == "Button" && IsWindowVisible(c) && IsWindowEnabled(c))
                {
                    // Only push buttons answer a dialog. A "Don't display this message again" check box is a Button too:
                    // clicking it as the only button left the oscillate warning (icon-only OK button) open.
                    // Mastercam's own warnings draw their OK button themselves (BS_OWNERDRAW, no text, control ID IDOK).
                    long kind = GetWindowLongPtr(c, GWL_STYLE).ToInt64() & BS_TYPEMASK;
                    if (kind is BS_PUSHBUTTON or BS_DEFPUSHBUTTON or BS_OWNERDRAW)
                    {
                        string t = TextOf(c).Replace("&", "").Trim();
                        if (t.Length == 0) t = GetDlgCtrlID(c) switch { 1 => "OK", 2 => "Cancel", 3 => "Abort", 4 => "Retry", 5 => "Ignore", 6 => "Yes", 7 => "No", 8 => "Close", _ => "(icon)" };
                        list.Add((c, t));
                    }
                }
                return true;
            }, IntPtr.Zero);
            return list;
        }

        /// <summary>Visible, enabled standard dialogs (#32770) owned by the thread.</summary>
        private static List<IntPtr> Dialogs(uint threadId)
        {
            var list = new List<IntPtr>();
            EnumThreadWindows(threadId, (h, _) =>
            {
                if (IsWindowVisible(h) && IsWindowEnabled(h) && ClassOf(h) == "#32770") list.Add(h);
                return true;
            }, IntPtr.Zero);
            return list;
        }

        private static string ClassOf(IntPtr h)
        {
            var sb = new StringBuilder(64);
            GetClassName(h, sb, sb.Capacity);
            return sb.ToString();
        }

        private static IEnumerable<string> ListItems(IntPtr list)
        {
            int n = (int)SendMessage(list, LB_GETCOUNT, IntPtr.Zero, null);
            for (int i = 0; i < Math.Min(n, 500); i++)
            {
                int len = (int)SendMessage(list, LB_GETTEXTLEN, (IntPtr)i, null);
                if (len <= 0) continue;
                var sb = new StringBuilder(len + 1);
                SendMessage(list, LB_GETTEXT, (IntPtr)i, sb);
                if (sb.Length > 0) yield return sb.ToString();
            }
        }

        private static string TextOf(IntPtr h)
        {
            int len = GetWindowTextLength(h);
            if (len <= 0) return "";
            var sb = new StringBuilder(len + 1);
            GetWindowText(h, sb, sb.Capacity);
            return sb.ToString();
        }

        private const int GWL_STYLE = -16;
        private const long BS_TYPEMASK = 0xF, BS_PUSHBUTTON = 0, BS_DEFPUSHBUTTON = 1, BS_OWNERDRAW = 0xB, ES_READONLY = 0x800, ES_MULTILINE = 0x4;
        private const uint LB_GETTEXT = 0x0189, LB_GETTEXTLEN = 0x018A, LB_GETCOUNT = 0x018B;
        private const uint BM_CLICK = 0x00F5;
        private const uint WM_COMMAND = 0x0111;
        private const int IDCANCEL = 2;

        private delegate bool EnumProc(IntPtr hWnd, IntPtr lParam);

        [DllImport("user32.dll")] private static extern bool EnumThreadWindows(uint threadId, EnumProc fn, IntPtr lParam);
        [DllImport("user32.dll")] private static extern bool EnumChildWindows(IntPtr parent, EnumProc fn, IntPtr lParam);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetClassName(IntPtr h, StringBuilder sb, int max);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetWindowText(IntPtr h, StringBuilder sb, int max);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetWindowTextLength(IntPtr h);
        [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr h);
        [DllImport("user32.dll")] private static extern bool IsWindowEnabled(IntPtr h);
        [DllImport("user32.dll", EntryPoint = "GetWindowLongPtrW")] private static extern IntPtr GetWindowLongPtr(IntPtr h, int index);
        [DllImport("user32.dll")] private static extern int GetDlgCtrlID(IntPtr h);
        [DllImport("user32.dll")] private static extern bool PostMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern IntPtr SendMessage(IntPtr h, uint msg, IntPtr w, StringBuilder? l);
    }
}
