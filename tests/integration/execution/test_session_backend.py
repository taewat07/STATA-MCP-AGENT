from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from stata_mcp.execution.base import CancellationToken, ExecutionRequest
from stata_mcp.execution.batch import BatchBackend
from stata_mcp.execution.session import (
    DeclaredResult,
    PyStataSessionBackend,
    SessionBackendResult,
    SessionCapabilities,
    SessionManager,
    discover_pystata_path,
)
from stata_mcp.results import collector_source
from stata_mcp.results.parser import ResultValue, parse_result_stream


@dataclass
class FakeSessionBackend:
    identity: int
    closed: bool = False
    commands: list[str] = field(default_factory=list)

    @property
    def capabilities(self) -> SessionCapabilities:
        return SessionCapabilities(
            supports_cancellation=True,
            isolated_worker=True,
            persistent_state=True,
            structured_results=True,
        )

    def execute(
        self,
        command: str,
        *,
        cancellation: CancellationToken,
        declared_results: tuple[object, ...] = (),
    ) -> SessionBackendResult:
        self.commands.append(command)
        if command == "wait":
            while not cancellation.is_cancelled:
                time.sleep(0.005)
            return SessionBackendResult(cancelled=True, error_code="CANCELLED")
        return SessionBackendResult(
            stdout=f"worker={self.identity}",
            results=(ResultValue("r", "N", "scalar", self.identity),),
        )

    def close(self) -> None:
        self.closed = True


@pytest.mark.integration
def test_sessions_use_isolated_backend_instances() -> None:
    created: list[FakeSessionBackend] = []

    def factory() -> FakeSessionBackend:
        backend = FakeSessionBackend(len(created) + 1)
        created.append(backend)
        return backend

    manager = SessionManager(factory)
    first = manager.create()
    second = manager.create()

    first_result = manager.execute(first.session_id, "set obs 1")
    second_result = manager.execute(second.session_id, "set obs 2")

    assert first_result.stdout == "worker=1"
    assert second_result.stdout == "worker=2"
    assert created[0].commands == ["set obs 1"]
    assert created[1].commands == ["set obs 2"]
    assert first_result.reproducible is False
    assert second_result.reproducible is False


@pytest.mark.integration
def test_idle_cleanup_closes_only_expired_sessions() -> None:
    now = [10.0]
    created: list[FakeSessionBackend] = []

    def factory() -> FakeSessionBackend:
        backend = FakeSessionBackend(len(created) + 1)
        created.append(backend)
        return backend

    manager = SessionManager(factory, idle_timeout_seconds=30, clock=lambda: now[0])
    expired = manager.create()
    now[0] = 25.0
    active = manager.create()
    now[0] = 41.0

    removed = manager.cleanup_idle()

    assert removed == (expired.session_id,)
    assert created[0].closed is True
    assert created[1].closed is False
    assert manager.get(active.session_id).session_id == active.session_id


@pytest.mark.integration
def test_session_cancellation_is_scoped_to_active_session() -> None:
    created: list[FakeSessionBackend] = []

    def factory() -> FakeSessionBackend:
        backend = FakeSessionBackend(len(created) + 1)
        created.append(backend)
        return backend

    manager = SessionManager(factory)
    first = manager.create()
    second = manager.create()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(manager.execute, first.session_id, "wait")
        while not created[0].commands:
            time.sleep(0.005)
        assert manager.cancel(first.session_id) is True
        result = future.result(timeout=1)

    second_result = manager.execute(second.session_id, "display 2")
    assert result.cancelled is True
    assert result.error_code == "CANCELLED"
    assert second_result.cancelled is False
    assert created[1].closed is False


@pytest.mark.stata
def test_official_pystata_session_preserves_state_and_returns_typed_results() -> None:
    pystata_parent, edition = discover_pystata_path()
    if pystata_parent is None and edition is None:
        pytest.skip("official PyStata was not discovered")
    backend = PyStataSessionBackend(
        edition=edition,
        pystata_parent=pystata_parent,
    )
    manager = SessionManager(lambda: backend)
    session = manager.create()
    try:
        manager.execute(session.session_id, "sysuse auto, clear")
        result = manager.execute(
            session.session_id,
            "count",
            declared_results=(DeclaredResult("r", "N", "scalar"),),
        )
        estimates = manager.execute(
            session.session_id,
            "regress mpg price",
            declared_results=(
                DeclaredResult("e", "N", "scalar"),
                DeclaredResult("e", "cmd", "macro"),
                DeclaredResult("e", "b", "matrix"),
            ),
        )
        returned = manager.execute(
            session.session_id,
            "program drop _all\nprogram define mcp_sreturn, sclass\n"
            'sreturn local label "ready"\nend\nmcp_sreturn',
            declared_results=(DeclaredResult("s", "label", "macro"),),
        )
    finally:
        manager.close(session.session_id)

    assert result.error_code is None
    assert result.results == (ResultValue("r", "N", "scalar", 74),)
    assert [(item.name, item.type) for item in estimates.results] == [
        ("N", "scalar"),
        ("cmd", "macro"),
        ("b", "matrix"),
    ]
    assert estimates.results[0].value == 74
    assert estimates.results[1].value == "regress"
    assert len(estimates.results[2].value) == 1
    assert returned.results == (ResultValue("s", "label", "macro", "ready"),)


@pytest.mark.stata
def test_stata_collector_emits_parser_compatible_scalar_macro_and_matrix(
    tmp_path: Path,
) -> None:
    from stata_mcp.stata.stata_finder import StataFinder

    executable = StataFinder().STATA_CLI
    if executable is None:
        pytest.skip("licensed Stata was not discovered")
    log = tmp_path / "collector.log"
    smcl = tmp_path / "collector.smcl"
    dofile = tmp_path / "collector-test.do"
    dofile.write_text(
        "set more off\nset linesize 255\n"
        + f'log using "{log}", text replace name(mcp_text)\n'
        + f'log using "{smcl}", smcl replace name(mcp_smcl)\n'
        + collector_source()
        + "\nsysuse auto, clear\nregress mpg price\n"
        + "_stata_mcp_collect, namespace(e) name(N) type(scalar)\n"
        + "_stata_mcp_collect, namespace(e) name(cmd) type(macro)\n"
        + "_stata_mcp_collect, namespace(e) name(b) type(matrix)\n"
        + "log close _all\n",
        encoding="utf-8",
    )
    result = BatchBackend().execute(
        ExecutionRequest(
            command=(executable,),
            dofile=dofile,
            working_directory=tmp_path,
            log_path=log,
            smcl_path=smcl,
            timeout_seconds=30,
        ),
        cancellation=CancellationToken(),
    )

    parsed = parse_result_stream(result.log_content)
    assert result.error_code is None, result.log_content
    assert parsed.warnings == (), result.log_content
    assert [(item.name, item.type) for item in parsed.values] == [
        ("N", "scalar"),
        ("cmd", "macro"),
        ("b", "matrix"),
    ], result.log_content
    assert parsed.values[0].value == 74
    assert parsed.values[1].value == "regress"
    assert parsed.values[2].column_names == ("price", "_cons")
