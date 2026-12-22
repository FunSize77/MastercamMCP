# Posting and checking

1. `regenerate_operations`; nothing should stay dirty.
2. `save_file` to a new .mcam (the post writes the .mcam name into the NC header).
3. `post_process {output_dir}`. Read the result:
   * `dirty_operations`: those posted no motion. Fix and post again.
   * `post_errors: true`: the post processor reported errors (often a tool plane the machine cannot reach), or
     `unreachable_planes` lists tool planes that one rotary axis cannot all reach. The NC file exists but must not be
     run until the cause is known. A job on a single plane is not checked (see `planes`).
   * `post_messages`: the lines the post processor logged (its `.err` file next to the NC), e.g.
     `RUN TIME -OPID(10)- Only single-axis rotation is allowed!`. OPID is the operation id: start there.
   * `nci_names`: the operations write more than one NCI file, so each NC file holds only part of the job.
4. `check_nc_file {path, travel_limits, stock_top_z}`: F0, spindle off while cutting, H/D not matching the tool,
   rapids into the stock zone, moves outside the travel, cycle bottom above R, missing M30; per-tool Z range, feeds
   and speeds. Give it the machine's travel in program coordinates when you know them.
5. `generate_setup_sheet` for the operator (tools, operations, offsets, cycle time, notes).
6. Tell the user: simulate (Mastercam Verify / machine simulation, or the shop's NC simulator), dry run, prove out. Automation has not.

## Reading NC

`read_nc_file {path, start_line, max_lines}` returns lines. Look at the header (program number, tool list), each tool
change (T, M6, G43 H, S, M3, coolant), the first moves of each tool, and the end (M5, M9, G28, M30).

## Known post quirks

* The generic Fanuc mill post's tool table prints "Z STOCK TO LEAVE - .05" for a facing operation. It reads NCI
  parameter 10068, which facing does not drive: the facing's floor stock (0 by default here) does not change it, and the
  cut goes to the asked depth. Only the comment is wrong; tell the user if they rely on that table.
