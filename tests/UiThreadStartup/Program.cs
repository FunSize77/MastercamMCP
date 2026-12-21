using System;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using McamMcp;

// Run in a fresh process with dotnet run --project tests/UiThreadStartup.
// NET-Hook initializes the bridge before NetScripting sets the exception mode.
internal static class Program
{
    [STAThread]
    static void Main()
    {
        UiThread.Initialize();
        UiThread.Initialize();
        Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException, true);

        int ui = Environment.CurrentManagedThreadId;
        var worker = Task.Run(() => UiThread.Invoke(() => Environment.CurrentManagedThreadId));
        long deadline = Environment.TickCount64 + 5000;
        while (!worker.IsCompleted)
        {
            if (Environment.TickCount64 >= deadline)
                throw new TimeoutException("The native message pump did not dispatch the worker request.");
            UiThread.Pump();
            Thread.Sleep(1);
        }
        if (worker.GetAwaiter().GetResult() != ui)
            throw new InvalidOperationException("The callback ran on the wrong thread.");
        Console.WriteLine("PASS: late exception mode and worker-to-UI invocation");
    }
}
