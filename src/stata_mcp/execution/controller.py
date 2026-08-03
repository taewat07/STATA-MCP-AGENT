"""Durable coordination between execution backends and the run ledger."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from stata_mcp.runs.artifacts import finalize_run_artifacts
from stata_mcp.runs.model import RunStatus
from stata_mcp.runs.store import RunNotFoundError, RunStore
from stata_mcp.security.redaction import SecretRedactor

from .base import (
    BackendDisposition,
    CancellationToken,
    ExecutionBackend,
    ExecutionRequest,
    ExecutionResult,
)


class ExecutionController:
    """Persist every run transition before returning execution results."""

    def __init__(
        self,
        store: RunStore,
        backend: ExecutionBackend,
        *,
        artifact_root: Path,
    ) -> None:
        self._store = store
        self._backend = backend
        self._artifact_root = artifact_root.resolve(strict=True)

    def execute(
        self,
        run_id: UUID,
        request: ExecutionRequest,
        *,
        cancellation: CancellationToken | None = None,
    ) -> ExecutionResult:
        if self._store.get(run_id) is None:
            raise RunNotFoundError(f"run {run_id} does not exist")
        token = cancellation or CancellationToken()
        redactor = SecretRedactor.from_environment()
        self._store.transition(run_id, RunStatus.RUNNING, at=datetime.now(UTC))
        try:
            backend_result = self._backend.execute(request, cancellation=token)
        except Exception as error:
            terminal_record = self._store.transition(
                run_id,
                RunStatus.FAILED,
                at=datetime.now(UTC),
            )
            error_code = (
                "BACKEND_LAUNCH_FAILED" if isinstance(error, OSError) else "BACKEND_FAILURE"
            )
            message = redactor.redact_text(f"{type(error).__name__}: {error}\n")
            finalize_run_artifacts(
                self._artifact_root,
                terminal_record,
                log_content=message,
                smcl_content="",
            )
            return ExecutionResult(
                run_id=run_id,
                status=RunStatus.FAILED,
                process_return_code=None,
                stata_return_code=None,
                stdout="",
                stderr=message,
                error_code=error_code,
            )
        target = (
            RunStatus.CANCELLED
            if backend_result.disposition is BackendDisposition.CANCELLED
            else RunStatus.COMPLETED
            if backend_result.disposition is BackendDisposition.SUCCEEDED
            else RunStatus.FAILED
        )
        terminal_record = self._store.transition(
            run_id,
            target,
            at=backend_result.finished_at,
        )
        finalize_run_artifacts(
            self._artifact_root,
            terminal_record,
            log_content=redactor.redact_text(backend_result.log_content),
            smcl_content=redactor.redact_text(backend_result.smcl_content),
            include_existing_outputs=True,
        )
        return ExecutionResult(
            run_id=run_id,
            status=target,
            process_return_code=backend_result.process_return_code,
            stata_return_code=backend_result.stata_return_code,
            stdout=redactor.redact_text(backend_result.stdout),
            stderr=redactor.redact_text(backend_result.stderr),
            warnings=tuple(redactor.redact_text(warning) for warning in backend_result.warnings),
            error_code=backend_result.error_code,
        )
