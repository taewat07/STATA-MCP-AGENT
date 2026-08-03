"""Per-server runtime state without import-time filesystem mutation."""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from uuid import UUID

from stata_mcp.execution.base import CancellationToken, ExecutionResult


@dataclass
class ActiveExecution:
    token: CancellationToken
    future: Future[ExecutionResult]


@dataclass
class MCPRuntime:
    process_working_directory: Path
    stata_command: tuple[str, ...] | None = None
    executor: ThreadPoolExecutor = field(
        default_factory=lambda: ThreadPoolExecutor(
            max_workers=4,
            thread_name_prefix="stata-mcp-run",
        )
    )
    active: dict[UUID, ActiveExecution] = field(default_factory=dict)
    active_lock: Lock = field(default_factory=Lock)

    def register(
        self,
        run_id: UUID,
        token: CancellationToken,
        future: Future[ExecutionResult],
    ) -> None:
        with self.active_lock:
            self.active[run_id] = ActiveExecution(token, future)

        def discard(_: Future[ExecutionResult]) -> None:
            with self.active_lock:
                self.active.pop(run_id, None)

        future.add_done_callback(discard)

    def cancellation_token(self, run_id: UUID) -> CancellationToken | None:
        with self.active_lock:
            active = self.active.get(run_id)
            return None if active is None else active.token
