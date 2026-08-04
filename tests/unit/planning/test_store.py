from __future__ import annotations

from uuid import uuid4

import pytest

from stata_mcp.planning.gate import AnalysisKind
from stata_mcp.planning.model import AnalysisPlanDraft
from stata_mcp.planning.store import PlanStore


@pytest.mark.unit
def test_partial_update_preserves_explicit_analysis_type(tmp_path) -> None:
    artifact_root = tmp_path / "artifacts"
    artifact_root.mkdir()
    store = PlanStore(artifact_root, uuid4())
    created = store.prepare(
        AnalysisPlanDraft(
            analysis_type=AnalysisKind.SURVIVAL,
            objective="Estimate time to death.",
        ),
        plan_id=None,
    )

    updated = store.prepare(
        AnalysisPlanDraft(objective="Estimate adjusted time to death."),
        plan_id=created.plan_id,
    )

    assert updated.draft.analysis_type is AnalysisKind.SURVIVAL


@pytest.mark.unit
def test_plan_store_module_owns_implementation() -> None:
    assert PlanStore.__module__ == "stata_mcp.planning.store"
