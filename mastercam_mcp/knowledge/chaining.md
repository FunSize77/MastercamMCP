# Chaining

`chain` tells contour, pocket and facing which curves to machine.

* `{"entity_ids": [..]}` chains exactly those curves (ids from `list_geometry` or `create_geometry`). Most precise.
* `{"level": n}` chains the curves on that level that lie **flat in the tool plane**. Vertical edges of a solid's
  wireframe are ignored, so they cannot create branches.
* If those curves are at several depths (the same outline at the top and the bottom of the part), you must say which:
  `{"level": 1, "depth": 0}` or `"depth": "all"`. The error `AmbiguousDepth` lists the depths found.
* `closed_only: true` drops open chains (pockets use closed chains only).

## Cutter side

Closed chains are oriented **clockwise seen from the tool plane**. So for a closed profile:

* `comp_side: left` = outside of the shape (an OD profile),
* `comp_side: right` = inside (a pocket wall cut with a contour).

Open chains run in the drawn direction of their curves, starting at the first one drawn (database order), so draw
an open profile end to end in the direction you want to cut it: `comp_side: left` is left of that direction. On its
own Mastercam picks either end, and a slot drawn top edge, end, bottom edge came back reversed and was cut on the
outside. Still check every open-chain contour before posting: `operation_stats` gives the toolpath extents in
**world / WCS** coordinates (not the tool plane), so convert the wall you expect into world X/Y/Z and compare.

## When chaining fails

* `NoChains`: wrong level, or the curves do not lie flat in the plane. `list_geometry` and check their Z.
* `ChainMismatch`: Mastercam chained a curve you did not ask for (touching geometry). Pass `entity_ids`.
* `ChainDirection`: the geometry is not flat in that plane, so the cutter side would be unknown.

Solids often have no wireframe on the edges you need. Draw it with `create_geometry` (rectangles with corner radius,
circles, polylines) on its own level, at the right Z, and chain that.
