from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from stata_mcp.mcp.server import CANONICAL_TOOLS, COMPATIBILITY_ALIASES, create_server


@pytest.mark.contract
@pytest.mark.asyncio
async def test_expected_tools_and_deprecation_metadata(tmp_path: Path) -> None:
    tools = await create_server(process_working_directory=tmp_path).list_tools()
    by_name = {tool.name: tool for tool in tools}

    assert set(by_name) == set(CANONICAL_TOOLS) | set(COMPATIBILITY_ALIASES)
    for alias, replacement in COMPATIBILITY_ALIASES.items():
        assert by_name[alias].meta == {
            "deprecated": True,
            "replacement": replacement,
            "removal": "0.3.0",
        }


@pytest.mark.contract
@pytest.mark.asyncio
async def test_every_tool_schema_matches_snapshot(tmp_path: Path) -> None:
    tools = await create_server(process_working_directory=tmp_path).list_tools()
    actual = {}
    for tool in sorted(tools, key=lambda item: item.name):
        schema = {"inputSchema": tool.inputSchema, "outputSchema": tool.outputSchema}
        canonical = json.dumps(schema, sort_keys=True, separators=(",", ":")).encode()
        actual[tool.name] = hashlib.sha256(canonical).hexdigest()
    snapshot = Path(__file__).parents[1] / "golden" / "mcp-tools.json"

    assert actual == json.loads(snapshot.read_text(encoding="utf-8"))


@pytest.mark.contract
@pytest.mark.asyncio
async def test_real_stdio_handshake_lists_expected_tools(tmp_path: Path) -> None:
    parameters = StdioServerParameters(
        command=str(Path(sys.executable).parent / "stata-mcp"),
        args=["server", "--transport", "stdio"],
        cwd=tmp_path,
    )
    async with (
        stdio_client(parameters) as (reader, writer),
        ClientSession(reader, writer) as session,
    ):
        await session.initialize()
        response = await session.list_tools()

    assert {tool.name for tool in response.tools} == set(CANONICAL_TOOLS) | set(
        COMPATIBILITY_ALIASES
    )
    assert list(tmp_path.iterdir()) == []
