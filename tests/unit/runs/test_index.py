from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest

from stata_mcp.runs.index import render_runs_index, write_runs_index
from stata_mcp.runs.model import RunRecord, RunStatus
from stata_mcp.runs.naming import create_run_stem, uuid7

NOW = datetime(2026, 8, 3, 14, 30, tzinfo=UTC)
GOLDEN = Path(__file__).parents[2] / "golden" / "RUNS.md"


def run_record(
    random_bits: int,
    name: str,
    created_at: datetime,
    *,
    parent_run_id: UUID | None = None,
) -> RunRecord:
    run_id = uuid7(now=created_at, random_bits=random_bits)
    prepared = RunRecord(
        run_id=run_id,
        project_id=UUID("018f7284-7bed-7f37-a9a6-91fdca3b78c2"),
        run_name=name,
        stem=create_run_stem(name, now=created_at, run_id=run_id),
        actor_type="human",
        actor_client="stata-mcp-cli",
        working_directory=Path("/research/Diabetes Study"),
        created_at=created_at,
        parent_run_id=parent_run_id,
    )
    running = prepared.transition(RunStatus.RUNNING, at=created_at + timedelta(seconds=1))
    return running.transition(RunStatus.COMPLETED, at=created_at + timedelta(seconds=2))


@pytest.mark.unit
def test_runs_index_matches_golden_with_relative_clickable_links(tmp_path: Path) -> None:
    parent = run_record(1, "adjusted-cox-survival", NOW)
    child = run_record(
        2,
        "adjusted-cox-survival-revision",
        NOW + timedelta(minutes=1),
        parent_run_id=parent.run_id,
    )

    rendered = render_runs_index([parent, child])

    assert rendered == GOLDEN.read_text(encoding="utf-8")
    assert str(tmp_path) not in rendered
    assert "[do]" in rendered and "[log]" in rendered and "[smcl]" in rendered


@pytest.mark.unit
def test_write_runs_index_is_atomic_and_replaces_prior_generated_index(tmp_path: Path) -> None:
    record = run_record(1, "adjusted-cox-survival", NOW)
    target = tmp_path / "RUNS.md"
    target.write_text("old generated index\n", encoding="utf-8")

    written = write_runs_index(tmp_path, [record])

    assert written == target
    assert target.read_text(encoding="utf-8") == render_runs_index([record])
    assert not list(tmp_path.glob(".RUNS.md.tmp-*"))
