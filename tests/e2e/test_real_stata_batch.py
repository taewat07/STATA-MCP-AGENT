from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest

from stata_mcp.execution.base import ExecutionRequest
from stata_mcp.execution.batch import BatchBackend
from stata_mcp.execution.controller import ExecutionController
from stata_mcp.mcp.server import create_server
from stata_mcp.runs.artifacts import prepare_run_artifacts
from stata_mcp.runs.model import RunRecord, RunStatus
from stata_mcp.runs.naming import create_run_stem, uuid7
from stata_mcp.runs.store import RunStore

STATA_MP = Path("/Applications/StataNow/StataMP.app/Contents/MacOS/stata-mp")


def structured(result: object) -> dict[str, object]:
    assert isinstance(result, tuple)
    payload = result[1]
    assert isinstance(payload, dict)
    return payload


@pytest.mark.stata
def test_licensed_stata_batch_produces_terminal_provenance(tmp_path: Path) -> None:
    if not STATA_MP.is_file():
        pytest.skip("licensed StataMP is not installed at the standard macOS location")
    now = datetime.now(UTC)
    run_id = uuid7(now=now, random_bits=9)
    name = "licensed-stata-batch-check"
    record = RunRecord(
        run_id=run_id,
        project_id=UUID("018f7284-7bed-7f37-a9a6-91fdca3b78c2"),
        run_name=name,
        stem=create_run_stem(name, now=now, run_id=run_id),
        actor_type="agent",
        actor_client="licensed-stata-e2e",
        working_directory=tmp_path,
        created_at=now,
    )
    store = RunStore(tmp_path)
    store.create(record)
    artifacts = prepare_run_artifacts(tmp_path, record, "")
    dofile = "\n".join(
        (
            "version 17",
            "set more off",
            "capture log close _all",
            f'log using "{artifacts.smcl}", smcl replace name(mcp_smcl)',
            f'log using "{artifacts.log}", text replace name(mcp_text)',
            'display "STATA_MCP_E2E_OK"',
            "log close mcp_text",
            "log close mcp_smcl",
            "exit 0",
            "",
        )
    )
    artifacts.dofile.write_text(dofile, encoding="utf-8")
    request = ExecutionRequest(
        command=(str(STATA_MP),),
        dofile=artifacts.dofile,
        working_directory=artifacts.run_directory,
        log_path=artifacts.log,
        smcl_path=artifacts.smcl,
        timeout_seconds=30,
    )

    result = ExecutionController(store, BatchBackend(), artifact_root=tmp_path).execute(
        run_id,
        request,
    )

    persisted = store.get(run_id)
    assert result.status is RunStatus.COMPLETED, result.stderr
    assert result.process_return_code == 0
    assert result.stata_return_code is None
    assert persisted is not None and persisted.status is RunStatus.COMPLETED
    assert "STATA_MCP_E2E_OK" in artifacts.log.read_text(encoding="utf-8")
    assert (artifacts.run_directory / ".immutable").is_file()


@pytest.mark.stata
@pytest.mark.asyncio
async def test_mcp_managed_dofile_and_help_work_with_licensed_stata(tmp_path: Path) -> None:
    if not STATA_MP.is_file():
        pytest.skip("licensed StataMP is not installed at the standard macOS location")
    server = create_server(
        process_working_directory=tmp_path,
        stata_command=(str(STATA_MP),),
    )
    structured(await server.call_tool("project_init", {"artifact_dir": "analysis/stata"}))
    prepared = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": "licensed-mcp-smoke-check",
                "dofile_content": 'display "STATA_MCP_MANAGED_OK"',
                "intent": "Simple licensed Stata smoke check",
            },
        )
    )
    executed = structured(
        await server.call_tool(
            "run_execute",
            {"run_id": prepared["run"]["run_id"]},
        )
    )
    help_result = structured(await server.call_tool("stata_help", {"command": "display"}))

    assert executed["run"]["status"] == "completed"
    assert "STATA_MCP_MANAGED_OK" in Path(prepared["data"]["log"]).read_text(encoding="utf-8")
    assert help_result["ok"] is True
    assert "display" in help_result["data"]["content"].lower()


@pytest.mark.stata
@pytest.mark.asyncio
async def test_safe_path_macros_keep_real_stata_outputs_inside_run(tmp_path: Path) -> None:
    if not STATA_MP.is_file():
        pytest.skip("licensed StataMP is not installed at the standard macOS location")
    server = create_server(
        process_working_directory=tmp_path,
        stata_command=(str(STATA_MP),),
    )
    structured(await server.call_tool("project_init", {"artifact_dir": "analysis/stata"}))
    plan = structured(
        await server.call_tool(
            "plan_prepare",
            {
                    "draft": {
                        "analysis_type": "descriptive",
                        "objective": "Verify run-owned Stata output containment.",
                        "population": "Two synthetic observations created inside the run.",
                        "outcome": "A synthetic numeric value.",
                        "variable_mapping": "Synthetic value variable generated in-run.",
                        "missing_data_strategy": "No missing values are generated.",
                        "reporting_requirements": "Verify output containment and provenance.",
                        "privacy_limitations": "No patient data are used.",
                    }
            },
        )
    )
    plan_id = plan["data"]["plan_id"]
    approved = structured(
        await server.call_tool(
            "plan_approve",
            {
                "plan_id": plan_id,
                "approved_by": "licensed-stata-e2e",
                "expected_plan_sha256": plan["data"]["content_sha256"],
                "approval_statement": "I approve this analysis plan",
            },
        )
    )
    assert approved["data"]["status"] == "approved"
    prepared = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": "run-owned-output-check",
                "dofile_content": (
                    "clear\nset obs 2\ngenerate value = _n\n"
                    'save "$STATA_MCP_RUN_OUTPUTS/result.dta"'
                ),
                "intent": "Simple run-owned output check",
                "plan_id": plan_id,
                "plan_scope": plan["data"]["scope"],
            },
        )
    )
    executed = structured(
        await server.call_tool("run_execute", {"run_id": prepared["run"]["run_id"]})
    )
    output = Path(executed["run"]["artifact_dir"]) / "outputs" / "result.dta"

    assert executed["run"]["status"] == "completed"
    assert output.is_file()
    manifest = (Path(executed["run"]["artifact_dir"]) / "manifest.json").read_text(encoding="utf-8")
    assert "outputs/result.dta" in manifest
