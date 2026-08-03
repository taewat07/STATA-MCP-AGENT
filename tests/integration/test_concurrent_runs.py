from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest

from stata_mcp.runs.artifacts import ArtifactLockError, artifact_finalization_lock
from stata_mcp.runs.model import RunRecord
from stata_mcp.runs.naming import create_run_stem, uuid7
from stata_mcp.runs.store import DuplicateRunError, RunStore

NOW = datetime(2026, 8, 3, 14, 30, tzinfo=UTC)
PROJECT_ID = UUID("018f7284-7bed-7f37-a9a6-91fdca3b78c2")


def make_run(number: int, *, name: str | None = None) -> RunRecord:
    run_name = name or f"concurrent-model-{number:02d}"
    run_id = uuid7(now=NOW, random_bits=number)
    return RunRecord(
        run_id=run_id,
        project_id=PROJECT_ID,
        run_name=run_name,
        stem=create_run_stem(run_name, now=NOW, run_id=run_id),
        actor_type="agent",
        actor_client="concurrency-test",
        working_directory=Path("/research/project"),
        created_at=NOW,
    )


@pytest.mark.integration
def test_concurrent_writers_create_every_distinct_run(tmp_path: Path) -> None:
    RunStore(tmp_path)

    def create(number: int) -> None:
        RunStore(tmp_path).create(make_run(number))

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(create, range(1, 33)))

    records = RunStore(tmp_path).list_runs()
    assert len(records) == 32
    assert len({record.run_id for record in records}) == 32
    assert len({record.stem for record in records}) == 32


@pytest.mark.integration
def test_concurrent_duplicate_stem_has_exactly_one_winner(tmp_path: Path) -> None:
    candidates = (
        make_run(1, name="shared-human-stem"),
        make_run((1 << 40) | 1, name="shared-human-stem"),
    )
    assert candidates[0].run_id != candidates[1].run_id
    assert candidates[0].stem == candidates[1].stem

    def create(run: RunRecord) -> str:
        try:
            RunStore(tmp_path).create(run)
            return "created"
        except DuplicateRunError:
            return "duplicate"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(create, candidates))

    assert sorted(results) == ["created", "duplicate"]
    assert len(RunStore(tmp_path).list_runs()) == 1


@pytest.mark.integration
def test_artifact_finalization_lock_serializes_writers(tmp_path: Path) -> None:
    active = 0
    maximum_active = 0
    guard = threading.Lock()

    def finalize() -> None:
        nonlocal active, maximum_active
        with artifact_finalization_lock(tmp_path, "shared-run", timeout=5):
            with guard:
                active += 1
                maximum_active = max(maximum_active, active)
            time.sleep(0.02)
            with guard:
                active -= 1

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: finalize(), range(8)))

    assert maximum_active == 1


@pytest.mark.integration
def test_artifact_finalization_lock_has_bounded_timeout(tmp_path: Path) -> None:
    with (
        artifact_finalization_lock(tmp_path, "busy-run", timeout=1),
        pytest.raises(ArtifactLockError, match="timed out"),
        artifact_finalization_lock(tmp_path, "busy-run", timeout=0.01),
    ):
        pass
