from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


def run_cli(project: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["STATA_MCP__LOGGING_ON"] = "false"
    return subprocess.run(
        [sys.executable, "-c", "from stata_mcp.cli import main; main()", *arguments],
        cwd=project,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
    )


@pytest.mark.contract
def test_project_status_is_read_only_when_uninitialized(tmp_path: Path) -> None:
    before = list(tmp_path.iterdir())

    result = run_cli(tmp_path, "project", "status")

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["initialized"] is False
    assert payload["workspace"] == str(tmp_path.resolve())
    assert list(tmp_path.iterdir()) == before


@pytest.mark.contract
def test_project_init_and_status_use_manifest_artifact_path(tmp_path: Path) -> None:
    initialized = run_cli(
        tmp_path,
        "project",
        "init",
        "--artifact-dir",
        "analysis/ผลลัพธ์ Stata",
    )
    status = run_cli(tmp_path, "project", "status")

    assert initialized.returncode == 0, initialized.stderr
    assert status.returncode == 0, status.stderr
    payload = json.loads(status.stdout)
    assert payload["initialized"] is True
    assert payload["artifact_dir"] == "analysis/ผลลัพธ์ Stata"
    assert Path(payload["artifact_root"]) == (tmp_path / "analysis/ผลลัพธ์ Stata").resolve()


@pytest.mark.contract
def test_project_init_reports_invalid_and_duplicate_requests(tmp_path: Path) -> None:
    invalid = run_cli(tmp_path, "project", "init", "--artifact-dir", "../outside")
    first = run_cli(tmp_path, "project", "init", "--artifact-dir", "analysis/runs")
    duplicate = run_cli(tmp_path, "project", "init", "--artifact-dir", "reports/runs")

    assert invalid.returncode == 1
    assert json.loads(invalid.stdout)["error"]["code"] == "PROJECT_INIT_INVALID"
    assert first.returncode == 0
    assert duplicate.returncode == 1
    assert json.loads(duplicate.stdout)["error"]["code"] == "PROJECT_ALREADY_INITIALIZED"


@pytest.mark.contract
def test_projects_list_is_human_readable_and_marks_live_pointer(tmp_path: Path) -> None:
    initialized = run_cli(
        tmp_path,
        "project",
        "init",
        "--artifact-dir",
        "analysis/stata",
        "--name",
        "Readable Cohort",
    )

    listed = run_cli(tmp_path, "projects", "list")

    assert initialized.returncode == 0, initialized.stderr
    assert listed.returncode == 0, listed.stderr
    assert "Readable Cohort" in listed.stdout
    assert "ready" in listed.stdout
    assert str(tmp_path.resolve()) in listed.stdout
    assert ".do" not in listed.stdout
    assert ".log" not in listed.stdout


@pytest.mark.contract
def test_central_command_is_warning_only_alias(tmp_path: Path) -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from stata_mcp.central_launcher import main; main()",
            "project",
            "status",
        ],
        cwd=tmp_path,
        env={**os.environ, "STATA_MCP__LOGGING_ON": "false"},
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0
    assert "deprecated" in result.stderr
    assert json.loads(result.stdout)["initialized"] is False
