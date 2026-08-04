from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from stata_mcp.cli.project import initialize_project
from stata_mcp.runs.store import RunStore
from stata_mcp.web.app import create_dashboard_app
from stata_mcp.web.auth import TokenAuthority
from stata_mcp.web.models import shared_json_schema
from stata_mcp.web.server import DashboardConfig
from stata_mcp.workspace.manifest import require_project_manifest
from stata_mcp.workspace.paths import resolve_project_path


@pytest.fixture
def project(tmp_path: Path) -> Path:
    initialize_project(tmp_path, "analysis/stata")
    return tmp_path


@pytest.fixture
def clock() -> list[datetime]:
    return [datetime(2026, 8, 4, 9, 0, tzinfo=UTC)]


@pytest.mark.security
def test_dashboard_rejects_non_loopback_binding() -> None:
    with pytest.raises(ValueError, match=r"127\.0\.0\.1"):
        DashboardConfig(host="0.0.0.0")


@pytest.mark.asyncio
@pytest.mark.security
async def test_api_requires_valid_unexpired_bearer(project: Path, clock: list[datetime]) -> None:
    authority = TokenAuthority(ttl=timedelta(minutes=5), now=lambda: clock[0])
    token = authority.issue()
    app = create_dashboard_app(project_path=project, authority=authority)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        missing = await client.get("/api/runs")
        invalid = await client.get("/api/runs", headers={"Authorization": "Bearer wrong"})
        valid = await client.get("/api/runs", headers={"Authorization": f"Bearer {token.value}"})
        clock[0] += timedelta(minutes=6)
        expired = await client.get("/api/runs", headers={"Authorization": f"Bearer {token.value}"})
    assert missing.status_code == invalid.status_code == expired.status_code == 401
    assert valid.status_code == 200
    assert valid.headers["cache-control"] == "no-store"
    assert valid.headers["x-content-type-options"] == "nosniff"


@pytest.mark.asyncio
async def test_human_run_uses_canonical_ledger_and_bounded_preview(project: Path) -> None:
    (project / "data.csv").write_text("id,value\n1,10\n2,20\n", encoding="utf-8")
    authority = TokenAuthority()
    token = authority.issue()
    app = create_dashboard_app(project_path=project, authority=authority)
    headers = {"Authorization": f"Bearer {token.value}"}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/api/runs",
            headers=headers,
            json={
                "run_name": "baseline-description",
                "dofile_content": "summarize value",
                "intent": "Describe baseline data",
            },
        )
        preview = await client.post(
            "/api/data/preview",
            headers=headers,
            json={"data_path": "data.csv", "preview_rows": 2},
        )
    assert created.status_code == 201, created.text
    artifact_root = resolve_project_path(project, require_project_manifest(project).artifact_dir)
    [record] = RunStore(artifact_root).list_runs()
    assert record.actor_type == "human"
    assert record.actor_client == "dashboard"
    assert preview.status_code == 200
    assert len(preview.json()["data"]["preview"]) == 2


@pytest.mark.asyncio
async def test_schema_history_files_and_comparison(project: Path) -> None:
    authority = TokenAuthority()
    token = authority.issue()
    app = create_dashboard_app(project_path=project, authority=authority)
    headers = {"Authorization": f"Bearer {token.value}"}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        schema = await client.get("/api/schema", headers=headers)
        first = await client.post(
            "/api/runs",
            headers=headers,
            json={"run_name": "first-run", "dofile_content": "display 1", "intent": "Test"},
        )
        second = await client.post(
            "/api/runs",
            headers=headers,
            json={"run_name": "second-run", "dofile_content": "display 2", "intent": "Test"},
        )
        left, right = first.json()["run"]["run_id"], second.json()["run"]["run_id"]
        history = await client.get("/api/runs", headers=headers)
        detail = await client.get(f"/api/runs/{left}", headers=headers)
        files = await client.get(f"/api/runs/{left}/files", headers=headers)
        dofile = next(
            item["relative_path"]
            for item in files.json()["files"]
            if item["relative_path"].endswith(".do")
        )
        file_content = await client.get(f"/api/runs/{left}/files/{dofile}", headers=headers)
        log = await client.get(f"/api/runs/{left}/log", headers=headers)
        results = await client.get(f"/api/runs/{left}/results", headers=headers)
        graphs = await client.get(f"/api/runs/{left}/graphs", headers=headers)
        cancellation = await client.post(f"/api/runs/{left}/cancel", headers=headers)
        comparison = await client.get(
            "/api/runs/compare", params={"left": left, "right": right}, headers=headers
        )
    assert "RunCreateRequest" in schema.json()["$defs"]
    assert len(history.json()["runs"]) == 2
    assert detail.json()["run"]["run_id"] == left
    assert any(item["relative_path"].endswith(".do") for item in files.json()["files"])
    assert "display 1" in file_content.json()["data"]["content"]
    assert "event: status" in log.text
    assert results.json()["error"]["code"] == "RUN_NOT_FINALIZED"
    assert graphs.json()["error"]["code"] == "GRAPH_MANIFEST_INVALID"
    assert cancellation.json()["error"]["code"] == "RUN_NOT_RUNNING"
    assert comparison.json()["left"]["run_id"] == left


def test_checked_vscode_schema_is_generated_and_extension_never_spawns_server() -> None:
    repository = Path(__file__).parents[2]
    checked_schema = json.loads(
        (repository / "clients/vscode/schema/stata-mcp-web.schema.json").read_text(encoding="utf-8")
    )
    source = (repository / "clients/vscode/src/extension.ts").read_text(encoding="utf-8")
    assert checked_schema == shared_json_schema()
    assert "child_process" not in source
    assert "spawn(" not in source
