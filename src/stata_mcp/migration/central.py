"""Read-only inventory and copy-first migration for legacy central workspaces."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast
from uuid import UUID

import tomlkit
from tomlkit.exceptions import ParseError

from stata_mcp.config.model import ProjectManifest
from stata_mcp.runs.artifacts import (
    finalize_run_artifacts,
    prepare_run_artifacts,
    run_artifact_paths,
)
from stata_mcp.runs.model import RunRecord, RunStatus
from stata_mcp.runs.naming import create_run_stem, normalize_run_name, uuid7
from stata_mcp.runs.store import RunStore
from stata_mcp.workspace.manifest import require_project_manifest
from stata_mcp.workspace.paths import resolve_project_path

PROJECT_METADATA = ".project.json"
MIGRATION_PLAN_VERSION = 1
MIGRATION_ID_RE = re.compile(r"^[0-9a-f]{16}$")


class MigrationError(RuntimeError):
    """Stable base for migration failures."""


class MigrationSourceError(MigrationError):
    """Legacy source data is malformed or unsafe to read."""


class MigrationPlanError(MigrationError):
    """Migration mapping is incomplete, malformed, or unsafe."""


class MigrationCollisionError(MigrationError):
    """An existing destination file differs from the legacy source."""


@dataclass(frozen=True)
class LegacyProjectInventory:
    """Read-only facts about one independently owned legacy project tree."""

    source_root: Path
    source_relative: Path
    project_name: str
    original_path: Path
    central_path: Path
    first_seen: str
    last_launched: str
    file_count: int
    total_bytes: int
    run_record_count: int
    tree_sha256: str


@dataclass(frozen=True)
class CentralInventory:
    """Complete non-mutating inventory of one legacy archive."""

    source_root: Path
    projects: tuple[LegacyProjectInventory, ...]

    @property
    def project_count(self) -> int:
        return len(self.projects)


@dataclass(frozen=True)
class ProjectMigration:
    migration_id: str
    source_relative: Path
    project_name: str
    original_path: Path
    source_tree_sha256: str
    source_file_count: int
    source_total_bytes: int
    source_run_records: int
    action: Literal["pending", "migrate", "skip"]
    target_project: Path | None
    artifact_dir: Path | None


@dataclass(frozen=True)
class MigrationPlan:
    source_root: Path
    projects: tuple[ProjectMigration, ...]


@dataclass(frozen=True)
class MigrationResult:
    """Verified outcome for one copied or intentionally skipped project."""

    migration_id: str
    action: Literal["migrate", "skip"]
    destination: Path | None
    copied_files: int
    unchanged_files: int
    converted_runs: int
    verified_tree_sha256: str | None


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _owned_files(project_root: Path, all_project_roots: set[Path]) -> list[Path]:
    files: list[Path] = []
    for path in project_root.rglob("*"):
        if path.is_symlink():
            raise MigrationSourceError(f"Legacy source contains a symbolic link: {path}")
        if not path.is_file():
            continue
        nested_owner = next(
            (
                candidate
                for candidate in all_project_roots
                if candidate != project_root
                and candidate.is_relative_to(project_root)
                and path.is_relative_to(candidate)
            ),
            None,
        )
        if nested_owner is None:
            files.append(path)
    return sorted(files, key=lambda item: item.relative_to(project_root).as_posix())


def _read_project_metadata(path: Path) -> dict[str, str]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise MigrationSourceError(f"Legacy project metadata is unreadable: {path}") from error
    required = {"project_name", "original_path", "central_path", "first_seen", "last_launched"}
    if not isinstance(payload, dict) or set(payload) != required:
        raise MigrationSourceError(f"Legacy project metadata has an unsupported schema: {path}")
    if any(not isinstance(payload[key], str) or not payload[key] for key in required):
        raise MigrationSourceError(f"Legacy project metadata contains invalid values: {path}")
    return payload


def inventory_central(source_root: Path) -> CentralInventory:
    """Inventory legacy projects without creating, deleting, or modifying any path."""
    root = source_root.expanduser().resolve(strict=True)
    if not root.is_dir():
        raise MigrationSourceError("Legacy central source must be a directory.")
    metadata_paths = sorted(root.rglob(PROJECT_METADATA), key=lambda item: str(item))
    project_roots = {path.parent.resolve(strict=True) for path in metadata_paths}
    projects: list[LegacyProjectInventory] = []
    for metadata_path in metadata_paths:
        project_root = metadata_path.parent.resolve(strict=True)
        metadata = _read_project_metadata(metadata_path)
        files = _owned_files(project_root, project_roots)
        tree_digest = hashlib.sha256()
        total_bytes = 0
        run_records = 0
        for path in files:
            relative = path.relative_to(project_root).as_posix()
            size = path.stat().st_size
            digest = _file_sha256(path)
            tree_digest.update(f"{relative}\0{size}\0{digest}\n".encode())
            total_bytes += size
            if ".runs" in path.parts and path.suffix.lower() == ".json":
                run_records += 1
        projects.append(
            LegacyProjectInventory(
                source_root=project_root,
                source_relative=project_root.relative_to(root),
                project_name=metadata["project_name"],
                original_path=Path(metadata["original_path"]),
                central_path=Path(metadata["central_path"]),
                first_seen=metadata["first_seen"],
                last_launched=metadata["last_launched"],
                file_count=len(files),
                total_bytes=total_bytes,
                run_record_count=run_records,
                tree_sha256=tree_digest.hexdigest(),
            )
        )
    return CentralInventory(source_root=root, projects=tuple(projects))


def _migration_id(project: LegacyProjectInventory) -> str:
    payload = f"{project.source_relative.as_posix()}\0{project.tree_sha256}".encode()
    return hashlib.sha256(payload).hexdigest()[:16]


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def write_migration_plan(inventory: CentralInventory, output_path: Path) -> Path:
    """Write an editable plan; every project remains pending until reviewed."""
    document = tomlkit.document()
    document.add(tomlkit.comment("Review every entry. Set action to migrate or skip."))
    document["schema_version"] = MIGRATION_PLAN_VERSION
    document["source_root"] = str(inventory.source_root)
    document["generated_at"] = datetime.now(UTC).isoformat()
    projects = tomlkit.aot()
    for project in inventory.projects:
        entry = tomlkit.table()
        entry["migration_id"] = _migration_id(project)
        entry["source_relative"] = project.source_relative.as_posix()
        entry["project_name"] = project.project_name
        entry["original_path"] = str(project.original_path)
        entry["source_tree_sha256"] = project.tree_sha256
        entry["source_file_count"] = project.file_count
        entry["source_total_bytes"] = project.total_bytes
        entry["source_run_records"] = project.run_record_count
        entry["action"] = "pending"
        entry["target_project"] = str(project.original_path)
        entry["artifact_dir"] = ""
        projects.append(entry)
    document["projects"] = projects
    _atomic_write(output_path, tomlkit.dumps(document))
    return output_path


def _required_value(entry: dict[str, object], key: str, expected: type) -> object:
    value = entry.get(key)
    if not isinstance(value, expected):
        raise MigrationPlanError(f"Migration entry field {key} is missing or invalid.")
    return value


def load_migration_plan(
    plan_path: Path,
    *,
    require_decisions: bool,
) -> MigrationPlan:
    """Load and validate an editable migration map without modifying either tree."""
    try:
        raw = tomlkit.parse(plan_path.read_text(encoding="utf-8")).unwrap()
    except (OSError, ParseError, TypeError) as error:
        raise MigrationPlanError("Migration map is unreadable or invalid TOML.") from error
    if raw.get("schema_version") != MIGRATION_PLAN_VERSION:
        raise MigrationPlanError("Migration map schema version is unsupported.")
    source_value = raw.get("source_root")
    if not isinstance(source_value, str):
        raise MigrationPlanError("Migration map source_root is missing.")
    source_root = Path(source_value).expanduser().resolve(strict=True)
    raw_projects = raw.get("projects")
    if not isinstance(raw_projects, list):
        raise MigrationPlanError("Migration map projects must be an array of tables.")

    projects: list[ProjectMigration] = []
    seen_ids: set[str] = set()
    for raw_entry in raw_projects:
        if not isinstance(raw_entry, dict):
            raise MigrationPlanError("Migration project entry is invalid.")
        migration_id = str(_required_value(raw_entry, "migration_id", str))
        if not MIGRATION_ID_RE.fullmatch(migration_id) or migration_id in seen_ids:
            raise MigrationPlanError("Migration IDs must be unique 16-character hex values.")
        seen_ids.add(migration_id)
        source_relative_raw = str(_required_value(raw_entry, "source_relative", str))
        source_relative = ProjectManifest.validate_artifact_dir(source_relative_raw)
        source_project = (source_root / source_relative).resolve(strict=True)
        if not source_project.is_relative_to(source_root):
            raise MigrationPlanError("Migration source escapes the central archive.")
        action = str(_required_value(raw_entry, "action", str))
        if action not in {"pending", "migrate", "skip"}:
            raise MigrationPlanError("Migration action must be pending, migrate, or skip.")
        if require_decisions and action == "pending":
            raise MigrationPlanError("Migration plan contains a pending project decision.")

        target_project: Path | None = None
        artifact_dir: Path | None = None
        if action == "migrate":
            target_raw = str(_required_value(raw_entry, "target_project", str)).strip()
            artifact_raw = str(_required_value(raw_entry, "artifact_dir", str)).strip()
            if not target_raw or not artifact_raw:
                raise MigrationPlanError("Every migrated project requires an explicit target and artifact_dir.")
            target_project = Path(target_raw).expanduser().resolve(strict=True)
            if not target_project.is_dir() or target_project.is_relative_to(source_root):
                raise MigrationPlanError("Migration target must be an existing project outside the archive.")
            artifact_dir = ProjectManifest.validate_artifact_dir(artifact_raw)

        projects.append(
            ProjectMigration(
                migration_id=migration_id,
                source_relative=source_relative,
                project_name=str(_required_value(raw_entry, "project_name", str)),
                original_path=Path(str(_required_value(raw_entry, "original_path", str))),
                source_tree_sha256=str(
                    _required_value(raw_entry, "source_tree_sha256", str)
                ),
                source_file_count=cast(
                    int, _required_value(raw_entry, "source_file_count", int)
                ),
                source_total_bytes=cast(
                    int, _required_value(raw_entry, "source_total_bytes", int)
                ),
                source_run_records=cast(
                    int, _required_value(raw_entry, "source_run_records", int)
                ),
                action=cast(Literal["pending", "migrate", "skip"], action),
                target_project=target_project,
                artifact_dir=artifact_dir,
            )
        )
    return MigrationPlan(source_root=source_root, projects=tuple(projects))


def _safe_source_project(plan: MigrationPlan, mapping: ProjectMigration) -> Path:
    source = (plan.source_root / mapping.source_relative).resolve(strict=True)
    if not source.is_dir() or not source.is_relative_to(plan.source_root):
        raise MigrationSourceError("Migration source project is missing or escapes the archive.")
    return source


def _copy_verified(source: Path, destination: Path) -> Literal["copied", "unchanged"]:
    if destination.exists():
        if not destination.is_file() or _file_sha256(destination) != _file_sha256(source):
            raise MigrationCollisionError(
                f"Destination has different content and was not overwritten: {destination}"
            )
        return "unchanged"
    destination.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        dir=destination.parent, prefix=f".{destination.name}.migration-"
    )
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        shutil.copyfile(source, temporary)
        if _file_sha256(temporary) != _file_sha256(source):
            raise MigrationError(f"Copied file failed SHA-256 verification: {source}")
        try:
            os.link(temporary, destination)
        except FileExistsError:
            if not destination.is_file() or _file_sha256(destination) != _file_sha256(source):
                raise MigrationCollisionError(
                    f"Destination has different content and was not overwritten: {destination}"
                ) from None
            return "unchanged"
    finally:
        temporary.unlink(missing_ok=True)
    return "copied"


def _parse_legacy_time(value: object) -> datetime:
    if not isinstance(value, str):
        raise MigrationSourceError("Legacy run updated_at must be an ISO-8601 timestamp.")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise MigrationSourceError("Legacy run updated_at is invalid.") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise MigrationSourceError("Legacy run updated_at must include a timezone.")
    return parsed


def _legacy_run_id(migration_id: str, relative: Path, updated_at: datetime) -> UUID:
    seed = hashlib.sha256(
        f"{migration_id}\0{relative.as_posix()}".encode()
    ).digest()
    return uuid7(now=updated_at, random_bits=int.from_bytes(seed, "big") & ((1 << 74) - 1))


def _legacy_file(source_tree: Path, raw_path: object, suffix: str) -> Path | None:
    if not isinstance(raw_path, str) or not raw_path:
        return None
    name = Path(raw_path).name
    matches = sorted(source_tree.rglob(name))
    valid = [path for path in matches if path.is_file() and path.suffix.lower() == suffix]
    if len(valid) > 1:
        raise MigrationSourceError(f"Legacy artifact name is ambiguous: {name}")
    return valid[0] if valid else None


def _load_legacy_run(path: Path) -> dict[str, object]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise MigrationSourceError(f"Legacy run record is unreadable: {path}") from error
    required = {
        "datasets", "dofile", "logs", "original_name", "results", "return_code",
        "run_name", "status", "stem", "updated_at",
    }
    if not isinstance(payload, dict) or set(payload) != required:
        raise MigrationSourceError(f"Legacy run record has an unsupported schema: {path}")
    return payload


def _convert_legacy_runs(
    *,
    source_tree: Path,
    artifact_root: Path,
    mapping: ProjectMigration,
    project_id: UUID,
) -> int:
    store = RunStore(artifact_root)
    converted = 0
    for legacy_path in sorted(source_tree.rglob(".runs/*.json")):
        payload = _load_legacy_run(legacy_path)
        updated_at = _parse_legacy_time(payload["updated_at"])
        relative = legacy_path.relative_to(source_tree)
        run_id = _legacy_run_id(mapping.migration_id, relative, updated_at)
        raw_name = payload["run_name"]
        try:
            run_name = normalize_run_name(str(raw_name))
        except ValueError:
            run_name = normalize_run_name(f"legacy-{payload['stem']}")
        dofile = _legacy_file(source_tree, payload["dofile"], ".do")
        raw_logs = payload["logs"]
        if not isinstance(raw_logs, list):
            raise MigrationSourceError(f"Legacy run logs must be a list: {legacy_path}")
        log_files = [
            found
            for raw in raw_logs
            if (found := _legacy_file(source_tree, raw, ".log")) is not None
        ]
        dofile_content = dofile.read_text(encoding="utf-8", errors="replace") if dofile else ""
        log_content = "\n\n".join(
            log.read_text(encoding="utf-8", errors="replace") for log in log_files
        )
        legacy_status = str(payload["status"])
        terminal_status = (
            RunStatus.COMPLETED if legacy_status == "completed" else RunStatus.INTERRUPTED
        )
        intent = (
            f"Imported from legacy central archive; unverified legacy status: {legacy_status}"
        )
        source_hash = _file_sha256(dofile) if dofile else None
        prepared = RunRecord(
            run_id=run_id,
            project_id=project_id,
            run_name=run_name,
            stem=create_run_stem(run_name, now=updated_at, run_id=run_id),
            actor_type="agent",
            actor_client="legacy-central-migration",
            intent_snapshot=intent,
            working_directory=artifact_root.parent,
            created_at=updated_at,
            source_dofile=dofile,
            source_sha256=source_hash,
        )
        existing = store.get(run_id)
        if existing is None:
            store.create(prepared)
            existing = prepared
        elif existing.run_name != prepared.run_name or existing.project_id != project_id:
            raise MigrationCollisionError(f"Ledger run ID collision: {run_id}")

        paths = run_artifact_paths(artifact_root, prepared)
        if existing.status is RunStatus.PREPARED:
            if not paths.run_directory.exists():
                prepare_run_artifacts(artifact_root, prepared, dofile_content)
            existing = store.transition(run_id, RunStatus.RUNNING, at=updated_at)
        if existing.status is RunStatus.RUNNING:
            existing = store.transition(run_id, terminal_status, at=updated_at)
        if not (paths.run_directory / ".immutable").exists():
            finalize_run_artifacts(
                artifact_root,
                existing,
                log_content=log_content,
                smcl_content="",
            )
        converted += 1
    return converted


def _verify_destination(source: Path, destination: Path, project_roots: set[Path]) -> str:
    digest = hashlib.sha256()
    for source_file in _owned_files(source, project_roots):
        relative = source_file.relative_to(source)
        destination_file = destination / relative
        if not destination_file.is_file():
            raise MigrationError(f"Migration verification found a missing file: {relative}")
        source_hash = _file_sha256(source_file)
        if _file_sha256(destination_file) != source_hash:
            raise MigrationError(f"Migration verification failed SHA-256: {relative}")
        digest.update(
            f"{relative.as_posix()}\0{source_file.stat().st_size}\0{source_hash}\n".encode()
        )
    return digest.hexdigest()


def apply_migration_plan(plan_path: Path) -> tuple[MigrationResult, ...]:
    """Copy and verify reviewed mappings; never mutate or remove the legacy archive."""
    plan = load_migration_plan(plan_path, require_decisions=True)
    inventories = inventory_central(plan.source_root)
    current_by_relative = {project.source_relative: project for project in inventories.projects}
    project_roots = {project.source_root for project in inventories.projects}
    results: list[MigrationResult] = []
    for mapping in plan.projects:
        if mapping.action == "skip":
            results.append(MigrationResult(mapping.migration_id, "skip", None, 0, 0, 0, None))
            continue
        current = current_by_relative.get(mapping.source_relative)
        if current is None or (
            current.tree_sha256 != mapping.source_tree_sha256
            or current.file_count != mapping.source_file_count
            or current.total_bytes != mapping.source_total_bytes
            or current.run_record_count != mapping.source_run_records
        ):
            raise MigrationSourceError(
                f"Legacy source changed after plan creation: {mapping.source_relative}"
            )
        assert mapping.target_project is not None and mapping.artifact_dir is not None
        manifest = require_project_manifest(mapping.target_project)
        if manifest.artifact_dir != mapping.artifact_dir:
            raise MigrationPlanError(
                "Mapped artifact_dir must equal the initialized project's configured artifact_dir."
            )
        artifact_root = resolve_project_path(mapping.target_project, manifest.artifact_dir)
        if not artifact_root.is_dir():
            raise MigrationPlanError("Mapped project artifact directory does not exist.")
        destination = artifact_root / "legacy-import" / mapping.migration_id
        source_tree = destination / "source-tree"
        copied = unchanged = 0
        source_project = _safe_source_project(plan, mapping)
        for source_file in _owned_files(source_project, project_roots):
            state = _copy_verified(source_file, source_tree / source_file.relative_to(source_project))
            copied += state == "copied"
            unchanged += state == "unchanged"
        verified_hash = _verify_destination(source_project, source_tree, project_roots)
        if verified_hash != mapping.source_tree_sha256:
            raise MigrationError("Copied project tree digest does not match reviewed plan.")
        converted = _convert_legacy_runs(
            source_tree=source_tree,
            artifact_root=artifact_root,
            mapping=mapping,
            project_id=manifest.project_id,
        )
        report = {
            "schema_version": 1,
            "migration_id": mapping.migration_id,
            "source_tree_sha256": verified_hash,
            "file_count": mapping.source_file_count,
            "total_bytes": mapping.source_total_bytes,
            "converted_runs": converted,
            "completed_at": datetime.now(UTC).isoformat(),
            "source_preserved": True,
        }
        _atomic_write(
            destination / "migration-report.json",
            json.dumps(report, indent=2, sort_keys=True) + "\n",
        )
        results.append(
            MigrationResult(
                mapping.migration_id,
                "migrate",
                destination,
                copied,
                unchanged,
                converted,
                verified_hash,
            )
        )
    return tuple(results)
