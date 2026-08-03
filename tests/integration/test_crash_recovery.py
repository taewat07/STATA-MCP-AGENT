from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest

from stata_mcp.runs.model import RunRecord, RunStatus
from stata_mcp.runs.naming import create_run_stem, uuid7
from stata_mcp.runs.store import RunStore

NOW = datetime(2026, 8, 3, 14, 30, tzinfo=UTC)


@pytest.mark.integration
def test_reopen_recovers_stale_running_run_as_interrupted(tmp_path: Path) -> None:
    run_id = uuid7(now=NOW, random_bits=99)
    prepared = RunRecord(
        run_id=run_id,
        project_id=UUID("018f7284-7bed-7f37-a9a6-91fdca3b78c2"),
        run_name="crash-recovery-check",
        stem=create_run_stem("crash-recovery-check", now=NOW, run_id=run_id),
        actor_type="agent",
        actor_client="crashed-process",
        working_directory=Path("/research/project"),
        created_at=NOW,
    )
    first_process = RunStore(tmp_path)
    first_process.create(prepared)
    first_process.transition(run_id, RunStatus.RUNNING, at=NOW + timedelta(seconds=1))

    restarted = RunStore(
        tmp_path,
        recover_before=NOW + timedelta(minutes=5),
        recovery_time=NOW + timedelta(minutes=10),
    )
    recovered = restarted.get(run_id)

    assert recovered is not None
    assert recovered.status is RunStatus.INTERRUPTED
    assert recovered.finished_at == NOW + timedelta(minutes=10)
    assert restarted.recovered_run_ids == (run_id,)


@pytest.mark.integration
def test_recovery_leaves_recent_running_run_untouched(tmp_path: Path) -> None:
    run_id = uuid7(now=NOW, random_bits=100)
    prepared = RunRecord(
        run_id=run_id,
        project_id=UUID("018f7284-7bed-7f37-a9a6-91fdca3b78c2"),
        run_name="active-run-check",
        stem=create_run_stem("active-run-check", now=NOW, run_id=run_id),
        actor_type="agent",
        actor_client="active-process",
        working_directory=Path("/research/project"),
        created_at=NOW,
    )
    store = RunStore(tmp_path)
    store.create(prepared)
    store.transition(run_id, RunStatus.RUNNING, at=NOW + timedelta(minutes=10))

    recovered = store.recover_stale_running(
        stale_before=NOW + timedelta(minutes=5),
        at=NOW + timedelta(minutes=20),
    )

    assert recovered == ()
    active = store.get(run_id)
    assert active is not None and active.status is RunStatus.RUNNING

    with pytest.raises(ValueError, match="timezone-aware"):
        store.recover_stale_running(
            stale_before=datetime(2026, 8, 3, 14, 30),
            at=NOW,
        )
