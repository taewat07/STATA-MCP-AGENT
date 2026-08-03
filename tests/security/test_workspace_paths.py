from __future__ import annotations

from pathlib import Path

import pytest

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
