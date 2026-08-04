"""Atomic project-local analysis-plan persistence."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from filelock import FileLock

from stata_mcp.mcp.schemas import ToolFailure

from .gate import assess_readiness
from .model import AnalysisPlanDraft, DatasetProfile, PlanRecord, PlanStatus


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
    """Persist privacy-safe plans with immutable approval and linked revisions."""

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
        except FileNotFoundError as error:
            raise ToolFailure(
                "PLAN_NOT_FOUND", "The requested analysis plan does not exist."
            ) from error
        if record.project_id != self.project_id:
            raise ToolFailure("PLAN_PROJECT_MISMATCH", "Analysis plan belongs to another project.")
        return record

    @staticmethod
    def _markdown(record: PlanRecord) -> str:
        readiness = assess_readiness(record.draft)
        lines = [
            "# Analysis Plan",
            "",
            f"- Plan ID: `{record.plan_id}`",
            f"- Status: **{record.status.value}**",
            f"- Analysis type: **{readiness.analysis_type.value}**",
            f"- Updated: {record.updated_at.isoformat()}",
        ]
        if record.status is PlanStatus.APPROVED:
            lines.extend(
                (
                    f"- Approved by: {record.approved_by}",
                    f"- Approved at: {record.approved_at.isoformat() if record.approved_at else ''}",
                    f"- Approved content SHA-256: `{record.approved_sha256}`",
                    f"- Approval statement: {record.approval_statement}",
                )
            )
        lines.extend(("", "## Decisions", ""))
        for key, value in record.draft.model_dump(mode="json").items():
            if value:
                lines.extend((f"### {key.replace('_', ' ').title()}", "", str(value), ""))
        if readiness.missing_decisions:
            lines.extend(
                (
                    "## Missing Decisions",
                    "",
                    *[f"- {item.replace('_', ' ')}" for item in readiness.missing_decisions],
                    "",
                )
            )
        if readiness.validity_issues:
            lines.extend(
                (
                    "## Blocking Validity Issues",
                    "",
                    *[f"- `{issue}`" for issue in readiness.validity_issues],
                    "",
                )
            )
        return "\n".join(lines)

    def _write(self, record: PlanRecord, dataset_profile: DatasetProfile | None = None) -> None:
        directory = self._json_path(record.plan_id).parent
        directory.mkdir(mode=0o755, exist_ok=True)
        _atomic_write(directory / "analysis-plan.json", record.model_dump_json(indent=2) + "\n")
        _atomic_write(directory / "analysis-plan.md", self._markdown(record))
        if dataset_profile is not None:
            _atomic_write(
                directory / "dataset-profile.json",
                dataset_profile.model_dump_json(indent=2) + "\n",
            )
        self._write_index()

    def _write_index(self) -> None:
        records = [
            PlanRecord.model_validate_json(path.read_text(encoding="utf-8"))
            for path in self.plans_root.glob("*/analysis-plan.json")
        ]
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
        supersedes_plan_id: UUID | None = None,
        dataset_profile: DatasetProfile | None = None,
    ) -> PlanRecord:
        now = datetime.now(UTC)
        with self.lock:
            predecessor: PlanRecord | None = None
            if plan_id is None:
                predecessor = (
                    self.load(supersedes_plan_id) if supersedes_plan_id is not None else None
                )
                if predecessor is not None and predecessor.status is not PlanStatus.APPROVED:
                    raise ToolFailure(
                        "PLAN_SUPERSESSION_INVALID", "Only an approved plan can be superseded."
                    )
                record = PlanRecord(
                    plan_id=uuid4(),
                    project_id=self.project_id,
                    status=PlanStatus.DRAFT,
                    draft=draft,
                    created_at=now,
                    updated_at=now,
                    supersedes_plan_id=supersedes_plan_id,
                )
            else:
                if supersedes_plan_id is not None:
                    raise ToolFailure(
                        "INVALID_ARGUMENT",
                        "supersedes_plan_id is valid only when creating a new plan.",
                    )
                existing = self.load(plan_id)
                if existing.status is not PlanStatus.DRAFT:
                    raise ToolFailure(
                        "PLAN_IMMUTABLE",
                        "Approved or superseded plans are immutable; prepare a revised plan.",
                    )
                merged = existing.draft.model_dump()
                merged.update(draft.model_dump(exclude_none=True, exclude_unset=True))
                record = existing.model_copy(
                    update={
                        "draft": AnalysisPlanDraft.model_validate(merged),
                        "updated_at": now,
                    }
                )
            self._write(record, dataset_profile)
            if predecessor is not None:
                self._write(
                    predecessor.model_copy(
                        update={
                            "status": PlanStatus.SUPERSEDED,
                            "updated_at": now,
                            "superseded_by_plan_id": record.plan_id,
                        }
                    )
                )
        return record

    def approve(self, plan_id: UUID, approved_by: str, expected_plan_sha256: str) -> PlanRecord:
        with self.lock:
            existing = self.load(plan_id)
            if existing.status is PlanStatus.APPROVED:
                if existing.approved_sha256 != expected_plan_sha256:
                    raise ToolFailure(
                        "PLAN_APPROVAL_MISMATCH",
                        "Approval does not match the frozen analysis plan.",
                    )
                return existing
            if existing.status is PlanStatus.SUPERSEDED:
                raise ToolFailure(
                    "PLAN_SUPERSEDED",
                    "This plan was superseded and cannot be approved or executed.",
                )
            readiness = assess_readiness(existing.draft)
            if not readiness.ready:
                raise ToolFailure(
                    "PLAN_NOT_READY",
                    "Resolve every material planning decision before approval.",
                    details={
                        "missing_decisions": list(readiness.missing_decisions),
                        "validity_issues": list(readiness.validity_issues),
                    },
                )
            now = datetime.now(UTC)
            canonical = json.dumps(
                existing.draft.model_dump(mode="json"),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
            content_sha256 = hashlib.sha256(canonical).hexdigest()
            if expected_plan_sha256 != content_sha256:
                raise ToolFailure(
                    "PLAN_APPROVAL_MISMATCH",
                    "Approval does not match the current rendered analysis plan.",
                    details={"current_plan_sha256": content_sha256},
                )
            record = existing.model_copy(
                update={
                    "status": PlanStatus.APPROVED,
                    "updated_at": now,
                    "approved_at": now,
                    "approved_by": approved_by,
                    "approved_sha256": content_sha256,
                    "approval_statement": "I approve this analysis plan",
                }
            )
            self._write(record)
        return record


__all__ = ["PlanStore"]
