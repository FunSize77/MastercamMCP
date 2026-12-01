# Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `BridgeUnavailable` / no bridge listening | Mastercam is not running or the MCP Bridge add-in is not loaded: Add-Ins > MCP Bridge, or reinstall with `-Startup`. |
| `version_warning` in `mastercam_status` | The add-in and server are different releases. Close Mastercam, reinstall, restart. |
| `scripts_warning` | `execute_csharp` is on in the server but off in Mastercam: set `MCAM_MCP_ALLOW_SCRIPTS=1` for the user and restart Mastercam. |
| A create returns `regenerated: false` | Read `warning` and `mastercam_messages`. Typical: chain open for a pocket, tool too big for the shape, depth above top of stock. |
| Cut is shallower than asked | Stock to leave on floors, or top of stock / depth incremental. `get_operation_parameters` and check `Linking` and `CutParams.LeaveStock`. |
| Wrong side of the line | `comp_side`: closed chains run clockwise, so left = outside, right = inside. |
| A call times out and Mastercam then calculates no toolpaths | Mastercam is waiting for Enter in its prompt area (e.g. a remachining stock preview, "Press [Enter] to continue"), which is not a dialog. The tools turn the remachining stock preview off; with `execute_csharp`, set `Remachining.DisplayStock` false yourself. Restart Mastercam if it stays stuck. |
| `AmbiguousDepth` | The level has the outline at several Z. Pass `chain.depth`. |
| `post_errors: true` | The post reported errors, usually a plane the machine cannot reach. Do not run the file. |
| `dirty_operations` after posting | Those operations posted no motion: regenerate, fix, post again. |
| Timeout | Mastercam is busy (a long regeneration) or a dialog is waiting. Look at the window; raise the timeout. |
| Several Mastercam windows | `mastercam_status` lists them; `select_mastercam` the right pid. |
