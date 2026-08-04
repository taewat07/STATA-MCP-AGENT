from __future__ import annotations

import sys
from pathlib import Path

import pytest

from stata_mcp.mcp.server import create_server

FAKE_STATA = Path(__file__).parents[1] / "fixtures" / "fake_stata.py"


def structured(result: object) -> dict[str, object]:
    assert isinstance(result, tuple)
    payload = result[1]
    assert isinstance(payload, dict)
    return payload


@pytest.mark.contract
@pytest.mark.asyncio
async def test_results_get_returns_typed_results_bound_to_completed_run(tmp_path: Path) -> None:
    server = create_server(
        process_working_directory=tmp_path,
        stata_command=(sys.executable, str(FAKE_STATA)),
    )
    structured(await server.call_tool("project_init", {"artifact_dir": "analysis/stata"}))
    prepared = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": "typed-result-contract",
                "dofile_content": "* FAKE:STRUCTURED_RESULTS\ndisplay 1",
                "intent": "Simple typed result contract check",
            },
        )
    )
    run_id = prepared["run"]["run_id"]
    structured(await server.call_tool("run_execute", {"run_id": run_id}))

    result = structured(await server.call_tool("results_get", {"run_id": run_id}))

    assert result["ok"] is True
    assert result["run"]["run_id"] == run_id
    assert result["data"]["reproducible"] is True
    assert result["data"]["results"] == [
        {
            "namespace": "r",
            "name": "N",
            "type": "scalar",
            "value": 74,
            "row_names": None,
            "column_names": None,
        },
        {
            "namespace": "e",
            "name": "cmd",
            "type": "macro",
            "value": "regress",
            "row_names": None,
            "column_names": None,
        },
        {
            "namespace": "e",
            "name": "b",
            "type": "matrix",
            "value": [[-0.25, 1.5]],
            "row_names": ["outcome"],
            "column_names": ["age", "_cons"],
        },
    ]

    log = Path(prepared["data"]["log"])
    log.write_text(log.read_text(encoding="utf-8") + "tampered\n", encoding="utf-8")
    rejected = structured(await server.call_tool("results_get", {"run_id": run_id}))
    assert rejected["error"]["code"] == "RESULT_PROVENANCE_INVALID"
