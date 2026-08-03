from __future__ import annotations

import sys
import time
from concurrent.futures import ThreadPoolExecutor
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

NOW = datetime(2026, 8, 3, 14, 30, tzinfo=UTC)
FAKE_STATA = Path(__file__).parents[2] / "fixtures" / "fake_stata.py"


def prepared_run(random_bits: int) -> RunRecord:
    run_id = uuid7(now=NOW, random_bits=random_bits)
    name = f"fake-batch-check-{random_bits}"
    return RunRecord(
        run_id=run_id,
        project_id=UUID("018f7284-7bed-7f37-a9a6-91fdca3b78c2"),
        run_name=name,
        stem=create_run_stem(name, now=NOW, run_id=run_id),
        actor_type="agent",
        actor_client="fake-batch-test",
        working_directory=Path("/research/project"),
        created_at=NOW,
    )


def execute_fake(
    tmp_path: Path,
    marker: str,
    *,
    random_bits: int,
    timeout: float = 2,
    cancellation: CancellationToken | None = None,
):
    record = prepared_run(random_bits)
    store = RunStore(tmp_path)
    store.create(record)
    artifacts = prepare_run_artifacts(tmp_path, record, f"* {marker}\n")
    request = ExecutionRequest(
        command=(sys.executable, str(FAKE_STATA)),
        dofile=artifacts.dofile,
        working_directory=artifacts.run_directory,
        log_path=artifacts.log,
        smcl_path=artifacts.smcl,
        timeout_seconds=timeout,
    )
    controller = ExecutionController(store, BatchBackend(), artifact_root=tmp_path)
    result = controller.execute(record.run_id, request, cancellation=cancellation)
    return result, store, artifacts


@pytest.mark.integration
def test_fake_batch_success_persists_completed_before_return(tmp_path: Path) -> None:
    result, store, artifacts = execute_fake(tmp_path, "FAKE:SUCCESS", random_bits=1)

    assert result.status is RunStatus.COMPLETED
    assert result.process_return_code == 0
    assert result.stata_return_code is None
    assert result.error_code is None
    assert store.get(result.run_id).status is RunStatus.COMPLETED  # type: ignore[union-attr]
    assert artifacts.log.is_file() and artifacts.smcl.is_file()
    assert (artifacts.run_directory / ".immutable").is_file()


@pytest.mark.integration
def test_fake_batch_stata_error_is_separate_from_process_success(tmp_path: Path) -> None:
    result, store, _ = execute_fake(tmp_path, "FAKE:STATA_ERROR=198", random_bits=2)

    assert result.status is RunStatus.FAILED
    assert result.process_return_code == 0
    assert result.stata_return_code == 198
    assert result.error_code == "STATA_RETURN_CODE"
    assert store.get(result.run_id).status is RunStatus.FAILED  # type: ignore[union-attr]


@pytest.mark.integration
def test_fake_batch_timeout_kills_process_group_and_persists_failure(tmp_path: Path) -> None:
    started = time.monotonic()
    result, store, _ = execute_fake(
        tmp_path,
        "FAKE:SLEEP=5",
        random_bits=3,
        timeout=0.1,
    )

    assert time.monotonic() - started < 2
    assert result.status is RunStatus.FAILED
    assert result.error_code == "TIMEOUT"
    assert store.get(result.run_id).status is RunStatus.FAILED  # type: ignore[union-attr]


@pytest.mark.integration
def test_fake_batch_cancellation_kills_process_group(tmp_path: Path) -> None:
    cancellation = CancellationToken()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            execute_fake,
            tmp_path,
            "FAKE:SLEEP=5",
            random_bits=4,
            cancellation=cancellation,
        )
        time.sleep(0.1)
        cancellation.cancel()
        result, store, _ = future.result(timeout=2)

    assert result.status is RunStatus.CANCELLED
    assert result.error_code == "CANCELLED"
    assert store.get(result.run_id).status is RunStatus.CANCELLED  # type: ignore[union-attr]


@pytest.mark.integration
def test_fake_batch_process_crash_is_not_stata_return_code(tmp_path: Path) -> None:
    result, _, _ = execute_fake(tmp_path, "FAKE:PROCESS_EXIT=7", random_bits=5)

    assert result.status is RunStatus.FAILED
    assert result.process_return_code == 7
    assert result.stata_return_code is None
    assert result.error_code == "PROCESS_EXIT"


@pytest.mark.integration
def test_fake_batch_missing_log_is_explicit_failure(tmp_path: Path) -> None:
    result, _, _ = execute_fake(tmp_path, "FAKE:NO_LOG", random_bits=6)

    assert result.status is RunStatus.FAILED
    assert result.error_code == "MISSING_LOG"


@pytest.mark.integration
def test_fake_batch_malformed_smcl_is_warning_not_crash(tmp_path: Path) -> None:
    result, _, _ = execute_fake(tmp_path, "FAKE:MALFORMED_SMCL", random_bits=7)

    assert result.status is RunStatus.COMPLETED
    assert "MALFORMED_SMCL" in result.warnings


@pytest.mark.integration
def test_launcher_failure_becomes_durable_terminal_result(tmp_path: Path) -> None:
    record = prepared_run(8)
    store = RunStore(tmp_path)
    store.create(record)
    artifacts = prepare_run_artifacts(tmp_path, record, "display 1\n")
    request = ExecutionRequest(
        command=(str(tmp_path / "missing-stata"),),
        dofile=artifacts.dofile,
        working_directory=artifacts.run_directory,
        log_path=artifacts.log,
        smcl_path=artifacts.smcl,
        timeout_seconds=2,
    )

    result = ExecutionController(store, BatchBackend(), artifact_root=tmp_path).execute(
        record.run_id,
        request,
    )

    persisted = store.get(record.run_id)
    assert result.status is RunStatus.FAILED
    assert result.error_code == "BACKEND_LAUNCH_FAILED"
    assert persisted is not None and persisted.status is RunStatus.FAILED
    assert (artifacts.run_directory / ".immutable").is_file()
