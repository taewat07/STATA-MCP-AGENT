"""Bounded MCP access to immutable run-owned graph artifacts."""

from __future__ import annotations

import unicodedata
from pathlib import PurePosixPath, PureWindowsPath
from uuid import UUID

from stata_mcp.runs.graphs import (
    MAX_GRAPH_PAYLOAD_BYTES,
    GraphArtifactError,
    graph_payload,
    list_run_graphs,
)
from stata_mcp.runs.store import RunStore

from ..schemas import ToolEnvelope, ToolFailure, success
from ._runtime import MCPRuntime
from .execution import _context, _run_summary


def graph_get(
    runtime: MCPRuntime,
    run_id: str,
    relative_path: str | None = None,
    max_bytes: int = MAX_GRAPH_PAYLOAD_BYTES,
    project_path: str | None = None,
) -> ToolEnvelope:
    """List run graphs or return one verified, bounded base64 payload."""
    _, artifact_root, _ = _context(runtime, project_path)
    record = RunStore(artifact_root).get(UUID(run_id))
    if record is None:
        raise ToolFailure("RUN_NOT_FOUND", "The requested run does not exist.")
    try:
        graphs = list_run_graphs(artifact_root, record)
    except (GraphArtifactError, OSError) as error:
        raise ToolFailure("GRAPH_MANIFEST_INVALID", "Run graph provenance is invalid.") from error
    metadata = [
        {
            "run_id": str(graph.run_id),
            "relative_path": graph.relative_path,
            "path": str(graph.path),
            "media_type": graph.media_type,
            "size": graph.size,
            "sha256": graph.sha256,
        }
        for graph in graphs
    ]
    if relative_path is None:
        return success({"graphs": metadata}, run=_run_summary(record, artifact_root))
    normalized = unicodedata.normalize("NFKC", relative_path).replace("\\", "/")
    if (
        not normalized
        or PurePosixPath(normalized).is_absolute()
        or bool(PureWindowsPath(relative_path).drive)
        or ".." in PurePosixPath(normalized).parts
        or any(ord(character) < 32 for character in normalized)
    ):
        raise ToolFailure("GRAPH_PATH_INVALID", "Graph path must stay inside its run.")
    graph = next((item for item in graphs if item.relative_path == relative_path), None)
    if graph is None:
        raise ToolFailure("GRAPH_NOT_FOUND", "Graph is not registered to this run.")
    try:
        payload = graph_payload(graph, max_bytes=max_bytes)
    except ValueError as error:
        raise ToolFailure(
            "GRAPH_TOO_LARGE",
            "Graph exceeds the bounded payload limit.",
            details={"size": graph.size, "max_bytes": max_bytes},
        ) from error
    except GraphArtifactError as error:
        raise ToolFailure("GRAPH_MANIFEST_INVALID", "Run graph provenance is invalid.") from error
    return success(payload, run=_run_summary(record, artifact_root))
