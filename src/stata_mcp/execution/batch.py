"""Stata batch-process backend with bounded, group-wide termination."""

from __future__ import annotations

import os
import signal
import subprocess
import time
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path

from .base import (
    BackendCapabilities,
    BackendDisposition,
    BackendResult,
    CancellationToken,
    ExecutionRequest,
)
from .parser import parse_smcl, parse_stata_return_code

POLL_SECONDS = 0.05
TERMINATION_GRACE_SECONDS = 0.5


def _signal_posix_process_group(pid: int, signal_name: str) -> None:
    """Signal a POSIX process group without exposing POSIX-only APIs to Windows typing."""
    killpg = getattr(os, "killpg", None)
    group_signal = getattr(signal, signal_name, None)
    if killpg is None or group_signal is None:  # pragma: no cover - guarded by os.name
        raise RuntimeError("POSIX process-group signaling is unavailable")
    killpg(pid, group_signal)


class BatchBackend:
    """Launch Stata in a fresh process group and capture durable output files."""

    @property
    def capabilities(self) -> BackendCapabilities:
        return BackendCapabilities(
            supports_cancellation=True,
            isolates_process_group=True,
            captures_smcl=True,
        )

    @staticmethod
    def _read_optional(path: Path) -> str | None:
        try:
            return path.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            return None

    @staticmethod
    def _terminate_group(process: subprocess.Popen[str]) -> None:
        if process.poll() is not None:
            return
        if os.name == "posix":
            try:
                _signal_posix_process_group(process.pid, "SIGTERM")
            except ProcessLookupError:
                return
        else:  # pragma: no cover - exercised by Windows CI
            try:
                subprocess.run(
                    ("taskkill", "/PID", str(process.pid), "/T", "/F"),
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=TERMINATION_GRACE_SECONDS,
                )
            except (OSError, subprocess.TimeoutExpired):
                process.kill()
        try:
            process.wait(timeout=TERMINATION_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            if os.name == "posix":
                with suppress(ProcessLookupError):
                    _signal_posix_process_group(process.pid, "SIGKILL")
            else:  # pragma: no cover - taskkill fallback
                process.kill()
            process.wait(timeout=TERMINATION_GRACE_SECONDS)

    def execute(
        self,
        request: ExecutionRequest,
        *,
        cancellation: CancellationToken,
    ) -> BackendResult:
        started_at = datetime.now(UTC)
        environment = os.environ.copy()
        environment.update(request.environment)
        environment["STATA_MCP_LOG_PATH"] = str(request.log_path)
        environment["STATA_MCP_SMCL_PATH"] = str(request.smcl_path)
        creation_flags = (
            0 if os.name == "posix" else int(getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        )

        process = subprocess.Popen(
            (*request.command, "-b", "do", str(request.dofile)),
            cwd=request.working_directory,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            shell=False,
            start_new_session=os.name == "posix",
            creationflags=creation_flags,
        )
        deadline = time.monotonic() + request.timeout_seconds
        error_code: str | None = None
        disposition = BackendDisposition.SUCCEEDED
        stdout = ""
        stderr = ""
        while True:
            if cancellation.is_cancelled:
                error_code = "CANCELLED"
                disposition = BackendDisposition.CANCELLED
                self._terminate_group(process)
                stdout, stderr = process.communicate()
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                error_code = "TIMEOUT"
                disposition = BackendDisposition.FAILED
                self._terminate_group(process)
                stdout, stderr = process.communicate()
                break
            try:
                stdout, stderr = process.communicate(timeout=min(POLL_SECONDS, remaining))
                break
            except subprocess.TimeoutExpired:
                continue
        log_content = self._read_optional(request.log_path)
        smcl_content = self._read_optional(request.smcl_path)
        warnings: list[str] = []
        if smcl_content is None:
            smcl_content = ""
            warnings.append("MISSING_SMCL")
        else:
            parsed_smcl = parse_smcl(smcl_content)
            warnings.extend(parsed_smcl.warnings)

        stata_return_code = (
            parse_stata_return_code(log_content) if log_content is not None else None
        )
        if error_code is None and process.returncode != 0:
            disposition = BackendDisposition.FAILED
            error_code = "PROCESS_EXIT"
        elif error_code is None and log_content is None:
            disposition = BackendDisposition.FAILED
            error_code = "MISSING_LOG"
        elif error_code is None and stata_return_code not in {None, 0}:
            disposition = BackendDisposition.FAILED
            error_code = "STATA_RETURN_CODE"

        return BackendResult(
            disposition=disposition,
            started_at=started_at,
            finished_at=datetime.now(UTC),
            process_return_code=process.returncode,
            stata_return_code=stata_return_code,
            stdout=stdout,
            stderr=stderr,
            log_content=log_content or "",
            smcl_content=smcl_content,
            warnings=tuple(warnings),
            error_code=error_code,
        )
