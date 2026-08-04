"""Immutable run lifecycle model."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .naming import display_id, normalize_run_name, slug_from_stem


class RunStatus(StrEnum):
    """Persistent states in the managed run lifecycle."""

    PREPARED = "prepared"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


TERMINAL_STATUSES = frozenset(
    {RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED, RunStatus.INTERRUPTED}
)
ALLOWED_TRANSITIONS = {
    RunStatus.PREPARED: frozenset({RunStatus.RUNNING}),
    RunStatus.RUNNING: TERMINAL_STATUSES,
}


class RunTransitionError(ValueError):
    """A state change violates the immutable lifecycle."""


class RunRecord(BaseModel):
    """Canonical immutable identity and lifecycle fields for one run."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    run_id: UUID
    project_id: UUID
    run_name: str
    stem: str
    status: RunStatus = RunStatus.PREPARED
    actor_type: Literal["human", "agent"]
    actor_client: str = Field(min_length=1, max_length=200)
    intent_snapshot: str | None = Field(default=None, min_length=1, max_length=2_000)
    working_directory: Path
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    parent_run_id: UUID | None = None
    plan_id: UUID | None = None
    plan_approval_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    plan_scope_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    source_dofile: Path | None = None
    executed_dofile: Path | None = None
    source_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @field_validator("created_at", "started_at", "finished_at")
    @classmethod
    def validate_aware_time(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("run timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_identity_and_state(self) -> RunRecord:
        if self.run_id.version != 7:
            raise ValueError("run_id must be UUIDv7")
        if normalize_run_name(self.run_name) != self.run_name:
            raise ValueError("run_name must be a normalized descriptive slug")
        if slug_from_stem(self.stem) != self.run_name or not self.stem.endswith(
            f"__{display_id(self.run_id)}"
        ):
            raise ValueError("stem must match run_name and run_id")
        if not self.stem.startswith(f"{self.created_at:%Y-%m-%d_%H%M%S}__"):
            raise ValueError("stem timestamp must match created_at")
        if self.parent_run_id == self.run_id:
            raise ValueError("parent_run_id cannot equal run_id")
        if self.status is RunStatus.PREPARED and (
            self.started_at is not None or self.finished_at is not None
        ):
            raise ValueError("prepared runs cannot have execution timestamps")
        if self.status is RunStatus.RUNNING and (
            self.started_at is None or self.finished_at is not None
        ):
            raise ValueError("running runs require started_at and no finished_at")
        if self.status in TERMINAL_STATUSES and (
            self.started_at is None or self.finished_at is None
        ):
            raise ValueError("terminal runs require started_at and finished_at")
        if self.started_at is not None and self.started_at < self.created_at:
            raise ValueError("started_at cannot precede created_at")
        if self.finished_at is not None and (
            self.started_at is None or self.finished_at < self.started_at
        ):
            raise ValueError("finished_at cannot precede started_at")
        return self

    def transition(self, target: RunStatus, *, at: datetime) -> RunRecord:
        """Return the next immutable record or reject an invalid transition."""
        if self.status in TERMINAL_STATUSES:
            raise RunTransitionError(f"run is terminal in state {self.status.value}")
        if target not in ALLOWED_TRANSITIONS[self.status]:
            raise RunTransitionError(
                f"invalid run transition from {self.status.value} to {target.value}"
            )
        if at.tzinfo is None or at.utcoffset() is None:
            raise RunTransitionError("transition time must be timezone-aware")

        updates: dict[str, object] = {"status": target}
        if target is RunStatus.RUNNING:
            updates["started_at"] = at
        else:
            updates["finished_at"] = at
        return RunRecord.model_validate({**self.model_dump(), **updates})
