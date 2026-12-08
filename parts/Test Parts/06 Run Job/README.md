# 06 Run Job

An operation template built once, then reused with `import_operations` and `run_job` on four machines.

Machine: `VMC-3X-IN plus a matrix` (inch). See [Test Machines](../../Test%20Machines/README.md).

## What it proves

* `list_library_operations` and `import_operations` with geometry reproduce the template's toolpaths.
* `run_job` on VMC-3X-IN, VMC-4X-A-IN, HMC-4X-B-IN and VMC-3X-MM, each checked against its machine envelope and travel.
* `run_job` with `template_path`, and its overwrite guard.

## Findings

* `run_job` imported library operations without their geometry, so chained operations (and drills) failed to
  regenerate, and still reported `success: true`. It now imports the geometry (`import_geometry`, default true) and
  reports `success: false` with the reason when operations fail to regenerate, post no motion or the post is flagged. Fixed in the server and confirmed by the live run of 2026-11-30.
* An inch part on a metric machine definition posts inch; on the HMC the Top-plane template posts B-90 without an error (see 03).

## Results

`results/verification.html` is the report: verdict, machine and simulation environment, verification layers, NC by tool, videos (`timelapse.gif`, `material_removal.gif`), screenshots and every check. `results/REPORT.md` lists the checks, `results/transcript.jsonl` every tool call.

Run it with Mastercam open and the MCP Bridge add-in loaded:

```
python "parts/Test Parts/run_tests.py" 06
```

Nothing here is proven on a machine.
