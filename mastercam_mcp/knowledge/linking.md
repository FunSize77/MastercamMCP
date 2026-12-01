# Linking heights

`linking: {clearance, retract, feed_plane, top_stock, depth_incremental, clearance_on, retract_on, rapid_retract}`

* Every height you give is **absolute Z in the tool plane** unless you add the matching `*_incremental: true`.
  Mastercam's own default for a new operation is incremental, which surprises people: a "retract .25" would be .25 above
  the top of stock, not Z.25.
* `depth` (the operation argument) is the final Z: absolute unless `linking.depth_incremental`.
* `top_stock` is where the material starts. Depth cuts are counted from it.
* Heights you do not give stay at the machine's defaults.

## Drilling

For drill cycles `feed_plane` is the **R plane**. Drill cycles have **one** absolute/incremental setting for the retract
and the R plane: Mastercam keeps them equal and silently drops a different value. The tool sets the retract's mode to
the R plane's. A retract given in the other mode is converted through an absolute `top_stock` (retract .25 absolute over
a Z-.5 top of stock becomes .75 incremental), and refused without one. For holes at several levels give the R plane
and the retract incrementally (each hole then gets its own R above its own top).

## Typical values (inch)

clearance 1.0, retract .25, feed plane .1, top of stock 0 for a finished top face; facing: top of stock at the raw
stock top. Ask the user for their shop's values.
