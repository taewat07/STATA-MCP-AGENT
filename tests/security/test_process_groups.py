from __future__ import annotations

import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest

from stata_mcp.execution.base import CancellationToken, ExecutionRequest
from stata_mcp.execution.batch import BatchBackend
from stata_mcp.execution.controller import ExecutionController
from stata_mcp.runs.artifacts import prepare_run_artifacts
from stata_mcp.runs.model import RunRecord, RunStatus
from stata_mcp.runs.naming import create_run_stem, uuid7
from stata_mcp.runs.store import RunStore

FAKE_STATA = Path(__file__).parents[1] / "fixtures" / "fake_stata.py"


def process_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.mark.security
@pytest.mark.skipif(os.name != "posix", reason="POSIX process-group assertion")
def test_timeout_kills_descendant_process_group(tmp_path: Path) -> None:
    now = datetime.now(UTC)
    run_id = uuid7(now=now, random_bits=55)
    name = "descendant-timeout-check"
    record = RunRecord(
        run_id=run_id,
        project_id=UUID("018f7284-7bed-7f37-a9a6-91fdca3b78c2"),
        run_name=name,
        stem=create_run_stem(name, now=now, run_id=run_id),
        actor_type="agent",
        actor_client="security-test",
        working_directory=tmp_path,
        created_at=now,
    )
    store = RunStore(tmp_path)
    store.create(record)
    artifacts = prepare_run_artifacts(tmp_path, record, "* FAKE:SPAWN_CHILD\n")
    pid_path = artifacts.run_directory / "child.pid"
    result = ExecutionController(store, BatchBackend(), artifact_root=tmp_path).execute(
        run_id,
        ExecutionRequest(
            command=(sys.executable, str(FAKE_STATA)),
            dofile=artifacts.dofile,
            working_directory=artifacts.run_directory,
            log_path=artifacts.log,
            smcl_path=artifacts.smcl,
            timeout_seconds=0.2,
            environment={"STATA_MCP_CHILD_PID_PATH": str(pid_path)},
        ),
        cancellation=CancellationToken(),
    )
    child_pid = int(pid_path.read_text(encoding="utf-8"))
    deadline = time.monotonic() + 2
    while process_exists(child_pid) and time.monotonic() < deadline:
        time.sleep(0.02)

    assert result.status is RunStatus.FAILED
    assert result.error_code == "TIMEOUT"
    assert not process_exists(child_pid)
