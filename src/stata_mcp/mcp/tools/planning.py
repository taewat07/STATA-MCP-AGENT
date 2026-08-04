"""Small durable draft-and-approval contract for managed analyses."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from uuid import UUID

from stata_mcp.planning.model import (
    AnalysisPlanDraft,
    AnalysisScope,
    DatasetProfile,
    PlanRecord,
    PlanStatus,
)
from stata_mcp.planning.store import PlanStore
from stata_mcp.workspace.discovery import discover_project
from stata_mcp.workspace.manifest import require_project_manifest
from stata_mcp.workspace.paths import resolve_project_path

from ..schemas import ToolEnvelope, ToolFailure, success
from ._runtime import MCPRuntime

__all__ = [
    "AnalysisPlanDraft",
    "DatasetProfile",
    "PlanStatus",
    "PlanStore",
    "plan_approve",
    "plan_prepare",
    "plan_store",
]


def plan_store(runtime: MCPRuntime, project_path: str | None = None) -> PlanStore:
    root = discover_project(
        explicit_project=Path(project_path) if project_path else runtime.process_working_directory,
        process_working_directory=runtime.process_working_directory,
    ).root
    manifest = require_project_manifest(root)
    artifact_root = resolve_project_path(root, manifest.artifact_dir)
    return PlanStore(artifact_root, manifest.project_id)


def _payload(record: PlanRecord, store: PlanStore) -> dict[str, object]:
    from stata_mcp.planning.gate import assess_readiness

    directory = store.plans_root / str(record.plan_id)
    profile_path = directory / "dataset-profile.json"
    readiness = assess_readiness(record.draft)
    canonical = json.dumps(
        record.draft.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return {
        "plan_id": str(record.plan_id),
        "status": record.status.value,
        "ready": record.ready,
        "missing_decisions": record.missing_decisions,
        "validity_issues": list(readiness.validity_issues),
        "analysis_type": readiness.analysis_type.value,
        "scope": AnalysisScope.from_draft(record.draft).model_dump(),
        "plan_markdown": str(directory / "analysis-plan.md"),
        "plan_json": str(directory / "analysis-plan.json"),
        "dataset_profile_json": str(profile_path) if profile_path.is_file() else None,
        "approved_sha256": record.approved_sha256,
        "content_sha256": hashlib.sha256(canonical).hexdigest(),
    }


def plan_prepare(
    runtime: MCPRuntime,
    draft: AnalysisPlanDraft,
    plan_id: str | None = None,
    supersedes_plan_id: str | None = None,
    dataset_profile: DatasetProfile | None = None,
    project_path: str | None = None,
) -> ToolEnvelope:
    store = plan_store(runtime, project_path)
    parsed_id = UUID(plan_id) if plan_id else None
    parsed_supersedes = UUID(supersedes_plan_id) if supersedes_plan_id else None
    return success(
        _payload(
            store.prepare(
                draft,
                plan_id=parsed_id,
                supersedes_plan_id=parsed_supersedes,
                dataset_profile=dataset_profile,
            ),
            store,
        )
    )


def plan_approve(
    runtime: MCPRuntime,
    plan_id: str,
    approved_by: str,
    expected_plan_sha256: str,
    approval_statement: str,
    project_path: str | None = None,
) -> ToolEnvelope:
    if not approved_by.strip() or len(approved_by.strip()) > 200:
        raise ToolFailure("INVALID_ARGUMENT", "approved_by must identify the approving client.")
    if approval_statement != "I approve this analysis plan":
        raise ToolFailure(
            "APPROVAL_REQUIRED",
            "Explicit approval statement is required for the rendered analysis plan.",
        )
    if len(expected_plan_sha256) != 64 or any(
        character not in "0123456789abcdef" for character in expected_plan_sha256
    ):
        raise ToolFailure("INVALID_ARGUMENT", "expected_plan_sha256 must be lowercase SHA-256.")
    store = plan_store(runtime, project_path)
    return success(
        _payload(
            store.approve(UUID(plan_id), approved_by.strip(), expected_plan_sha256),
            store,
        )
    )
