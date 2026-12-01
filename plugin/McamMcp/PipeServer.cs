using System;
using System.IO;
using System.IO.Pipes;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace McamMcp
{
    /// <summary>
    /// Named-pipe server speaking newline-delimited JSON (one request per line, one response per line).
    /// Several clients may be connected at once; their commands are serialized by the UI thread.
    /// The pipe only accepts connections from the same Windows user (PipeOptions.CurrentUserOnly)
    /// and rejects remote clients.
    /// </summary>
    internal sealed class PipeServer : IDisposable
    {
        private const int MaxInstances = 4;
        private const int MaxLineChars = 64 * 1024 * 1024;
        private static readonly UTF8Encoding Utf8NoBom = new(false);

        private readonly string _name;
        private readonly Func<string, string> _handler;
        private readonly bool _exclusive;
        private readonly CancellationTokenSource _cts = new();
        private Task? _acceptLoop;
        private int _liveHandles;
        private volatile bool _ownsName;

        /// <param name="exclusive">
        /// Claim the name only if no other process serves it (FILE_FLAG_FIRST_PIPE_INSTANCE). Without this,
        /// a second Mastercam would add instances to the first one's pipe and clients would land in either
        /// process at random. While another process owns the name, the claim is retried every few seconds.
        /// </param>
        public PipeServer(string name, Func<string, string> handler, bool exclusive = false)
        {
            _name = name;
            _handler = handler;
            _exclusive = exclusive;
        }

        public string Name => _name;
        internal static string PipePath(string name) => @"\\.\pipe\" + name;
        public bool IsRunning => _acceptLoop is { IsCompleted: false } && !_cts.IsCancellationRequested;

        /// <summary>True while this process serves the pipe name (always true for non-exclusive servers once started).</summary>
        public bool OwnsName => _ownsName;

        public void Start() => _acceptLoop = Task.Run(() => AcceptLoopAsync(_cts.Token));

        private NamedPipeServerStream CreateInstance()
        {
            var options = PipeOptions.Asynchronous | PipeOptions.CurrentUserOnly;
            // The first handle of ours must be the first instance system-wide; later ones join our own pipe.
            if (_exclusive && Volatile.Read(ref _liveHandles) == 0) options |= PipeOptions.FirstPipeInstance;
            var pipe = new NamedPipeServerStream(_name, PipeDirection.InOut, MaxInstances, PipeTransmissionMode.Byte, options);
            Interlocked.Increment(ref _liveHandles);
            return pipe;
        }

        private void Release(NamedPipeServerStream pipe)
        {
            try { pipe.Dispose(); } catch { /* ignore */ }
            Interlocked.Decrement(ref _liveHandles);
        }

        private async Task AcceptLoopAsync(CancellationToken ct)
        {
            bool loggedBusy = false;
            while (!ct.IsCancellationRequested)
            {
                NamedPipeServerStream? pipe = null;
                try
                {
                    pipe = CreateInstance();
                    if (!_ownsName) { _ownsName = true; Log.Info($"Serving {PipePath(_name)}"); }
                    loggedBusy = false;
                    await pipe.WaitForConnectionAsync(ct).ConfigureAwait(false);
                    var connected = pipe;
                    pipe = null;
                    // Never fire-and-forget a Task that can fault: an unobserved Task exception reaches Mastercam's crash
                    // reporter when the GC finalizes it ("Mastercam has stopped working" while Mastercam keeps running).
                    _ = Task.Run(() => ServeClientAsync(connected, ct), ct).ContinueWith(
                        t => Log.Error("Pipe client task failed", t.Exception), TaskContinuationOptions.OnlyOnFaulted);
                }
                catch (OperationCanceledException)
                {
                    break;
                }
                catch (Exception ex) when (ex is UnauthorizedAccessException or IOException)
                {
                    // Another process owns the name (exclusive), or all our instances are busy.
                    if (Volatile.Read(ref _liveHandles) == 0 && _ownsName) _ownsName = false;
                    if (!loggedBusy)
                    {
                        Log.Warn(_exclusive && !_ownsName
                            ? $"{PipePath(_name)} is served by another Mastercam; this instance answers on its per-process pipe only (retrying)."
                            : $"Pipe accept failed: {ex.Message}");
                        loggedBusy = true;
                    }
                    try { await Task.Delay(_ownsName ? 1000 : 5000, ct).ConfigureAwait(false); } catch (OperationCanceledException) { break; }
                }
                catch (Exception ex)
                {
                    Log.Error("Pipe accept loop error", ex);
                    try { await Task.Delay(1000, ct).ConfigureAwait(false); } catch (OperationCanceledException) { break; }
                }
                finally
                {
                    if (pipe != null) Release(pipe);
                }
            }
            _ownsName = false;
        }

        private async Task ServeClientAsync(NamedPipeServerStream pipe, CancellationToken ct)
        {
            try
            {
            using (var reader = new StreamReader(pipe, Utf8NoBom, detectEncodingFromByteOrderMarks: false, bufferSize: 65536, leaveOpen: true))
            using (var writer = new StreamWriter(pipe, Utf8NoBom, bufferSize: 65536, leaveOpen: true) { AutoFlush = false, NewLine = "\n" })
            {
                try
                {
                    while (!ct.IsCancellationRequested && pipe.IsConnected)
                    {
                        string? line = await reader.ReadLineAsync(ct).ConfigureAwait(false);
                        if (line == null) break; // client closed
                        if (line.Length == 0) continue;

                        string response = line.Length > MaxLineChars
                            ? Protocol.ErrorResponse(null, "RequestTooLarge", "Request exceeds 64 MB")
                            : _handler(line);

                        await writer.WriteAsync(response.AsMemory(), ct).ConfigureAwait(false);
                        await writer.WriteAsync('\n').ConfigureAwait(false);
                        await writer.FlushAsync(ct).ConfigureAwait(false);
                    }
                }
                catch (OperationCanceledException) { }
                catch (IOException) { /* client vanished mid-request */ }
                catch (Exception ex)
                {
                    Log.Error("Pipe client error", ex);
                }
            }
            }
            // Disposing the writer flushes what is left of a reply; when the client hung up mid-reply (it timed out on a
            // long call) that flush throws IOException, outside the loop's handlers.
            catch (IOException) { }
            catch (ObjectDisposedException) { }
            catch (Exception ex) { Log.Error("Pipe client cleanup error", ex); }
            finally
            {
                Release(pipe);
            }
        }

        public void Dispose()
        {
            _cts.Cancel();
            try { _acceptLoop?.Wait(2000); } catch { /* ignore */ }
        }
    }
}
