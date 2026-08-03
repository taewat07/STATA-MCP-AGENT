"""Project-local CLI operations."""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

from pydantic import ValidationError

from stata_mcp.config.loader import ManifestError, load_manifest
from stata_mcp.workspace.discovery import discover_project
from stata_mcp.workspace.manifest import initialize_project
from stata_mcp.workspace.paths import WorkspacePathError, resolve_project_path
from stata_mcp.workspace.registry import REGISTRY_UNAVAILABLE_WARNING, ProjectRegistry


def _register_pointer(project_root: Path, payload: dict[str, object]) -> None:
    try:
        ProjectRegistry().register_project(project_root)
    except (OSError, sqlite3.Error):
        logging.warning("Global project pointer registry update failed")
        payload["registry_warning"] = REGISTRY_UNAVAILABLE_WARNING


def project_status(explicit_project: Path | None = None) -> dict[str, object]:
    """Return read-only project state suitable for human or agent inspection."""
    location = discover_project(
        explicit_project=explicit_project,
        process_working_directory=Path.cwd(),
    )
    payload: dict[str, object] = {
        "ok": True,
        "initialized": location.initialized,
        "workspace": str(location.root),
        "discovery_source": location.source.value,
        "manifest": str(location.manifest_path),
    }
    if not location.initialized:
        return payload

    manifest = load_manifest(location.manifest_path)
    payload.update(
        {
            "project_id": str(manifest.project_id),
            "project_name": manifest.project_name,
            "artifact_dir": manifest.artifact_dir.as_posix(),
            "artifact_root": str(resolve_project_path(location.root, manifest.artifact_dir)),
        }
    )
    _register_pointer(location.root, payload)
    return payload


def project_init(
    artifact_dir: str,
    *,
    explicit_project: Path | None = None,
    project_name: str | None = None,
) -> dict[str, object]:
    """Initialize one selected project and return its persisted paths."""
    location = discover_project(
        explicit_project=explicit_project,
        process_working_directory=Path.cwd(),
    )
    initialized = initialize_project(
        location.root,
        artifact_dir,
        project_name=project_name,
    )
    payload: dict[str, object] = {
        "ok": True,
        "initialized": True,
        "workspace": str(initialized.root),
        "manifest": str(initialized.root / ".stata-mcp.toml"),
        "artifact_dir": initialized.manifest.artifact_dir.as_posix(),
        "artifact_root": str(initialized.artifact_root),
        "project_id": str(initialized.manifest.project_id),
        "project_name": initialized.manifest.project_name,
    }
    _register_pointer(initialized.root, payload)
    return payload


def project_error(error: Exception) -> dict[str, object]:
    """Convert known project failures into a stable CLI envelope."""
    if isinstance(error, ManifestError):
        return error.as_dict()
    if isinstance(error, WorkspacePathError):
        return {
            "ok": False,
            "error": {
                "code": error.code,
                "message": error.message,
                "path": str(error.path),
            },
        }
    if isinstance(error, ValidationError):
        return {
            "ok": False,
            "error": {
                "code": "PROJECT_INIT_INVALID",
                "message": f"Project initialization failed validation: {error.error_count()} error(s).",
            },
        }
    raise error
