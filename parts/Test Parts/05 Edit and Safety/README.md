# 05 Edit and Safety

A small job used to exercise the editing, checking, file and safety tools, with deliberate mistakes.

Machine: `VMC-3X-IN` (inch). See [Test Machines](../../Test%20Machines/README.md).

## What it proves

* All 22 tool types; parameter round trips; `update_operation`; copy / move / delete; active group and output folder.
* `check_nc_file` catches deliberate faults (F0, spindle off, wrong H, no M30, rapid into stock, over travel) in copies of the NC.
* Save and export overwrite guards, every export format, screenshots of every view, and the `MCAM_MCP_ALLOWED_DIRS` path policy.

## Findings

* A locked operation was still changed by `set_operation_parameters`. `set_operation_parameters` and `update_operation`
  now refuse a locked operation (unlocking is allowed). Fixed in the add-in and confirmed by the live run of 2026-11-30.
* `post_process also_nci` wrote the NCI to Mastercam's own NCI folder and did not report it. The NCI is now copied to
  `output_dir` and listed with the posted files. Fixed in the add-in and confirmed by the live run of 2026-12-01.
* `list_library_tools` read tools from a .mcam but not from a .tooldb library (Mastercam's API reads neither a holder
  library nor a tool library). The server now reads a .tooldb itself; the test also used BT30-in.tooldb, which holds only
  holders, and now reads Mill_Inch.tooldb. Fixed in the server and confirmed by the live run of 2026-12-01.

## Results

`results/verification.html` is the report: verdict, machine and simulation environment, verification layers, NC by tool, videos (`timelapse.gif`, `material_removal.gif`), screenshots and every check. `results/REPORT.md` lists the checks, `results/transcript.jsonl` every tool call.

Run it with Mastercam open and the MCP Bridge add-in loaded:

```
python "parts/Test Parts/run_tests.py" 05
```

Nothing here is proven on a machine.
