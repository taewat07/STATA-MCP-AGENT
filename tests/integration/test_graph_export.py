from __future__ import annotations

import hashlib
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest

from stata_mcp.mcp.server import create_server
from stata_mcp.runs.artifacts import (
    RunArtifactError,
    finalize_run_artifacts,
    prepare_run_artifacts,
)
from stata_mcp.runs.graphs import graph_payload, list_run_graphs
from stata_mcp.runs.model import RunRecord, RunStatus
from stata_mcp.runs.naming import create_run_stem, uuid7
from stata_mcp.stata.stata_finder import StataFinder

NOW = datetime(2026, 8, 4, 10, 0, tzinfo=UTC)
PNG = b"\x89PNG\r\n\x1a\n" + b"png-fixture"
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0"/></svg>\n'
PDF = b"%PDF-1.7\n% graph fixture\n%%EOF\n"
GRAPH_FORMATS = (
    ("png", "image/png"),
    ("svg", "image/svg+xml"),
    ("pdf", "application/pdf"),
)
FAKE_STATA = Path(__file__).parents[1] / "fixtures" / "fake_stata.py"


def prepared_run() -> RunRecord:
    run_id = uuid7(now=NOW, random_bits=17)
    return RunRecord(
        run_id=run_id,
        project_id=UUID("018f7284-7bed-7f37-a9a6-91fdca3b78c2"),
        run_name="adjusted-survival-figures",
        stem=create_run_stem("adjusted-survival-figures", now=NOW, run_id=run_id),
        actor_type="agent",
        actor_client="graph-test",
        working_directory=Path("/research/project"),
        created_at=NOW,
    )


def completed(run: RunRecord) -> RunRecord:
    return run.transition(RunStatus.RUNNING, at=NOW + timedelta(seconds=1)).transition(
        RunStatus.COMPLETED,
        at=NOW + timedelta(seconds=2),
    )


@pytest.mark.integration
@pytest.mark.parametrize(
    ("name", "content", "media_type"),
    [
        ("kaplan-meier.png", PNG, "image/png"),
        ("forest-plot.svg", SVG, "image/svg+xml"),
        ("diagnostic.pdf", PDF, "application/pdf"),
    ],
)
def test_graph_is_hashed_registered_and_bound_to_owning_run(
    tmp_path: Path,
    name: str,
    content: bytes,
    media_type: str,
) -> None:
    run = prepared_run()
    paths = prepare_run_artifacts(tmp_path, run, "display 1\n")
    graph = paths.figures_directory / name
    graph.write_bytes(content)

    finalized = finalize_run_artifacts(
        tmp_path,
        completed(run),
        log_content="completed\n",
        smcl_content="{txt}completed",
        include_existing_figures=True,
    )

    manifest = json.loads(finalized.manifest.read_text(encoding="utf-8"))
    record = next(item for item in manifest["artifacts"] if item["path"] == f"figures/{name}")
    graphs = list_run_graphs(tmp_path, completed(run))
    assert record["kind"] == "graph"
    assert record["run_id"] == str(run.run_id)
    assert record["sha256"] == hashlib.sha256(content).hexdigest()
    assert graphs[0].run_id == run.run_id
    assert graphs[0].media_type == media_type
    assert graph_payload(graphs[0], max_bytes=len(content))["content"]


@pytest.mark.integration
def test_graph_symlink_cannot_escape_owning_run(tmp_path: Path) -> None:
    run = prepared_run()
    paths = prepare_run_artifacts(tmp_path, run, "display 1\n")
    outside = tmp_path / "outside.png"
    outside.write_bytes(PNG)
    (paths.figures_directory / "escape.png").symlink_to(outside)

    with pytest.raises(RunArtifactError, match="symbolic link"):
        finalize_run_artifacts(
            tmp_path,
            completed(run),
            log_content="completed\n",
            smcl_content="{txt}completed",
            include_existing_figures=True,
        )


@pytest.mark.integration
def test_graph_payload_is_bounded(tmp_path: Path) -> None:
    run = prepared_run()
    paths = prepare_run_artifacts(tmp_path, run, "display 1\n")
    (paths.figures_directory / "large.png").write_bytes(PNG)
    finalize_run_artifacts(
        tmp_path,
        completed(run),
        log_content="completed\n",
        smcl_content="{txt}completed",
        include_existing_figures=True,
    )
    graph = list_run_graphs(tmp_path, completed(run))[0]

    with pytest.raises(ValueError, match="bounded"):
        graph_payload(graph, max_bytes=len(PNG) - 1)


def structured(result: object) -> dict[str, object]:
    assert isinstance(result, tuple)
    payload = result[1]
    assert isinstance(payload, dict)
    return payload


@pytest.mark.integration
@pytest.mark.asyncio
async def test_graph_mcp_lists_and_reads_only_registered_run_graphs(tmp_path: Path) -> None:
    server = create_server(
        process_working_directory=tmp_path,
        stata_command=(sys.executable, str(FAKE_STATA)),
    )
    structured(await server.call_tool("project_init", {"artifact_dir": "analysis/stata"}))
    prepared = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": "bounded-graph-contract",
                "dofile_content": "display 1",
                "intent": "Simple graph retrieval contract check",
            },
        )
    )
    run_id = prepared["run"]["run_id"]
    run_directory = Path(prepared["run"]["artifact_dir"])
    (run_directory / "figures" / "forest.png").write_bytes(PNG)
    structured(await server.call_tool("run_execute", {"run_id": run_id}))

    listed = structured(await server.call_tool("graph_get", {"run_id": run_id}))
    loaded = structured(
        await server.call_tool(
            "graph_get",
            {"run_id": run_id, "relative_path": "forest.png"},
        )
    )
    escaped = structured(
        await server.call_tool(
            "graph_get",
            {"run_id": run_id, "relative_path": "../forest.png"},
        )
    )
    bounded = structured(
        await server.call_tool(
            "graph_get",
            {"run_id": run_id, "relative_path": "forest.png", "max_bytes": len(PNG) - 1},
        )
    )

    assert listed["data"]["graphs"][0]["run_id"] == run_id
    assert loaded["data"]["sha256"] == hashlib.sha256(PNG).hexdigest()
    assert loaded["data"]["path"] == str(run_directory / "figures" / "forest.png")
    assert escaped["error"]["code"] == "GRAPH_PATH_INVALID"
    assert bounded["error"]["code"] == "GRAPH_TOO_LARGE"


@pytest.mark.stata
@pytest.mark.asyncio
@pytest.mark.parametrize(("extension", "media_type"), GRAPH_FORMATS)
async def test_licensed_stata_exports_registered_run_graph(
    tmp_path: Path,
    extension: str,
    media_type: str,
) -> None:
    executable = StataFinder().STATA_CLI
    if executable is None:
        pytest.skip("licensed Stata was not discovered")
    server = create_server(
        process_working_directory=tmp_path,
        stata_command=(executable,),
    )
    structured(await server.call_tool("project_init", {"artifact_dir": "analysis/stata"}))
    prepared = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": f"licensed-scatter-{extension}",
                "dofile_content": (
                    "sysuse auto, clear\nscatter mpg weight\n"
                    f'graph export "$STATA_MCP_RUN_FIGURES/scatter.{extension}"'
                ),
                "intent": "Simple graph export contract check",
            },
        )
    )
    assert prepared["ok"] is True, prepared["error"]
    run_id = prepared["run"]["run_id"]

    executed = structured(await server.call_tool("run_execute", {"run_id": run_id}))
    graph = structured(
        await server.call_tool(
            "graph_get",
            {"run_id": run_id, "relative_path": f"scatter.{extension}"},
        )
    )
    escaped = structured(
        await server.call_tool(
            "graph_get",
            {"run_id": run_id, "relative_path": f"../scatter.{extension}"},
        )
    )

    assert executed["ok"] is True
    assert graph["ok"] is True
    assert graph["data"]["run_id"] == run_id
    assert graph["data"]["media_type"] == media_type
    assert graph["data"]["path"].startswith(prepared["run"]["artifact_dir"])
    assert graph["data"]["content"]
    assert escaped["error"]["code"] == "GRAPH_PATH_INVALID"
