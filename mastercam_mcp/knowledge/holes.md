# Holes

## Picking the holes

`create_drill`, `create_circle_mill` and `create_helix_bore` take any combination of:

* `entity_ids`: arcs or points,
* `arc_diameter` (+ `tolerance`, default .001): every full circle of that size,
* `positions`: `[[x, y], [x, y, z], ...]` in the operation's plane,
* `bolt_circle`: `{diameter, count, start_angle, center, z}` or a list of them, like a print callout.

Drill points are copies of the picked arcs or points: deleting the circles later does not change the drill.

## Cycles (`create_drill cycle`)

| cycle | use |
|---|---|
| `drill` | spot drills, shallow holes (G81/G82 with `dwell`) |
| `peck` | deep holes, full retract (G83); `peck` = peck depth |
| `chip_break` | partial retract (G73) |
| `tap` | rigid or floating tap (G84; G74 with M4 for a `tap_lh` tool, whose operations get a negative, counterclockwise spindle speed). The tap tool needs `threads` (TPI, or pitch in mm) in `create_tool`, otherwise it posts F0. |
| `bore1`, `bore2` | bore cycles (feed out, or rapid out with spindle stop); `shift` for fine bore |
| `misc1`, `misc2` | post-specific cycles |

`dwell` defaults to 0 and `shift` to 0 (except bore cycles), because new operations otherwise carry stale values that
some posts print as P / Q.

## Spot, drill, tap sequence

Spot with a 90 degree spot drill to a depth that gives the chamfer you want (depth = chamfer diameter / 2 for 90 deg),
drill to full depth plus the drill point (0.3 x diameter for 118 deg), tap to thread depth. Check the drill size against
the thread (e.g. 10-24 uses a #25 / .1495, often a 5/32 is used) with the user.

## Round holes and counterbores

* `create_circle_mill`: an end mill circles the hole at each depth step. For pre-drilled holes, or with
  `roughing: {stepover}` to spiral out from the center. Helical entry is on and sized to fit the hole.
* `create_helix_bore`: helixes down from solid at `pitch` (default 10% of the tool diameter) with a finish pass at the
  bottom. Good for counterbores and holes from solid.
* `circle_diameter` must be bigger than the tool.
