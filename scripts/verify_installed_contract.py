"""Smoke-test MCP discovery from an installed wheel, outside its source tree."""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

EXPECTED = {
    "artifact_read",
    "data_inspect",
    "graph_get",
    "plan_approve",
    "plan_prepare",
    "project_init",
    "project_status",
    "results_get",
    "run_control",
    "run_execute",
    "run_prepare",
    "run_status",
    "stata_help",
}


async def verify() -> None:
    with tempfile.TemporaryDirectory() as directory:
        executable = Path(sys.executable).parent / "stata-mcp"
        parameters = StdioServerParameters(
            command=str(executable), args=["server"], cwd=directory
        )
        async with (
            stdio_client(parameters) as (reader, writer),
            ClientSession(reader, writer) as session,
        ):
            await session.initialize()
            tools = await session.list_tools()
        names = {tool.name for tool in tools.tools}
        missing = EXPECTED - names
        if missing:
            raise RuntimeError(
                f"installed wheel is missing canonical MCP tools: {sorted(missing)}"
            )
        if list(Path(directory).iterdir()):
            raise RuntimeError("installed MCP startup created workspace artifacts")
    print("Installed-wheel MCP handshake and no-startup-mutation contract passed.")


if __name__ == "__main__":
    asyncio.run(verify())
