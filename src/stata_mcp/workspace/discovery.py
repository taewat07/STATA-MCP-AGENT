"""Read-only project discovery with deterministic precedence."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from stata_mcp.config.loader import MANIFEST_FILENAME

from .paths import validate_project_root


class DiscoverySource(StrEnum):
    """Why a directory was selected as the project root."""

    EXPLICIT = "explicit"
    MANIFEST = "manifest"
    CLIENT_WORKING_DIRECTORY = "client_working_directory"
    GIT_ROOT = "git_root"
    PROCESS_WORKING_DIRECTORY = "process_working_directory"


@dataclass(frozen=True)
class ProjectLocation:
    """Canonical project selection without filesystem mutation."""

    root: Path
    source: DiscoverySource

    @property
    def manifest_path(self) -> Path:
        return self.root / MANIFEST_FILENAME

    @property
    def initialized(self) -> bool:
        return self.manifest_path.is_file()


def _nearest_marker(start: Path, marker: str) -> Path | None:
    for candidate in (start, *start.parents):
        if (candidate / marker).exists():
            return candidate
    return None


def discover_project(
    *,
    explicit_project: Path | None = None,
    client_working_directory: Path | None = None,
    process_working_directory: Path | None = None,
    home: Path | None = None,
    central_roots: tuple[Path, ...] = (),
) -> ProjectLocation:
    """Select a project root without creating or updating any path."""
    if explicit_project is not None:
        root = validate_project_root(explicit_project, home=home, central_roots=central_roots)
        return ProjectLocation(root, DiscoverySource.EXPLICIT)

    process_directory = process_working_directory or Path.cwd()
    search_start = client_working_directory or process_directory
    canonical_start = validate_project_root(search_start, home=home, central_roots=central_roots)

    manifest_root = _nearest_marker(canonical_start, MANIFEST_FILENAME)
    if manifest_root is not None:
        root = validate_project_root(manifest_root, home=home, central_roots=central_roots)
        return ProjectLocation(root, DiscoverySource.MANIFEST)

    if client_working_directory is not None:
        return ProjectLocation(canonical_start, DiscoverySource.CLIENT_WORKING_DIRECTORY)

    git_root = _nearest_marker(canonical_start, ".git")
    if git_root is not None:
        root = validate_project_root(git_root, home=home, central_roots=central_roots)
        return ProjectLocation(root, DiscoverySource.GIT_ROOT)

    return ProjectLocation(canonical_start, DiscoverySource.PROCESS_WORKING_DIRECTORY)
