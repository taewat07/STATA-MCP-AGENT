from __future__ import annotations

import pytest

from stata_mcp.planning.gate import AnalysisKind, assess_readiness, next_question
from stata_mcp.planning.model import AnalysisPlanDraft


@pytest.mark.contract
def test_vague_medical_objective_starts_with_one_material_question() -> None:
    draft = AnalysisPlanDraft(objective="Find what improves survival in our patients.")
    question = next_question(draft, inspected_facts={"dataset": "cohort.dta"})
    assert question is not None
    assert question.decision == "objective"
    assert question.question.count("?") == 1


@pytest.mark.contract
def test_undefined_causal_estimand_blocks_readiness() -> None:
    draft = AnalysisPlanDraft(
        analysis_type=AnalysisKind.CAUSAL,
        objective="Estimate the causal effect of treatment on mortality.",
        study_design="Observational cohort.",
        population="Eligible adults.",
        outcome="Thirty-day mortality.",
    )
    assessment = assess_readiness(draft)
    assert assessment.ready is False
    assert "estimand" in assessment.missing_decisions
    assert "causal_structure" in assessment.missing_decisions


@pytest.mark.contract
def test_survival_requires_time_zero_censoring_and_competing_risks() -> None:
    draft = AnalysisPlanDraft(
        analysis_type=AnalysisKind.SURVIVAL,
        objective="Compare time to death.",
        study_design="Clinical cohort.",
        population="Eligible adults.",
        outcome="All-cause death.",
    )
    assessment = assess_readiness(draft)
    assert "time_origin" in assessment.missing_decisions
    assert "censoring" in assessment.missing_decisions
    assert "competing_risks" in assessment.missing_decisions
    assert "TIME_ORIGIN_UNDEFINED" in assessment.validity_issues
