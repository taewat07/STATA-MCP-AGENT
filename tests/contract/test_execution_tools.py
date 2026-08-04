from __future__ import annotations

import sys
import time
from pathlib import Path

import pandas as pd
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
async def test_prepare_execute_status_and_artifact_read_contract(tmp_path: Path) -> None:
    server = create_server(
        process_working_directory=tmp_path,
        stata_command=(sys.executable, str(FAKE_STATA)),
    )
    structured(await server.call_tool("project_init", {"artifact_dir": "analysis/stata"}))
    prepared = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": "simple-quality-check",
                "dofile_content": "* FAKE:SUCCESS\ndisplay 1",
                "intent": "Simple execution quality check",
            },
        )
    )
    run_id = prepared["run"]["run_id"]

    executed = structured(await server.call_tool("run_execute", {"run_id": run_id}))
    status = structured(await server.call_tool("run_status", {"run_id": run_id}))
    log_name = Path(prepared["data"]["log"]).name
    artifact = structured(
        await server.call_tool(
            "artifact_read",
            {"run_id": run_id, "relative_path": log_name},
        )
    )

    assert executed["ok"] is True
    assert executed["run"]["status"] == "completed"
    assert executed["data"]["process_return_code"] == 0
    assert status["run"]["status"] == "completed"
    assert "completed" in artifact["data"]["content"]


@pytest.mark.contract
@pytest.mark.asyncio
async def test_background_run_can_be_cancelled_without_orphan_state(tmp_path: Path) -> None:
    server = create_server(
        process_working_directory=tmp_path,
        stata_command=(sys.executable, str(FAKE_STATA)),
    )
    structured(await server.call_tool("project_init", {"artifact_dir": "analysis/stata"}))
    plan = structured(
        await server.call_tool(
            "plan_prepare",
            {
                "draft": {
                    "analysis_type": "descriptive",
                    "objective": "Verify cancellable background execution.",
                    "population": "Synthetic fake-backend observations.",
                    "outcome": "Execution lifecycle status.",
                    "variable_mapping": "Fake backend status fields.",
                    "missing_data_strategy": "No analytical variables.",
                    "reporting_requirements": "Report terminal status.",
                    "privacy_limitations": "No patient data.",
                    "runtime_plan": "Run in background and permit cancellation.",
                }
            },
        )
    )
    structured(
        await server.call_tool(
            "plan_approve",
            {
                "plan_id": plan["data"]["plan_id"],
                "approved_by": "contract-test",
                "expected_plan_sha256": plan["data"]["content_sha256"],
                "approval_statement": "I approve this analysis plan",
            },
        )
    )
    prepared = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": "cancel-long-quality-check",
                "dofile_content": "* FAKE:SLEEP=5\ndisplay 1",
                "intent": "Simple execution cancellation check",
                "plan_id": plan["data"]["plan_id"],
                "plan_scope": plan["data"]["scope"],
            },
        )
    )
    run_id = prepared["run"]["run_id"]
    started = structured(
        await server.call_tool("run_execute", {"run_id": run_id, "background": True})
    )
    cancelled = structured(
        await server.call_tool(
            "run_control",
            {"run_id": run_id, "action": "cancel"},
        )
    )
    deadline = time.monotonic() + 2
    status = structured(await server.call_tool("run_status", {"run_id": run_id}))
    while status["run"]["status"] == "running" and time.monotonic() < deadline:
        time.sleep(0.02)
        status = structured(await server.call_tool("run_status", {"run_id": run_id}))

    assert started["run"]["status"] == "running"
    assert cancelled["data"]["cancellation_requested"] is True
    assert status["run"]["status"] == "cancelled"


@pytest.mark.contract
@pytest.mark.asyncio
async def test_data_inspect_returns_metadata_before_bounded_preview(tmp_path: Path) -> None:
    data_path = tmp_path / "cohort.csv"
    pd.DataFrame({"outcome": [0, 1, None], "age": [40, 51, 62]}).to_csv(
        data_path,
        index=False,
    )
    server = create_server(process_working_directory=tmp_path)
    structured(await server.call_tool("project_init", {"artifact_dir": "analysis/stata"}))

    inspected = structured(
        await server.call_tool(
            "data_inspect",
            {"data_path": "cohort.csv", "preview_rows": 2},
        )
    )

    assert inspected["ok"] is True
    assert inspected["data"]["rows"] == 3
    assert inspected["data"]["columns"][0]["missing"] == 1
    assert len(inspected["data"]["preview"]) == 2
    assert inspected["warnings"]

    metadata_only = structured(
        await server.call_tool("data_inspect", {"data_path": "cohort.csv"})
    )
    assert metadata_only["data"]["preview"] == []
