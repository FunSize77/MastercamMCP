# Plan

The detailed feature map, status and roadmap live in [docs/FEATURES.md](docs/FEATURES.md). This file tracks the
release plan.

## 1.0 (this branch)

Done and verified live on Mastercam 2027 Update 1:

- MCP server (stdio) with ~40 tools, a `program_part` prompt and the `run_job` workflow.
- NET-Hook bridge with per-process and shared pipes, multi-instance selection, UI-thread dispatch.
- Dialog watcher: Mastercam pop-ups are answered and returned as `mastercam_messages`, never hanging a call.
- Part inspection, extents, levels, geometry listing, screenshots.
- Machine groups, stock, output folder.
- Tool creation (22 types) and toolpath creation: facing, contour, pocket, drill/peck/tap/bore, with absolute
  linking, tool-matched H/D offsets, depth cuts, cutter comp, and a generic parameter get/set for everything else.
- Library operations import, regenerate, cycle time, post to NC, HTML and native setup sheets.
- Installer with elevation and hash verification; opt-in `execute_csharp`.

- Circle mill, helix bore, bolt circles, tool planes, coolant, tap threads (from programming a real hole-making part).
- rc2: chaining works in any plane and at any depth, with a known cutter side (see below); Save As never replaces a file
  by default; `mastercam_status` warns when the add-in and server are different releases.

Chaining facts worth keeping (measured live, not in the API docs):

- `ChainManager.ChainAll(view)` only sees curves at Z0 of that view; with no view it fails on branching wireframe.
- Chain direction is computed in the construction plane. Elsewhere it reads `Undefined`, cannot be set, and the cutter side
  is arbitrary.
- `ChainGeometry` also chains whatever is already selected and leaves its curves selected for the next call.
- A filtered chain array still links to the chains left out until `RelinkChains`.
- A one-curve closed chain (circle) always reads `CounterClockwise`; setting `Clockwise` reverses it.

A new operation copies the last operation of its own type in the machine group (cycle, cutter side and type, depth
cuts, heights, anything set through parameters); a new machine group or file starts clean. rc4 reads the machine's
defaults from operations constructed (never committed) where nothing of that type exists, or once per session from a
temporary machine group, and copies them onto each new operation. Building an operation in the temporary group and
committing it later corrupts the Toolpaths manager; the temporary group also moves the insert point to the top of the
toolpath group (the operation is moved to the end, which takes the insert point with it). With construction plane Front
and tool plane Top, `new PocketOperation()` throws, so defaults are read with both planes Top.

New-operation defaults that must be overwritten (measured in posted NC): pocket and facing leave .05 (1 mm) stock, pocket
stepover is a fixed .25 (10 mm), facing stepover/overlaps are sized for a 2" tool.

Remaining before 1.0 final:

- (done) Chaining test on the installed add-in: inch, and metric contours. Metric pocket checked at true scale.
- (done) rc3 installed: chaining and stock/stepover tests pass on the installed add-in, inch and metric.
- (done) Milled part end to end (face, rough, finish, drill) checked by an independent Z-map of the posted NC; it
  exposed the copied-settings bug (OD FINISH cut five depth passes), fixed in rc4.
- (done) rc4 installed: no settings copied for any of the six create_* types; milled part Z-map passes with OD FINISH
  in one pass; chaining and stock/stepover tests pass. The existing-file path (temporary group) was verified side-loaded.
- (explained) The generic Fanuc post's tool table prints "Z STOCK TO LEAVE - .05" for facing: it reads NCI parameter
  10068, which facing does not drive (floor stock .02 or 0 both print .05; the cut is at the asked depth). Post
  comment only; noted in `knowledge posting`.
- (done) Release packaging: `scripts\make-release.ps1` builds `dist\mastercam-mcp-<version>.zip` (prebuilt add-in,
  wheel, `install.ps1` that needs no .NET SDK, with `-Startup`, `-ClaudeDesktop`, `-ClaudeCode`, `-Uninstall`).
  Installed from the zip on a clean stop/start of a test instance; bridge 1.0.0 and the server from the wheel verified
  over a real stdio MCP session. The Claude Desktop config merge was tested on a scratch copy under Windows
  PowerShell 5.1.
- (done) Tester guide: docs/TESTING.md.
- (done) 1.0 additions, all verified live on the installed add-in: `get_state`, `create_geometry` / `delete_geometry`
  / `set_level`, planes and work offsets (`list_planes`, `create_plane`, `update_plane`, `set_planes`), toolpath
  groups (`create_toolpath_group`, `set_active_group`), `move_operations` / `copy_operations`, `operation_stats`,
  `export_file`, `check_nc_file`, `knowledge`; `execute_csharp` gated in the add-in as well.

Plane and operation facts measured for these (also in `knowledge gotchas`):

- A new `MCView` keeps origin, matrix, name and work offset only when they are set after a first empty `Commit()`.
  Re-committing a view with its own name renames it "NETHOOK VIEW [n]".
- `MoveOperation(op, group)` and moving after an operation of another group report success and change nothing (even
  after save/reopen); `CopyOperation(op, group)` works, so a group move is copy + delete (new id). Copies come out dirty.
- `FileManager.SaveAs` exports by extension (STEP, x_t, x_b, sat, stl, dxf verified by file headers) and leaves the
  current file name alone; IGES blocks on an options dialog.
- `post_operations also_nci` does not leave an .nci in the output folder (not investigated).

## 1.0.1: any client, any model

- Not tied to one vendor: `--configure <clients>` / `--print-config` (Claude Desktop, Claude Code, Cursor, VS Code,
  Windsurf, Codex, Gemini CLI, LM Studio; each file backed up), `install.ps1 -Client`, `--http` (streamable HTTP on
  127.0.0.1:8765/mcp), tool profiles (`MCAM_MCP_TOOLS` / `--tools`: `core` ~24 tools, or groups), start-here hints in
  `mastercam_status` / `get_state`, and `examples/ollama_agent.py`.
- Verified: HTTP client session; generated configs for every client in a scratch home (Codex's own `codex mcp list`
  parses its TOML); a local 4B Gemma model (Ollama) answered from tool results and built a contour end to end.
  Not run yet: Codex / Cursor / VS Code against a live model (the Codex command line works; it needs a signed-in account).
- Found by checking the local model's contour: new contours got fixed 0.5 lead-in/out lines and 0.5 arcs whatever the
  tool (a 0.25 endmill swung 1" outside the part). Fixed in 1.0.2: 100% of the tool, `lead` to change, verified live.

## 1.0.2: security and public release prep

- HTTP mode rejects foreign Host headers (DNS rebinding) and browser origins (421 / 403 verified live).
- File tools only touch their own types: `read_nc_file` / `check_nc_file` read NC extensions only (they could read any
  file before), Save As `.mcam`, screenshots `.png`, exports their CAD types.
- LICENSE (MIT), SECURITY.md, trademark notice; stale prototype PRs (#5-#7) closed and old branches deleted.

## Next: verification (before more toolpath types)

The API has no Verify / Simulator / Machine Simulation calls (only their ribbon buttons), so checks come in layers:

1. Independent material removal from the posted NC (dexel / Z-map), compared with the part exported to STL: gouges,
   material left, rapids through stock, holder clearance. 3-axis and 3+2 first.
2. Machine travel limits read from the machine definition.
3. CIMCO Edit (its MCP is on this PC) as a second opinion: solid / machine simulation, collision and limit checks.
4. Mastercam Verify / Simulator through the ribbon + dialog layer, with screenshots and its collision report.

Multiaxis, lathe, mill-turn, wire: the API only constructs 2D mill operations. The rest is reachable by operation
library import, parameter editing, and the ribbon + dialog layer, but needs a licensed seat to build and test.

## After 1.0 (see FEATURES.md)

1. Universal `run_command` / dialog layer, so any ribbon command is reachable.
2. More toolpaths: 2D dynamic / HST, 3D (optirough, scallop, waterline), multiaxis, lathe.
3. Simulation and verification (collision, stock compare) with results returned to the agent.
4. Machine and control definition building; post-processor editing and testing.
5. Blueprint → SolidWorks → Mastercam pipeline using the SolidWorks MCP.
