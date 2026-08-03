from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest

from stata_mcp.runs.artifacts import (
    ImmutableRunError,
    RunArtifactError,
    create_child_run,
    finalize_run_artifacts,
    prepare_run_artifacts,
)
from stata_mcp.runs.model import RunRecord, RunStatus
from stata_mcp.runs.naming import create_run_stem, uuid7

NOW = datetime(2026, 8, 3, 14, 30, tzinfo=UTC)


def prepared_run(random_bits: int = 1) -> RunRecord:
    run_id = uuid7(now=NOW, random_bits=random_bits)
    return RunRecord(
        run_id=run_id,
        project_id=UUID("018f7284-7bed-7f37-a9a6-91fdca3b78c2"),
        run_name="adjusted-cox-survival",
        stem=create_run_stem("adjusted-cox-survival", now=NOW, run_id=run_id),
        actor_type="agent",
        actor_client="codex",
        working_directory=Path("/research/project"),
        created_at=NOW,
    )


def completed_run(run: RunRecord) -> RunRecord:
    running = run.transition(RunStatus.RUNNING, at=NOW + timedelta(seconds=1))
    return running.transition(RunStatus.COMPLETED, at=NOW + timedelta(seconds=2))


@pytest.mark.unit
def test_prepare_creates_atomic_human_readable_tree(tmp_path: Path) -> None:
    run = prepared_run()

    artifacts = prepare_run_artifacts(tmp_path, run, "display 1\n")

    expected = tmp_path / "runs" / "2026" / "08" / "03" / run.stem
    assert artifacts.run_directory == expected
    assert artifacts.dofile.name == f"{run.stem}.do"
    assert artifacts.log.name == f"{run.stem}.log"
    assert artifacts.smcl.name == f"{run.stem}.smcl"
    assert artifacts.dofile.read_text(encoding="utf-8") == "display 1\n"
    assert artifacts.figures_directory.is_dir()
    assert artifacts.outputs_directory.is_dir()
    assert artifacts.manifest.is_file()
    assert not list(expected.parent.glob(f".{run.stem}.tmp-*"))


@pytest.mark.unit
def test_prepare_refuses_existing_run_directory(tmp_path: Path) -> None:
    run = prepared_run()
    prepare_run_artifacts(tmp_path, run, "display 1\n")

    with pytest.raises(RunArtifactError, match="already exists"):
        prepare_run_artifacts(tmp_path, run, "display 2\n")


@pytest.mark.unit
def test_finalize_writes_matching_logs_manifest_and_hashes(tmp_path: Path) -> None:
    run = prepared_run()
    artifacts = prepare_run_artifacts(tmp_path, run, "display 1\n")
    terminal = completed_run(run)

    finalized = finalize_run_artifacts(
        tmp_path,
        terminal,
        log_content=". display 1\n1\n",
        smcl_content="{txt}display 1\n",
        outputs={"estimates/model.txt": b"hazard ratio = 1.25\n"},
    )
    manifest = json.loads(finalized.manifest.read_text(encoding="utf-8"))

    assert finalized == artifacts
    assert finalized.log.is_file()
    assert finalized.smcl.is_file()
    assert finalized.dofile.stem == finalized.log.stem == finalized.smcl.stem == run.stem
    assert manifest["run"] == json.loads(terminal.model_dump_json())
    artifact_records = {item["path"]: item for item in manifest["artifacts"]}
    assert artifact_records[f"{run.stem}.do"]["sha256"]
    assert artifact_records[f"{run.stem}.log"]["sha256"]
    assert artifact_records[f"{run.stem}.smcl"]["sha256"]
    assert artifact_records["outputs/estimates/model.txt"]["sha256"]


@pytest.mark.unit
def test_completed_run_cannot_be_rewritten_through_public_api(tmp_path: Path) -> None:
    run = prepared_run()
    prepare_run_artifacts(tmp_path, run, "display 1\n")
    terminal = completed_run(run)
    finalized = finalize_run_artifacts(
        tmp_path,
        terminal,
        log_content="original log\n",
        smcl_content="original smcl\n",
    )
    before = {
        path.name: path.read_bytes() for path in finalized.run_directory.iterdir() if path.is_file()
    }

    with pytest.raises(ImmutableRunError, match="immutable"):
        finalize_run_artifacts(
            tmp_path,
            terminal,
            log_content="changed log\n",
            smcl_content="changed smcl\n",
        )

    after = {
        path.name: path.read_bytes() for path in finalized.run_directory.iterdir() if path.is_file()
    }
    assert after == before


@pytest.mark.unit
@pytest.mark.parametrize("relation", ["rerun", "revision"])
def test_child_run_preserves_parent_lineage(relation: str) -> None:
    parent = completed_run(prepared_run())

    child = create_child_run(
        parent,
        relation=relation,
        now=NOW + timedelta(minutes=1),
        actor_client="codex-review",
    )

    assert child.status is RunStatus.PREPARED
    assert child.parent_run_id == parent.run_id
    assert child.run_name == f"{parent.run_name}-{relation}"
    assert child.actor_client == "codex-review"
