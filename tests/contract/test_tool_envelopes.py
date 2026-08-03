from __future__ import annotations

from pathlib import Path

import pytest

from stata_mcp.mcp.server import create_server


def structured(result: object) -> dict[str, object]:
    assert isinstance(result, tuple)
    payload = result[1]
    assert isinstance(payload, dict)
    return payload


@pytest.mark.contract
@pytest.mark.asyncio
async def test_project_tools_return_uniform_success_envelopes(tmp_path: Path) -> None:
    server = create_server(process_working_directory=tmp_path)

    status = structured(await server.call_tool("project_status", {}))
    initialized = structured(
        await server.call_tool(
            "project_init",
            {"artifact_dir": "research-output/stata", "project_name": "Trial analysis"},
        )
    )

    assert status["ok"] is True
    assert status["data"]["initialized"] is False
    assert status["data"]["workspace"] == str(tmp_path)
    assert status["data"]["execution"]["backend"] == "batch"
    assert status["warnings"] == []
    assert status["run"] is None
    assert status["error"] is None
    assert initialized["ok"] is True
    assert initialized["data"]["artifact_dir"] == "research-output/stata"
    assert initialized["warnings"] == []
    assert initialized["run"] is None
    assert initialized["error"] is None


@pytest.mark.contract
@pytest.mark.asyncio
async def test_known_failure_uses_stable_code_not_exception_contract(tmp_path: Path) -> None:
    result = structured(
        await create_server(process_working_directory=tmp_path).call_tool(
            "project_init",
            {"artifact_dir": "/forbidden/absolute/path"},
        )
    )

    assert result["ok"] is False
    assert result["data"] is None
    assert result["warnings"] == []
    assert result["run"] is None
    assert result["error"]["code"] == "PROJECT_INIT_INVALID"
    assert isinstance(result["error"]["message"], str)
