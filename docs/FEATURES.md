# Mastercam MCP — Feature List & Roadmap

Goal: an agent can do **everything a Mastercam programmer, machine builder, and post developer can do**,
not just open parts and post. This list is grounded in what Mastercam 2027 actually exposes on this
machine: the NET-Hook API (2,274 public types), the ribbon command model (~2,600 commands), and
the file formats in Mastercam's shared data folder.

Status: ✅ in 1.0 (live-tested) · 🔜 next (1.1) · 🗺 planned (1.2+)

---

## 0. How the MCP reaches "all of Mastercam"

Design principles:

* Small, typed verbs that match how a user thinks (chain → contour → post), inspection tools (`get_state`,
  `list_operations`), plus an `execute_csharp` escape hatch.
* `get_state` first, `knowledge` guides, `list_commands`/`run_command` over the **entire ribbon**, a `dialog` tool
  to finish what commands open, and `screenshot` to see the result.

The Mastercam MCP uses four layers. Every feature below uses the highest layer that works:

| Layer | What | Coverage |
|---|---|---|
| 1. Structured tools | Typed, validated, documented verbs (open, create_pocket, post...) | Common workflows, safest |
| 2. Universal ribbon | `list_commands` / `run_command` on `Mastercam.UI.RibbonCategories` (each a `RibbonCommand.Run()`) + `dialog` (UI Automation) + selection helpers + `screenshot` | **Every** ribbon function (~2,600) |
| 3. Direct file engines | `.pst` (MP text), `.tooldb` (SQLite), MachSim `.xml` + STL, `.set`/`.rpx` templates | Post, tool library, simulation-machine building without the UI |
| 4. `execute_csharp` | Roslyn inside Mastercam, full NET-Hook API (opt-in) | Anything left |

Plus `knowledge` (curated guides and an API cookbook) so agents reason from how Mastercam works, not guesses.

---

## 1. Session, state & safety

| Feature | How | Status |
|---|---|---|
| `mastercam_status`, `launch_mastercam` (auto-detect install, wait for bridge) | Python + bridge | ✅ |
| Bridge auto-loads as startup add-in; reconnect; timeouts; per-request ids | NET-Hook + pipe | ✅ |
| **Multi-instance safety**: one pipe owner per Mastercam; `mastercam_status.instances`, target a specific PID | NET-Hook (`FILE_FLAG_FIRST_PIPE_INSTANCE`, per-PID pipes), `select_mastercam` | ✅ |
| `get_state`: active file, units, active machine / toolpath group, planes (WCS/T/C) with work offsets, level, entity and selection counts; running function, open dialogs | API + UIA | ✅ / 🔜 function, dialogs |
| Event log read (`EventManager`), Mastercam error/warning capture after each command | API | 🔜 |
| Undo/redo, "checkpoint" (save temp copy before destructive steps) and restore | Ribbon + API | 🔜 |
| Approval gates: destructive tools flagged; never overwrite user files; `MCAM_MCP_ALLOWED_DIRS`; audit log of every command | Python | ✅ partial / 🔜 audit log |
| Cancel long-running regen/sim (Esc injection) | UIA | 🗺 |

## 2. Files & data exchange

| Feature | How | Status |
|---|---|---|
| Open / merge `.mcam` and CAD (SLDPRT, STEP, Parasolid, IGES, STL, DXF/DWG, ...) | `FileManager.Open` | ✅ |
| New, Save, Save As | `FileManager` | ✅ |
| Export: STEP/Parasolid/ACIS/STL/DXF (`export_file`); IGES, PDF, stock model → STL | `FileManager.SaveAs` by extension; IGES needs its options dialog, `ExportStockModelToSTL` | ✅ STEP/x_t/x_b/sat/stl/dxf / 🔜 IGES, PDF, stock |
| File properties/descriptor, thumbnails, recent files | `FileManager.Get/SetFileDescriptor` | 🔜 |
| Zip2Go job packet (part + machine + post + tools) | Zip2Go add-in / `ArchiveManager` | 🗺 |
| Compare two `.mcam` files (ops, tools, params) | API diff | 🗺 |

## 3. Universal ribbon & dialogs (the "all functions" layer)

| Feature | How | Status |
|---|---|---|
| `list_commands(tab?, group?, search?)` — full ribbon tree with names/tooltips | Reflect `RibbonCategories` | 🔜 |
| `run_command(path)` — e.g. `MillToolpathsTab.TwoDGroup.DynamicMill`, `MachineTab.MachineSimulationGroup.Run` | `RibbonCommand.Run()` | 🔜 |
| `select_entities(ids / level / type / chain)` before a command; answer selection prompts | `Geometry.Selected`, `ChainManager` | 🔜 |
| `dialog`: read the open dialog/function panel (fields, values, buttons), set values, press OK/Cancel | Windows UI Automation (pywinauto/uiautomation) | 🔜 |
| `run_ft_command` / `run_net_script` (any C-Hook/NET-Hook function, `.csx` NET-Scripts) | `ExternalAppsManager` | 🔜 |
| `screenshot` (graphics window), `screenshot_window` (whole app/dialog) | API + Win32 | ✅ / 🔜 |
| View control: standard views, zoom fit/window, shading, section view, show/hide tool | Ribbon View tab, `GraphicsManager` | ✅ standard views + fit (`screenshot`) / 🔜 |

## 4. CAD: geometry, model prep, analysis

| Feature | How | Status |
|---|---|---|
| Inspect: part info, extents, levels, entity listing (arcs/lines/points detail) | API | ✅ |
| Create wireframe: points, lines, arcs, circles, rectangles (corner radius), polylines in any plane at any depth (`create_geometry`); delete by id or level | API `*Geometry` classes | ✅ / 🔜 polygons, splines, text |
| Modify: trim/break/extend, offset chain, fillet/chamfer chains, project, join | API (`SearchManager.Create*`, `Chain.OffsetChain2D`) + ribbon | 🔜 |
| Transform: translate, rotate, mirror, scale, array, roll, stretch | `Geometry.Xform*` | 🔜 |
| Solids: extrude and revolve (new body, cut, boss, draft angle), constant fillet, chamfer, booleans, faces and edges with their positions (`create_solid`, `fillet_solid`, `chamfer_solid`, `boolean_solids`, `list_solids`); shell, thicken, history edits | API (`SolidOperations`, `SearchManager.CreateSolid*`) + ribbon | ✅ / 🔜 shell, thicken, history |
| **Model prep**: push-pull, move/remove faces, remove fillets/holes, split solid, simplify for CAM | Ribbon Model Prep tab + dialog | 🗺 |
| Surfaces & mesh: create/repair/offset surfaces; mesh from STL; mesh to solid | Ribbon | 🗺 |
| Drafting: dimensions, notes, hole tables, hatch | Ribbon Drafting | 🗺 |
| Levels, named level groups, colors, attributes, blank/unblank | `LevelsManager`, attributes | ✅ read, `set_level` (name, active, visible) / 🔜 groups, attributes |
| Planes / WCS / work offsets: create plane from a base view + origin + rotation, set WCS/Tplane/Cplane, assign work offsets (G54...); from face/geometry | `MCView`, `ViewManager` | ✅ `list_planes`, `create_plane`, `update_plane`, `set_planes` / 🔜 from face |
| Analyze: distance, angle, entity properties, chain check, dynamic, **min internal radius, draft angle, curvature, wall thickness** | Ribbon Analyze + API | 🔜 |

## 5. Part understanding for CAM (what the agent plans from)

| Feature | How | Status |
|---|---|---|
| `describe_part`: envelope, stock suggestion, planar faces by Z, through/blind holes (dia, depth, axis), pockets (floor Z, min corner radius), bosses, undercuts | Solid face/edge API + `SolidHoleDatabase` | 🔜 |
| Hole recognition + **Process Hole** / hole table (drill → spot → tap/ream sequences from `SolidHoleDatabase`) | API + ribbon | 🔜 |
| FBM Drill / FBM Mill (feature-based machining) with settings templates | Ribbon + `common\FBM` settings | 🔜 |
| Setup planning: faces needing each tool axis → setups/WCS suggestions (3+2, 4th axis) | Analysis | 🗺 |

## 6. Machine groups, stock, job setup

| Feature | How | Status |
|---|---|---|
| List machine groups (machine, post, output folder, toolpath groups) | API | ✅ |
| Create machine group from any machine definition; change machine/control/post of a group | `MachineDefManager` | ✅ create / 🔜 change |
| Stock: all solids / all entities / box ✅; cylinder, from solid body, from STL/mesh, stock origin, margins | `MillStock` | ✅ / 🔜 |
| Material (SFM/chip-load library), tool settings (sequential numbering, feed calc), program number/name | `MillStockData`, `JobSetup.IMaterialManager` | 🔜 |
| Fixtures & components (2027 Component Library, Load Components) | Ribbon + dialog | 🗺 |
| Toolpath groups: create, make active; rename, set NC name per group | `GroupManager` | ✅ create/activate / 🔜 rename, NC name |

## 7. Tools, holders, libraries

| Feature | How | Status |
|---|---|---|
| List part tools; list tools in any `.tooldb` / `.mcam` | API | ✅ |
| **Tool library engine** (SQLite `.tooldb`, 79 tables): search by type/dia/flute length/manufacturer; full assemblies (tool + holder + adapters); read cutting data | Python SQLite (read-only by default) | 🔜 |
| Create/edit tools (flat/bull/ball endmill, drill, tap, spot, chamfer, face mill, thread mill...), holders | API `Mastercam.Tools.*`, `ToolHolder` | ✅ `create_tool` (22 types), holders 🔜 |
| Add library tools to the part; renumber; set offsets | API | 🔜 |
| Write tool libraries (new shop library from part tools, standardize numbering) | API `LibrarySave` / SQLite with backup | 🗺 |
| Feeds & speeds calculator from material SFM + chip load; apply to ops | Python + API | 🔜 |
| Check tool reach / check holder clearance (structured results) | Ribbon `CheckToolReach`/`CheckHolder` + API | 🔜 |

## 8. Toolpaths

| Feature | How | Status |
|---|---|---|
| List/inspect operations (type, tool, feeds, dirty/locked, NCI) | API | ✅ |
| Import from operation libraries (`Mill_Inch.mcam-operations` etc.); list library contents | API | ✅ |
| Update basic params (name, feeds, speeds, lock), delete, regenerate, cycle time | API; regenerate with Mastercam's own command (rest material included) | ✅ (3D high-speed and lathe ops: read-only, see below) |
| **Create 2D**: facing, contour (2D/chamfer/ramp/remachining), pocket (std/facing/island/open/remachining), drill (drill/peck/chip-break/tap/bore cycles), circle mill, helix bore, thread mill, slot mill, engrave | API op classes (`ContourOperation`, `PocketOperation`, `FacingOperation`, `DrillOperation` + `DrillPoint`, ...), chaining via `ChainManager.ChainGeometry/ChainAll` | ✅ face/contour/pocket/drill/circle mill/helix bore; thread, slot, engrave 🔜 |
| Linking (clearance/retract/feed plane/top of stock/depth, abs/inc), depth cuts, multi-passes, lead in/out, cutter comp, stock to leave, tabs | API param structs (`LinkingParams`, `ContourDepthCutsParams`, `CutterCompParams`, ...) | ✅ linking, depth cuts, cutter comp, stock to leave; rest via parameter set |
| Dynamic Mill / Dynamic Contour / Area Mill / Peel Mill / Blend / Model Chamfer | Ribbon + dialog; ops library templates | 🔜 |
| **Generic parameter access**: get/set any operation parameter by path (reflective param tree), copy params between ops | API reflection | ✅ get/set; copy 🔜 |
| 3D: Optirough, Area Roughing, Waterline, Raster, Scallop, Spiral, Pencil, Flowline, Hybrid, Equal Scallop... | Ribbon + dialog / op templates | ✅ list, read parameters, regenerate (rest material), post, cycle time for ops built in Mastercam (read-only: the API's generic class loses their settings on save); create 🗺 |
| Multiaxis: Unified, Swarf, Flow, Curve, Rotary, Multiaxis Pocketing, Deburr, Port/Blade Expert, Convert to 5-axis | Ribbon + dialog / templates | 🗺 |
| **ATP — Automatic Toolpathing** (Machine tab): run on current file with strategy templates | Ribbon `ATPCurrentFile` + options | 🔜 |
| Toolpath utilities: transform (pattern/rotate/mirror with work offsets), trim, editor, nesting, multiaxis linking | `TransformOperation`, ribbon | 🗺 |
| Reorder / copy / move operations between groups; batch flags; post-on/off | `OperationsManager.Move/Copy` (between groups: copy + delete, the API move does nothing) | ✅ `move_operations`, `copy_operations` / 🔜 flags |
| Lathe: face, rough, finish, groove, thread, drill, cutoff, Prime Turning, Dynamic rough; stock/chuck/tailstock | `OpData` (no API lathe op class) + ribbon; create through the C++ lathe bridge (Mastercam C++ SDK) | ✅ list, regenerate, post, cycle time for ops built in Mastercam (1.2, read-only); ✅ create face, rough, finish, groove, drill, lathe tools and stock (1.3); thread, cutoff, Prime Turning, Dynamic rough 🗺 |
| Mill-Turn, Router (block drill, nesting), Wire EDM (contour, 4-axis, power libraries) | API + ribbon | 🗺 |

## 9. Verification & simulation

| Feature | How | Status |
|---|---|---|
| Toolpath stats per op: min/max Z, extents, rapid vs feed length, time | `GetOperationExtents`, `CalcCycleTime` | ✅ `operation_stats` (extents in WCS and world, time) / 🔜 lengths |
| Backplot / Verify / **Machine Simulation** run from the agent; screenshots/GIF of the result | Ribbon Machine tab + UIA | 🔜 |
| **Collision & gouge report as data** (which op, which component, where) | MachSim/Simulator report parsing + UIA | 🗺 |
| Stock model ops: create stock model, compare stock to part (remaining material), export stock STL | API + ribbon | 🔜 |
| NC-level simulation handoff: open the posted NC in the shop's own NC editor / simulator | File handoff; KarlEdit setup file (stock, part, fixture STLs, tools with holders) | ✅ `send_to_karledit` and Add-Ins > Send to KarlEdit (1.3) / 🔜 other simulators |
| Pre-post checks: dirty ops, missing tools, rapid moves below clearance, feeds = 0, over-travel vs machine limits | `check_nc_file` on the posted NC (also in `run_job`) | ✅ NC level / 🔜 limits from the machine definition |

## 10. Machine building

| Feature | How | Status |
|---|---|---|
| **Machine definition report**: component tree (axes, travel limits, spindle, tool changer, rotary config), linked control & post | `Cnc.MachineDef` API / Machine Definition Manager + dialog | 🔜 |
| Create machine definitions by cloning a generic one and editing axes/limits/components | Machine Definition Manager (2027 modernized) + dialog / API | 🗺 |
| **Control definition** settings (arc output, comp, tolerances, misc values text, NC extension, subprograms) | Control Definition Manager + dialog | 🗺 |
| **Simulation machine builder**: generate MachSim XML (axis chain, limits, colors, collision groups, tool/holder/workpiece transforms) + STL per component | Python writer for `MachSim\*.xml` (format verified on 18 shipped machines) | 🔜 |
| Get component STLs from CAD: export each moving body of the machine's CAD assembly to STL, place into the MachSim tree | CAD export + XML writer | 🗺 |
| Validate a built machine: exercise each axis to limits with a test program, check collision groups, compare to machine spec | MachSim + generated NC | 🗺 |

## 11. Post processor development

| Feature | How | Status |
|---|---|---|
| **Post parser**: sections, postblocks (`p...`, `pheader`, `ptlchg`...), variables, formats (`fs2`), strings, numbered questions, misc values | Python (`.pst` is plain MP text) | 🔜 |
| Read/write numbered questions and post switches with diff + backup | Python | 🔜 |
| Edit postblocks (agent writes MP code) with lint: undefined vars, unbalanced brackets, duplicate labels | Python | 🔜 |
| **Regression harness**: re-post reference parts/NCI with the old and new post, diff NC, explain every changed line | Bridge post + diff | 🔜 |
| Trace "which postblock produced this NC line" (MP Debugger / debug output) | `MPDebugClient`, post debug switches | 🗺 |
| Build a new post from a controller spec (Fanuc/Haas/Fadal/Siemens dialect): header, tool change, canned cycles, arcs, subprograms, 4th/5th axis | Start from shipped generic posts + guided edits + regression | 🗺 |
| Update post to new Mastercam version | `UpdatePost.dll` | 🗺 |
| NC output analysis: parse G-code (tools, offsets, feeds, limits, M-codes), compare against machine limits | Python (`nc_check`) | ✅ |

## 12. Output & documentation

| Feature | How | Status |
|---|---|---|
| Post all / selected ops; per-op outputs; NC file discovery | API | ✅ |
| `read_nc_file` (paged) | Python | ✅ |
| HTML setup sheet + operator run sheet (ops, tools, offsets, times, image) | Python | ✅ |
| Native setup sheet (configured template, PDF) | `ReportManager.RunSetupSheetNoDialog` | ✅ |
| Per-operation images, tool list report, material list report | `ReportManager` | 🔜 |
| Job packet: `.mcam` + `.nc` + sheets + stock STL + summary JSON | Python | 🔜 |

## 13. Automation at scale

| Feature | How | Status |
|---|---|---|
| `run_job`: CAD → machine group → stock → ops (library) → regen → save → post → sheets | Python workflow | ✅ |
| Templates: family-of-parts programming (template `.mcam` + op library + rules) | Python | ✅ basic / 🔜 rules |
| Job queue / watch folder (one Mastercam license → serialize jobs), report per job | Python | 🗺 |
| Mastercam Batch mode, NET-Script library | Ribbon / `RunNetScript` | 🗺 |

## 14. Knowledge & guidance

| Feature | How | Status |
|---|---|---|
| `knowledge` tool: master guide + topic guides (workflow, toolpath selection, chaining, linking, holes, planes/WCS, posting, measured gotchas, troubleshooting) and search; simulation, MP language, machine definitions | Markdown in the package | ✅ / 🔜 sim, MP, machines |
| API cookbook for `execute_csharp` (verified snippets: create contour, drill from arcs, set linking, etc.) | `knowledge csharp` + `gotchas` | ✅ basic / 🔜 more snippets |
| Shop standards resource: preferred machines, tool library, posts, numbering, feeds policy | Config file | 🔜 |
| Prompts: `program_part` ✅, `build_sim_machine`, `edit_post`, `review_program` | MCP prompts | ✅ / 🔜 |

## 15. Cross-app workflows

* **CAD → Mastercam loop**: model or modify the part in CAD → open in Mastercam →
  operations re-chain/regenerate → post → compare cycle time. 🗺
* **Mastercam → NC simulator**: post → open the NC in the shop's NC simulator → machine simulation/backplot → report. 🔜
* **Quoting/ERP**: cycle time + tool list + stock size → estimate. 🗺

---

## Suggested order of work

1. **1.0 final** ✅: release packaging (prebuilt add-in, one-step install), tester guide, a milled part end to end,
   `get_state`, planes, wireframe, operation order, NC check, export, `knowledge`. Next: the audit log.
2. **Universal layer (1.1)**: `list_commands`/`run_command`, `dialog` (UI Automation), selection helpers,
   `run_ft_command`, window screenshots. This alone unlocks every ribbon function.
3. **Structured CAM (1.1)**: thread mill, slot mill, engrave; describe_part + hole recognition; ATP.
4. **Post engine (1.2)**: parser, numbered questions, lint, regression harness, NC analysis.
5. **Machine & simulation (1.2)**: machine-definition report, MachSim XML builder (+ CAD STL export), simulation
   runs with collision reporting, NC simulator handoff.
6. **Lathe / Mill-Turn / Router / Wire and multiaxis (1.3)**.

Sources: Mastercam 2027 API (`NETHook3_0.xml`, in the Mastercam installer's documentation), live reflection inside
Mastercam 2027, shipped files in the Mastercam shared data folder, [Mastercam 2027 What's New](https://www.mastercam.com/wp-content/uploads/2026/06/Mastercam-2027-Whats-New.pdf),
[Mastercam 2027 Modernizes Machine Definitions](https://www.mastercam.com/community/blog/mastercam-2027-modernizes-machine-definitions/).
