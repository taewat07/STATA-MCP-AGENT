from __future__ import annotations

from pathlib import Path

import pytest

from stata_mcp.runs.artifacts import ArtifactLockError, artifact_finalization_lock
from stata_mcp.runs.store import RunStore
from stata_mcp.workspace.paths import (
    WorkspacePathError,
    resolve_project_path,
    validate_project_root,
)


@pytest.mark.security
@pytest.mark.parametrize("relative_path", ["../outside", "runs/../../outside"])
def test_traversal_outside_project_is_rejected(tmp_path: Path, relative_path: str) -> None:
    project = tmp_path / "project"
    project.mkdir()

    with pytest.raises(WorkspacePathError, match="inside the project"):
        resolve_project_path(project, relative_path)


@pytest.mark.security
def test_symlink_escape_is_rejected(tmp_path: Path) -> None:
    project = tmp_path / "project"
    outside = tmp_path / "outside"
    project.mkdir()
    outside.mkdir()
    (project / "linked").symlink_to(outside, target_is_directory=True)

    with pytest.raises(WorkspacePathError, match="inside the project"):
        resolve_project_path(project, "linked/runs")


@pytest.mark.security
def test_home_root_and_central_workspace_are_rejected(tmp_path: Path) -> None:
    home = tmp_path / "home"
    central = tmp_path / "central"
    nested_central = central / "project"
    home.mkdir()
    nested_central.mkdir(parents=True)

    with pytest.raises(WorkspacePathError):
        validate_project_root(home, home=home)
    with pytest.raises(WorkspacePathError):
        validate_project_root(Path(home.anchor), home=home)
    with pytest.raises(WorkspacePathError):
        validate_project_root(nested_central, home=home, central_roots=(central,))


@pytest.mark.security
def test_ledger_and_artifact_locks_reject_symlink_escape(tmp_path: Path) -> None:
    artifact_root = tmp_path / "artifacts"
    outside = tmp_path / "outside"
    artifact_root.mkdir()
    outside.mkdir()
    (artifact_root / ".stata-mcp").symlink_to(outside, target_is_directory=True)

    with pytest.raises(ValueError, match="escapes"):
        RunStore(artifact_root)
    with (
        pytest.raises(ArtifactLockError, match="escapes"),
        artifact_finalization_lock(artifact_root, "safe-run", timeout=1),
    ):
        pass


@pytest.mark.security
def test_artifact_lock_rejects_unsafe_key(tmp_path: Path) -> None:
    with (
        pytest.raises(ArtifactLockError, match="unsafe"),
        artifact_finalization_lock(tmp_path, "../outside", timeout=1),
    ):
        pass
