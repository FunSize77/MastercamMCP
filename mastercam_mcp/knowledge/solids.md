# Solid models: the part and the stock blank

Model a part (or the blank it starts from) in Mastercam from wireframe profiles. Every fact here was measured on
Mastercam 2027.

## Steps

1. Draw one closed profile per feature with `create_geometry`, in the plane the feature needs:
   * an extrusion: in `top` (or any plane) at the depth where it starts (`z`);
   * a revolve: in a plane that holds the axis. For a turned part about Z, draw the half profile in `front`: x is the
     radius, y is Z. Close it along the axis.
2. `create_solid`:
   * `type: "extrude"`: `distance` runs along the plane's +Z (from `top`, -0.5 cuts down .5). Add `both_directions`
     or a `draft_angle` in degrees (negative narrows along the extrusion: a drafted pocket).
   * `type: "revolve"`: `axis: {"from": [...], "to": [...]}` in world (a line is drawn for it), or `axis_id`.
     `start_angle` and `end_angle` default to a full turn.
   * `operation`: `new` body, `cut` from a body, `add` a boss. With more than one body, pass `body`.
3. Aim later features from `list_solids`. A flat face has a `normal` and a box (`min`/`max`), so the up-facing face
   with `max[2] = -1` is a floor at Z-1. `list_solids normal=[0,0,1]` lists only up-facing faces. Round faces report
   their axis and radius, cones their half angle, spheres their center, tori major and minor radius. `edges: true`
   adds every edge's start, middle and end point (find the circular edge at a radius and Z).
4. `fillet_solid` or `chamfer_solid` with face tags (every edge of the face: a pocket floor fillets all around) or
   edge tags.
5. `boolean_solids remove` subtracts tool bodies (a drill body from a shaft); the tools are used up.
6. The stock blank: put it on its own level (`set_level` 'PART STOCK', active) and build it as a new body after the
   part, then `set_stock mode=entity entity_id=<its id>`.

Every command returns the bodies (`created_bodies`, `removed_bodies`) and each new face with its type and position.
Check them: a cut that added no faces missed.

## Measured behaviour

* Profiles must meet exactly. An arc that ends 4e-6 in off its line still chains closed, but the solid fails (Mastercam
  says "would result in a disjoint body"). `create_solid` then answers `ProfileGap` with the size of the gap. Compute
  end angles and points (for example `atan2`) instead of rounding them.
* A drafted cut with `draft_angle: -10` gives walls whose normals lean 10 degrees and cone corners with a 10 degree
  half angle.
* Mastercam reports face sizes in meters internally; `list_solids` converts them to the part's units.
* A ring-shaped flat face (a turned shoulder) has no normal in Mastercam's face query; `list_solids` takes it from the
  face's outer boundary loop, which runs counterclockwise about the outward normal.
* After a boolean remove, Mastercam keeps the used-up tool body in its history; `list_solids` leaves it out.
* An exported STL reads slightly under the true volume on round faces (0.16 % on a turned shaft): use it to compare
  models, not as an exact volume.
