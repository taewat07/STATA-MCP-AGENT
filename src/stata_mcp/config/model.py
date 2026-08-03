"""Typed contract for project-local STATA-MCP manifests."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ManifestModel(BaseModel):
    """Strict immutable base for manifest sections."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class StataSettings(ManifestModel):
    """Stata discovery requirements."""

    edition: Literal["auto", "be", "se", "mp"] = "auto"
    minimum_version: Annotated[int, Field(ge=11, le=99)] = 17


class ExecutionSettings(ManifestModel):
    """Bounded batch-execution defaults."""

    backend: Literal["batch"] = "batch"
    timeout_seconds: Annotated[int, Field(ge=1, le=86_400)] = 600
    max_parallel_runs: Annotated[int, Field(ge=1, le=64)] = 1


class SecuritySettings(ManifestModel):
    """Project security policy."""

    profile: Literal["safe"] = "safe"
    allow_package_install: bool = False
    allow_shell: bool = False


class ProjectManifest(ManifestModel):
    """Versioned project identity, storage, execution, and security contract."""

    schema_version: Literal[1] = 1
    project_id: UUID
    project_name: Annotated[str, Field(min_length=1, max_length=200)]
    artifact_dir: Path
    created_at: datetime
    stata: StataSettings = Field(default_factory=StataSettings)
    execution: ExecutionSettings = Field(default_factory=ExecutionSettings)
    security: SecuritySettings = Field(default_factory=SecuritySettings)

    @field_validator("project_name")
    @classmethod
    def validate_project_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("project_name must contain visible characters")
        return cleaned

    @field_validator("artifact_dir", mode="before")
    @classmethod
    def validate_artifact_dir(cls, value: object) -> Path:
        if not isinstance(value, (str, Path)):
            raise ValueError("artifact_dir must be a safe non-empty relative path")

        raw = str(value).strip()
        normalized = raw.replace("\\", "/")
        posix_path = PurePosixPath(normalized)
        windows_path = PureWindowsPath(raw)

        if posix_path.is_absolute() or windows_path.is_absolute() or windows_path.drive:
            raise ValueError("artifact_dir must be a relative path inside the project")
        if (
            not raw
            or normalized in {".", ".."}
            or ".." in posix_path.parts
            or posix_path.parts[0].startswith("~")
        ):
            raise ValueError("artifact_dir must be a safe non-empty relative path")

        return Path(*posix_path.parts)

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
        return value
