"""Crash-safe SQLite ledger for immutable project-local run records."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from filelock import FileLock, Timeout
from pydantic import ValidationError

from .model import RunRecord, RunStatus

DATABASE_SCHEMA_VERSION = 1
DEFAULT_BUSY_TIMEOUT_MS = 5_000


class RunStoreError(RuntimeError):
    """Base class for stable ledger failures."""


class DuplicateRunError(RunStoreError):
    """A run ID or human-readable stem already exists."""


class RunNotFoundError(RunStoreError):
    """A requested run does not exist in this project."""


class RunStoreMigrationError(RunStoreError):
    """An existing ledger cannot be upgraded without data loss."""


class RunStore:
    """One project ledger with a new SQLite connection per transaction."""

    def __init__(
        self,
        artifact_root: Path,
        *,
        busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
        recover_before: datetime | None = None,
        recovery_time: datetime | None = None,
    ) -> None:
        if busy_timeout_ms < 1:
            raise ValueError("busy_timeout_ms must be positive")
        self.artifact_root = artifact_root.resolve(strict=True)
        if not self.artifact_root.is_dir():
            raise ValueError("artifact_root must be an existing directory")
        self.control_directory = self.artifact_root / ".stata-mcp"
        self.control_directory.mkdir(mode=0o700, exist_ok=True)
        if not self.control_directory.resolve(strict=True).is_relative_to(self.artifact_root):
            raise ValueError("ledger control directory escapes artifact_root")
        self.locks_directory = self.control_directory / "locks"
        self.locks_directory.mkdir(mode=0o700, exist_ok=True)
        self.database_path = self.control_directory / "runs.sqlite3"
        self.busy_timeout_ms = busy_timeout_ms
        self.recovered_run_ids: tuple[UUID, ...] = ()
        schema_lock = FileLock(
            self.locks_directory / "schema.lock",
            timeout=self.busy_timeout_ms / 1_000,
        )
        try:
            with schema_lock:
                connection = self._connect()
                try:
                    connection.execute("PRAGMA journal_mode = WAL")
                finally:
                    connection.close()
                self._initialize_schema()
        except Timeout as error:
            raise RunStoreError("timed out waiting to initialize the run ledger") from error
        if recover_before is not None:
            if recovery_time is None:
                raise ValueError("recovery_time is required with recover_before")
            self.recovered_run_ids = self.recover_stale_running(
                stale_before=recover_before,
                at=recovery_time,
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self.database_path,
            timeout=self.busy_timeout_ms / 1_000,
            isolation_level=None,
        )
        connection.row_factory = sqlite3.Row
        connection.execute(f"PRAGMA busy_timeout = {self.busy_timeout_ms}")
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def _transaction(self, mode: str = "IMMEDIATE") -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        transaction_started = False
        try:
            connection.execute(f"BEGIN {mode}")
            transaction_started = True
            yield connection
            connection.execute("COMMIT")
        except BaseException:
            if transaction_started and connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

    @staticmethod
    def _create_current_schema(connection: sqlite3.Connection) -> None:
        statuses = ", ".join(f"'{status.value}'" for status in RunStatus)
        connection.execute(
            f"""
            CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                stem TEXT NOT NULL UNIQUE,
                status TEXT NOT NULL CHECK (status IN ({statuses})),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                record_json TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS runs_status_created_idx ON runs(status, created_at)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
            """
        )

    @staticmethod
    def _insert_record(connection: sqlite3.Connection, record: RunRecord) -> None:
        updated_at = record.finished_at or record.started_at or record.created_at
        connection.execute(
            """
            INSERT INTO runs (
                run_id, project_id, stem, status, created_at, updated_at, record_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(record.run_id),
                str(record.project_id),
                record.stem,
                record.status.value,
                record.created_at.isoformat(),
                updated_at.isoformat(),
                record.model_dump_json(),
            ),
        )

    def _initialize_schema(self) -> None:
        with self._transaction("EXCLUSIVE") as connection:
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version > DATABASE_SCHEMA_VERSION:
                raise RunStoreMigrationError(
                    f"ledger schema {version} is newer than supported version {DATABASE_SCHEMA_VERSION}"
                )
            if version == DATABASE_SCHEMA_VERSION:
                self._create_current_schema(connection)
                return

            table_exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'runs'"
            ).fetchone()
            legacy_rows: list[sqlite3.Row] = []
            if table_exists is not None:
                columns = {
                    row[1] for row in connection.execute("PRAGMA table_info(runs)").fetchall()
                }
                if columns != {"run_id", "record_json"}:
                    raise RunStoreMigrationError("unrecognized prototype ledger schema")
                legacy_rows = connection.execute(
                    "SELECT run_id, record_json FROM runs ORDER BY run_id"
                ).fetchall()
                connection.execute("ALTER TABLE runs RENAME TO runs_prototype_v0")

            self._create_current_schema(connection)
            try:
                for row in legacy_rows:
                    record = RunRecord.model_validate_json(row["record_json"])
                    if str(record.run_id) != row["run_id"]:
                        raise RunStoreMigrationError("prototype run ID disagrees with record JSON")
                    self._insert_record(connection, record)
            except (ValidationError, sqlite3.IntegrityError) as error:
                raise RunStoreMigrationError(
                    "prototype ledger contains invalid run data"
                ) from error

            if table_exists is not None:
                connection.execute("DROP TABLE runs_prototype_v0")
            connection.execute(f"PRAGMA user_version = {DATABASE_SCHEMA_VERSION}")
            connection.execute(
                "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                (DATABASE_SCHEMA_VERSION, datetime.now().astimezone().isoformat()),
            )

    def connection_settings(self) -> dict[str, Any]:
        """Return safety-relevant settings from a configured connection."""
        connection = self._connect()
        try:
            return {
                "foreign_keys": connection.execute("PRAGMA foreign_keys").fetchone()[0],
                "journal_mode": connection.execute("PRAGMA journal_mode").fetchone()[0],
                "busy_timeout": connection.execute("PRAGMA busy_timeout").fetchone()[0],
            }
        finally:
            connection.close()

    def create(self, record: RunRecord) -> None:
        """Atomically insert one prepared run."""
        record = RunRecord.model_validate(record.model_dump())
        if record.status is not RunStatus.PREPARED:
            raise ValueError("new ledger records must be prepared")
        try:
            with self._transaction() as connection:
                self._insert_record(connection, record)
        except sqlite3.IntegrityError as error:
            message = "duplicate run stem" if "runs.stem" in str(error) else "duplicate run ID"
            raise DuplicateRunError(message) from error

    @staticmethod
    def _row_record(row: sqlite3.Row) -> RunRecord:
        try:
            return RunRecord.model_validate_json(row["record_json"])
        except ValidationError as error:
            raise RunStoreError("ledger row contains invalid run JSON") from error

    def get(self, run_id: UUID) -> RunRecord | None:
        """Read one immutable run snapshot."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT record_json FROM runs WHERE run_id = ?", (str(run_id),)
            ).fetchone()
        return None if row is None else self._row_record(row)

    def list_runs(self) -> list[RunRecord]:
        """List runs in stable creation and identity order."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT record_json FROM runs ORDER BY created_at, run_id"
            ).fetchall()
        return [self._row_record(row) for row in rows]

    @staticmethod
    def _update_record(connection: sqlite3.Connection, record: RunRecord) -> None:
        updated_at = record.finished_at or record.started_at or record.created_at
        cursor = connection.execute(
            """
            UPDATE runs
            SET status = ?, updated_at = ?, record_json = ?
            WHERE run_id = ?
            """,
            (
                record.status.value,
                updated_at.isoformat(),
                record.model_dump_json(),
                str(record.run_id),
            ),
        )
        if cursor.rowcount != 1:
            raise RunNotFoundError(f"run {record.run_id} does not exist")

    def transition(self, run_id: UUID, target: RunStatus, *, at: datetime) -> RunRecord:
        """Apply one lifecycle transition inside an immediate transaction."""
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT record_json FROM runs WHERE run_id = ?", (str(run_id),)
            ).fetchone()
            if row is None:
                raise RunNotFoundError(f"run {run_id} does not exist")
            updated = self._row_record(row).transition(target, at=at)
            self._update_record(connection, updated)
        return updated

    def recover_stale_running(self, *, stale_before: datetime, at: datetime) -> tuple[UUID, ...]:
        """Atomically mark runs left running before a restart cutoff as interrupted."""
        if (
            stale_before.tzinfo is None
            or stale_before.utcoffset() is None
            or at.tzinfo is None
            or at.utcoffset() is None
        ):
            raise ValueError("recovery timestamps must be timezone-aware")
        recovered: list[UUID] = []
        with self._transaction() as connection:
            rows = connection.execute(
                "SELECT record_json FROM runs WHERE status = ? ORDER BY created_at, run_id",
                (RunStatus.RUNNING.value,),
            ).fetchall()
            for row in rows:
                record = self._row_record(row)
                if record.started_at is not None and record.started_at <= stale_before:
                    updated = record.transition(RunStatus.INTERRUPTED, at=at)
                    self._update_record(connection, updated)
                    recovered.append(record.run_id)
        return tuple(recovered)
