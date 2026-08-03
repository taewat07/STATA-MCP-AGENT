"""Canonical path authorization for project-local operations."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path, PurePosixPath, PureWindowsPath


class WorkspacePathError(ValueError):
    """A requested filesystem capability is outside the approved project."""

    def __init__(self, code: str, message: str, path: Path) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.path = path


def _is_within(path: Path, root: Path) -> bool:
    return path == root or path.is_relative_to(root)


def validate_project_root(
    path: Path,
    *,
    home: Path | None = None,
    central_roots: Iterable[Path] = (),
) -> Path:
    """Return one canonical project directory after rejecting dangerous roots."""
    try:
        candidate = path.expanduser().resolve(strict=True)
    except OSError as error:
        raise WorkspacePathError(
            "PROJECT_PATH_INVALID", "Project directory does not exist.", path
        ) from error
    if not candidate.is_dir():
        raise WorkspacePathError(
            "PROJECT_PATH_INVALID", "Project path is not a directory.", candidate
        )
    if candidate.parent == candidate:
        raise WorkspacePathError(
            "PROJECT_ROOT_FORBIDDEN", "Filesystem root cannot be a project.", candidate
        )

    canonical_home = (home or Path.home()).expanduser().resolve(strict=False)
    if candidate == canonical_home:
        raise WorkspacePathError(
            "PROJECT_ROOT_FORBIDDEN", "User home cannot be a project.", candidate
        )

    for central_root in central_roots:
        canonical_central = central_root.expanduser().resolve(strict=False)
        if _is_within(candidate, canonical_central):
            raise WorkspacePathError(
                "CENTRAL_WORKSPACE_FORBIDDEN",
                "Legacy central workspace cannot be initialized as a project.",
                candidate,
            )
    return candidate


def resolve_project_path(project_root: Path, relative_path: str | Path) -> Path:
    """Resolve a relative path and prove its canonical target stays in the project."""
    canonical_root = project_root.expanduser().resolve(strict=True)
    raw = str(relative_path).strip()
    normalized = raw.replace("\\", "/")
    posix_path = PurePosixPath(normalized)
    windows_path = PureWindowsPath(raw)

    if (
        not raw
        or posix_path.is_absolute()
        or windows_path.is_absolute()
        or bool(windows_path.drive)
        or ".." in posix_path.parts
        or posix_path.parts[0].startswith("~")
    ):
        raise WorkspacePathError(
            "PATH_OUTSIDE_PROJECT",
            "Requested path must stay inside the project.",
            Path(raw),
        )

    candidate = canonical_root.joinpath(*posix_path.parts).resolve(strict=False)
    if not _is_within(candidate, canonical_root):
        raise WorkspacePathError(
            "PATH_OUTSIDE_PROJECT",
            "Requested path must stay inside the project.",
            candidate,
        )
    return candidate
