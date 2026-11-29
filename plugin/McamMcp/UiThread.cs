using System;
using System.Runtime.ExceptionServices;
using System.Threading;
using System.Windows.Forms;

namespace McamMcp
{
    /// <summary>
    /// Mastercam's API is single-threaded: every call must happen on its main (UI) thread.
    /// The pipe server runs on worker threads, so commands are marshalled to the UI thread
    /// through a hidden WinForms control whose window lives on that thread. Mastercam's
    /// MFC message loop dispatches the posted messages, so this works whether or not
    /// any managed message loop is running.
    /// </summary>
    internal static class UiThread
    {
        private static Control? _marshal;
        private static int _uiThreadId;

        /// <summary>Win32 id of Mastercam's UI thread (for finding its dialogs).</summary>
        public static uint NativeThreadId { get; private set; }

        [System.Runtime.InteropServices.DllImport("kernel32.dll")] private static extern uint GetCurrentThreadId();

        /// <summary>Must be called on the UI thread (NET-Hook Init/Run are).</summary>
        public static void Initialize()
        {
            if (_marshal != null && _marshal.IsHandleCreated) return;
            _uiThreadId = Environment.CurrentManagedThreadId;
            NativeThreadId = GetCurrentThreadId();
            var c = new Control();
            _ = c.Handle; // force window creation on this thread
            _marshal = c;
        }

        public static bool IsUiThread => Environment.CurrentManagedThreadId == _uiThreadId;

        /// <summary>Runs <paramref name="func"/> on the UI thread and returns its result (exceptions propagate).</summary>
        public static T Invoke<T>(Func<T> func)
        {
            var m = _marshal ?? throw new InvalidOperationException("UI dispatcher not initialized");
            if (IsUiThread) return func();

            T result = default!;
            ExceptionDispatchInfo? error = null;
            m.Invoke(new Action(() =>
            {
                try { result = func(); }
                catch (Exception ex) { error = ExceptionDispatchInfo.Capture(ex); }
            }));
            error?.Throw();
            return result;
        }

        /// <summary>Lets Mastercam process pending window messages (e.g. repaint) from inside a long command.</summary>
        public static void Pump()
        {
            if (IsUiThread) Application.DoEvents();
        }
    }
}
