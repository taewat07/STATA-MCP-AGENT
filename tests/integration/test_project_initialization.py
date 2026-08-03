from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest

from stata_mcp.config.loader import MANIFEST_FILENAME, ManifestError, load_manifest
from stata_mcp.workspace.manifest import initialize_project, require_project_manifest


@pytest.mark.integration
def test_uninitialized_project_returns_stable_error(tmp_path: Path) -> None:
    with pytest.raises(ManifestError) as captured:
        require_project_manifest(tmp_path)

    assert captured.value.code == "PROJECT_NOT_INITIALIZED"
    assert (
        captured.value.message == "Initialize this project with project_init before running Stata."
    )
    assert captured.value.path == tmp_path / MANIFEST_FILENAME
    assert captured.value.as_dict() == {
        "ok": False,
        "error": {
            "code": "PROJECT_NOT_INITIALIZED",
            "message": "Initialize this project with project_init before running Stata.",
            "workspace": str(tmp_path),
        },
    }


@pytest.mark.integration
def test_unicode_and_spaces_initialize_human_readable_artifact_root(tmp_path: Path) -> None:
    project = tmp_path / "การศึกษา diabetes"
    project.mkdir()

    initialized = initialize_project(
        project,
        "ผลวิเคราะห์/Stata Runs",
        project_id=UUID("018f7284-7bed-7f37-a9a6-91fdca3b78c2"),
        created_at=datetime(2026, 8, 3, 14, 30, tzinfo=UTC),
    )

    assert initialized.artifact_root == (project / "ผลวิเคราะห์/Stata Runs").resolve()
    assert initialized.artifact_root.is_dir()
    assert (initialized.artifact_root / "README.md").is_file()
    assert load_manifest(project / MANIFEST_FILENAME) == initialized.manifest
    assert not (project / ("stata" + "-mcp-folder")).exists()


@pytest.mark.integration
def test_existing_human_readme_is_never_overwritten(tmp_path: Path) -> None:
    artifact_root = tmp_path / "analysis" / "runs"
    artifact_root.mkdir(parents=True)
    readme = artifact_root / "README.md"
    readme.write_text("Human-owned notes\n", encoding="utf-8")

    initialize_project(tmp_path, "analysis/runs")

    assert readme.read_text(encoding="utf-8") == "Human-owned notes\n"


@pytest.mark.integration
def test_concurrent_initializers_publish_exactly_one_manifest(tmp_path: Path) -> None:
    choices = ("analysis/agent-runs", "reports/human-runs")

    def initialize(artifact_dir: str) -> tuple[str, str]:
        try:
            result = initialize_project(tmp_path, artifact_dir)
            return ("ok", result.manifest.artifact_dir.as_posix())
        except ManifestError as error:
            return (error.code, artifact_dir)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(initialize, choices))

    successes = [value for code, value in results if code == "ok"]
    failures = [code for code, _ in results if code != "ok"]
    persisted = load_manifest(tmp_path / MANIFEST_FILENAME)

    assert len(successes) == 1
    assert failures == ["PROJECT_ALREADY_INITIALIZED"]
    assert persisted.artifact_dir.as_posix() == successes[0]
    losing_choice = next(choice for choice in choices if choice != successes[0])
    assert not (tmp_path / losing_choice).exists()
