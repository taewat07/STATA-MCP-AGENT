from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest

from stata_mcp.execution.base import CancellationToken, ExecutionRequest
from stata_mcp.execution.session import (
    BatchPromotionRunner,
    CleanBatchOutcome,
    DeclaredResult,
    SessionBackendResult,
    SessionCapabilities,
    SessionManager,
    promote_session_to_run,
)
from stata_mcp.results.parser import ResultValue
from stata_mcp.runs.artifacts import prepare_run_artifacts, run_artifact_paths
from stata_mcp.runs.model import RunRecord, RunStatus
from stata_mcp.runs.naming import create_run_identity
from stata_mcp.runs.store import RunStore
from stata_mcp.stata.stata_finder import StataFinder

RUN_ID = UUID("018f7284-7bed-7f37-a9a6-91fdca3b78c2")


@dataclass
class HistoryBackend:
    @property
    def capabilities(self) -> SessionCapabilities:
        return SessionCapabilities(True, True, True, True)

    def execute(
        self,
        command: str,
        *,
        cancellation: CancellationToken,
        declared_results: tuple[DeclaredResult, ...] = (),
    ) -> SessionBackendResult:
        value = 12 if command == "count" else 0
        return SessionBackendResult(results=(ResultValue("r", "N", "scalar", value),))

    def close(self) -> None:
        pass


@dataclass
class FakeCleanBatchRunner:
    results: tuple[ResultValue, ...]
    calls: list[tuple[str, tuple[DeclaredResult, ...]]] = field(default_factory=list)

    def execute(
        self,
        dofile_content: str,
        declared_results: tuple[DeclaredResult, ...],
    ) -> CleanBatchOutcome:
        self.calls.append((dofile_content, declared_results))
        return CleanBatchOutcome(RUN_ID, RunStatus.COMPLETED, self.results)


@pytest.mark.integration
def test_promotion_reexecutes_history_in_clean_batch_and_matches_results() -> None:
    manager = SessionManager(HistoryBackend)
    session = manager.create()
    manager.execute(session.session_id, "sysuse auto, clear")
    exploratory = manager.execute(
        session.session_id,
        "count",
        declared_results=(DeclaredResult("r", "N", "scalar"),),
    )
    runner = FakeCleanBatchRunner((ResultValue("r", "N", "scalar", 12),))

    promoted = promote_session_to_run(manager, session.session_id, runner)

    assert exploratory.reproducible is False
    assert len(runner.calls) == 1
    promoted_dofile, declarations = runner.calls[0]
    assert "sysuse auto, clear\ncount\n" in promoted_dofile
    assert "_stata_mcp_collect, namespace(r) name(N) type(scalar)" in promoted_dofile
    assert declarations == (DeclaredResult("r", "N", "scalar"),)
    assert promoted.run_id == RUN_ID
    assert promoted.reproducible is True
    assert promoted.mismatches == ()


@pytest.mark.integration
def test_promotion_surfaces_structured_result_mismatch() -> None:
    manager = SessionManager(HistoryBackend)
    session = manager.create()
    manager.execute(
        session.session_id,
        "count",
        declared_results=(DeclaredResult("r", "N", "scalar"),),
    )
    runner = FakeCleanBatchRunner((ResultValue("r", "N", "scalar", 11),))

    promoted = promote_session_to_run(manager, session.session_id, runner)

    assert promoted.reproducible is False
    assert promoted.error_code == "PROMOTION_RESULT_MISMATCH"
    assert promoted.mismatches[0].expected == 12
    assert promoted.mismatches[0].actual == 11


@dataclass
class LicensedHistoryBackend:
    @property
    def capabilities(self) -> SessionCapabilities:
        return SessionCapabilities(True, True, True, True)

    def execute(
        self,
        command: str,
        *,
        cancellation: CancellationToken,
        declared_results: tuple[DeclaredResult, ...] = (),
    ) -> SessionBackendResult:
        results = (ResultValue("r", "N", "scalar", 74),) if declared_results else ()
        return SessionBackendResult(results=results)

    def close(self) -> None:
        pass


@pytest.mark.stata
def test_promotion_uses_fresh_licensed_batch_process(tmp_path: Path) -> None:
    executable = StataFinder().STATA_CLI
    if executable is None:
        pytest.skip("licensed Stata was not discovered")
    store = RunStore(tmp_path)

    def prepare(dofile_content: str) -> tuple[UUID, ExecutionRequest]:
        identity = create_run_identity(
            "licensed-session-promotion",
            now=datetime.now(UTC),
        )
        record = RunRecord(
            run_id=identity.run_id,
            project_id=RUN_ID,
            run_name=identity.run_name,
            stem=identity.stem,
            actor_type="agent",
            actor_client="licensed-promotion-test",
            working_directory=tmp_path,
            created_at=identity.created_at,
        )
        paths = run_artifact_paths(tmp_path, record)
        managed = (
            "set more off\nset linesize 255\n"
            f'log using "{paths.log}", text replace name(mcp_text)\n'
            f'log using "{paths.smcl}", smcl replace name(mcp_smcl)\n'
            f"{dofile_content}"
            "log close _all\n"
        )
        store.create(record)
        artifacts = prepare_run_artifacts(tmp_path, record, managed)
        return record.run_id, ExecutionRequest(
            command=(executable,),
            dofile=artifacts.dofile,
            working_directory=artifacts.run_directory,
            log_path=artifacts.log,
            smcl_path=artifacts.smcl,
            timeout_seconds=30,
        )

    manager = SessionManager(LicensedHistoryBackend)
    session = manager.create()
    manager.execute(session.session_id, "sysuse auto, clear")
    manager.execute(
        session.session_id,
        "count",
        declared_results=(DeclaredResult("r", "N", "scalar"),),
    )

    promoted = promote_session_to_run(
        manager,
        session.session_id,
        BatchPromotionRunner(store, artifact_root=tmp_path, prepare=prepare),
    )

    assert promoted.reproducible is True
    assert promoted.error_code is None
    assert promoted.mismatches == ()
    assert store.get(promoted.run_id).status is RunStatus.COMPLETED  # type: ignore[union-attr]
