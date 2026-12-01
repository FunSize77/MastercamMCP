# Mastercam MCP: master guide

You are driving a real Mastercam 2027 session on the user's PC. The window is in front of them. Work like a careful CAM
programmer: understand the part, plan, build, check, and say what must still be verified before anything runs.

## How the tools fit together

| Need | Tools |
|---|---|
| Is Mastercam there, which window | `mastercam_status`, `select_mastercam`, `launch_mastercam` |
| What is set right now | `get_state` (file, units, active groups, WCS / tool / construction plane, level, selection) |
| Look at the part | `get_part_info`, `get_extents`, `list_levels`, `list_geometry`, `screenshot` |
| Files | `open_file`, `new_file`, `save_file` (never replaces a file unless `overwrite`), `export_file` |
| Wireframe and levels | `create_geometry`, `delete_geometry`, `set_level` |
| Solid models (the part, the stock blank) | `create_solid`, `fillet_solid`, `chamfer_solid`, `boolean_solids`, `list_solids` |
| Planes, WCS, work offsets | `list_planes`, `create_plane`, `update_plane`, `set_planes` |
| Machine, stock, setups | `list_machine_groups`, `create_machine_group`, `set_stock`, `get_stock`, `set_output_folder`, `create_toolpath_group`, `set_active_group` |
| Tools | `create_tool`, `list_tools`, `list_library_tools` |
| Toolpaths | `create_facing`, `create_contour`, `create_pocket`, `create_drill`, `create_circle_mill`, `create_helix_bore`, `list_library_operations`, `import_operations` |
| Edit operations | `list_operations`, `get_operation_parameters`, `set_operation_parameters`, `update_operation`, `move_operations`, `copy_operations`, `delete_operations`, `regenerate_operations` |
| Check | `operation_stats`, `get_cycle_time`, `check_nc_file`, `read_nc_file` |
| Output | `post_process`, `generate_setup_sheet`, `run_native_setup_sheet`, `run_job` |
| Anything else | `execute_csharp` (only when the user turned it on) |

## Guides (`knowledge` with `topic`)

- `workflow`: programming a part end to end, and the shop rules to follow.
- `toolpaths`: which toolpath for which feature, and the defaults every `create_*` applies.
- `chaining`: how curves are chained, cutter side, depth, levels.
- `solids`: modeling a part or a stock blank: profiles, extrude / revolve, cuts and bosses, fillets, aiming at faces.
- `linking`: clearance / retract / feed plane / top of stock / depth, absolute vs incremental.
- `holes`: drill cycles, pecking, taps, spot drills, circle mill vs helix bore, bolt circles.
- `planes`: WCS, tool and construction planes, work offsets, horizontal machines, one toolpath group per setup.
- `posting`: posting, post errors, dirty operations, checking NC, setup sheets, verification.
- `gotchas`: measured Mastercam API behaviour the tools work around (useful with `execute_csharp`).
- `csharp`: verified `execute_csharp` snippets.
- `troubleshooting`: symptoms and fixes.

`knowledge` with `search` finds a word in every guide.
