# Test machines

Five generic machines the example parts are programmed and checked against. Each profile pairs three things:

1. **A Mastercam machine definition** shipped with Mastercam (`CNC_MACHINES` in the shared Mastercam folder). This sets
   the control definition and post processor, so it decides what the NC looks like.
2. **The matching Mastercam simulation machine** (`MachineSimulation/MachSim/...xml`). The axis travel is read from this
   file, so the envelope check uses the same machine that Mastercam's Machine Simulation shows.
3. **Shop limits and a setup model** written here: spindle, feed, magazine size, rotary axis, work offsets and the tool
   gauge length.

| Profile | Machine | Definition | Simulation | Max rpm | Max feed (in/min) | Tools | Rotary |
|---|---|---|---|---|---|---|---|
| `VMC-3X-IN` | 3-axis VMC (inch) | MILL DEFAULT | 1_3AXGEN_VMC | 10000 | 400 | 24 | none |
| `VMC-3X-MM` | 3-axis VMC (metric) | MILL DEFAULT MM | 1_3AXGEN_VMC | 10000 | 400 | 24 | none |
| `VMC-4X-A-IN` | 4-axis VMC, A rotary (inch) | MILL 4 - AXIS VMC | 2_4AXGEN_VMCTA | 10000 | 400 | 24 | A, continuous |
| `HMC-4X-B-IN` | 4-axis HMC, B table (inch) | MILL 4 - AXIS HMC | 3_4AXGEN_HMCTB | 12000 | 500 | 60 | B, continuous |
| `HMC-4X-B-MM` | 4-axis HMC, B table (metric) | MILL 4 - AXIS HMC MM | 3_4AXGEN_HMCTB | 12000 | 500 | 60 | B, continuous |

Paths in the profiles start with `{SHARED}`: the shared Mastercam 2027 folder. The harness finds it from
`MCAM_SHARED_DIR`, a mapped `M:\Shared Mastercam 2027`, or the default `C:\Users\Public\Documents\Shared Mastercam 2027`.

## What the machine checks do

For every posted program the harness (`_harness/machines.py`) runs:

* **Envelope**: every move converted to machine coordinates with the simplified model
  `machine = program + work offset (+ tool gauge length on Z)` and checked against the simulation machine's axis
  travel. Rotary positions are checked against the rotary axis, and the program is checked against the spindle, feed and
  magazine limits.
* **`check_nc_file` with travel limits**: the server's own NC review, given the same travel converted into program
  coordinates for the work offset.
* **A diagram** (`machine_envelope.png`) of the program motion inside the travel, top and side.

The envelope check is not a collision check: it does not model the fixture, the tool holder or the head. Prove every
program on the machine (or in Mastercam's Machine Simulation) as usual.

## Measured on these machines

* The HMC posts each face in its own coordinates and work offset with front B0, right B-90, back B-180, left B90
  (`03 HMC Cube`).
* The HMC post outputs a B position for a Top tool plane, which a horizontal cannot reach, without reporting an error
  (`03 HMC Cube`, `06 Run Job`).
* An inch part run on a metric machine definition posts in inch (`06 Run Job`).
