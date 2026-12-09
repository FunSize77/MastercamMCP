# 07 Turned Shaft: building the toolpath template

The test models the shaft. You program it once in Mastercam, the normal way. Afterwards the test opens your file,
checks that lathe ops can't be edited through the MCP, regenerates, posts and checks the NC against the design. About 20–30 minutes.

## Start

1. Run the test once (`python "tests/live/parts/run_tests.py" 07`). It saves the model and the bar stock solid to
   `07 Turned Shaft/results/07 Turned Shaft.mcam`.
2. Open that file and add **Machine Type > Lathe > Default** (`LATHE DEFAULT.MCAM-LMD`, inch).
3. Stock setup (left spindle): **Ø2.0 bar from Z+.05 to Z-3.5**. Either the cylinder settings or the stock solid on
   level 2 works. Chuck jaws gripping the bar past Z-3.0.
4. Material: 6061 aluminum. Choose your own feeds and speeds.

Z0 is the front face and X is diameter. Keep the part where the test built it.

## Operations

Use these exact names and tool numbers: the test finds the operations by name. The toolpath type in brackets is a
suggestion; any equivalent Mastercam toolpath is fine.

| # | Name | Tool | What |
|---|---|---|---|
| 1 | `FACE` | T0101 80° CNMG 432 (R1/32) OD rough | Face Z+.05 to Z0 [Face] |
| 2 | `ROUGH OD` | T0101 | Rough the outside profile to Z-2.8. Leave .01 on X and .005 on Z; depth of cut about .06. Skip the groove [Rough] |
| 3 | `FINISH OD` | T0202 35° VNMG 331 (R1/64) OD finish | Finish the outside profile Z0 to Z-2.8: chamfers, Ø.75, relief, Ø1.25, R.125, Ø1.75. Plunge into the groove off [Finish] |
| 4 | `DRILL` | T0505 Ø.375 drill, 118° | .75 deep to full diameter (point at Z-.8627), peck .25 [Drill] |
| 5 | `GROOVE` | T0404 .125 wide OD groove | Ø1.55 groove from Z-2.3 to Z-2.425: one plunge, it is exactly the insert width [Groove] |
| 6 | `THREAD` | T0606 OD thread, 60° | 3/4-10 UNC external, Z-.05 to Z-1.0 (the relief starts at Z-1.0) [Thread] |
| 7 | `CUTOFF` | T0707 .125 cutoff blade | Part off at Z-2.75 (back face of the part) [Cutoff] |

Make sure all seven regenerate and post with no errors.

## Save

Save as `07 Turned Shaft/template/07 Turned Shaft template.mcam`. That folder is committed; `results/` is not.

## As built (2026-12-01)

The committed template follows the table above. It uses Lathe Default, a Ø2.0 x 3.55 bar from Z+.05, chuck jaws
gripping .5 at Z-3.0, and 6061.
The turn profile (X = radius) is on level 3, `TURN PROFILE`.

| Op | Settings |
|---|---|
| `FACE` | 800 SFM, max 3000 RPM |
| `ROUGH OD` | .012 ipr, .06 depth of cut, leaves .01 X / .005 Z |
| `FINISH OD` | 1000 SFM, .004 ipr. Plunging is on, so the Ø.6 relief behind the thread is cut; the groove is not in the finish chain |
| `DRILL` | 2000 RPM, .006 ipr, peck .25, flood on |
| `GROOVE` | 500 SFM, .002 ipr, one plunge to Ø1.55 at Z-2.425 (the tool's reference corner) |
| `THREAD` | G76, minor Ø.6309, 8 passes, 800 RPM |
| `CUTOFF` | 400 SFM, .002 ipr. It posts Z-2.875, the blade's reference side, for a cut face at Z-2.75 |

The posted NC has each op name as a comment.
