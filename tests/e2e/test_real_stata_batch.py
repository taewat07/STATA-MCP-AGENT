from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest

from stata_mcp.execution.base import ExecutionRequest
from stata_mcp.execution.batch import BatchBackend
from stata_mcp.execution.controller import ExecutionController
from stata_mcp.runs.artifacts import prepare_run_artifacts
from stata_mcp.runs.model import RunRecord, RunStatus
from stata_mcp.runs.naming import create_run_stem, uuid7
from stata_mcp.runs.store import RunStore

STATA_MP = Path("/Applications/StataNow/StataMP.app/Contents/MacOS/stata-mp")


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
