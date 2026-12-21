# Testing the Mastercam MCP

Thanks for trying it. This guide takes about 30 minutes: install, one guided session on a simple part, and what to
send back. **Nothing it produces is proven: never run its NC code on a machine without your normal simulation and
prove-out.**

## 1. Before you start

* Windows with **Mastercam 2027** (Mill license; tested on Update 1).
* **Python 3.10 or newer** (python.org; tick "Add python.exe to PATH").
* An AI client that supports MCP, with any model that can call tools: Claude Desktop or Claude Code, Cursor, VS Code
  (Copilot agent mode), Windsurf, OpenAI Codex CLI, Gemini CLI, LM Studio, or your own harness. Tell us which client and
  model you used: results differ a lot between models.
* Work on copies of parts in a scratch folder, e.g. `C:\CAM\mcp-test`. The tools never replace a file unless asked, but
  keep your real jobs out of it anyway.

## 2. Install

**Easiest:** close Mastercam and tell an agent that can run commands on your PC (Claude Code, Cursor, Codex, ...):
*"Install the Mastercam MCP server from https://github.com/FunSize77/MastercamMCP"*. Approve the UAC prompt when it
asks, restart the agent, then go to step 4. To do it by hand:

1. Close Mastercam.
2. Unzip `mastercam-mcp-<version>.zip` anywhere.
3. In that folder, Shift + right-click > *Open PowerShell window here*, then:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install.ps1 -Startup -Client cursor
   ```

   Put your client(s) after `-Client`, separated by commas: `claude-desktop`, `claude-code`, `cursor`, `vscode`,
   `windsurf`, `codex`, `gemini`, `lmstudio`. The installer backs up each client's config file before adding the
   `mastercam` entry. For any other client, run `python -m mastercam_mcp --print-config` and paste the block into its
   MCP settings (or use `--http` for clients that connect to a URL; see the README).

   Approve the Windows UAC prompt: it copies the add-in into `C:\Program Files\mcam\chooks`. If Mastercam is installed
   elsewhere add `-MastercamDir "D:\...\mcam"`.
4. Start Mastercam, then check from PowerShell:

   ```powershell
   python -m mastercam_mcp --check
   ```

   It prints the bridge and Mastercam versions. If it says no bridge is listening, open **Add-Ins > MCP Bridge** in
   Mastercam once.
5. Restart your client. The `mastercam` server should be listed with its tools.

Optional settings, in the `env` of the `mastercam` entry in your client's config:

* `"MCAM_MCP_ALLOWED_DIRS": "C:\\CAM\\mcp-test"` limits file access to your test folder.
* `"MCAM_MCP_TOOLS": "core"` exposes about 25 tools instead of 54. Use it if your client limits the number of tools
  (Cursor has had a limit around 40) or with a small or local model, which picks better from a short list. Installing
  with `-Tools core` writes it for you.

## 3. First session

With Mastercam open and empty, ask the agent, one step at a time:

1. "Check that Mastercam is connected and tell me what is set up." (`mastercam_status`, `get_state`)
2. "Read the Mastercam MCP master guide." (`knowledge`)
3. "Open C:\CAM\mcp-test\<your part>.step and describe the part: size, faces, pockets, holes."
4. "Add a mill machine group with my default machine and stock from the solid."
5. "Plan the operations to machine the top side with Z0 at the top of the part. Show me the plan first."
6. After you agree: "Create the tools and toolpaths, regenerate, and show me a screenshot."
7. "Save as C:\CAM\mcp-test\test1.mcam, post to C:\CAM\mcp-test\nc, check the NC file and make a setup sheet."

Then look at the result in Mastercam yourself: Toolpaths Manager, Backplot / Verify, the NC file. Do not trust a
"regenerated successfully" from the agent alone: check depths, cutter side and lead-ins yourself.

Things worth trying after that:

* A part with tapped holes and a bolt circle ("spot, drill and tap the 1/4-20 holes").
* A second setup: "Create a plane for the back face with work offset G55 and a toolpath group SETUP 2".
* "Copy the finish contour into SETUP 2 and move it before the drill."
* `run_job` with your template `.mcam` and operation library.

## 4. What to report

For each problem, a short note with:

* The client and model you used.
* What you asked, and what the agent did (copy the tool calls / results from the client if you can).
* What Mastercam showed (a screenshot), and any `warning`, `mastercam_messages` or `post_errors` in the results.
* Versions: the output of `python -m mastercam_mcp --check`.
* The bridge log: `%LOCALAPPDATA%\McamMcp\bridge.log`.
* If it is safe to share: the `.mcam` and NC file. Do not send customer parts without permission.

Most useful: toolpaths that are wrong but look right (wrong depth, wrong side, missing passes, oversized lead-ins),
settings carried over from a previous operation, anything posted that a careful programmer would not post, and
anything that froze Mastercam.

## 5. Remove it

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 -Uninstall
```

This removes the add-in, the Python package and the startup setting. Remove the `mastercam` entry from your client's
configuration if you added one (the installer left a `.bak-<time>` copy of each file it changed).

## 6. Live test parts (for developers)

`tests/live/parts` in the repository holds example parts that drive a running Mastercam through the MCP and check
the results independently:

* 01–06 program mill parts: posted NC checked by a Z-map against the design, machine limits, edits, `run_job`.
* 07 Turned Shaft and 08 Dome and Pocket model a lathe part and a 3D part with the solid tools. The model and its stock
  are checked against the design numbers and an independent reference model.

With Mastercam open and the add-in loaded:

```
python "tests/live/parts/run_tests.py"            # every part
python "tests/live/parts/run_tests.py" 07 08      # some parts
```

Each part writes `results/` (a report, every tool call, screenshots). `tests/live/parts/RESULTS.md` has the last
run of each part.

## Startup regression test (Windows, .NET 10 SDK)

From a source checkout, run `dotnet run --project tests/UiThreadStartup` in a fresh process.
The test initializes the real UI dispatcher twice, then sets the Windows Forms thread exception mode
as NetScripting does. It also checks that a worker request runs on the original UI thread.
It needs neither Mastercam nor a license.

For a live smoke test, start Mastercam with the installed bridge, wait for the main window, and
check the bridge version with `mastercam_status`. Exercise `get_state` and `screenshot`, then
restart and repeat. Check the Mastercam event log for exception-mode and duplicate assembly errors.
