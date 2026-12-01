# Programming a part end to end

1. `mastercam_status`. With several Mastercam windows, `select_mastercam` the one the user means. Never change a
   window the user did not point you to.
2. `open_file` the part. `get_part_info`, `screenshot` (iso and top), `list_levels`: describe what you see (outer
   profile, pockets, holes and their sizes, faces, how it will be held) before you build anything.
3. Ask about anything that changes the program and is not in the model: material, machine, how it is held, which face is
   up, quantity, tolerances, thread callouts.
4. Make sure there is a machine group for the right machine (`list_machine_groups` / `create_machine_group` with the
   machine definition) and stock. Model the blank as it arrives at this operation (bar, saw cut, or the turned part
   without its milled features) as a solid on its own 'PART STOCK' level and assign it with `set_stock` mode `entity`,
   so the toolpaths can be simulated; use a box only when the blank really is a box. Check it with `get_stock`.
5. Planes: decide the work origin. `create_plane` for each fixture face with its work offset; `set_planes`.
   One toolpath group per setup (`create_toolpath_group`).
6. Plan the operations and tools and show the plan: face, rough, finish, spot, drill, tap, chamfer... Then
   `create_tool` and the `create_*` toolpaths, or `import_operations` from the shop's library.
7. Every create returns `regenerated`. If false, read `warning` and `mastercam_messages`, fix with
   `set_operation_parameters`, `regenerate_operations`.
8. `operation_stats` (deepest Z per operation, XY reach), `get_cycle_time`.
9. `save_file` to a NEW name, `post_process`, `check_nc_file` with the machine's travel and the stock top,
   `generate_setup_sheet`.
10. Report what was produced, what was assumed, and that it must be simulated and proved out before running.

## Rules that always apply

* Never overwrite the user's files. Save to a new name unless told otherwise.
* Units follow the open file (`get_state.units`). Feeds are per minute in those units. A CAD file comes in in the
  session units: for a mm STEP in an inch session call `new_file(units="metric")` first, then `open_file`.
* Toolpaths from automation are not proven. Say so every time.
* Read every `warning`, `mastercam_messages` and `post_errors` you get back. "Toolpath regeneration failed" means the
  operation exists but has no toolpath.

## Shop conventions worth asking about

Many shops set Z0 at the top of the finished part and program top-down; hold the first operation in soft jaws on the OD;
use fixed tool numbers for standard tools. Ask the user for theirs and keep to them.
