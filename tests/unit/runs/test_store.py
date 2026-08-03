from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest

from stata_mcp.runs.model import RunRecord, RunStatus, RunTransitionError
from stata_mcp.runs.naming import create_run_stem, uuid7
from stata_mcp.runs.store import (
    DuplicateRunError,
    RunNotFoundError,
    RunStore,
    RunStoreMigrationError,
)

NOW = datetime(2026, 8, 3, 14, 30, tzinfo=UTC)
PROJECT_ID = UUID("018f7284-7bed-7f37-a9a6-91fdca3b78c2")


def make_run(random_bits: int = 1, *, name: str = "adjusted-cox-survival") -> RunRecord:
    run_id = uuid7(now=NOW, random_bits=random_bits)
    return RunRecord(
        run_id=run_id,
        project_id=PROJECT_ID,
        run_name=name,
        stem=create_run_stem(name, now=NOW, run_id=run_id),
        actor_type="agent",
        actor_client="codex",
        working_directory=Path("/research/diabetes"),
        created_at=NOW,
    )


@pytest.mark.unit
def test_store_creates_versioned_safe_schema(tmp_path: Path) -> None:
    store = RunStore(tmp_path)

    with sqlite3.connect(store.database_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        journal_mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
        foreign_keys = store.connection_settings()["foreign_keys"]
        busy_timeout = store.connection_settings()["busy_timeout"]
        columns = {row[1] for row in connection.execute("PRAGMA table_info(runs)").fetchall()}

    assert version == 1
    assert journal_mode == "wal"
    assert foreign_keys == 1
    assert busy_timeout == 5_000
    assert {"run_id", "project_id", "stem", "status", "record_json"} <= columns


@pytest.mark.unit
def test_store_migrates_prototype_json_schema(tmp_path: Path) -> None:
    database_path = tmp_path / ".stata-mcp" / "runs.sqlite3"
    database_path.parent.mkdir()
    run = make_run()
    with sqlite3.connect(database_path) as connection:
        connection.execute("CREATE TABLE runs (run_id TEXT PRIMARY KEY, record_json TEXT NOT NULL)")
        connection.execute(
            "INSERT INTO runs VALUES (?, ?)", (str(run.run_id), run.model_dump_json())
        )
        connection.execute("PRAGMA user_version = 0")

    store = RunStore(tmp_path)

    assert store.get(run.run_id) == run
    with sqlite3.connect(database_path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 1


@pytest.mark.unit
def test_run_creation_is_atomic_and_duplicate_safe(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    run = make_run()

    store.create(run)
    with pytest.raises(DuplicateRunError):
        store.create(run)

    assert store.list_runs() == [run]


@pytest.mark.unit
def test_duplicate_human_stem_is_rejected(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    first = make_run(1)
    second = make_run((1 << 40) | 1)

    assert second.run_id != first.run_id
    assert second.stem == first.stem

    store.create(first)
    with pytest.raises(DuplicateRunError, match="stem"):
        store.create(second)

    assert len(store.list_runs()) == 1


@pytest.mark.unit
def test_state_transitions_are_transactional_and_terminal(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    run = make_run()
    store.create(run)

    running = store.transition(run.run_id, RunStatus.RUNNING, at=NOW + timedelta(seconds=1))
    completed = store.transition(
        run.run_id,
        RunStatus.COMPLETED,
        at=NOW + timedelta(seconds=2),
    )

    assert running.status is RunStatus.RUNNING
    assert completed.status is RunStatus.COMPLETED
    with pytest.raises(RunTransitionError, match="terminal"):
        store.transition(run.run_id, RunStatus.FAILED, at=NOW + timedelta(seconds=3))
    assert store.get(run.run_id) == completed


@pytest.mark.unit
def test_missing_run_and_invalid_store_configuration_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="positive"):
        RunStore(tmp_path, busy_timeout_ms=0)

    store = RunStore(tmp_path)
    missing = uuid7(now=NOW, random_bits=123)
    assert store.get(missing) is None
    with pytest.raises(RunNotFoundError):
        store.transition(missing, RunStatus.RUNNING, at=NOW)


@pytest.mark.unit
def test_future_and_unknown_schemas_fail_without_mutation(tmp_path: Path) -> None:
    future_root = tmp_path / "future"
    future_database = future_root / ".stata-mcp" / "runs.sqlite3"
    future_database.parent.mkdir(parents=True)
    with sqlite3.connect(future_database) as connection:
        connection.execute("PRAGMA user_version = 99")
    with pytest.raises(RunStoreMigrationError, match="newer"):
        RunStore(future_root)

    unknown_root = tmp_path / "unknown"
    unknown_database = unknown_root / ".stata-mcp" / "runs.sqlite3"
    unknown_database.parent.mkdir(parents=True)
    with sqlite3.connect(unknown_database) as connection:
        connection.execute("CREATE TABLE runs (unexpected TEXT)")
    with pytest.raises(RunStoreMigrationError, match="unrecognized"):
        RunStore(unknown_root)
