from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest


def run_python(
    project: Path,
    source: str,
    *,
    environment: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    process_environment = os.environ.copy()
    process_environment["STATA_MCP__LOGGING_ON"] = "false"
    process_environment.update(environment or {})
    return subprocess.run(
        [sys.executable, "-c", source],
        cwd=project,
        env=process_environment,
        check=False,
        capture_output=True,
        text=True,
    )


@pytest.mark.contract
def test_server_import_creates_no_project_artifact_folder(tmp_path: Path) -> None:
    result = run_python(tmp_path, "import stata_mcp.mcp_servers")

    assert result.returncode == 0, result.stderr
    assert list(tmp_path.iterdir()) == []


@pytest.mark.contract
def test_execution_refuses_uninitialized_project_without_creating_folder(tmp_path: Path) -> None:
    result = run_python(
        tmp_path,
        """
from stata_mcp.config.loader import ManifestError
from stata_mcp.mcp_servers import write_dofile
try:
    write_dofile("display 1", "descriptive-check")
except ManifestError as error:
    print(error.code)
""",
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "PROJECT_NOT_INITIALIZED"
    assert list(tmp_path.iterdir()) == []


@pytest.mark.contract
def test_legacy_routing_environment_cannot_force_folder_creation(tmp_path: Path) -> None:
    forced_output = tmp_path / "forced-central-output"
    legacy_output_key = "STATA_MCP__" + "OUTPUT_ROOT"
    legacy_folder_key = "STATA_MCP__" + "FOLDER_TAG"
    legacy_folder_name = "stata" + "-mcp-folder"
    result = run_python(
        tmp_path,
        """
from stata_mcp.config.loader import ManifestError
from stata_mcp.mcp_servers import write_dofile
try:
    write_dofile("display 1", "descriptive-check")
except ManifestError as error:
    print(error.code)
""",
        environment={
            legacy_output_key: str(forced_output),
            legacy_folder_key: legacy_folder_name,
        },
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "PROJECT_NOT_INITIALIZED"
    assert not forced_output.exists()
    assert not (tmp_path / legacy_folder_name).exists()


@pytest.mark.contract
def test_mcp_configuration_reads_selected_manifest_artifact_root(tmp_path: Path) -> None:
    from stata_mcp.workspace.manifest import initialize_project

    initialized = initialize_project(tmp_path, "research outputs/stata runs")
    result = run_python(
        tmp_path,
        "from stata_mcp.mcp_servers import config; print(config.STATA_MCP_FOLDER.path)",
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(initialized.artifact_root)
