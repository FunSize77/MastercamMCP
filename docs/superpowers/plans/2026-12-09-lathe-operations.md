# Lathe Operations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Create, regenerate and check the seven common lathe operations (face, rough, finish, drill, groove, thread,
cutoff) through the MCP, from an empty lathe file, with lathe library tools and lathe stock.

**Architecture:** A new C++/CLI bridge DLL (`McamMcp.Lathe.dll`) holds all Mastercam C++ SDK work, in native files
compiled without `/clr`, behind one managed facade class. The C# add-in calls the facade from a new
`LatheCommands.cs`. That file handles arguments, diameter-to-radius conversion, tool lookup and result checks. The
Python server adds one tool per operation, following the `create_contour` pattern.

**Tech Stack:** C++20 / C++/CLI (`CLRSupport=NetCore`, `net10.0`), MSVC v145 with MFC, Mastercam 2027 SDK; C# .NET 10
NET-Hook add-in; Python MCP server (pytest unit tests with `FakeMastercam`); live tests under `tests/live/parts`.

**Spec:** [docs/superpowers/specs/2026-12-09-lathe-operations-design.md](../specs/2026-12-09-lathe-operations-design.md)

## Global Constraints

- No Mastercam SDK source in the repo, the release package or the public snapshot. Only our own code, compiled
  against an installed SDK.
- No shop-specific content. Every optional argument falls back to Mastercam's default for that operation type.
- No driving the Mastercam UI (clicks, keystrokes) to build operations.
- No silent partial success: an op that regenerates to an empty toolpath is an error, not "done".
- No hard-coded Shared-folder paths. Get the folder from Mastercam (`APP_DIR_SHARED`). No user paths, emails or
  network shares in code, docs or test results.
- Repo docs never name third-party software.
- Lathe arguments are **diameters** (X) and **Z** along the spindle axis, in part units. Mastercam stores radius: the
  C# layer converts.
- A failed op is **kept** and its id returned, with Mastercam's message, as the 2D tools do.
- A build without the SDK still produces a working add-in. The lathe tools then answer `LatheNotInstalled`.
- Every live experiment starts from a fresh copy of the file.
- Work on branch `feature/lathe-ops` (from `release/v1.0-rc`). Commit per task. Push or publish only when the user asks.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Mastercam instances: only act on ones this session launched. Never minimized. Close crash reporters and error
  dialogs from them. Before any UAC prompt, stop and wait for the user to confirm they are at the PC.

## Review Focus

1. **A chain given in the "wrong" direction.** Rough and finish auto-orient the chain to start at the face end; the
   caller must never get an empty toolpath for that reason. Test: Task 7 creates a rough from a chain whose first
   entity is at the chuck end, and expects a regenerated, non-empty op.
2. **A lathe tool asked for while the file is open under Mastercam Design** (no Lathe license), or while the active
   machine group is a mill group. Expected: a clear `NotLathe` error before anything is created, with no empty op left
   behind. Test: Task 6 calls `create_lathe_face` in a mill group.
3. **A library tool whose number is already used by a different tool in the part.** Expected: the next free number
   is used and reported, and the existing tool is untouched. Test: Task 4 adds the same library tool twice with
   different names.
4. **A metric part.** Expected: diameters and Z are taken in mm, and the default library is the metric one. Test:
   Task 3 unit-tests `default_lathe_library` by units, and Task 13's live run does one metric face with
   `tool={"number": 1}` and no library.

Note on the spec: it says the add-in "references `McamMcp.Lathe.vcxproj`". `dotnet build` cannot build C++/CLI
projects, so the plan builds the bridge with MSBuild first and references the built DLL, conditioned on it existing.
The outcome is the same.
5. **Entity ids that are not curves in the lathe plane** (a solid, a point, a curve off Y0). Expected: `ArgumentError`
   naming the bad ids, with no op created. Test: Task 7 passes a solid's id.

---

## File Structure

| File | Responsibility |
|---|---|
| `plugin/McamMcp.Lathe/McamMcp.Lathe.vcxproj` | C++/CLI project; SDK paths from `$(MastercamSdkDir)` (default `$(MastercamDir)\sdk`) |
| `plugin/McamMcp.Lathe/pch.h`, `pch.cpp` | Native precompiled header (MFC + SDK includes), no `/clr` |
| `plugin/McamMcp.Lathe/Native.h` | Plain C++ declarations shared by the native files and the facade (no SDK types) |
| `plugin/McamMcp.Lathe/NativeOps.cpp` | List, delete, create, rewrite, regenerate, NCI size (no `/clr`) |
| `plugin/McamMcp.Lathe/NativeGeometry.cpp` | Toolpath points and chains, chain orientation (no `/clr`) |
| `plugin/McamMcp.Lathe/NativeParams.cpp` | Per-op parameter setters on `prm_lface`, `prm_lrgh`, `prm_lfin`, `prm_lgrv`, drill, thread and cutoff (no `/clr`) |
| `plugin/McamMcp.Lathe/NativeSetup.cpp` | Library tools into the part, lathe stock and chuck (no `/clr`) |
| `plugin/McamMcp.Lathe/Lathe.cpp` | The managed facade (`/clr:netcore`), the only managed file |
| `plugin/McamMcp/LatheBridge.cs` | Loads and calls the facade; `Available`; maps `LatheException` to `CommandException` |
| `plugin/McamMcp/Commands/LatheCommands.cs` | Pipe commands `create_lathe_*`, `set_lathe_stock`, `add_lathe_tool` |
| `plugin/McamMcp/Commands/OperationCommands.cs` | `delete_operations` falls back to the bridge for lathe ops |
| `mastercam_mcp/tooldb.py` | Also reads lathe tools |
| `mastercam_mcp/server.py` | New tools and the `lathe` tool group |
| `tests/unit/fakes.py`, `tests/unit/test_server.py`, `tests/unit/test_lathe.py` | Unit tests |
| `tests/live/parts/07 Turned Shaft/test_07_turned_shaft.py` | Parity stage on the template, from-scratch stage |
| `scripts/install-plugin.ps1`, `scripts/make-release.ps1` | Build the bridge with MSBuild, copy it and `Ijwhost.dll` |

---

### Task 1: Bridge skeleton, build wiring and the load test (de-risk gate)

**Files:**
- Create: `plugin/McamMcp.Lathe/McamMcp.Lathe.vcxproj`, `pch.h`, `pch.cpp`, `Native.h`, `NativeOps.cpp`, `Lathe.cpp`
- Create: `plugin/McamMcp/LatheBridge.cs`
- Modify: `plugin/McamMcp/McamMcp.csproj`, `plugin/McamMcp/Commands/PartCommands.cs` (`part_info`), `scripts/install-plugin.ps1`
- Modify: `.gitignore` (`plugin/McamMcp.Lathe/x64/`, `*.vcxproj.user`)

**Interfaces:**
- Produces (C++/CLI, namespace `McamMcp::Lathe`):
  - `public value struct LatheOpInfo { int Id; int OpCode; System::String^ Comment; int ToolNumber; bool Dirty; }`
  - `public ref class LatheException : System::Exception { property System::String^ Code; }`. Codes are
    `NotFound`, `CreateFailed`, `GeometryFailed`, `RegenFailed`, `EmptyToolpath`, `ToolFailed`, `StockFailed` and
    `SdkError`.
  - `public ref class Lathe abstract sealed { static System::String^ Version(); static array<LatheOpInfo>^ ListOperations(); }`
- Produces (C#): `static class LatheBridge { bool Available; string? LoadError; T Call<T>(Func<T> f) }`. `Call`
  throws `CommandException("Lathe operation support is not installed ...", "LatheNotInstalled")` when unavailable,
  and maps `LatheException` to `CommandException(message, Code)`.
- Produces: `part_info` gains `"lathe_support": {"available": bool, "version": str | null, "error": str | null}`.

- [ ] **Step 1: Create the project.** Start from the spike's settings (`C:\Users\CNC\Dev\lathe-spike\LatheSpike.vcxproj`,
  outside the repo; read it, don't copy SDK content):
  - DynamicLibrary, `UseOfMfc=Dynamic`, Unicode, v145, `stdcpp20`, `/Zc:__cplusplus /bigobj`, `_AFXEXT`.
  - Include every `$(MastercamSdkDir)interfaces\*` folder. Link `Mastercam, MCCore, MCCoreBase, MCLathe, MCMill,
    MCTool, TlCore, SysTypes, Database, MCGuiBase` from `$(MastercamSdkDir)x64\release`.
  - Project-level `CLRSupport=NetCore` and `TargetFramework=net10.0`. Per file, `CompileAsManaged=false` and the
    native PCH on every file except `Lathe.cpp`, which gets `/clr:netcore` and no PCH.
- [ ] **Step 2: Implement** `ListOperations()` in `NativeOps.cpp` (walk `TpMainOpMgr.GetMainOpList()` as in the
  spike's `SpikeList`) and the facade in `Lathe.cpp`. `Version()` returns the add-in version string `1.3.0`.
- [ ] **Step 3: Build.** Run: `& (vswhere -latest -find MSBuild\**\Bin\MSBuild.exe) plugin\McamMcp.Lathe\McamMcp.Lathe.vcxproj -p:Configuration=Release -p:Platform=x64`.
  Expected: `McamMcp.Lathe.dll` and `Ijwhost.dll` in `plugin\McamMcp.Lathe\x64\Release\`, 0 errors.
- [ ] **Step 4: Wire the add-in.**
  - In `McamMcp.csproj`, add a `Reference` to that DLL (`Private=true`) plus `DefineConstants` `LATHE_BRIDGE`, both
    conditioned on the DLL existing, and copy `Ijwhost.dll` to the output.
  - `LatheBridge.cs` compiles under `#if LATHE_BRIDGE`. Its facade calls sit in `[MethodImpl(NoInlining)]` methods
    inside a try/catch for `FileNotFoundException`/`BadImageFormatException`, which sets `LoadError`.
  - Run `dotnet build plugin\McamMcp -c Release` once with the DLL present and once with it renamed away. Expected:
    both builds succeed.
- [ ] **Step 5: Installer.** In `install-plugin.ps1`, before the add-in build, build the bridge with MSBuild (found via
  `vswhere`) when the SDK folder exists, and otherwise warn `Lathe support skipped: Mastercam SDK not found`. Copy
  `McamMcp.Lathe.dll` and `Ijwhost.dll` next to `McamMcp.dll`, and remove both on `-Uninstall`.
- [ ] **Step 6: Live load test.** Close Mastercam instances this session launched. Install. Wait for the user before
  any UAC prompt. Launch Mastercam (`MCAM_MCP_ALLOW_SCRIPTS=1`), open a fresh copy of
  `tests/live/parts/07 Turned Shaft/template/07 Turned Shaft template.mcam`, and call `get_part_info`.
  Expected: `lathe_support.available == true`, and a `execute_csharp` call of `LatheBridge` listing shows the 7
  template ops with opcodes 66, 60, 61, 64, 68, 63, 67.
- [ ] **Step 7: Gate.** If the bridge does not load in Mastercam's process, stop. Report the load error to the user
  and propose the fallback (a native DLL plus P/Invoke behind the same `LatheBridge` surface). Continue only on their
  answer.
- [ ] **Step 8: Commit** `Add the C++/CLI lathe bridge skeleton and build wiring`.

### Task 2: Delete lathe operations

**Files:** Modify `NativeOps.cpp`, `Native.h`, `Lathe.cpp`, `plugin/McamMcp/Commands/OperationCommands.cs:333-345`, `tests/unit/fakes.py`, `tests/unit/test_server.py`

**Interfaces:**
- Produces: `static bool Lathe::DeleteOperation(int id)` (`OPMGR_DELETE`; false if no such op).
- `delete_operations` result unchanged: `{"deleted": [ids]}`.

- [ ] **Step 1: Implement.** In `DeleteOperations`, for an id where `SearchManager.GetOperation(id)` is null but the id
  is in `LatheBridge` `ListOperations`, call `DeleteOperation`. Then refresh the operations manager.
- [ ] **Step 2: Build, install, live check** on a fresh copy of the 07 template: `delete_operations ids=[<CUTOFF id>]`.
  Expected: `{"deleted": [id]}`, and `list_operations` shows 6 ops.
- [ ] **Step 3: Commit** `delete_operations deletes lathe operations`.

### Task 3: Read lathe tool libraries

**Files:** Modify `mastercam_mcp/tooldb.py`, `mastercam_mcp/server.py` (`list_library_tools`); Test `tests/unit/test_lathe.py`

**Interfaces:**
- Produces: `tooldb.read_tools(path)` also returns lathe tools, as dicts:
  `{"number", "name", "kind": "turning"|"boring"|"groove"|"thread"|"drill", "hand": "right"|"left", "insert_shape": str|None, "nose_radius": float|None, "width": float|None, "diameter": float|None, "metric": bool}`.
- Produces: `tooldb.default_lathe_library(shared_dir: Path, metric: bool) -> Path`, which returns
  `<shared>/lathe/Tools/Lathe_Inch.tooldb` or `lathe_mm.tooldb`, matched case-insensitively.
- Schema (from Mastercam 2027's `Lathe_Inch.tooldb`): `TlTool(ID, ToolNumber)` joins `TlToolLathe(ID, HolderID,
  InsertID)`. `TlHolderLathe(ID, AnsiShapeCode, LeftHandTool)` and `TlAssemblyItem(ID, Name, IsMetric)` add the rest.
  The kind is whichever of `TlHolderLatheTurning`, `TlHolderLatheBoring`, `TlHolderLatheGrooving`,
  `TlHolderLatheThreading` and `TlHolderLatheDrill` holds `HolderID`. Insert sizes come from `TlInsertTurningBoring`,
  `TlInsertGrooving`, `TlInsertThreading` and `TlInsertLatheDrill`; read their columns from the shipped library.

- [ ] **Step 1: Write the failing tests** in `tests/unit/test_lathe.py`:
  - `test_tooldb_reads_lathe_tools`: build a minimal SQLite with one turning tool (number 1, right hand, shape `76`)
    and one groove tool (number 41, width .125). Assert
    `[(t["number"], t["kind"], t["hand"]) for t in read_tools(db)] == [(1, "turning", "right"), (41, "groove", "right")]`
    and that the groove tool's `width == .125`.
  - `test_tooldb_mill_library_unchanged`: the existing mill fixture still returns the same rows.
  - `test_default_lathe_library_by_units`: in a tmp shared dir with both files, `metric=False` returns
    `Lathe_Inch.tooldb` and `metric=True` returns `lathe_mm.tooldb`.
- [ ] **Step 2: Run** `pytest tests/unit/test_lathe.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** a second query in `tooldb.py` for lathe tools, merged with the mill rows by number.
- [ ] **Step 4: Run** `pytest tests/unit -q`. Expected: all pass. Then a manual check against the shipped
  `Lathe_Inch.tooldb` in Mastercam's Shared folder: 76 lathe tools, tool 1 `OD ROUGH RIGHT - 80 DEG.`.
- [ ] **Step 5: Commit** `list_library_tools reads lathe tool libraries`.

### Task 4: Lathe tools into the part

**Files:** Create `NativeSetup.cpp`; Modify `Native.h`, `Lathe.cpp`; Create `plugin/McamMcp/Commands/LatheCommands.cs`; Modify `mastercam_mcp/server.py`, `tests/unit/fakes.py`, `tests/unit/test_lathe.py`

**Interfaces:**
- Produces: `static int Lathe::AddLibraryTool(System::String^ libraryPath, int libraryNumber, System::String^ name, int partNumber)`.
  It finds the tool by number (or by name when `libraryNumber <= 0`), copies it into the part as `partNumber` (or the
  next free number when `partNumber <= 0` or taken by a different tool), and returns the number used. It throws
  `ToolFailed` if the tool isn't found.
- Produces (C#): `static int LatheCommands.ResolveTool(JsonElement tool)` for the shared `tool` argument
  (`{"number"}` = in the part; `{"library"?, "number"|"name", "as"?}` = from a library). The default library comes
  from Mastercam's Shared folder and the part's units.
- Produces pipe command and MCP tool `add_lathe_tool(library?, number?, name?, as_number?)`, which returns
  `{"number", "name", "kind", "renumbered": bool}`.

- [ ] **Step 1: Spike** (throwaway, fresh copy of the 07 template, a new spike DLL name). Find how a lathe library
  tool is copied into the part: the SDK tool system `Cnc::Tool::GetToolSystem()`, or the .NET tool API if it accepts
  lathe tools. Record the finding in the memory note `mastercam-sdk-resources.md`. If neither works, stop and report
  to the user.
- [ ] **Step 2: Write the failing unit tests** (fake): `test_add_lathe_tool_forwards_args` (args reach the fake
  unchanged; unset ones are not sent) and `test_add_lathe_tool_needs_number_or_name` (neither given → tool error).
- [ ] **Step 3: Implement** the native function, the facade, `ResolveTool`, the command and the server tool. Add
  `add_lathe_tool` to a new `TOOL_GROUPS["lathe"]`.
- [ ] **Step 4: Run** `pytest tests/unit -q`. Expected: pass. Then a live check on a fresh lathe file:
  - `add_lathe_tool number=1` → 1.
  - Again with `name="OD FINISH RIGHT - 35 DEG."` and `as_number=1` → `renumbered: true`, a different number, and
    tool 1 unchanged in `list_tools` (Review Focus 3).
- [ ] **Step 5: Commit** `add_lathe_tool: lathe library tools into the part`.

### Task 5: Lathe stock

**Files:** Modify `NativeSetup.cpp`, `Native.h`, `Lathe.cpp`, `LatheCommands.cs`, `server.py`, `fakes.py`, `test_lathe.py`

**Interfaces:**
- Produces: `public value struct LatheStock { double OuterRadius; double InnerRadius; double ZFace; double Length; int SolidId; double ChuckGrip; double ChuckRadius; }`
  (`SolidId > 0` means stock from that revolved solid; `ChuckGrip <= 0` means no chuck) and
  `static void Lathe::SetStock(LatheStock s)`.
- Produces MCP tool `set_lathe_stock(od, length, z_face=0, id=0, solid_id=None, chuck=None)`, where `chuck` is
  `{"grip_length", "diameter"}`. It returns what `get_part_info` reports for the stock.

- [ ] **Step 1: Spike** in a fresh lathe file: how the machine group's lathe stock (cylinder; from a solid) and chuck
  are set through the SDK. Check against the 07 template's stock setup. If it cannot be done, stop and report to the
  user.
- [ ] **Step 2: Write the failing unit tests:** `test_set_lathe_stock_converts_diameters` (the fake receives `od`
  unchanged; the server rejects `od <= 0` and `id >= od`).
- [ ] **Step 3: Implement.** C# converts diameters to radii.
- [ ] **Step 4: Live check** on a fresh lathe file: `set_lathe_stock od=2 length=3.55 z_face=.05`, then a screenshot
  shows the stock. Regenerating a copied template face op on it gives a non-empty toolpath.
- [ ] **Step 5: Commit** `set_lathe_stock`.

### Task 6: The create pipeline and `create_lathe_face`

**Files:** Modify `NativeOps.cpp`, Create `NativeGeometry.cpp`, `NativeParams.cpp`; Modify `Native.h`, `Lathe.cpp`, `LatheCommands.cs`, `server.py`, `fakes.py`, `test_lathe.py`, `tests/live/parts/07 Turned Shaft/test_07_turned_shaft.py`

**Interfaces:**
- Produces (facade):
  - `public value struct OpCommon { int ToolNumber; System::String^ Name; double Css; double Rpm; double MaxRpm; double FeedPerRev; int Coolant; }`.
    Zero or null means "keep Mastercam's default". Coolant: 0 = default, 1 = off, 2 = flood, 3 = mist, 4 = thru.
  - `static int Lathe::CreateOperation(int opCode, OpCommon c)` does init-add, the tool and holder, the lathe planes
    and WCS from the active machine group, the comment, then rewrite and dirty. It returns the op id. It throws
    `NotLathe` when the active group is not lathe.
  - `static void Lathe::SetPoints(int opId, array<double>^ radiusZ)` stores flat `[r1, z1, r2, z2, ...]` as
    `TP_PT_PT` entities.
  - `public value struct FaceParams { double ZFinish; double RoughStep; double FinishStock; }` and
    `static void Lathe::SetFaceParams(int opId, FaceParams p)`.
  - `public value struct RegenResult { bool Ok; int NciMoves; System::String^ Message; }` and
    `static RegenResult Lathe::Regenerate(int opId)` (`OPMGR_NCI_REGEN`; `NciMoves` = the op's NCI motion count).
- Produces (C#): `static Result LatheCommands.Finish(int opId, string kind)`.
  - Dirty earlier ops are regenerated first, through the existing regenerate path.
  - Then the op is regenerated and its result read: `regenerated`, `nci_moves`, `cycle_time`, and Mastercam's
    messages from `DialogWatcher`.
  - It throws `CommandException(..., "EmptyToolpath")` with the op id in the message when `NciMoves == 0`, and
    `RegenFailed` when not ok. The op is kept either way.
- Produces MCP tool `create_lathe_face(tool, z=0, from_diameter=None, to_diameter=0, rough_step=None, finish_stock=None, spindle=None, feed=None, coolant=None, name=None)`.
  It is added to the `lathe` group, which also gets the later `create_lathe_*` tools.
- Shared server types in `server.py`:
  - `LatheToolArg`: dict, required, described as in the spec.
  - `SpindleArg`: `{"css"|"rpm", "max_rpm"}`.
  - `LatheFeed`: float > 0, per rev.

- [ ] **Step 1: Write the failing unit tests:**
  - `test_create_lathe_face_forwards_args`: `tool={"number": 1}, z=0, from_diameter=2.1` reach the fake. Unset
    optionals are not sent.
  - `test_lathe_tool_arg_required`: no `tool` → error.
  - `test_spindle_arg_one_of_css_rpm`: both `css` and `rpm` → error.
- [ ] **Step 2: Run** `pytest tests/unit/test_lathe.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the facade functions (the spike's `SpikeAddFace` and `SpikeAddPts` show the recipe), the
  pipe command, `Finish` and the server tool.
  - Before `CreateOperation`, the command checks `license_level` contains "Lathe" and that the active group is a lathe
    group, and throws `NotLathe` otherwise (Review Focus 2).
  - `from_diameter` defaults to the stock OD plus Mastercam's face overcut. Leave it unset so Mastercam computes it.
- [ ] **Step 4: Run** `pytest tests/unit -q`. Expected: pass.
- [ ] **Step 5: Add the live parity stage** `create_on_template(mcp, rep)` to test 07:
  - Open a fresh copy of the template, then `create_lathe_face` with the template FACE's tool and Mastercam defaults.
  - Post it. The program body matches the template FACE's section apart from the op comment and the overcut lines the
    spike saw differ. Write the check to name those lines.
  - Also check that `create_lathe_face` in a mill machine group fails with `NotLathe` and adds no op.
- [ ] **Step 6: Run** `python "tests/live/parts/run_tests.py" 07`. Expected: the new checks pass, and the existing ones
  are unchanged.
- [ ] **Step 7: Commit** `create_lathe_face and the lathe create pipeline`.

### Task 7: `create_lathe_rough` and `create_lathe_finish`

**Files:** Modify `NativeGeometry.cpp`, `NativeParams.cpp`, `Native.h`, `Lathe.cpp`, `LatheCommands.cs`, `server.py`, `fakes.py`, `test_lathe.py`, test 07

**Interfaces:**
- Produces: `static void Lathe::AttachChain(int opId, array<int>^ entityIds, double startRadius, double startZ)`.
  - It chains the entities as one open chain (TEMP2 bits + `chain_all_selected`, as in the spike) and reverses it if
    its start is not the endpoint nearest `(startRadius, startZ)`.
  - It throws `GeometryFailed` naming any ids that are not curves lying in the lathe plane (Review Focus 5), or that
    don't make one chain. The op is then deleted, so nothing is left behind.
- Produces: `public value struct RoughParams { int Side; double DepthOfCut; double StockX; double StockZ; }` and
  `public value struct FinishParams { int Side; int Passes; double StockX; double StockZ; int Comp; }`, with setters
  `SetRoughParams` and `SetFinishParams`.
  - `Side`: 0 = default, 1 = OD, 2 = ID. `Comp`: 0 = default, 1 = computer, 2 = control, 3 = wear.
  - Because `AttachChain` validates before attaching, `LatheCommands` creates the op only after the ids are checked.
- Produces MCP tools `create_lathe_rough(tool, chain, start="face", side="od", depth_of_cut, stock_x, stock_z, ...)`
  and `create_lathe_finish(tool, chain, start="face", side="od", passes, stock_x, stock_z, comp, ...)`.
  - `chain` is `{"entity_ids": [...]}`.
  - `start` is `"face"` (the end with the greatest Z), `"chuck"` (the least Z) or `[diameter, z]`.
- Common args (`spindle`, `feed`, `coolant`, `name`) as in Task 6.

- [ ] **Step 1: Write the failing unit tests:**
  - `test_create_lathe_rough_forwards_chain_and_start`.
  - `test_lathe_start_point_is_diameter_z`: `start=[1.5, -1]` is sent as given; the C# side converts it.
  - `test_chain_required_for_rough_and_finish`.
- [ ] **Step 2: Run, fail. Implement. Run** `pytest tests/unit -q`. Expected: pass.
- [ ] **Step 3: Extend the live parity stage:**
  - Rough on the template profile with defaults and the template ROUGH OD's tool. The NC matches ROUGH OD's section.
  - Finish likewise against FINISH OD.
  - A rough whose `chain.entity_ids` are listed chuck end first still regenerates non-empty (Review Focus 1).
  - A rough given a solid's id fails `GeometryFailed` and adds no op.
- [ ] **Step 4: Run** test 07 live. Expected: pass.
- [ ] **Step 5: Commit** `create_lathe_rough and create_lathe_finish`.

### Task 8: `create_lathe_groove`

**Files:** as Task 7

**Interfaces:**
- Produces: `public value struct GrooveParams { int Side; double RoughStep; int Finish; double StockX; double StockZ; }`
  with `Finish` -1 = default, 0 = off, 1 = on, and `SetGrooveParams`.
  - The op code is `TP_LPLUNGE_ROUGH` (68), not `TP_LGROOVE` (62).
  - The shape stays chain mode (`shape.type = 3`).
  - Side: 1 = OD, 2 = ID, 3 = face.
- Produces MCP tool `create_lathe_groove(tool, chain, side="od", rough_step, finish, stock_x, stock_z, ...)`.

- [ ] **Step 1: Write the failing unit test** `test_create_lathe_groove_forwards_args`, then **run** it. Expected: FAIL.
- [ ] **Step 2: Implement. Run** the unit tests. Expected: pass.
- [ ] **Step 3: Live parity:** a groove on the template's groove chain, defaults and the template GROOVE's tool. The
  NC matches GROOVE's section. A second groove with the chain reversed also regenerates.
- [ ] **Step 4: Commit** `create_lathe_groove`.

### Task 9: `create_lathe_drill`

**Files:** as Task 7

**Interfaces:**
- Produces: `public value struct DrillParams { double StartZ; double Depth; int DepthAtTip; int Cycle; double Peck; double Dwell; }`
  (Cycle: 0 = default, 1 = drill, 2 = peck, 3 = chip_break, 4 = tap) and `SetDrillParams`.
- Produces MCP tool `create_lathe_drill(tool, depth, depth_at="tip"|"full_diameter", cycle, peck, dwell, start_z=0, ...)`.

- [ ] **Step 1: Spike** (fresh template copy): what geometry the drill op stores (points? none?). Compare `SpikeTpEnts`
  output for the template DRILL. Record it in the memory note.
- [ ] **Step 2: Write the failing unit test** `test_create_lathe_drill_forwards_args`, then implement and run.
  Expected: pass.
- [ ] **Step 3: Live:** the drill posts on X0, its depth is Z-.8627 with `depth=-.75, depth_at="full_diameter"`, and
  with `cycle="peck"` it pecks, using the same checks test 07 already applies to the template DRILL.
- [ ] **Step 4: Commit** `create_lathe_drill`.

### Task 10: `create_lathe_thread`

**Files:** as Task 7

**Interfaces:**
- Produces: `public value struct ThreadParams { int Side; double StartZ; double EndZ; double MajorRadius; double MinorRadius; double Lead; int Canned; double FirstCut; int Passes; int SpringPasses; }`
  and `SetThreadParams`. `Lead` is in part units; the server turns `tpi` into `1/tpi`.
- Produces MCP tool `create_lathe_thread(tool, start_z, end_z, major_diameter, minor_diameter=None, depth=None, pitch=None, tpi=None, side="od", cycle="canned"|"longhand", first_cut, passes, spring_passes, ...)`.
  Exactly one of `pitch`/`tpi` is required, and exactly one of `minor_diameter`/`depth`.

- [ ] **Step 1: Spike** the thread op's geometry and parameters on the template THREAD. Record them.
- [ ] **Step 2: Write the failing unit tests:**
  - `test_thread_pitch_xor_tpi`.
  - `test_thread_minor_xor_depth`.
  - `test_thread_tpi_becomes_lead`: `tpi=20` is sent as `pitch=.05`.

  Implement, then run. Expected: pass.
- [ ] **Step 3: Live:** reproduce the template THREAD's values. The NC has the same G76 lines as the template.
- [ ] **Step 4: Commit** `create_lathe_thread`.

### Task 11: `create_lathe_cutoff`

**Files:** as Task 7

**Interfaces:**
- Produces: `public value struct CutoffParams { double Z; double FromRadius; double ToRadius; }` and `SetCutoffParams`.
  The geometry is one point, from the spike.
- Produces MCP tool `create_lathe_cutoff(tool, z, from_diameter=None, to_diameter=0, ...)`.

- [ ] **Step 1: Spike** the cutoff op's geometry on the template CUTOFF. Record it.
- [ ] **Step 2: Write the failing unit test** `test_create_lathe_cutoff_forwards_args`, then implement and run.
  Expected: pass.
- [ ] **Step 3: Live:** reproduce the template CUTOFF at Z-2.75. The NC section matches.
- [ ] **Step 4: Commit** `create_lathe_cutoff`.

### Task 12: Shared-argument and error-path hardening

**Files:** `LatheCommands.cs`, `test_lathe.py`

- [ ] **Step 1: Write the failing unit tests** (fake raises the add-in errors):
  - `test_lathe_errors_become_tool_errors`: `NotLathe`, `EmptyToolpath` and `LatheNotInstalled` each surface as a
    tool error containing the code and, for `EmptyToolpath`, the op id.
  (The metric default library is resolved in C#, so Review Focus 4 is checked live in Task 13.)
- [ ] **Step 2: Implement** any missing mapping. **Run** `pytest tests/unit -q`. Expected: pass.
- [ ] **Step 3: Commit** `Lathe tool error paths`.

### Task 13: Live from-scratch rebuild of 07

**Files:** `tests/live/parts/07 Turned Shaft/test_07_turned_shaft.py`, `README.md` of the part, `tests/live/parts/RESULTS.md`

- [ ] **Step 1: Add the stage** `create_from_scratch(mcp, rep)` after the model stage:
  - Create a lathe machine group from Mastercam's generic lathe machine definition.
  - `set_lathe_stock od=2 length=3.55 z_face=.05`.
  - `add_lathe_tool` for each op's tool from Mastercam's default library, chosen with `list_library_tools`.
  - Create the seven ops on the modeled profile: face Z0, rough and finish the OD, drill .75 deep, groove, thread,
    cutoff at Z-2.75.
- [ ] **Step 2: Checks:**
  - Every op regenerated with `nci_moves > 0`.
  - The posted NC passes `check_nc_file`.
  - The NC is read with `_harness/lathe.py`: the turned profile has every diameter on size, as the template checks
    already do.
  - One metric face on a fresh mm lathe file (Review Focus 4).
- [ ] **Step 3: Run** test 07 live. Update the part README objectives and `RESULTS.md`. Expected: all checks pass, or
  failures are recorded with evidence.
- [ ] **Step 4: Commit** `07: rebuild the turned shaft from scratch with the lathe tools`.

### Task 14: Release wiring and docs

**Files:** `scripts/make-release.ps1`, `scripts/release/install.ps1`, `docs/FEATURES.md`, `docs/TESTING.md`,
`mastercam_mcp/knowledge/toolpaths.md`, `README.md`, `mastercam_mcp/__init__.py`, `pyproject.toml`,
`plugin/McamMcp/McamMcp.csproj` (version 1.3.0)

- [ ] **Step 1:** `make-release.ps1` builds the bridge first and fails with `Lathe bridge missing: install the
  Mastercam 2027 SDK` if it can't. It copies `McamMcp.Lathe.dll` and `Ijwhost.dll` into `addin\`, and
  `install.ps1` installs them.
- [ ] **Step 2:** Docs:
  - The FEATURES lathe row becomes ✅ create for the seven ops, with stock, library tools and delete.
  - Prime/Dynamic turning stay 🗺.
  - The knowledge `toolpaths.md` gets a lathe section: diameters, chain start, the empty-toolpath error and what to
    check.
  - The README build section notes that the SDK is needed to build lathe support from source.
  - No third-party names, and no user paths.
- [ ] **Step 3:** Bump the version to 1.3.0. **Run** `pytest tests/unit -q` and `.\scripts\make-release.ps1`.
  Expected: pass, and the zip contains `addin\McamMcp.Lathe.dll` and `addin\Ijwhost.dll`.
- [ ] **Step 4: Commit** `Mastercam MCP 1.3.0: lathe operations`.
