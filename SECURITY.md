# Security

This server lets an AI agent drive Mastercam on your PC and read and write files there. Treat the agent's access as you
would a person sitting at that PC.

## What protects you by default

* **The add-in's named pipe accepts only the Windows user who runs Mastercam** (`PipeOptions.CurrentUserOnly`).
* **`execute_csharp` is off** in both the server and the add-in. It runs only when `MCAM_MCP_ALLOW_SCRIPTS=1` is set for
  both. It can do anything Mastercam can, so enable it only for clients and models you trust.
* **Files are limited by type.** Parts open only with CAD/CAM extensions; Save As writes `.mcam`; exports, screenshots and
  setup sheets write only their own types; `read_nc_file` / `check_nc_file` read only NC program extensions (extend
  with `MCAM_MCP_NC_EXTENSIONS`). Existing files are kept unless `overwrite` is set.
* **`MCAM_MCP_ALLOWED_DIRS`** (recommended) confines every path the server reads or writes to the folders you list.
* **HTTP mode (`--http`) listens on 127.0.0.1 only** and rejects requests whose Host header is not this server (DNS
  rebinding) or that come from a web page (any `Origin`). It has no authentication: do not expose it with `--host`
  unless a firewall or an authenticated tunnel you control is in front of it.

## Prompt injection

Text inside parts, file names, NC files or web pages the agent reads can try to give it instructions. Keep
`execute_csharp` off unless needed, set `MCAM_MCP_ALLOWED_DIRS`, and review what the agent did. Every toolpath and NC
program must be verified (simulation, prove-out) before it runs on a machine.

## Reporting a vulnerability

Please open a [private security advisory](../../security/advisories/new) on this repository rather than a public issue.
Include the version (`python -m mastercam_mcp --check`), what an attacker can do, and the steps to reproduce.
