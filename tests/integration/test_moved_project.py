from __future__ import annotations

import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest

from stata_mcp.cli.project import project_status
from stata_mcp.mcp.server import create_server
from stata_mcp.workspace.manifest import initialize_project
from stata_mcp.workspace.registry import ProjectRegistry

FAKE_STATA = Path(__file__).parents[1] / "fixtures" / "fake_stata.py"


def structured(result: object) -> dict[str, object]:
    assert isinstance(result, tuple)
    payload = result[1]
    assert isinstance(payload, dict)
    return payload


@pytest.mark.integration
def test_moved_project_is_repaired_by_stable_manifest_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = tmp_path / "original-location"
    moved = tmp_path / "moved-location"
    original.mkdir()
    project_id = UUID("018f7284-7bed-7f37-a9a6-91fdca3b78c2")
    initialize_project(original, "analysis/stata", project_id=project_id)
    registry_path = tmp_path / "global" / "registry.sqlite3"
    monkeypatch.setenv("STATA_MCP_REGISTRY_PATH", str(registry_path))
    registry = ProjectRegistry()
    first_open = datetime(2026, 8, 3, 10, tzinfo=UTC)
    registry.register_project(original, opened_at=first_open)

    original.rename(moved)

    stale = registry.list_projects()
    assert len(stale) == 1
    assert stale[0].project_id == project_id
    assert stale[0].project_path == original.resolve(strict=False)
    assert stale[0].stale is True

    status = project_status(moved)

    repaired = registry.list_projects()
    assert status["initialized"] is True
    assert len(repaired) == 1
    assert repaired[0].project_id == project_id
    assert repaired[0].project_path == moved.resolve()
    assert repaired[0].manifest_path == moved.resolve() / ".stata-mcp.toml"
    assert repaired[0].last_opened_at > first_open
    assert repaired[0].stale is False


@pytest.mark.integration
@pytest.mark.asyncio
async def test_managed_run_updates_registry_summary_without_copying_artifacts(
    tmp_path: Path,
) -> None:
    server = create_server(
        process_working_directory=tmp_path,
        stata_command=(sys.executable, str(FAKE_STATA)),
    )
    initialized = structured(
        await server.call_tool("project_init", {"artifact_dir": "analysis/stata"})
    )
    prepared = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": "registry-summary-check",
                "dofile_content": "display 42",
                "intent": "Simple registry integration check",
            },
        )
    )

    executed = structured(
        await server.call_tool("run_execute", {"run_id": prepared["run"]["run_id"]})
    )

    [pointer] = ProjectRegistry().list_projects()
    assert str(pointer.project_id) == initialized["data"]["project_id"]
    assert str(pointer.last_run_id) == executed["run"]["run_id"]
    assert pointer.last_run_status == "completed"
    registry_files = {path.name for path in ProjectRegistry().path.parent.iterdir()}
    assert not any(name.endswith((".do", ".log", ".dta", ".png")) for name in registry_files)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_registry_failure_cannot_change_terminal_run_result(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = create_server(
        process_working_directory=tmp_path,
        stata_command=(sys.executable, str(FAKE_STATA)),
    )
    structured(await server.call_tool("project_init", {"artifact_dir": "analysis/stata"}))
    prepared = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": "registry-failure-isolation",
                "dofile_content": "display 42",
                "intent": "Simple registry failure isolation check",
            },
        )
    )
    monkeypatch.setattr(
        ProjectRegistry,
        "register_project",
        lambda self, project_root: (_ for _ in ()).throw(sqlite3.OperationalError("locked")),
    )

    executed = structured(
        await server.call_tool("run_execute", {"run_id": prepared["run"]["run_id"]})
    )

    assert executed["run"]["status"] == "completed"
    assert "Global project registry is temporarily unavailable." in executed["warnings"]
