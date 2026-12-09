# Test parts

Eight example parts that exercise the Mastercam MCP server end to end against a real Mastercam, and record what works and
what does not. Each part folder has the model, the test (`test_*.py`), a README with its objectives and findings, and a
`results/` folder.

| Part | Machine | What it proves |
|---|---|---|
| [01 Pocket Plate](01%20Pocket%20Plate/README.md) | VMC-3X-IN | wireframe chaining, facing, every pocket and contour subtype |
| [02 Hole Block](02%20Hole%20Block/README.md) | VMC-3X-IN | every drill cycle and every way to pick holes, at two levels |
| [03 HMC Cube](03%20HMC%20Cube/README.md) | HMC-4X-B-IN | planes, work offsets and B positions per face on a horizontal |
| [04 Spiral Gear](04%20Spiral%20Gear/README.md) | HMC-4X-B-MM | a metric job from a modeled blank: keyway and radial M8 tap |
| [05 Edit and Safety](05%20Edit%20and%20Safety/README.md) | VMC-3X-IN | editing, NC checking, files, exports and the path policy |
| [06 Run Job](06%20Run%20Job/README.md) | four machines | operation templates, `import_operations` and `run_job` |
| [07 Turned Shaft](07%20Turned%20Shaft/README.md) | none yet (lathe) | modeling a turned part in Mastercam; a lathe template regenerated, posted and read back (lathe ops through `OpData`) |
| [08 Dome and Pocket](08%20Dome%20and%20Pocket/README.md) | VMC-3X-IN | modeling a 3D part in Mastercam; 3D toolpaths on rest material regenerated, posted and Z-mapped |

Results: [RESULTS.md](RESULTS.md). Machines: [Test Machines](../Test%20Machines/README.md).

## How a part is verified

Every check is independent of the thing it checks where possible:

1. **The MCP's own answers**: each tool result is checked (regenerated, read back, ids, extents).
2. **The posted NC**, read by the harness's own parser (`_harness/nc.py`): cycles, hole positions, R planes, depths,
   work offsets, B positions, H/D numbers, feeds and speeds.
3. **`check_nc_file`** with the machine's travel converted to program coordinates.
4. **A Z-map** (`_harness/zmap.py`): the NC is cut into a height field of the stock with the tool shapes, and compared with
   the finished part (no gouge, nothing left, no rapid through stock).
5. **The machine envelope** (`_harness/machines.py`): travel, rotary, spindle, feed and magazine.

Each run also records the work: `timelapse.gif` (Mastercam's graphics window after each step), `material_removal.gif`
(the Z-map being cut), screenshots, the NC, a setup sheet, `transcript.jsonl` (every tool call and result) and
`verification.html`, which puts all of it on one page. Paths to this PC (user folder, network share) are replaced with
placeholders before results are written.

## Running

Mastercam 2027 with the MCP Bridge add-in, started with `MCAM_MCP_ALLOW_SCRIPTS=1` (test 04 switches to metric through
`execute_csharp`, because the server has no units setting):

```
python "parts/Test Parts/run_tests.py"                         # all parts
python "parts/Test Parts/run_tests.py" 03 04                   # some parts
python "parts/Test Parts/run_tests.py" --pipe mastercam_mcp_1234   # one Mastercam instance
```

A failed check is a result, not a crash: the run continues and the failure is reported with its evidence. Checks marked
`known` document a limitation that is understood. Nothing here is proven on a machine.
