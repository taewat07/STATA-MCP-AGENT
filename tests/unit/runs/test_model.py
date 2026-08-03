from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from pydantic import ValidationError

from stata_mcp.runs.model import RunRecord, RunStatus, RunTransitionError
from stata_mcp.runs.naming import create_run_stem, uuid7

NOW = datetime(2026, 8, 3, 14, 30, tzinfo=UTC)
PROJECT_ID = UUID("018f7284-7bed-7f37-a9a6-91fdca3b78c2")


def prepared_run() -> RunRecord:
    run_id = uuid7(now=NOW, random_bits=42)
    return RunRecord(
        run_id=run_id,
        project_id=PROJECT_ID,
        run_name="adjusted-cox-survival",
        stem=create_run_stem("adjusted-cox-survival", now=NOW, run_id=run_id),
        status=RunStatus.PREPARED,
        actor_type="agent",
        actor_client="codex",
        working_directory=Path("/research/diabetes"),
        created_at=NOW,
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    "terminal",
    [RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED, RunStatus.INTERRUPTED],
)
def test_valid_run_lifecycle_reaches_each_terminal_state(terminal: RunStatus) -> None:
    prepared = prepared_run()
    started = prepared.transition(RunStatus.RUNNING, at=NOW + timedelta(seconds=1))
    finished = started.transition(terminal, at=NOW + timedelta(seconds=2))

    assert prepared.status is RunStatus.PREPARED
    assert started.status is RunStatus.RUNNING
    assert started.started_at == NOW + timedelta(seconds=1)
    assert finished.status is terminal
    assert finished.finished_at == NOW + timedelta(seconds=2)


@pytest.mark.unit
@pytest.mark.parametrize(
    "terminal",
    [RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED, RunStatus.INTERRUPTED],
)
def test_terminal_run_cannot_transition_or_mutate(terminal: RunStatus) -> None:
    running = prepared_run().transition(RunStatus.RUNNING, at=NOW + timedelta(seconds=1))
    finished = running.transition(terminal, at=NOW + timedelta(seconds=2))

    with pytest.raises(RunTransitionError, match="terminal"):
        finished.transition(RunStatus.RUNNING, at=NOW + timedelta(seconds=3))
    with pytest.raises(ValidationError):
        finished.status = RunStatus.RUNNING


@pytest.mark.unit
def test_invalid_state_transitions_are_rejected() -> None:
    prepared = prepared_run()
    with pytest.raises(RunTransitionError, match=r"prepared.*completed"):
        prepared.transition(RunStatus.COMPLETED, at=NOW)

    running = prepared.transition(RunStatus.RUNNING, at=NOW)
    with pytest.raises(RunTransitionError, match=r"running.*prepared"):
        running.transition(RunStatus.PREPARED, at=NOW)


@pytest.mark.unit
def test_run_requires_uuid7_and_matching_stem() -> None:
    data = prepared_run().model_dump()
    data["run_id"] = UUID("12345678-1234-4234-9234-123456789abc")
    with pytest.raises(ValidationError, match="UUIDv7"):
        RunRecord.model_validate(data)

    data = prepared_run().model_dump()
    data["stem"] = "2026-08-03_143000__different-name__12345678"
    with pytest.raises(ValidationError, match="stem"):
        RunRecord.model_validate(data)


@pytest.mark.unit
def test_identity_relationships_are_validated() -> None:
    data = prepared_run().model_dump()
    data["run_name"] = "Adjusted Cox Survival"
    with pytest.raises(ValidationError, match="normalized descriptive slug"):
        RunRecord.model_validate(data)

    data = prepared_run().model_dump()
    data["stem"] = data["stem"].replace("2026-08-03_143000", "2026-08-03_143001")
    with pytest.raises(ValidationError, match="timestamp"):
        RunRecord.model_validate(data)

    run = prepared_run()
    data = run.model_dump()
    data["parent_run_id"] = run.run_id
    with pytest.raises(ValidationError, match="parent_run_id"):
        RunRecord.model_validate(data)


@pytest.mark.unit
def test_state_timestamps_are_validated() -> None:
    data = prepared_run().model_dump()
    data["started_at"] = NOW
    with pytest.raises(ValidationError, match="prepared runs"):
        RunRecord.model_validate(data)

    data = prepared_run().model_dump()
    data["status"] = RunStatus.RUNNING
    with pytest.raises(ValidationError, match="running runs"):
        RunRecord.model_validate(data)

    data = prepared_run().model_dump()
    data["status"] = RunStatus.COMPLETED
    with pytest.raises(ValidationError, match="terminal runs"):
        RunRecord.model_validate(data)


@pytest.mark.unit
def test_timestamp_order_and_timezone_are_validated() -> None:
    data = prepared_run().model_dump()
    data["created_at"] = datetime(2026, 8, 3, 14, 30)
    with pytest.raises(ValidationError, match="timezone-aware"):
        RunRecord.model_validate(data)

    data = prepared_run().model_dump()
    data.update({"status": RunStatus.RUNNING, "started_at": NOW - timedelta(seconds=1)})
    with pytest.raises(ValidationError, match="started_at"):
        RunRecord.model_validate(data)

    data = prepared_run().model_dump()
    data.update(
        {
            "status": RunStatus.COMPLETED,
            "started_at": NOW + timedelta(seconds=2),
            "finished_at": NOW + timedelta(seconds=1),
        }
    )
    with pytest.raises(ValidationError, match="finished_at"):
        RunRecord.model_validate(data)


@pytest.mark.unit
def test_transition_requires_aware_ordered_time() -> None:
    prepared = prepared_run()
    with pytest.raises(RunTransitionError, match="timezone-aware"):
        prepared.transition(RunStatus.RUNNING, at=datetime(2026, 8, 3, 14, 30))

    with pytest.raises(ValidationError, match="started_at"):
        prepared.transition(RunStatus.RUNNING, at=NOW - timedelta(seconds=1))
