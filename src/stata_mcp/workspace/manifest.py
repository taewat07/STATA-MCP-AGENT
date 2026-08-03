"""Safe initialization of project-local manifests and artifact roots."""

from __future__ import annotations

import hashlib
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from filelock import FileLock, Timeout

from stata_mcp.config.loader import MANIFEST_FILENAME, ManifestError, create_manifest, load_manifest
from stata_mcp.config.model import ProjectManifest

from .paths import WorkspacePathError, resolve_project_path, validate_project_root

ARTIFACT_README = """# Stata analysis runs

This directory contains project-local, human-readable Stata run artifacts.
Each managed run will keep its do-file, log, status, and provenance together.
"""


@dataclass(frozen=True)
class InitializedProject:
    """Result of one successful project initialization."""

    root: Path
    artifact_root: Path
    manifest: ProjectManifest


class ProjectNotInitializedError(ManifestError):
    """Execution was requested before a project manifest existed."""

    def __init__(self, workspace: Path) -> None:
        super().__init__(
            "PROJECT_NOT_INITIALIZED",
            "Initialize this project with project_init before running Stata.",
            workspace / MANIFEST_FILENAME,
        )
        self.workspace = workspace

    def as_dict(self) -> dict[str, object]:
        return {
            "ok": False,
            "error": {
                "code": self.code,
                "message": self.message,
                "workspace": str(self.workspace),
            },
        }


def require_project_manifest(project_root: Path) -> ProjectManifest:
    """Return a validated manifest or a stable uninitialized-project failure."""
    root = validate_project_root(project_root)
    if not (root / MANIFEST_FILENAME).is_file():
        raise ProjectNotInitializedError(root)
    return load_manifest(root / MANIFEST_FILENAME)


def _lock_for(root: Path) -> FileLock:
    digest = hashlib.sha256(str(root).encode("utf-8")).hexdigest()
    lock_directory = Path(tempfile.gettempdir()) / "stata-mcp-repro-init-locks"
    lock_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    return FileLock(lock_directory / f"{digest}.lock", timeout=30)


def _create_artifact_root(root: Path, artifact_root: Path) -> list[Path]:
    created: list[Path] = []
    missing: list[Path] = []
    cursor = artifact_root
    while cursor != root and not cursor.exists():
        missing.append(cursor)
        cursor = cursor.parent
    for directory in reversed(missing):
        directory.mkdir()
        created.append(directory)

    canonical_artifact_root = artifact_root.resolve(strict=True)
    if canonical_artifact_root != artifact_root or not canonical_artifact_root.is_dir():
        raise WorkspacePathError(
            "ARTIFACT_PATH_INVALID",
            "Artifact directory must resolve to a directory inside the project.",
            artifact_root,
        )
    resolve_project_path(root, artifact_root.relative_to(root))
    return created


def _rollback_created_paths(created_paths: list[Path]) -> None:
    for path in reversed(created_paths):
        try:
            path.rmdir()
        except OSError:
            break


def initialize_project(
    project_root: Path,
    artifact_dir: str | Path,
    *,
    project_name: str | None = None,
    project_id: UUID | None = None,
    created_at: datetime | None = None,
    home: Path | None = None,
    central_roots: tuple[Path, ...] = (),
) -> InitializedProject:
    """Persist one explicit project choice without overwriting human files."""
    root = validate_project_root(project_root, home=home, central_roots=central_roots)
    manifest = ProjectManifest(
        project_id=project_id or uuid4(),
        project_name=project_name or root.name,
        artifact_dir=Path(artifact_dir),
        created_at=created_at or datetime.now(UTC),
    )
    manifest_path = root / MANIFEST_FILENAME

    try:
        with _lock_for(root):
            if manifest_path.exists():
                raise ManifestError(
                    "PROJECT_ALREADY_INITIALIZED",
                    "Project manifest already exists and was not changed.",
                    manifest_path,
                )

            artifact_root = resolve_project_path(root, manifest.artifact_dir)
            created_paths = _create_artifact_root(root, artifact_root)
            readme_path = artifact_root / "README.md"
            readme_created = False
            try:
                try:
                    with readme_path.open("x", encoding="utf-8", newline="") as handle:
                        handle.write(ARTIFACT_README)
                    readme_created = True
                except FileExistsError:
                    pass
                create_manifest(manifest_path, manifest)
            except BaseException:
                if readme_created:
                    readme_path.unlink(missing_ok=True)
                _rollback_created_paths(created_paths)
                raise
    except Timeout as error:
        raise ManifestError(
            "PROJECT_INITIALIZATION_BUSY",
            "Another process is initializing this project.",
            manifest_path,
        ) from error

    return InitializedProject(root=root, artifact_root=artifact_root, manifest=manifest)
