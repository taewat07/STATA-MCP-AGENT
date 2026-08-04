"""Isolated exploratory sessions and explicit clean-batch promotion."""

from __future__ import annotations

import sys
import time
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass, field
from importlib.util import find_spec
from io import StringIO
from multiprocessing import get_context
from multiprocessing.connection import Connection
from pathlib import Path
from threading import Lock, RLock
from typing import Protocol
from uuid import UUID, uuid4

from pydantic import ValidationError

from stata_mcp.results import collector_source
from stata_mcp.results.parser import (
    Namespace,
    ResultValue,
    ValueType,
    parse_result_stream,
    validate_result_value,
)
from stata_mcp.runs.model import RunStatus
from stata_mcp.runs.store import RunStore

from .base import CancellationToken, ExecutionRequest
from .batch import BatchBackend
from .controller import ExecutionController

PYSTATA_STARTUP_TIMEOUT_SECONDS = 120.0
PYSTATA_POLL_SECONDS = 0.05


class SessionError(RuntimeError):
    """Base class for stable session lifecycle failures."""


class SessionNotFoundError(SessionError):
    """A requested session does not exist or was already closed."""


class SessionBusyError(SessionError):
    """A second command targeted a session that is already executing."""


@dataclass(frozen=True)
class SessionCapabilities:
    """Guarantees required from a persistent exploratory backend."""

    supports_cancellation: bool
    isolated_worker: bool
    persistent_state: bool
    structured_results: bool


@dataclass(frozen=True)
class DeclaredResult:
    """One typed Stata result whose value must survive clean replay."""

    namespace: Namespace
    name: str
    type: ValueType

    @property
    def key(self) -> tuple[Namespace, str, ValueType]:
        return self.namespace, self.name, self.type


@dataclass(frozen=True)
class SessionBackendResult:
    """One backend command result; session values are never reproducible evidence."""

    stdout: str = ""
    stderr: str = ""
    results: tuple[ResultValue, ...] = ()
    cancelled: bool = False
    error_code: str | None = None


class SessionBackend(Protocol):
    """A stateful worker contract kept separate from batch execution."""

    @property
    def capabilities(self) -> SessionCapabilities: ...

    def execute(
        self,
        command: str,
        *,
        cancellation: CancellationToken,
        declared_results: tuple[DeclaredResult, ...] = (),
    ) -> SessionBackendResult: ...

    def close(self) -> None: ...


def _plain_result_value(value: object) -> object:
    """Convert NumPy-like PyStata values to cross-process Python containers."""
    tolist = getattr(value, "tolist", None)
    if callable(tolist):
        return tolist()
    return value


def discover_pystata_path() -> tuple[str | None, str | None]:
    """Find official bundled PyStata from the selected Stata executable."""
    if find_spec("pystata") is not None:
        return None, None
    from stata_mcp.stata.stata_finder import StataFinder

    executable = StataFinder().STATA_CLI
    if executable is None:
        return None, None
    executable_path = Path(executable).resolve(strict=True)
    installation_root = next(
        (
            parent
            for parent in executable_path.parents
            if (parent / "utilities" / "pystata" / "__init__.py").is_file()
        ),
        None,
    )
    if installation_root is None:
        return None, None
    executable_name = executable_path.name.lower()
    edition = next(
        (candidate for candidate in ("mp", "se", "be") if candidate in executable_name),
        None,
    )
    return str(installation_root / "utilities"), edition


def _pystata_worker(
    connection: Connection,
    edition: str | None,
    pystata_parent: str | None,
) -> None:
    """Own one official embedded Stata instance inside one isolated process."""
    try:
        if pystata_parent is not None:
            sys.path.insert(0, pystata_parent)
        from pystata import config

        if not config.is_stata_initialized():
            if edition is None:
                raise RuntimeError("PyStata is not initialized and no Stata edition was supplied")
            # Virtual-environment launchers do not sit beside libpython. Stata must
            # receive the base interpreter path so its SFI bridge can locate it.
            base_executable = getattr(sys, "_base_executable", None)
            if isinstance(base_executable, str) and Path(base_executable).is_file():
                sys.executable = base_executable
            config.init(edition, splash=False)
        from pystata import stata

        connection.send({"ready": True})
    except BaseException as error:
        connection.send({"ready": False, "error": f"{type(error).__name__}: {error}"})
        connection.close()
        return

    while True:
        try:
            message = connection.recv()
        except EOFError:
            break
        if message["action"] == "close":
            break
        stdout = StringIO()
        stderr = StringIO()
        try:
            with redirect_stdout(stdout), redirect_stderr(stderr):
                stata.run(message["command"], echo=False, inline=False)
                namespaces: dict[str, dict[str, object]] = {}
                for namespace in {item["namespace"] for item in message["declared"]}:
                    if namespace == "r":
                        namespaces[namespace] = stata.get_return()
                    elif namespace == "e":
                        namespaces[namespace] = stata.get_ereturn()
                    elif namespace == "s":
                        namespaces[namespace] = stata.get_sreturn()
                payloads: list[dict[str, object]] = []
                for declaration in message["declared"]:
                    namespace = declaration["namespace"]
                    name = declaration["name"]
                    if namespace == "global":
                        from sfi import Macro

                        value: object = Macro.getGlobal(name)
                    else:
                        value = namespaces[namespace][f"{namespace}({name})"]
                    payloads.append(
                        {
                            **declaration,
                            "value": _plain_result_value(value),
                        }
                    )
            connection.send(
                {
                    "ok": True,
                    "stdout": stdout.getvalue(),
                    "stderr": stderr.getvalue(),
                    "results": payloads,
                }
            )
        except BaseException as error:
            connection.send(
                {
                    "ok": False,
                    "stdout": stdout.getvalue(),
                    "stderr": stderr.getvalue(),
                    "error": f"{type(error).__name__}: {error}",
                }
            )
    connection.close()


class PyStataSessionBackend:
    """Optional official PyStata backend isolated in a dedicated spawned worker."""

    def __init__(
        self,
        *,
        edition: str | None = None,
        pystata_parent: str | None = None,
        startup_timeout_seconds: float = PYSTATA_STARTUP_TIMEOUT_SECONDS,
    ) -> None:
        if startup_timeout_seconds <= 0:
            raise ValueError("startup_timeout_seconds must be positive")
        if pystata_parent is None:
            discovered_parent, discovered_edition = discover_pystata_path()
            pystata_parent = discovered_parent
            edition = edition or discovered_edition
        if pystata_parent is None and find_spec("pystata") is None:
            raise SessionError("official PyStata package is unavailable")
        context = get_context("spawn")
        parent, child = context.Pipe()
        self._connection = parent
        self._process = context.Process(
            target=_pystata_worker,
            args=(child, edition, pystata_parent),
            name="stata-mcp-pystata-session",
            daemon=True,
        )
        self._closed = False
        self._process.start()
        child.close()
        if not parent.poll(startup_timeout_seconds):
            self._terminate()
            raise SessionError("timed out starting isolated PyStata worker")
        ready = parent.recv()
        if not ready["ready"]:
            self._terminate()
            raise SessionError(f"PyStata worker failed to start: {ready['error']}")

    @property
    def capabilities(self) -> SessionCapabilities:
        return SessionCapabilities(True, True, True, True)

    def _terminate(self) -> None:
        if self._process.is_alive():
            self._process.terminate()
        self._process.join(timeout=2)
        self._connection.close()
        self._closed = True

    def execute(
        self,
        command: str,
        *,
        cancellation: CancellationToken,
        declared_results: tuple[DeclaredResult, ...] = (),
    ) -> SessionBackendResult:
        if self._closed or not self._process.is_alive():
            raise SessionError("PyStata session worker is closed")
        self._connection.send(
            {
                "action": "execute",
                "command": command,
                "declared": [
                    {
                        "namespace": item.namespace,
                        "name": item.name,
                        "type": item.type,
                    }
                    for item in declared_results
                ],
            }
        )
        while not self._connection.poll(PYSTATA_POLL_SECONDS):
            if cancellation.is_cancelled:
                self._terminate()
                return SessionBackendResult(cancelled=True, error_code="CANCELLED")
            if not self._process.is_alive():
                self._terminate()
                return SessionBackendResult(error_code="PYSTATA_WORKER_EXITED")
        response = self._connection.recv()
        if not response["ok"]:
            return SessionBackendResult(
                stdout=response["stdout"],
                stderr=f"{response['stderr']}{response['error']}\n",
                error_code="PYSTATA_COMMAND_FAILED",
            )
        try:
            results = tuple(validate_result_value(payload) for payload in response["results"])
        except (KeyError, TypeError, ValidationError) as error:
            return SessionBackendResult(
                stdout=response["stdout"],
                stderr=f"{response['stderr']}{type(error).__name__}: {error}\n",
                error_code="PYSTATA_RESULT_INVALID",
            )
        return SessionBackendResult(
            stdout=response["stdout"],
            stderr=response["stderr"],
            results=results,
        )

    def close(self) -> None:
        if self._closed:
            return
        if self._process.is_alive():
            try:
                self._connection.send({"action": "close"})
                self._process.join(timeout=2)
            except (BrokenPipeError, EOFError, OSError):
                pass
        if self._process.is_alive():
            self._process.terminate()
            self._process.join(timeout=2)
        self._connection.close()
        self._closed = True


@dataclass(frozen=True)
class SessionHistoryEntry:
    command: str
    declared_results: tuple[DeclaredResult, ...]
    observed_results: tuple[ResultValue, ...]
    error_code: str | None


@dataclass(frozen=True)
class SessionSnapshot:
    session_id: UUID
    history: tuple[SessionHistoryEntry, ...]
    reproducible: bool = False


@dataclass(frozen=True)
class SessionExecution:
    session_id: UUID
    stdout: str
    stderr: str
    results: tuple[ResultValue, ...]
    cancelled: bool
    error_code: str | None
    reproducible: bool = False


@dataclass
class _ManagedSession:
    session_id: UUID
    backend: SessionBackend
    last_used: float
    history: list[SessionHistoryEntry] = field(default_factory=list)
    operation_lock: Lock = field(default_factory=Lock)
    cancellation: CancellationToken | None = None


class SessionManager:
    """Own isolated backends and bound their lifetime without touching run artifacts."""

    def __init__(
        self,
        backend_factory: Callable[[], SessionBackend],
        *,
        idle_timeout_seconds: float = 900,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if idle_timeout_seconds <= 0:
            raise ValueError("idle_timeout_seconds must be positive")
        self._backend_factory = backend_factory
        self._idle_timeout_seconds = idle_timeout_seconds
        self._clock = clock
        self._sessions: dict[UUID, _ManagedSession] = {}
        self._lock = RLock()

    def create(self) -> SessionSnapshot:
        backend = self._backend_factory()
        capabilities = backend.capabilities
        if not (
            capabilities.isolated_worker
            and capabilities.persistent_state
            and capabilities.structured_results
        ):
            backend.close()
            raise SessionError("session backend lacks required isolation or state guarantees")
        session_id = uuid4()
        managed = _ManagedSession(session_id, backend, self._clock())
        with self._lock:
            self._sessions[session_id] = managed
        return SessionSnapshot(session_id, ())

    def _require(self, session_id: UUID) -> _ManagedSession:
        with self._lock:
            try:
                return self._sessions[session_id]
            except KeyError as error:
                raise SessionNotFoundError(f"session {session_id} does not exist") from error

    def get(self, session_id: UUID) -> SessionSnapshot:
        managed = self._require(session_id)
        with self._lock:
            return SessionSnapshot(session_id, tuple(managed.history))

    def execute(
        self,
        session_id: UUID,
        command: str,
        *,
        declared_results: tuple[DeclaredResult, ...] = (),
    ) -> SessionExecution:
        if not command.strip():
            raise ValueError("session command cannot be empty")
        managed = self._require(session_id)
        if not managed.operation_lock.acquire(blocking=False):
            raise SessionBusyError(f"session {session_id} is already executing")
        token = CancellationToken()
        try:
            with self._lock:
                if self._sessions.get(session_id) is not managed:
                    raise SessionNotFoundError(f"session {session_id} does not exist")
                managed.cancellation = token
                managed.last_used = self._clock()
            result = managed.backend.execute(
                command,
                cancellation=token,
                declared_results=declared_results,
            )
            result_map = {(item.namespace, item.name, item.type): item for item in result.results}
            missing = [item.key for item in declared_results if item.key not in result_map]
            if missing and result.error_code is None:
                result = SessionBackendResult(
                    stdout=result.stdout,
                    stderr=result.stderr,
                    results=result.results,
                    cancelled=result.cancelled,
                    error_code="DECLARED_RESULT_MISSING",
                )
            entry = SessionHistoryEntry(
                command=command.strip(),
                declared_results=declared_results,
                observed_results=result.results,
                error_code=result.error_code,
            )
            with self._lock:
                managed.history.append(entry)
                managed.last_used = self._clock()
            return SessionExecution(
                session_id=session_id,
                stdout=result.stdout,
                stderr=result.stderr,
                results=result.results,
                cancelled=result.cancelled,
                error_code=result.error_code,
            )
        finally:
            with self._lock:
                managed.cancellation = None
            managed.operation_lock.release()

    def cancel(self, session_id: UUID) -> bool:
        managed = self._require(session_id)
        with self._lock:
            token = managed.cancellation
            if token is None:
                return False
            token.cancel()
            return True

    def close(self, session_id: UUID) -> None:
        with self._lock:
            managed = self._sessions.pop(session_id, None)
        if managed is None:
            raise SessionNotFoundError(f"session {session_id} does not exist")
        if managed.cancellation is not None:
            managed.cancellation.cancel()
        with managed.operation_lock:
            managed.backend.close()

    def cleanup_idle(self) -> tuple[UUID, ...]:
        cutoff = self._clock() - self._idle_timeout_seconds
        with self._lock:
            expired = tuple(
                session_id
                for session_id, managed in self._sessions.items()
                if managed.last_used <= cutoff and managed.cancellation is None
            )
            removed = [self._sessions.pop(session_id) for session_id in expired]
        for managed in removed:
            with managed.operation_lock:
                managed.backend.close()
        return expired


@dataclass(frozen=True)
class CleanBatchOutcome:
    """Structured evidence returned by one newly launched batch process."""

    run_id: UUID
    status: RunStatus
    results: tuple[ResultValue, ...]
    error_code: str | None = None


class CleanBatchRunner(Protocol):
    """Prepare and execute a clean immutable batch run."""

    def execute(
        self,
        dofile_content: str,
        declared_results: tuple[DeclaredResult, ...],
    ) -> CleanBatchOutcome: ...


class PromotionBatchPreparer(Protocol):
    """Create a new prepared run and request for instrumented Stata code."""

    def __call__(self, dofile_content: str) -> tuple[UUID, ExecutionRequest]: ...


class BatchPromotionRunner:
    """Execute promotion through a newly constructed clean batch backend."""

    def __init__(
        self,
        store: RunStore,
        *,
        artifact_root: Path,
        prepare: PromotionBatchPreparer,
    ) -> None:
        self._store = store
        self._artifact_root = artifact_root.resolve(strict=True)
        self._prepare = prepare

    def execute(
        self,
        dofile_content: str,
        declared_results: tuple[DeclaredResult, ...],
    ) -> CleanBatchOutcome:
        del declared_results  # Collector calls are already bound to command history.
        run_id, request = self._prepare(dofile_content)
        result = ExecutionController(
            self._store,
            BatchBackend(),
            artifact_root=self._artifact_root,
        ).execute(run_id, request)
        parsed = parse_result_stream(request.log_path.read_text(encoding="utf-8"))
        error_code = result.error_code
        if parsed.warnings and error_code is None:
            error_code = "PROMOTION_RESULT_PARSE_FAILED"
        return CleanBatchOutcome(run_id, result.status, parsed.values, error_code)


@dataclass(frozen=True)
class ResultMismatch:
    result: DeclaredResult
    expected: object | None
    actual: object | None


@dataclass(frozen=True)
class PromotionResult:
    run_id: UUID
    reproducible: bool
    mismatches: tuple[ResultMismatch, ...]
    error_code: str | None = None


def _declared_evidence(
    history: tuple[SessionHistoryEntry, ...],
) -> tuple[tuple[DeclaredResult, ...], dict[tuple[Namespace, str, ValueType], ResultValue]]:
    declarations: dict[tuple[Namespace, str, ValueType], DeclaredResult] = {}
    expected: dict[tuple[Namespace, str, ValueType], ResultValue] = {}
    for entry in history:
        observed = {(item.namespace, item.name, item.type): item for item in entry.observed_results}
        for declaration in entry.declared_results:
            declarations[declaration.key] = declaration
            value = observed.get(declaration.key)
            if value is not None:
                expected[declaration.key] = value
    return tuple(declarations.values()), expected


def _promotion_dofile(history: tuple[SessionHistoryEntry, ...]) -> str:
    lines = [collector_source().rstrip(), ""]
    for entry in history:
        lines.append(entry.command)
        lines.extend(
            f"_stata_mcp_collect, namespace({item.namespace}) name({item.name}) type({item.type})"
            for item in entry.declared_results
        )
    return "\n".join(lines).rstrip() + "\n"


def promote_session_to_run(
    manager: SessionManager,
    session_id: UUID,
    runner: CleanBatchRunner,
) -> PromotionResult:
    """Replay complete history in a clean batch and compare declared typed evidence."""
    snapshot = manager.get(session_id)
    if not snapshot.history:
        raise SessionError("cannot promote an empty session")
    if any(entry.error_code is not None for entry in snapshot.history):
        raise SessionError("cannot promote session history containing failed commands")
    declarations, expected = _declared_evidence(snapshot.history)
    dofile_content = _promotion_dofile(snapshot.history)
    outcome = runner.execute(dofile_content, declarations)
    actual = {(item.namespace, item.name, item.type): item for item in outcome.results}

    def value_or_none(item: ResultValue | None) -> object | None:
        return None if item is None else item.value

    mismatches = tuple(
        ResultMismatch(
            declaration,
            value_or_none(expected.get(declaration.key)),
            value_or_none(actual.get(declaration.key)),
        )
        for declaration in declarations
        if expected.get(declaration.key) != actual.get(declaration.key)
    )
    reproducible = outcome.status is RunStatus.COMPLETED and not mismatches
    error_code = outcome.error_code
    if outcome.status is RunStatus.COMPLETED and mismatches:
        error_code = "PROMOTION_RESULT_MISMATCH"
    elif outcome.status is not RunStatus.COMPLETED and error_code is None:
        error_code = "PROMOTION_BATCH_FAILED"
    return PromotionResult(outcome.run_id, reproducible, mismatches, error_code)
