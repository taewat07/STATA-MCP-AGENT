"""Small durable draft-and-approval contract for managed analyses."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from filelock import FileLock
from pydantic import BaseModel, ConfigDict, Field

from stata_mcp.workspace.discovery import discover_project
from stata_mcp.workspace.manifest import require_project_manifest
from stata_mcp.workspace.paths import resolve_project_path

from ..schemas import ToolEnvelope, ToolFailure, success
from ._runtime import MCPRuntime

PlanText = Annotated[str | None, Field(default=None, max_length=20_000)]
REQUIRED_DECISIONS = (
    "objective",
    "population",
    "outcome",
    "estimand",
    "model_family",
    "missing_data_strategy",
)


class AnalysisPlanDraft(BaseModel):
    """Privacy-safe decisions needed before a managed analysis can run."""

    model_config = ConfigDict(extra="forbid")

    objective: PlanText = None
    intended_use: PlanText = None
    study_design: PlanText = None
    data_provenance: PlanText = None
    population: PlanText = None
    eligibility: PlanText = None
    exposure_or_intervention: PlanText = None
    comparator: PlanText = None
    outcome: PlanText = None
    time_horizon: PlanText = None
    estimand: PlanText = None
    effect_measure: PlanText = None
    variable_mapping: PlanText = None
    missing_data_strategy: PlanText = None
    covariate_strategy: PlanText = None
    model_family: PlanText = None
    assumptions_and_diagnostics: PlanText = None
    sensitivity_analyses: PlanText = None
    multiplicity_policy: PlanText = None
    reporting_requirements: PlanText = None
    precision_constraints: PlanText = None
    privacy_limitations: PlanText = None
    known_limitations: PlanText = None


class PlanStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"


class PlanRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int = 1
    plan_id: UUID
    project_id: UUID
    status: PlanStatus
    draft: AnalysisPlanDraft
    created_at: datetime
    updated_at: datetime
    approved_at: datetime | None = None
    approved_by: str | None = None
    approved_sha256: str | None = None

    @property
    def missing_decisions(self) -> list[str]:
        payload = self.draft.model_dump()
        return [name for name in REQUIRED_DECISIONS if not payload.get(name)]

    @property
    def ready(self) -> bool:
        return not self.missing_decisions


def _atomic_write(path: Path, text: str) -> None:
    descriptor, temporary_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


class PlanStore:
    """Atomic project-local plan persistence with immutable approval."""

    def __init__(self, artifact_root: Path, project_id: UUID) -> None:
        self.artifact_root = artifact_root.resolve(strict=True)
        self.project_id = project_id
        self.plans_root = self.artifact_root / "plans"
        self.plans_root.mkdir(mode=0o755, exist_ok=True)
        lock_root = self.artifact_root / ".stata-mcp" / "locks"
        lock_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock = FileLock(lock_root / "plans.lock", timeout=30)

    def _json_path(self, plan_id: UUID) -> Path:
        return self.plans_root / str(plan_id) / "analysis-plan.json"

    def load(self, plan_id: UUID) -> PlanRecord:
        path = self._json_path(plan_id)
        try:
            record = PlanRecord.model_validate_json(path.read_text(encoding="utf-8"))
            if record.project_id != self.project_id:
                raise ToolFailure(
                    "PLAN_PROJECT_MISMATCH", "Analysis plan belongs to another project."
                )
            return record
        except FileNotFoundError as error:
            raise ToolFailure(
                "PLAN_NOT_FOUND", "The requested analysis plan does not exist."
            ) from error

    @staticmethod
    def _markdown(record: PlanRecord) -> str:
        lines = [
            "# Analysis Plan",
            "",
            f"- Plan ID: `{record.plan_id}`",
            f"- Status: **{record.status.value}**",
            f"- Updated: {record.updated_at.isoformat()}",
            "",
            "## Decisions",
            "",
        ]
        for key, value in record.draft.model_dump().items():
            if value:
                lines.extend((f"### {key.replace('_', ' ').title()}", "", value, ""))
        if record.missing_decisions:
            lines.extend(
                (
                    "## Missing Decisions",
                    "",
                    *[f"- {item.replace('_', ' ')}" for item in record.missing_decisions],
                    "",
                )
            )
        return "\n".join(lines)

    def _write(self, record: PlanRecord) -> None:
        directory = self._json_path(record.plan_id).parent
        directory.mkdir(mode=0o755, exist_ok=True)
        _atomic_write(
            directory / "analysis-plan.json",
            record.model_dump_json(indent=2) + "\n",
        )
        _atomic_write(directory / "analysis-plan.md", self._markdown(record))
        self._write_index()

    def _write_index(self) -> None:
        records: list[PlanRecord] = []
        for path in self.plans_root.glob("*/analysis-plan.json"):
            records.append(PlanRecord.model_validate_json(path.read_text(encoding="utf-8")))
        lines = [
            "# Stata MCP Analysis Plans",
            "",
            "| Updated | Plan | Status | Human plan |",
            "|---|---|---|---|",
        ]
        for record in sorted(records, key=lambda item: item.updated_at, reverse=True):
            link = f"plans/{record.plan_id}/analysis-plan.md"
            lines.append(
                f"| {record.updated_at.isoformat()} | `{record.plan_id}` | "
                f"{record.status.value} | [open]({link}) |"
            )
        _atomic_write(self.artifact_root / "PLANS.md", "\n".join(lines) + "\n")

    def prepare(
        self,
        draft: AnalysisPlanDraft,
        *,
        plan_id: UUID | None,
    ) -> PlanRecord:
        now = datetime.now(UTC)
        with self.lock:
            if plan_id is None:
                record = PlanRecord(
                    plan_id=uuid4(),
                    project_id=self.project_id,
                    status=PlanStatus.DRAFT,
                    draft=draft,
                    created_at=now,
                    updated_at=now,
                )
            else:
                existing = self.load(plan_id)
                if existing.status is PlanStatus.APPROVED:
                    raise ToolFailure(
                        "PLAN_IMMUTABLE",
                        "Approved plans are immutable; prepare a revised plan.",
                    )
                merged = existing.draft.model_dump()
                merged.update(draft.model_dump(exclude_none=True))
                record = existing.model_copy(
                    update={"draft": AnalysisPlanDraft.model_validate(merged), "updated_at": now}
                )
            self._write(record)
        return record

    def approve(self, plan_id: UUID, approved_by: str) -> PlanRecord:
        with self.lock:
            existing = self.load(plan_id)
            if existing.status is PlanStatus.APPROVED:
                return existing
            if not existing.ready:
                raise ToolFailure(
                    "PLAN_NOT_READY",
                    "Resolve every material planning decision before approval.",
                    details={"missing_decisions": existing.missing_decisions},
                )
            now = datetime.now(UTC)
            canonical = json.dumps(
                existing.draft.model_dump(),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            record = existing.model_copy(
                update={
                    "status": PlanStatus.APPROVED,
                    "updated_at": now,
                    "approved_at": now,
                    "approved_by": approved_by,
                    "approved_sha256": hashlib.sha256(canonical).hexdigest(),
                }
            )
            self._write(record)
        return record


def plan_store(runtime: MCPRuntime, project_path: str | None = None) -> PlanStore:
    root = discover_project(
        explicit_project=Path(project_path) if project_path else runtime.process_working_directory,
        process_working_directory=runtime.process_working_directory,
    ).root
    manifest = require_project_manifest(root)
    artifact_root = resolve_project_path(root, manifest.artifact_dir)
    return PlanStore(artifact_root, manifest.project_id)


def _payload(record: PlanRecord, store: PlanStore) -> dict[str, object]:
    directory = store.plans_root / str(record.plan_id)
    return {
        "plan_id": str(record.plan_id),
        "status": record.status.value,
        "ready": record.ready,
        "missing_decisions": record.missing_decisions,
        "plan_markdown": str(directory / "analysis-plan.md"),
        "plan_json": str(directory / "analysis-plan.json"),
        "approved_sha256": record.approved_sha256,
    }


def plan_prepare(
    runtime: MCPRuntime,
    draft: AnalysisPlanDraft,
    plan_id: str | None = None,
    project_path: str | None = None,
) -> ToolEnvelope:
    store = plan_store(runtime, project_path)
    parsed_id = UUID(plan_id) if plan_id else None
    return success(_payload(store.prepare(draft, plan_id=parsed_id), store))


def plan_approve(
    runtime: MCPRuntime,
    plan_id: str,
    approved_by: str,
    project_path: str | None = None,
) -> ToolEnvelope:
    if not approved_by.strip() or len(approved_by.strip()) > 200:
        raise ToolFailure("INVALID_ARGUMENT", "approved_by must identify the approving client.")
    store = plan_store(runtime, project_path)
    return success(_payload(store.approve(UUID(plan_id), approved_by.strip()), store))
