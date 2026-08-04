"""Typed serialization helpers for structured Stata results and promotions."""

from __future__ import annotations

import json
from typing import cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from stata_mcp.execution.session import PromotionResult
from stata_mcp.results.parser import (
    MatrixCell,
    Namespace,
    ResultValue,
    ValueType,
    parse_result_stream,
)
from stata_mcp.runs.artifacts import run_artifact_paths, sha256_file
from stata_mcp.runs.model import RunStatus
from stata_mcp.runs.store import RunStore

from ..schemas import ToolEnvelope, ToolFailure, success
from ._runtime import MCPRuntime
from .execution import _context, _run_summary


class StructuredResultModel(BaseModel):
    """Strict JSON-facing representation of one typed Stata result."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    namespace: Namespace
    name: str
    type: ValueType
    value: int | float | str | list[list[int | float | str]]
    row_names: list[str] | None = None
    column_names: list[str] | None = None


class ResultsModel(BaseModel):
    """Run-bound structured results returned through MCP."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: UUID
    reproducible: bool
    results: list[StructuredResultModel]


def result_payload(result: ResultValue) -> dict[str, object]:
    """Return a JSON-ready result while preserving namespace and value type."""
    value: object = result.value
    if result.type == "matrix":
        matrix = cast(tuple[tuple[MatrixCell, ...], ...], result.value)
        value = [list(row) for row in matrix]
    return {
        "namespace": result.namespace,
        "name": result.name,
        "type": result.type,
        "value": value,
        "row_names": result.row_names,
        "column_names": result.column_names,
    }


def promotion_payload(promotion: PromotionResult) -> dict[str, object]:
    """Expose clean-run evidence without upgrading exploratory session claims."""
    return {
        "run_id": str(promotion.run_id),
        "reproducible": promotion.reproducible,
        "error_code": promotion.error_code,
        "mismatches": [
            {
                "namespace": mismatch.result.namespace,
                "name": mismatch.result.name,
                "type": mismatch.result.type,
                "expected": mismatch.expected,
                "actual": mismatch.actual,
            }
            for mismatch in promotion.mismatches
        ],
    }


def results_get(
    runtime: MCPRuntime,
    run_id: str,
    project_path: str | None = None,
) -> ToolEnvelope:
    """Return validated structured results from one immutable batch run."""
    _, artifact_root, _ = _context(runtime, project_path)
    record = RunStore(artifact_root).get(UUID(run_id))
    if record is None:
        raise ToolFailure("RUN_NOT_FOUND", "The requested run does not exist.")
    paths = run_artifact_paths(artifact_root, record)
    if not paths.log.is_file() or not (paths.run_directory / ".immutable").is_file():
        raise ToolFailure("RUN_NOT_FINALIZED", "Structured results require a finalized run.")
    try:
        manifest = json.loads(paths.manifest.read_text(encoding="utf-8"))
        artifact_records = manifest["artifacts"]
        log_record = next(item for item in artifact_records if item.get("path") == paths.log.name)
        provenance_matches = (
            manifest["run"]["run_id"] == str(record.run_id)
            and log_record["size"] == paths.log.stat().st_size
            and log_record["sha256"] == sha256_file(paths.log)
        )
    except (FileNotFoundError, json.JSONDecodeError, KeyError, StopIteration, TypeError):
        provenance_matches = False
    if not provenance_matches:
        raise ToolFailure(
            "RESULT_PROVENANCE_INVALID",
            "Structured result log differs from its immutable run manifest.",
        )
    parsed = parse_result_stream(paths.log.read_text(encoding="utf-8", errors="replace"))
    model = ResultsModel(
        run_id=record.run_id,
        reproducible=record.status is RunStatus.COMPLETED,
        results=[
            StructuredResultModel.model_validate(result_payload(item)) for item in parsed.values
        ],
    )
    return success(
        model.model_dump(mode="json"),
        warnings=list(parsed.warnings),
        run=_run_summary(record, artifact_root),
    )
