# Choosing toolpaths, and the defaults applied

| Feature | Toolpath | Notes |
|---|---|---|
| Top face | `create_facing` with the part outline | Face mill; `depth` is the final Z. `stepover` default 75% of the tool. |
| Outside profile | `create_contour`, `comp_side: left` (closed chains run clockwise) | Rough with `leave_stock`, finish in a second contour. |
| Closed pocket | `create_pocket` | Inner closed chains are islands. Helical/ramp entry is Mastercam's default. |
| Open slot / open pocket | `create_pocket subtype: open` or a contour | |
| Round hole or bore (pre-drilled or not) | `create_circle_mill` / `create_helix_bore` | See `holes`. |
| Drilled / tapped holes | `create_drill` | See `holes`. |
| Anything else (3D, dynamic, chamfer by model) | `import_operations` from a library, or `execute_csharp` | |

## What every create_* does for you

* **Starts from the machine's default settings.** Mastercam itself would copy the last operation of the same type in the
  machine group (a plain drill after a tap came out as a tap). Only what you pass changes the defaults.
* **Stock to leave is 0** unless given (`leave_stock` walls, `leave_stock_floor` floors), so the depth asked for is the
  depth cut. Mastercam's own default would leave .05 (1 mm).
* **Stepovers follow the tool**: pocket 50%, facing 75% (Mastercam's are fixed distances for one tool size).
* **Contour lead in/out** lines and arcs are 100% of the tool diameter (Mastercam's own come up as a fixed .5, which
  swings a small tool far off the part). `lead: {line, arc_radius}` changes them, `lead: false` turns them off; inside
  a tight pocket wall make them smaller than the gap.
* **Oscillate contours** (`subtype: oscillate_2d`) move the tool up and down along the wall to spread flute wear.
  `oscillate: {distance, depth}` sets one wave's length and its height (Mastercam's defaults are 2 and .5). `depth`
  stays the deepest Z: the contour runs `oscillate.depth` above it (Mastercam itself would cut that far *below* the
  depth). Mastercam warns when the flute length is shorter than the oscillation distance.
* **Heights are absolute** when you give them (see `linking`).
* **H and D numbers** come from the tool unless `length_offset` / `diameter_offset` are given.
* **Feeds and speeds** come from the tool unless given (`spindle_speed`, `feed_rate`, `plunge_rate`, `retract_rate`).
* The tool plane is `plane` if given, otherwise the current tool plane (`get_state`).

## Depth cuts and passes

`depth_cuts: {max_rough_step, finish_cuts, finish_step}` turns on multiple Z steps. Without it the operation cuts at
full depth in one pass: fine for a finish contour, wrong for a deep rough.

## Pocket corners

Mastercam's 2D pocket rounds every tool-center corner by `TrochoidalCuts.SmoothingRadius` (default .1 / 2.5 mm), on
the finish pass too. When a pocket's corner radius minus the tool radius is smaller than that, material is left in the
corners: set it lower with `set_operation_parameters {"TrochoidalCuts.SmoothingRadius": 0.01}`.

## Checking the result

`regenerated: true` only means a toolpath exists. Check `operation_stats` (deepest Z, XY reach), `screenshot`, and after
posting `check_nc_file`. Anything you set through `parameters` is applied as given: read it back with
`get_operation_parameters` if in doubt.
