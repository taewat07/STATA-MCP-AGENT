"""Comment-preserving, atomic project-manifest persistence."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Mapping
from datetime import date, datetime
from pathlib import Path
from uuid import UUID

import tomlkit
from pydantic import ValidationError
from tomlkit.exceptions import ParseError
from tomlkit.items import Table
from tomlkit.toml_document import TOMLDocument

from .model import ProjectManifest

MANIFEST_FILENAME = ".stata-mcp.toml"


class ManifestError(Exception):
    """Stable structured manifest error safe for CLI and MCP responses."""

    def __init__(self, code: str, message: str, path: Path) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.path = path

    def as_dict(self) -> dict[str, object]:
        return {
            "ok": False,
            "error": {
                "code": self.code,
                "message": self.message,
                "path": str(self.path),
            },
        }


def _manifest_from_document(document: TOMLDocument, path: Path) -> ProjectManifest:
    try:
        return ProjectManifest.model_validate(document.unwrap())
    except ValidationError as error:
        raise ManifestError(
            "MANIFEST_INVALID",
            f"Project manifest failed validation: {error.error_count()} error(s).",
            path,
        ) from error


def _parse_document(text: str, path: Path) -> TOMLDocument:
    try:
        return tomlkit.parse(text)
    except (ParseError, TypeError) as error:
        raise ManifestError(
            "MANIFEST_INVALID_TOML",
            "Project manifest is not valid TOML.",
            path,
        ) from error


def load_manifest(path: Path) -> ProjectManifest:
    """Load and validate one manifest without modifying the filesystem."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise ManifestError(
            "PROJECT_NOT_INITIALIZED",
            "Initialize this project before running Stata.",
            path,
        ) from error
    except OSError as error:
        raise ManifestError(
            "MANIFEST_IO_ERROR", "Project manifest could not be read.", path
        ) from error
    return _manifest_from_document(_parse_document(text, path), path)


def _toml_scalar(value: object) -> object:
    if isinstance(value, (UUID, Path)):
        return str(value)
    if isinstance(value, (str, int, float, bool, datetime, date)):
        return value
    raise TypeError(f"Unsupported manifest value type: {type(value).__name__}")


def _table(values: Mapping[str, object]) -> Table:
    table = tomlkit.table()
    for key, value in values.items():
        if isinstance(value, Mapping):
            table.add(key, _table(value))
        else:
            table.add(key, _toml_scalar(value))
    return table


def _document_for(manifest: ProjectManifest) -> TOMLDocument:
    values = manifest.model_dump(mode="python")
    document = tomlkit.document()
    for key in ("schema_version", "project_id", "project_name", "artifact_dir", "created_at"):
        document.add(key, _toml_scalar(values[key]))
    for key in ("stata", "execution", "security"):
        section = values[key]
        if not isinstance(section, Mapping):
            raise TypeError(f"Manifest section {key!r} is not a mapping")
        document.add(key, _table(section))
    return document


def _render(manifest: ProjectManifest) -> str:
    return tomlkit.dumps(_document_for(manifest))


def _write_temp(path: Path, content: str) -> Path:
    descriptor, temporary_name = tempfile.mkstemp(
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
        text=True,
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        temporary_path.unlink(missing_ok=True)
        raise
    return temporary_path


def create_manifest(path: Path, manifest: ProjectManifest) -> None:
    """Atomically publish a new manifest and refuse every existing target."""
    if not path.parent.is_dir():
        raise ManifestError("MANIFEST_IO_ERROR", "Project directory does not exist.", path)

    temporary_path = _write_temp(path, _render(manifest))
    try:
        os.link(temporary_path, path)
    except FileExistsError as error:
        raise ManifestError(
            "PROJECT_ALREADY_INITIALIZED",
            "Project manifest already exists and was not changed.",
            path,
        ) from error
    except OSError as error:
        raise ManifestError(
            "MANIFEST_IO_ERROR", "Project manifest could not be created.", path
        ) from error
    finally:
        temporary_path.unlink(missing_ok=True)


def _merge(document: TOMLDocument | Table, changes: Mapping[str, object]) -> None:
    for key, value in changes.items():
        current = document.get(key)
        if isinstance(value, Mapping) and isinstance(current, Table):
            _merge(current, value)
        elif isinstance(value, Mapping):
            document[key] = _table(value)
        else:
            document[key] = _toml_scalar(value)


def update_manifest(path: Path, changes: Mapping[str, object]) -> ProjectManifest:
    """Validate and atomically persist explicit changes while retaining comments."""
    try:
        document = _parse_document(path.read_text(encoding="utf-8"), path)
    except FileNotFoundError as error:
        raise ManifestError(
            "PROJECT_NOT_INITIALIZED",
            "Initialize this project before updating its manifest.",
            path,
        ) from error
    except OSError as error:
        raise ManifestError(
            "MANIFEST_IO_ERROR", "Project manifest could not be read.", path
        ) from error

    _merge(document, changes)
    manifest = _manifest_from_document(document, path)
    temporary_path = _write_temp(path, tomlkit.dumps(document))
    try:
        os.replace(temporary_path, path)
    except OSError as error:
        raise ManifestError(
            "MANIFEST_IO_ERROR", "Project manifest could not be updated.", path
        ) from error
    finally:
        temporary_path.unlink(missing_ok=True)
    return manifest
