from __future__ import annotations

from pathlib import Path

import pytest

from stata_mcp.workspace.discovery import DiscoverySource, discover_project


@pytest.mark.unit
def test_explicit_project_has_highest_precedence(tmp_path: Path) -> None:
    parent = tmp_path / "parent"
    child = parent / "child"
    explicit = tmp_path / "explicit"
    child.mkdir(parents=True)
    explicit.mkdir()
    (parent / ".stata-mcp.toml").touch()

    result = discover_project(
        explicit_project=explicit,
        client_working_directory=child,
        home=tmp_path / "home",
    )

    assert result.root == explicit.resolve()
    assert result.source is DiscoverySource.EXPLICIT


@pytest.mark.unit
def test_nearest_manifest_wins_before_client_directory(tmp_path: Path) -> None:
    outer = tmp_path / "outer"
    inner = outer / "inner"
    working = inner / "src"
    working.mkdir(parents=True)
    (outer / ".stata-mcp.toml").touch()
    (inner / ".stata-mcp.toml").touch()

    result = discover_project(client_working_directory=working, home=tmp_path / "home")

    assert result.root == inner.resolve()
    assert result.source is DiscoverySource.MANIFEST


@pytest.mark.unit
def test_client_working_directory_wins_before_git_fallback(tmp_path: Path) -> None:
    repository = tmp_path / "repository"
    working = repository / "analysis"
    working.mkdir(parents=True)
    (repository / ".git").mkdir()

    result = discover_project(client_working_directory=working, home=tmp_path / "home")

    assert result.root == working.resolve()
    assert result.source is DiscoverySource.CLIENT_WORKING_DIRECTORY


@pytest.mark.unit
def test_git_root_is_process_directory_fallback(tmp_path: Path) -> None:
    repository = tmp_path / "repository"
    working = repository / "analysis"
    working.mkdir(parents=True)
    (repository / ".git").mkdir()

    result = discover_project(process_working_directory=working, home=tmp_path / "home")

    assert result.root == repository.resolve()
    assert result.source is DiscoverySource.GIT_ROOT


@pytest.mark.unit
def test_discovery_does_not_mutate_filesystem(tmp_path: Path) -> None:
    working = tmp_path / "research"
    working.mkdir()
    before = sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*"))

    discover_project(client_working_directory=working, home=tmp_path / "home")

    after = sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*"))
    assert after == before
