"""Execution backend contracts independent of Stata launch strategy."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from threading import Event
from typing import Protocol
from uuid import UUID

from stata_mcp.runs.model import RunStatus


@dataclass(frozen=True)
class BackendCapabilities:
    """Behavior a concrete execution backend guarantees."""

    supports_cancellation: bool
    isolates_process_group: bool
    captures_smcl: bool


class CancellationToken:
    """Thread-safe cooperative cancellation signal."""

    def __init__(self) -> None:
        self._event = Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()


@dataclass(frozen=True)
class ExecutionRequest:
    """Validated input required to start one Stata process."""

    command: tuple[str, ...]
    dofile: Path
    working_directory: Path
    log_path: Path
    smcl_path: Path
    timeout_seconds: float
    environment: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.command or any(not part for part in self.command):
            raise ValueError("command must contain non-empty arguments")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")


class BackendDisposition(StrEnum):
    """Backend-level outcome before mapping to the run lifecycle."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class BackendResult:
    """Raw backend result with process and Stata outcomes kept separate."""

    disposition: BackendDisposition
    started_at: datetime
    finished_at: datetime
    process_return_code: int | None
    stata_return_code: int | None
    stdout: str
    stderr: str
    log_content: str
    smcl_content: str
    warnings: tuple[str, ...] = ()
    error_code: str | None = None


@dataclass(frozen=True)
class ExecutionResult:
    """Public result returned only after terminal state is durable."""

    run_id: UUID
    status: RunStatus
    process_return_code: int | None
    stata_return_code: int | None
    stdout: str
    stderr: str
    warnings: tuple[str, ...] = ()
    error_code: str | None = None


class ExecutionBackend(Protocol):
    """Replaceable Stata transport boundary."""

    @property
    def capabilities(self) -> BackendCapabilities: ...

    def execute(
        self,
        request: ExecutionRequest,
        *,
        cancellation: CancellationToken,
    ) -> BackendResult: ...
