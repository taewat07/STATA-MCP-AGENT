"""Pointer-only global registry for initialized Stata projects."""

from __future__ import annotations

import os
import sqlite3
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from platformdirs import user_data_dir

from stata_mcp.config.loader import MANIFEST_FILENAME, ManifestError, load_manifest
from stata_mcp.runs.model import RunStatus

REGISTRY_ENV = "STATA_MCP_REGISTRY_PATH"
REGISTRY_FILENAME = "registry.sqlite3"
REGISTRY_SCHEMA_VERSION = 1
REGISTRY_UNAVAILABLE_WARNING = "Global project registry is temporarily unavailable."


def default_registry_path() -> Path:
    """Return the registry file path without creating its parent directory."""
    override = os.environ.get(REGISTRY_ENV)
    if override:
        return Path(override).expanduser()
    return Path(user_data_dir("stata-mcp-repro")) / REGISTRY_FILENAME


class RegistryConflictError(RuntimeError):
    """A path already points at a different stable project identity."""


class RegistryProjectNotFoundError(LookupError):
    """A last-run update named a project absent from the registry."""


@dataclass(frozen=True)
class ProjectPointer:
    """Human-readable registry row with a live-path assessment."""

    project_id: UUID
    project_name: str
    project_path: Path
    manifest_path: Path
    last_opened_at: datetime
    last_run_status: str | None
    last_run_id: UUID | None
    stale: bool


class ProjectRegistry:
    """Store project pointers and bounded summary state, never artifacts."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = (path or default_registry_path()).expanduser().resolve(strict=False)

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=5)
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS registry_meta (
                schema_version INTEGER NOT NULL
            )
            """
        )
        connection.execute(
            "INSERT INTO registry_meta(schema_version) "
            "SELECT ? WHERE NOT EXISTS (SELECT 1 FROM registry_meta)",
            (REGISTRY_SCHEMA_VERSION,),
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS projects (
                project_id TEXT PRIMARY KEY,
                project_name TEXT NOT NULL,
                project_path TEXT NOT NULL UNIQUE,
                manifest_path TEXT NOT NULL UNIQUE,
                last_opened_at TEXT NOT NULL,
                last_run_status TEXT,
                last_run_id TEXT
            )
            """
        )
        return connection

    def register_project(
        self,
        project_root: Path,
        *,
        opened_at: datetime | None = None,
    ) -> UUID:
        """Register or repair one pointer by stable manifest project ID."""
        root = project_root.expanduser().resolve(strict=True)
        if not root.is_dir():
            raise NotADirectoryError(root)
        manifest_path = root / MANIFEST_FILENAME
        manifest = load_manifest(manifest_path)
        timestamp = opened_at or datetime.now(UTC)
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("opened_at must be timezone-aware")

        with self._connect() as connection:
            collision = connection.execute(
                "SELECT project_id FROM projects WHERE project_path = ? AND project_id <> ?",
                (str(root), str(manifest.project_id)),
            ).fetchone()
            if collision is not None:
                raise RegistryConflictError(
                    "Project path is already registered to a different project ID."
                )
            connection.execute(
                """
                INSERT INTO projects (
                    project_id, project_name, project_path, manifest_path,
                    last_opened_at, last_run_status, last_run_id
                ) VALUES (?, ?, ?, ?, ?, NULL, NULL)
                ON CONFLICT(project_id) DO UPDATE SET
                    project_name = excluded.project_name,
                    project_path = excluded.project_path,
                    manifest_path = excluded.manifest_path,
                    last_opened_at = excluded.last_opened_at
                """,
                (
                    str(manifest.project_id),
                    manifest.project_name,
                    str(root),
                    str(manifest_path),
                    timestamp.astimezone(UTC).isoformat(),
                ),
            )
        with suppress(OSError):
            self.path.chmod(0o600)
        return manifest.project_id

    @staticmethod
    def _is_stale(project_id: UUID, project_path: Path, manifest_path: Path) -> bool:
        try:
            root = project_path.resolve(strict=True)
            if not root.is_dir() or manifest_path != root / MANIFEST_FILENAME:
                return True
            return load_manifest(manifest_path).project_id != project_id
        except (ManifestError, OSError, ValueError):
            return True

    def list_projects(self) -> list[ProjectPointer]:
        """List all pointers without reading or copying project artifacts."""
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT project_id, project_name, project_path, manifest_path,
                       last_opened_at, last_run_status, last_run_id
                FROM projects
                ORDER BY last_opened_at DESC, project_name COLLATE NOCASE, project_id
                """
            ).fetchall()
        pointers: list[ProjectPointer] = []
        for row in rows:
            project_id = UUID(row[0])
            project_path = Path(row[2])
            manifest_path = Path(row[3])
            pointers.append(
                ProjectPointer(
                    project_id=project_id,
                    project_name=row[1],
                    project_path=project_path,
                    manifest_path=manifest_path,
                    last_opened_at=datetime.fromisoformat(row[4]),
                    last_run_status=row[5],
                    last_run_id=UUID(row[6]) if row[6] else None,
                    stale=self._is_stale(project_id, project_path, manifest_path),
                )
            )
        return pointers

    def update_last_run(
        self,
        project_id: UUID,
        run_id: UUID,
        status: RunStatus | str,
    ) -> None:
        """Update only the bounded run summary for an existing project pointer."""
        normalized_status = RunStatus(status).value
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE projects
                SET last_run_status = ?, last_run_id = ?
                WHERE project_id = ?
                """,
                (normalized_status, str(run_id), str(project_id)),
            )
            if cursor.rowcount != 1:
                raise RegistryProjectNotFoundError(f"Project {project_id} is not registered.")
