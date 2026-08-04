"""Project-local locks for atomic run artifact finalization."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from filelock import FileLock, Timeout

from .graphs import GraphArtifactError, validate_graph_file
from .model import TERMINAL_STATUSES, RunRecord, RunStatus
from .naming import create_run_identity

LOCK_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,99}$")


class ArtifactLockError(RuntimeError):
    """An artifact finalization lock is invalid or unavailable."""


class RunArtifactError(RuntimeError):
    """A run artifact tree cannot be safely created or finalized."""


class ImmutableRunError(RunArtifactError):
    """A public operation attempted to rewrite a terminal run tree."""


@dataclass(frozen=True)
class RunArtifacts:
    """Canonical human-readable paths belonging to one managed run."""

    run_directory: Path
    dofile: Path
    log: Path
    smcl: Path
    manifest: Path
    figures_directory: Path
    outputs_directory: Path


@contextmanager
def artifact_finalization_lock(
    artifact_root: Path,
    lock_key: str,
    *,
    timeout: float,
) -> Iterator[None]:
    """Serialize finalization for one run using a lock inside its project."""
    if LOCK_KEY_RE.fullmatch(lock_key) is None:
        raise ArtifactLockError("artifact lock key contains unsafe characters")
    canonical_root = artifact_root.resolve(strict=True)
    control_directory = canonical_root / ".stata-mcp"
    if control_directory.exists() and not control_directory.resolve(strict=True).is_relative_to(
        canonical_root
    ):
        raise ArtifactLockError("artifact lock directory escapes the project artifact root")
    locks_directory = control_directory / "locks"
    locks_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not locks_directory.resolve(strict=True).is_relative_to(canonical_root):
        raise ArtifactLockError("artifact lock directory escapes the project artifact root")

    lock = FileLock(locks_directory / f"{lock_key}.lock", timeout=timeout)
    try:
        with lock:
            yield
    except Timeout as error:
        raise ArtifactLockError(f"timed out waiting for artifact lock {lock_key}") from error


def _run_directory(artifact_root: Path, record: RunRecord) -> Path:
    return (
        artifact_root
        / "runs"
        / f"{record.created_at:%Y}"
        / f"{record.created_at:%m}"
        / f"{record.created_at:%d}"
        / record.stem
    )


def _paths(run_directory: Path, stem: str) -> RunArtifacts:
    return RunArtifacts(
        run_directory=run_directory,
        dofile=run_directory / f"{stem}.do",
        log=run_directory / f"{stem}.log",
        smcl=run_directory / f"{stem}.smcl",
        manifest=run_directory / "manifest.json",
        figures_directory=run_directory / "figures",
        outputs_directory=run_directory / "outputs",
    )


def run_artifact_paths(artifact_root: Path, record: RunRecord) -> RunArtifacts:
    """Return canonical paths for a run without creating or changing files."""
    canonical_root = artifact_root.resolve(strict=True)
    return _paths(_run_directory(canonical_root, record), record.stem)


def sha256_file(path: Path) -> str:
    """Hash one artifact without loading it wholly into memory."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_write(path: Path, content: bytes) -> None:
    descriptor, temporary_name = tempfile.mkstemp(
        dir=path.parent,
        prefix=f".{path.name}.tmp-",
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _artifact_record(
    path: Path,
    run_directory: Path,
    record: RunRecord,
) -> dict[str, object]:
    relative = path.relative_to(run_directory).as_posix()
    payload: dict[str, object] = {
        "path": relative,
        "size": path.stat().st_size,
        "sha256": sha256_file(path),
    }
    if relative.startswith("figures/"):
        payload.update({"kind": "graph", "run_id": str(record.run_id)})
    return payload


def _write_manifest(paths: RunArtifacts, record: RunRecord, files: list[Path]) -> None:
    payload = {
        "schema_version": 1,
        "run": json.loads(record.model_dump_json()),
        "artifacts": [
            _artifact_record(path, paths.run_directory, record)
            for path in sorted(files, key=lambda item: item.as_posix())
        ],
    }
    _atomic_write(
        paths.manifest,
        (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"),
    )


def prepare_run_artifacts(
    artifact_root: Path,
    record: RunRecord,
    dofile_content: str,
) -> RunArtifacts:
    """Build a prepared run privately, then publish its directory with one rename."""
    if record.status is not RunStatus.PREPARED:
        raise RunArtifactError("only a prepared run can create an artifact tree")
    canonical_root = artifact_root.resolve(strict=True)
    target = _run_directory(canonical_root, record)
    target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)

    with artifact_finalization_lock(canonical_root, str(record.run_id), timeout=30):
        if target.exists():
            raise RunArtifactError(f"run directory already exists: {target}")
        temporary = Path(tempfile.mkdtemp(dir=target.parent, prefix=f".{record.stem}.tmp-"))
        temporary_paths = _paths(temporary, record.stem)
        try:
            temporary_paths.figures_directory.mkdir()
            temporary_paths.outputs_directory.mkdir()
            temporary_paths.dofile.write_text(dofile_content, encoding="utf-8", newline="")
            _write_manifest(temporary_paths, record, [temporary_paths.dofile])
            temporary.rename(target)
        except BaseException:
            shutil.rmtree(temporary, ignore_errors=True)
            raise
    return _paths(target, record.stem)


def _validated_output_path(outputs_directory: Path, relative_path: str) -> Path:
    candidate = (outputs_directory / relative_path).resolve(strict=False)
    if Path(relative_path).is_absolute() or not candidate.is_relative_to(outputs_directory):
        raise RunArtifactError("output path must stay inside the run outputs directory")
    return candidate


def finalize_run_artifacts(
    artifact_root: Path,
    record: RunRecord,
    *,
    log_content: str,
    smcl_content: str,
    outputs: dict[str, bytes] | None = None,
    include_existing_outputs: bool = False,
    include_existing_figures: bool = True,
) -> RunArtifacts:
    """Write terminal artifacts once, hash them, then seal the public API with a marker."""
    if record.status not in TERMINAL_STATUSES:
        raise RunArtifactError("only a terminal run can finalize artifacts")
    canonical_root = artifact_root.resolve(strict=True)
    paths = _paths(_run_directory(canonical_root, record), record.stem)
    if not paths.run_directory.is_dir():
        raise RunArtifactError("prepared run directory does not exist")

    with artifact_finalization_lock(canonical_root, str(record.run_id), timeout=30):
        immutable_marker = paths.run_directory / ".immutable"
        if immutable_marker.exists():
            raise ImmutableRunError("completed run directory is immutable")

        generated_files = [paths.dofile]
        if include_existing_figures:
            for existing in sorted(paths.figures_directory.rglob("*")):
                if existing.is_symlink():
                    raise RunArtifactError("run graph cannot be a symbolic link")
                if existing.is_file():
                    resolved = existing.resolve(strict=True)
                    if not resolved.is_relative_to(paths.figures_directory):
                        raise RunArtifactError("run graph escapes its figures directory")
                    try:
                        validate_graph_file(existing)
                    except GraphArtifactError as error:
                        raise RunArtifactError(str(error)) from error
                    generated_files.append(existing)
        _atomic_write(paths.log, log_content.encode("utf-8"))
        _atomic_write(paths.smcl, smcl_content.encode("utf-8"))
        generated_files.extend((paths.log, paths.smcl))
        if include_existing_outputs:
            for existing in sorted(paths.outputs_directory.rglob("*")):
                if existing.is_symlink():
                    raise RunArtifactError("run output cannot be a symbolic link")
                if existing.is_file():
                    resolved = existing.resolve(strict=True)
                    if not resolved.is_relative_to(paths.outputs_directory):
                        raise RunArtifactError("run output escapes its outputs directory")
                    generated_files.append(existing)
        for relative_path, content in (outputs or {}).items():
            output_path = _validated_output_path(paths.outputs_directory, relative_path)
            output_path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
            if output_path.exists():
                raise RunArtifactError(f"output already exists: {relative_path}")
            _atomic_write(output_path, content)
            generated_files.append(output_path)

        _write_manifest(paths, record, generated_files)
        _atomic_write(immutable_marker, f"{record.status.value}\n".encode())
    return paths


def create_child_run(
    parent: RunRecord,
    *,
    relation: Literal["rerun", "revision"] | str,
    now: datetime,
    actor_client: str,
) -> RunRecord:
    """Create a prepared rerun or revision linked to an immutable parent."""
    if parent.status not in TERMINAL_STATUSES:
        raise RunArtifactError("lineage parent must be terminal")
    if relation not in {"rerun", "revision"}:
        raise RunArtifactError("lineage relation must be rerun or revision")
    identity = create_run_identity(f"{parent.run_name}-{relation}", now=now)
    return RunRecord(
        run_id=identity.run_id,
        project_id=parent.project_id,
        run_name=identity.run_name,
        stem=identity.stem,
        actor_type=parent.actor_type,
        actor_client=actor_client,
        working_directory=parent.working_directory,
        created_at=identity.created_at,
        parent_run_id=parent.run_id,
        plan_id=parent.plan_id,
        source_dofile=parent.source_dofile,
        source_sha256=parent.source_sha256,
    )
