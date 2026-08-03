from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest

from stata_mcp.runs.artifacts import finalize_run_artifacts, prepare_run_artifacts
from stata_mcp.runs.index import render_runs_index, write_runs_index
from stata_mcp.runs.model import RunRecord, RunStatus
from stata_mcp.runs.naming import create_run_stem, uuid7
from stata_mcp.runs.store import RunStore

NOW = datetime(2026, 8, 3, 14, 30, tzinfo=UTC)


@pytest.mark.integration
def test_ledger_manifest_and_human_index_agree(tmp_path: Path) -> None:
    run_id = uuid7(now=NOW, random_bits=321)
    prepared = RunRecord(
        run_id=run_id,
        project_id=UUID("018f7284-7bed-7f37-a9a6-91fdca3b78c2"),
        run_name="provenance-consistency-check",
        stem=create_run_stem("provenance-consistency-check", now=NOW, run_id=run_id),
        actor_type="agent",
        actor_client="integration-test",
        working_directory=tmp_path,
        created_at=NOW,
    )
    store = RunStore(tmp_path)
    store.create(prepared)
    paths = prepare_run_artifacts(tmp_path, prepared, "display 1\n")
    store.transition(run_id, RunStatus.RUNNING, at=NOW + timedelta(seconds=1))
    terminal = store.transition(
        run_id,
        RunStatus.COMPLETED,
        at=NOW + timedelta(seconds=2),
    )
    finalize_run_artifacts(
        tmp_path,
        terminal,
        log_content=". display 1\n1\n",
        smcl_content="{txt}display 1\n",
    )
    index_path = write_runs_index(tmp_path, store.list_runs())

    persisted = store.get(run_id)
    manifest = json.loads(paths.manifest.read_text(encoding="utf-8"))
    links = re.findall(r"\[[^]]+\]\(([^)]+)\)", index_path.read_text(encoding="utf-8"))

    assert persisted == terminal
    assert manifest["run"] == json.loads(terminal.model_dump_json())
    assert links
    assert all((tmp_path / link).is_file() for link in links)


@pytest.mark.integration
def test_concurrent_index_writers_never_publish_partial_markdown(tmp_path: Path) -> None:
    run_id = uuid7(now=NOW, random_bits=322)
    record = RunRecord(
        run_id=run_id,
        project_id=UUID("018f7284-7bed-7f37-a9a6-91fdca3b78c2"),
        run_name="concurrent-index-check",
        stem=create_run_stem("concurrent-index-check", now=NOW, run_id=run_id),
        actor_type="agent",
        actor_client="integration-test",
        working_directory=tmp_path,
        created_at=NOW,
    )

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: write_runs_index(tmp_path, [record]), range(32)))

    assert (tmp_path / "RUNS.md").read_text(encoding="utf-8") == render_runs_index([record])
    assert not list(tmp_path.glob(".RUNS.md.tmp-*"))
