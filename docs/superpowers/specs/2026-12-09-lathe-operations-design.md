# Lathe operations: design

Status: draft for review, 2026-12-09.

## Why

The MCP can create 2D mill toolpaths, but for lathe it can only list, regenerate and post operations someone built
by hand in Mastercam. Mastercam's .NET add-in API has no lathe operation classes, so a turned part cannot be
programmed from scratch through the MCP. A throwaway spike showed that the Mastercam C++ SDK can create lathe
operations. A Face, a Rough OD and a Groove built that way, mostly on Mastercam's defaults, posted NC identical to the
hand-made operations in the turned-shaft test part (07).

The goal is lathe programming through the MCP from an empty file: stock, tools, face, rough, finish, drill, groove,
thread and cutoff. It must work in any shop on any lathe machine definition.

## Goals

- New MCP tools that create and regenerate the seven common lathe operations in the active lathe machine group:
  face, rough, finish, drill, groove, thread and cutoff.
- Lathe tools come from a lathe tool library (Mastercam's own by default, or any `.tooldb`) or from tools already in
  the part.
- Lathe stock can be defined so that the toolpaths can be simulated and remaining-stock analysis works.
- `delete_operations` works on lathe operations; today it silently deletes nothing.
- Failures are reported, never silent. Mastercam sometimes "succeeds" with an empty toolpath, or shows an empty
  "Errors or Warnings" box. The tools check for both and say what happened.

## Non-goals (this release)

- Building lathe tools from scratch (insert shape, size, holder). Library and in-part tools only; scratch tools may
  come later.
- Editing the parameters of existing lathe operations beyond what the create tools set. Lathe ops stay read-only to
  `set_operation_parameters`.
- Prime Turning, Dynamic Rough, Contour Rough, canned turning cycles, Mill-Turn, live tooling and C/Y axis ops.
- Pattern tools (multiple grooves from one call): call the tool once per groove.

## Anti-goals

- No shop-specific content. Tools, feeds, depths and strategies are arguments, with Mastercam's own defaults as the
  fallback. There are no templates of one shop's practice. Real machines may appear as examples. Example parts are
  designed from scratch and contain no customer geometry.
- No Mastercam SDK source in the repo, the release package or the public snapshot. Only our own code, compiled against
  an installed SDK.
- No driving the Mastercam UI (clicks, keystrokes) to build operations.
- No silent partial success: an op that regenerates to an empty toolpath is an error, not "done".

## Constraints

- Mastercam 2027, the add-in on .NET 10 (`net10.0-windows`, x64), loaded as a NET-Hook from `chooks\McamMcp\`.
- Only the C++ SDK can create lathe operations. The SDK FAQ recommends a C# front end with the C++ logic in a C++/CLI
  DLL.
- The SDK headers pull in MFC, so the native code needs the C++ toolchain with MFC/ATL support.
- Building the bridge needs the Mastercam 2027 SDK installed. Installing the release must not.
- The lathe license on a seat can come and go. A lathe file opened without it reads as Mastercam Design and nothing
  regenerates. The tools check the product level first.
- The Shared folder comes from Mastercam (`APP_DIR_SHARED`), never from a hard-coded path.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | **C++/CLI bridge DLL** (`McamMcp.Lathe.dll`), referenced by the C# add-in | Typed calls; native errors become .NET exceptions; the layout the SDK recommends. A second project in the build, buildable only where the SDK is installed. |
| B | Plain native DLL with `extern "C"` exports, P/Invoked from C# (what the spike did) | Simplest to build, but hand-written marshalling and string error codes for seven op types. Ships the same way as A, so A costs little more. |
| C | Mastercam 2027's C++ Turning accessor API | Its factory has no public header, and it covers only facing, roughing and finishing. Ruled out. |
| — | Driving the UI | Too fragile for a tool other shops rely on. Ruled out. |

The user chose A.

## Architecture

```
MCP server (Python)  --pipe-->  McamMcp.dll (C#, NET-Hook)  --calls-->  McamMcp.Lathe.dll (C++/CLI)
                                LatheCommands.cs                         managed facade (/clr:netcore)
                                                                         native lathe code (no /clr, MFC, SDK)
```

- **`plugin/McamMcp.Lathe/`**: a new C++/CLI project, x64 Release, targeting the same .NET as the add-in
  (`CLRSupport=NetCore`, `net10.0`). It has two layers:
  - **Native layer** (`.cpp` files compiled without `/clr`). It includes the SDK headers and does all the operation
    work. Keeping MFC and the SDK out of `/clr` files sidesteps mixed-mode MFC problems.
  - **Managed facade** (one or two `/clr:netcore` files). A `public ref class Lathe` with static methods that take
    and return plain .NET types: ints, doubles, arrays and small `value struct`s. A native failure becomes a
    `LatheException` carrying Mastercam's message and an error code.
- **`plugin/McamMcp/Commands/LatheCommands.cs`**: the pipe commands. These do argument checks, units and
  diameter-to-radius conversion, tool lookup and the post-regenerate checks, then call the facade. Every call runs on
  Mastercam's UI thread, as the existing commands do.
- **`mastercam_mcp/server.py`**: new tool definitions, following the `create_contour` pattern (typed `Annotated`
  arguments, `op_args`, `LONG` timeout).
- **`mastercam_mcp/tooldb.py`**: extended to read lathe tools from `.tooldb` files for `list_library_tools`.

### Build and ship

- The add-in project references `McamMcp.Lathe.vcxproj`. A build without the SDK (a `MastercamSdkDir` property that
  doesn't exist) skips the bridge with a warning. The add-in still builds and loads, and the lathe tools then answer
  "lathe operation support is not installed".
- `install-plugin.ps1` and the release package copy `McamMcp.Lathe.dll`, and the `Ijwhost.dll` that C++/CLI on .NET
  needs, into `chooks\McamMcp\` next to `McamMcp.dll`. The release zip ships the prebuilt bridge.
- CI and outside contributors without the SDK can build and unit-test everything except the bridge.
- `make-release.ps1` fails if the bridge is missing, so a release never ships without lathe support.

**First task of the build (de-risk):** a hello-world bridge loaded by the add-in inside Mastercam. It returns the
lathe op list from the SDK. This proves `/clr:netcore` plus MFC plus the SDK libraries load together in Mastercam's
process. If it can't be made to load, fall back to approach B (native DLL plus P/Invoke) behind the same C# interface,
and tell the user.

## The operation recipe (proven in the spike)

Every create tool follows the same steps in the native layer:

1. Check: a lathe machine group is active, and the file is open under a Lathe license.
2. Create the operation with Mastercam's defaults for its type (`OPMGR_INIT_ADD`).
3. Set explicitly what the init doesn't: tool (and its assembly/holder), tool plane, construction plane and WCS
   (the lathe plane of the machine group, not the current graphics plane), and the comment/name (init blanks it).
4. Apply the caller's arguments on top of the defaults.
5. Attach geometry:
   - **Point-defined ops** (face, and probably drill, thread, cutoff) store their points as toolpath entities from
     coordinates.
   - **Chained ops** (rough, finish, groove) chain the given entities. The chain must start at the end the caller
     asked for. For rough and finish the default is the face end (the end nearest the stock face); a chain started at
     the chuck end gives an empty toolpath with no error.
6. Rewrite and mark dirty (`OPMGR_REWRITE`, `OPMGR_NCI_FLAG`). The op is added at the end of the active toolpath
   group.
7. Regenerate, then **check the result**:
   - The op is still dirty, or Mastercam showed an error box: the call fails and returns Mastercam's message (from the
     dialog watcher and the Event Log).
   - The op regenerated but its toolpath is empty (no NCI moves): the call fails with "the toolpath is empty". For
     chained ops it adds the likely causes: chain direction or side, or no stock left to cut.
   - On failure the op is **kept** and its id returned, so it can be inspected and deleted. This matches the 2D
     tools, which return a warning and keep the op.

Remaining-stock analysis: lathe ops cut the stock left by earlier ops, as in the UI. A new op is regenerated after
any dirty earlier ops, through the existing `regenerate_operations` path, so it sees the right stock.

Coordinates: lathe arguments use the language of the print. **Diameters** (X on the lathe), **Z** along the spindle
axis, Z0 wherever the part was drawn (shop standard: the uppermost surface, but the tools don't assume it). The
C# layer converts diameters to the radius values Mastercam stores. Units follow the part.

## MCP tools

The arguments below are the interface. Every optional argument falls back to Mastercam's default for that operation
type. The builder may rename an argument to match an existing MCP convention, but not add shop-specific defaults.

**Shared by every create tool:**
- `tool`: `{"number": n}` for a tool in the part, or `{"library": path or omitted, "number": n | "name": s}`. The
  library defaults to Mastercam's lathe library for the part's units. A library tool is copied into the part. If its
  number is taken by a different tool, the next free number is used and reported.
- `spindle`: `{"css": sfm_or_smm}` or `{"rpm": n}`, plus `"max_rpm"`. Defaults to the tool's.
- `feed`: per revolution. Defaults to the tool's.
- `coolant`, `name`.
- Returned: op id, name, type, tool, `regenerated`, and the NCI size and cycle time when it regenerated.

| Tool | Geometry | Main arguments |
|---|---|---|
| `create_lathe_face` | Two points from arguments | `z` (finished face, default 0), `from_diameter` (default: stock OD), `to_diameter` (default 0, with Mastercam's overcut), `rough_step`, `finish_stock` |
| `create_lathe_rough` | Chain of the profile | `chain` (`{"entity_ids": [...]}`), `start` (`"face"` default, or `"chuck"`, or a point), `side` (`od`/`id`, default od), `depth_of_cut`, `stock_x`, `stock_z` |
| `create_lathe_finish` | Chain of the profile | `chain`, `start`, `side`, `passes`, `stock_x`, `stock_z`, `comp` (computer/control/wear) |
| `create_lathe_groove` | Chain of the groove walls and bottom | `chain`, `side` (`od`/`id`/`face`), `rough_step`, `finish` (bool), `stock_x`, `stock_z` |
| `create_lathe_drill` | X0 on the spindle axis | `depth` (Z of the full-diameter depth or the tip, with `depth_at`), `cycle` (drill/peck/chip_break/tap), `peck`, `dwell`, `start_z` (default 0) |
| `create_lathe_thread` | From arguments | `side` (od/id), `start_z`, `end_z`, `major_diameter`, `minor_diameter` (or `depth`), `pitch` or `tpi`, `cycle` (`canned` / `longhand`), `first_cut`, `passes`, `spring_passes` |
| `create_lathe_cutoff` | One point from arguments | `z` (cut position, at the part's back face), `from_diameter` (default: stock OD), `to_diameter` (default 0, or a negative value to clear) |

**Supporting tools:**
- `list_library_tools`: extended to lathe libraries. It returns number, name, type (turning/groove/thread/drill/
  cutoff), insert, nose radius or width, OD/ID and hand, so the AI can pick a tool before creating an op.
- `set_lathe_stock`: stock as a cylinder (`od`, `id` (default 0), `length`, `z_face`), or from a revolved solid or
  chain. Optionally the chuck (jaw grip length and diameter). The shop standard is to always model the incoming blank
  as stock, and remaining-stock analysis needs it.
- `delete_operations`: lathe ops are deleted through the bridge (`OPMGR_DELETE`). Today it returns `[]` for them.

## Tests

- **Unit (no Mastercam):** server tool schemas, argument checks, the diameter/radius and units conversion, and lathe
  `.tooldb` parsing.
- **Live (Mastercam with a lathe license):** rebuild the 07 Turned Shaft from an empty lathe file. Geometry comes from
  the MCP's own modeling tools and stock from `set_lathe_stock`. Tools come from Mastercam's stock lathe library, and
  all seven ops from the new tools. Then:
  - each op regenerates with a non-empty toolpath;
  - the posted NC passes `check_nc_file` against the lathe machine's travel;
  - **parity check:** for face, rough and groove on Mastercam's defaults, the NC matches the committed template's
    ops, as in the spike;
  - the failure paths: a reversed rough chain reports "empty toolpath", missing face points or a deleted chain
    entity report Mastercam's error, and neither hangs.
- Each live experiment starts from a fresh copy of the file. The spike showed that leftover state corrupts later ops.

## Phases

1. Bridge skeleton and the load test (the de-risk above); `delete_operations` for lathe ops; lathe ops listed through
   the bridge.
2. Tools: lathe `list_library_tools`, and copying library tools into the part. Then `set_lathe_stock`.
3. Face, rough, finish, groove, each with the result checks.
4. Drill, thread, cutoff. These are unproven in the spike, so spike each one first in a fresh file to find how its
   geometry is stored.
5. The live 07 rebuild test, then the docs (FEATURES.md rows, knowledge `toolpaths.md` lathe section) and the
   installer and release changes.

## Left to the builder

- Exact argument names and which further Mastercam parameters to expose. Keep the defaults Mastercam's.
- How library tools are copied into the part (SDK tool system or the add-in's tool API). It is unproven; settle it in
  phase 2.
- How lathe stock and chuck are set through the SDK. It is unproven; settle it in phase 2. If it can't be done, say
  so and stop for a decision.
- How each of drill, thread and cutoff stores its geometry (phase 4 spikes).
- How "empty toolpath" is detected: NCI length or the op's NCI file. Pick the cheapest reliable signal.

## Calls I made (for review)

- Arguments are diameters, not radii, because prints and lathe operators use diameters.
- Failed ops are kept and their id returned rather than deleted, matching the 2D tools.
- `set_lathe_stock` is in scope even though it wasn't discussed. Without stock, programming from scratch and
  simulation don't work.
- Editing existing lathe ops, scratch-built tools and Prime/Dynamic turning are out of this release.
- A build without the SDK still produces a working add-in without lathe support, rather than failing.
