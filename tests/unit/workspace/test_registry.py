from __future__ import annotations

import sqlite3
from pathlib import Path
from uuid import UUID

import pytest

from stata_mcp.workspace.manifest import initialize_project
from stata_mcp.workspace.registry import ProjectRegistry, default_registry_path


@pytest.mark.unit
def test_default_registry_uses_platformdirs_location(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("STATA_MCP_REGISTRY_PATH", raising=False)
    monkeypatch.setattr(
        "stata_mcp.workspace.registry.user_data_dir",
        lambda app_name: str(tmp_path / app_name),
    )

    assert default_registry_path() == tmp_path / "stata-mcp-repro" / "registry.sqlite3"
    assert not (tmp_path / "stata-mcp-repro").exists()


@pytest.mark.unit
def test_registry_stores_pointers_and_summary_only(tmp_path: Path) -> None:
    project = tmp_path / "clinical-project"
    project.mkdir()
    initialized = initialize_project(project, "analysis/stata")
    dataset_secret = "PATIENT-ROW-MUST-NEVER-ENTER-REGISTRY"
    (project / "cohort.csv").write_text(dataset_secret, encoding="utf-8")
    (initialized.artifact_root / "analysis.do").write_text(
        "display 42",
        encoding="utf-8",
    )
    registry_path = tmp_path / "global" / "registry.sqlite3"

    ProjectRegistry(registry_path).register_project(project)

    with sqlite3.connect(registry_path) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(projects)").fetchall()}
    assert columns == {
        "project_id",
        "project_name",
        "project_path",
        "manifest_path",
        "last_opened_at",
        "last_run_status",
        "last_run_id",
    }
    database_bytes = registry_path.read_bytes()
    assert dataset_secret.encode() not in database_bytes
    assert b"display 42" not in database_bytes
    assert not any(
        path.suffix in {".do", ".log", ".dta", ".csv", ".png"}
        for path in registry_path.parent.iterdir()
    )


@pytest.mark.unit
def test_registry_records_only_bounded_last_run_summary(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    initialized = initialize_project(project, "analysis/stata")
    registry = ProjectRegistry(tmp_path / "global" / "registry.sqlite3")
    registry.register_project(project)
    run_id = UUID("018f7284-7bed-7f37-a9a6-91fdca3b78c3")

    registry.update_last_run(initialized.manifest.project_id, run_id, "completed")

    [pointer] = registry.list_projects()
    assert pointer.last_run_id == run_id
    assert pointer.last_run_status == "completed"
