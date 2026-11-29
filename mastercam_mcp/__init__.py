"""Mastercam MCP server: lets AI agents drive Mastercam through the Model Context Protocol.

Two halves:

* ``plugin/McamMcp`` - a NET-Hook add-in that runs inside Mastercam and executes
  JSON commands received over a local named pipe on Mastercam's UI thread.
* this package - an MCP server (stdio) that exposes those commands as MCP tools,
  plus higher-level workflows (``run_job``, setup sheets, launching Mastercam).
"""

__version__ = "1.0.2"
