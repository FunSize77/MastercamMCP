# Linking heights

`linking: {clearance, retract, feed_plane, top_stock, depth_incremental, clearance_on, retract_on, rapid_retract}`

* Every height you give is **absolute Z in the tool plane** unless you add the matching `*_incremental: true`.
  Mastercam's own default for a new operation is incremental, which surprises people: a "retract .25" would be .25 above
  the top of stock, not Z.25.
* `depth` (the operation argument) is the final Z: absolute unless `linking.depth_incremental`.
* `top_stock` is where the material starts. Depth cuts are counted from it.
* Heights you do not give stay at the machine's defaults.

## Drilling

For drill cycles `feed_plane` is the **R plane**. Mastercam adds the top of stock to an absolute R plane, so when you give
`top_stock` with an absolute `feed_plane` the tool converts it to the same height as an increment above the stock (an R
of .1 over a face at Z-.325 must post R-.225, not R-.55).

## Typical values (inch)

clearance 1.0, retract .25, feed plane .1, top of stock 0 for a finished top face; facing: top of stock at the raw
stock top. Ask the user for their shop's values.
