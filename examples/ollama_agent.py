"""Minimal agent loop: a local Ollama model driving the Mastercam MCP server over stdio.

Shows that the server works with any model that supports tool calling, not just one vendor's.

    python examples/ollama_agent.py --model qwen3:8b --tools core "Check Mastercam and describe the open part."

Needs Ollama running locally (http://127.0.0.1:11434) and a model with tool support. Everything stays on this PC.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SYSTEM = (
    "You drive Mastercam through tools. Call tools to get facts; never invent results. "
    "Start with mastercam_status. Do not change anything the user did not ask for."
)


def _attr(obj, new: str, old: str):
    """MCP SDK 2.x uses snake_case attributes, 1.x camelCase."""
    return getattr(obj, new, None) if hasattr(obj, new) else getattr(obj, old)


def ollama_chat(url: str, model: str, messages: list, tools: list) -> dict:
    body = json.dumps({"model": model, "messages": messages, "tools": tools, "stream": False}).encode()
    req = urllib.request.Request(url.rstrip("/") + "/api/chat", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as resp:
        return json.loads(resp.read())["message"]


async def run(args: argparse.Namespace) -> None:
    env = {**os.environ, "MCAM_MCP_TOOLS": args.tools}
    params = StdioServerParameters(command=sys.executable, args=["-m", "mastercam_mcp"], env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            listed = (await session.list_tools()).tools
            tools = [{"type": "function", "function": {"name": t.name, "description": t.description or "",
                                                       "parameters": _attr(t, "input_schema", "inputSchema")}} for t in listed]
            print(f"[{len(tools)} tools, model {args.model}]", flush=True)
            messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": args.prompt}]
            for _ in range(args.max_steps):
                msg = await anyio.to_thread.run_sync(lambda: ollama_chat(args.ollama, args.model, messages, tools))
                messages.append(msg)
                calls = msg.get("tool_calls") or []
                if not calls:
                    print("\n" + (msg.get("content") or "").strip())
                    return
                for call in calls:
                    fn = call["function"]
                    name, fargs = fn["name"], fn.get("arguments") or {}
                    if isinstance(fargs, str):
                        fargs = json.loads(fargs or "{}")
                    print(f"-> {name} {json.dumps(fargs)[:200]}", flush=True)
                    res = await session.call_tool(name, fargs)
                    text = "\n".join(getattr(c, "text", "") for c in res.content)
                    if _attr(res, "is_error", "isError"):
                        text = "ERROR: " + text
                    messages.append({"role": "tool", "tool_name": name, "content": text[: args.max_result_chars]})
            print("\n[stopped after max steps]")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("prompt")
    ap.add_argument("--model", default="qwen3:8b")
    ap.add_argument("--tools", default="core", help="MCAM_MCP_TOOLS profile (core keeps small models focused)")
    ap.add_argument("--ollama", default="http://127.0.0.1:11434")
    ap.add_argument("--max-steps", type=int, default=12)
    ap.add_argument("--max-result-chars", type=int, default=6000)
    anyio.run(run, ap.parse_args())


if __name__ == "__main__":
    main()
