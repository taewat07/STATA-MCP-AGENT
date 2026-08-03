"""Canonical filesystem capability checks shared by every public tool."""

from __future__ import annotations

import unicodedata
from enum import StrEnum
from pathlib import Path, PurePosixPath, PureWindowsPath


class PathCapability(StrEnum):
    PROJECT_READ = "project_read"
    ARTIFACT_READ = "artifact_read"
    RUN_READ = "run_read"
    RUN_WRITE = "run_write"


class PathPolicyError(ValueError):
    def __init__(self, code: str, message: str, path: str | Path) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.path = Path(path)


def _contains_forbidden_character(value: str) -> bool:
    return any(
        character == "\x00" or unicodedata.category(character) in {"Cc", "Cf"}
        for character in value
    )


def _canonical_directory(path: Path, label: str) -> Path:
    try:
        resolved = path.resolve(strict=True)
    except OSError as error:
        raise PathPolicyError(
            "CAPABILITY_ROOT_INVALID", f"{label} does not exist.", path
        ) from error
    if not resolved.is_dir():
        raise PathPolicyError("CAPABILITY_ROOT_INVALID", f"{label} is not a directory.", path)
    return resolved


def authorize_path(
    raw_path: str | Path,
    *,
    capability: PathCapability,
    project_root: Path,
    artifact_root: Path,
    run_root: Path | None = None,
    must_exist: bool = False,
) -> Path:
    """Resolve one path and prove it is contained by the requested capability root."""
    raw = str(raw_path)
    visible = raw.strip()
    normalized = unicodedata.normalize("NFKC", visible).replace("\\", "/")
    posix = PurePosixPath(normalized)
    windows = PureWindowsPath(visible)
    if (
        not visible
        or _contains_forbidden_character(visible)
        or visible.startswith("~")
        or bool(windows.drive)
        or windows.is_absolute()
        or normalized.startswith("//")
        or ".." in posix.parts
    ):
        raise PathPolicyError(
            "PATH_SYNTAX_DENIED",
            "Path contains traversal, control characters, or unsupported platform syntax.",
            visible,
        )

    canonical_project = _canonical_directory(project_root, "project root")
    canonical_artifact = _canonical_directory(artifact_root, "artifact root")
    if not canonical_artifact.is_relative_to(canonical_project):
        raise PathPolicyError(
            "CAPABILITY_ROOT_INVALID",
            "Artifact root is outside the project root.",
            canonical_artifact,
        )
    if capability is PathCapability.PROJECT_READ:
        allowed_root = canonical_project
    elif capability is PathCapability.ARTIFACT_READ:
        allowed_root = canonical_artifact
    elif capability in {PathCapability.RUN_READ, PathCapability.RUN_WRITE}:
        if run_root is None:
            raise PathPolicyError(
                "CAPABILITY_ROOT_INVALID",
                "Run-write authorization requires a run root.",
                visible,
            )
        allowed_root = run_root.resolve(strict=False)
        if not allowed_root.is_relative_to(canonical_artifact):
            raise PathPolicyError(
                "CAPABILITY_ROOT_INVALID",
                "Run root is outside the artifact root.",
                allowed_root,
            )
    else:  # pragma: no cover - exhaustive enum defense
        raise PathPolicyError("CAPABILITY_INVALID", "Unknown path capability.", visible)

    candidate_path = Path(visible)
    candidate = candidate_path if candidate_path.is_absolute() else allowed_root / candidate_path
    try:
        resolved = candidate.resolve(strict=must_exist)
    except OSError as error:
        raise PathPolicyError(
            "PATH_NOT_FOUND", "Authorized path does not exist.", candidate
        ) from error
    if not resolved.is_relative_to(allowed_root):
        raise PathPolicyError(
            "PATH_OUTSIDE_CAPABILITY",
            "Requested path resolves outside its authorized capability root.",
            resolved,
        )
    return resolved
