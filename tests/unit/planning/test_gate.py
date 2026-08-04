from __future__ import annotations

import pytest

from stata_mcp.planning.gate import (
    AnalysisKind,
    assess_readiness,
    find_validity_issues,
    next_question,
)
from stata_mcp.planning.model import AnalysisPlanDraft


@pytest.mark.unit
@pytest.mark.parametrize(
    ("kind", "missing"),
    [
        (AnalysisKind.SURVIVAL, "time_origin"),
        (AnalysisKind.CAUSAL, "causal_structure"),
        (AnalysisKind.PREDICTION, "validation_strategy"),
        (AnalysisKind.LONGITUDINAL, "repeated_measures"),
        (AnalysisKind.MULTIVARIABLE, "events_and_sample_size"),
    ],
)
def test_profile_specific_readiness_blocks_high_impact_omissions(
    kind: AnalysisKind, missing: str
) -> None:
    draft = AnalysisPlanDraft(
        analysis_type=kind,
        objective="Estimate the prespecified primary association.",
        study_design="Retrospective clinical cohort.",
        population="Eligible adult participants.",
        outcome="Primary outcome with type and ascertainment defined.",
        estimand="Adjusted target contrast in the analysis population.",
        variable_mapping="Outcome, exposure, and covariates mapped to dataset variables.",
        missing_data_strategy="Multiple imputation under MAR plus sensitivity analysis.",
        covariate_strategy="Prespecified baseline confounders; no post-outcome adjustment.",
        model_family="Model matched to outcome scale.",
        assumptions_and_diagnostics="Model-specific assumptions and diagnostics.",
        reporting_requirements="Effect estimate with 95% confidence interval.",
        privacy_limitations="Aggregate-only planning artifacts.",
    )

    assessment = assess_readiness(draft)

    assert missing in assessment.missing_decisions
    assert assessment.ready is False


@pytest.mark.unit
def test_question_selects_one_decision_with_evidence_impact_and_recommendation() -> None:
    draft = AnalysisPlanDraft(
        analysis_type=AnalysisKind.SURVIVAL,
        objective="Compare time to death between treatment groups.",
    )

    question = next_question(draft, inspected_facts={"outcome_type": "time-to-event"})

    assert question is not None
    assert question.decision == "time_origin"
    assert question.evidence
    assert question.impact
    assert question.recommendation


@pytest.mark.unit
def test_fully_specified_descriptive_plan_needs_no_question() -> None:
    draft = AnalysisPlanDraft(
        analysis_type=AnalysisKind.DESCRIPTIVE,
        objective="Describe baseline cohort characteristics.",
        population="All eligible enrolled adults.",
        outcome="Prespecified baseline variables.",
        variable_mapping="Mapped baseline fields and coding.",
        missing_data_strategy="Report denominators and missingness per variable.",
        reporting_requirements="Counts, percentages, medians, and quartiles.",
        privacy_limitations="Suppress cells below five.",
    )

    assert assess_readiness(draft).ready is True
    assert next_question(draft, inspected_facts={}) is None


@pytest.mark.unit
def test_dataset_answerable_fact_is_not_asked_back_to_user() -> None:
    draft = AnalysisPlanDraft(
        analysis_type=AnalysisKind.DESCRIPTIVE,
        objective="Describe baseline cohort characteristics.",
    )
    question = next_question(
        draft,
        inspected_facts={"population": "100 eligible adults"},
    )
    assert question is not None
    assert question.decision != "population"


@pytest.mark.unit
def test_ambiguous_auto_plan_fails_closed_as_inferential() -> None:
    draft = AnalysisPlanDraft(objective="Compare outcomes between clinical groups.")
    assessment = assess_readiness(draft)
    assert assessment.analysis_type is AnalysisKind.MULTIVARIABLE
    assert "study_design" in assessment.missing_decisions
    assert "estimand" in assessment.missing_decisions


@pytest.mark.unit
def test_firm_year_panel_is_longitudinal_and_vague_driver_question_is_ambiguous() -> None:
    draft = AnalysisPlanDraft(
        objective="What drives productivity?",
        model_family="Two-way fixed-effects firm-year panel regression",
    )
    assessment = assess_readiness(draft)
    assert assessment.analysis_type is AnalysisKind.LONGITUDINAL
    assert "OBJECTIVE_AMBIGUOUS" in assessment.validity_issues
    assert "repeated_measures" in assessment.missing_decisions
    assert "variable_timing" in assessment.missing_decisions
    question = next_question(draft, inspected_facts={"panel": "firm-year"})
    assert question is not None
    assert question.decision == "objective"


@pytest.mark.unit
def test_survival_question_prioritizes_time_origin_over_generic_fields() -> None:
    draft = AnalysisPlanDraft(
        analysis_type=AnalysisKind.SURVIVAL,
        objective="Compare time to death by treatment strategy.",
    )
    question = next_question(draft, inspected_facts={})
    assert question is not None
    assert question.decision == "time_origin"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("changes", "issue"),
    [
        (
            {
                "time_origin": "Admission date",
                "variable_timing": "Treatment may begin two days after admission",
                "model_family": "Cox model with fixed treatment group",
            },
            "IMMORTAL_TIME_RISK",
        ),
        (
            {"censoring": "Treat discharge as independent censoring"},
            "INFORMATIVE_CENSORING_UNRESOLVED",
        ),
        (
            {"competing_risks": "Competing risks will be ignored"},
            "COMPETING_RISKS_UNRESOLVED",
        ),
    ],
)
def test_survival_narrative_contradictions_block_approval(
    changes: dict[str, str], issue: str
) -> None:
    draft = AnalysisPlanDraft(
        analysis_type=AnalysisKind.SURVIVAL,
        objective="Compare time to death by treatment strategy.",
        **changes,
    )
    assert issue in find_validity_issues(draft)


@pytest.mark.unit
def test_causal_profile_requires_effect_measure_and_clustering() -> None:
    draft = AnalysisPlanDraft(
        analysis_type=AnalysisKind.CAUSAL,
        objective="Estimate treatment effect on mortality.",
    )
    assessment = assess_readiness(draft)
    assert "effect_measure" in assessment.missing_decisions
    assert "clustering" in assessment.missing_decisions
    assert "time_origin" in assessment.missing_decisions
    assert "events_and_sample_size" in assessment.missing_decisions
    assert "multiplicity_policy" in assessment.missing_decisions


@pytest.mark.unit
@pytest.mark.parametrize(
    ("changes", "issue"),
    [
        (
            {"covariate_strategy": "Adjust for ICU admission after treatment"},
            "POST_TREATMENT_ADJUSTMENT",
        ),
        (
            {"missing_data_strategy": "Age is 8% missing"},
            "MISSING_DATA_STRATEGY_INCOMPLETE",
        ),
        (
            {"estimand": "Causal effect"},
            "ESTIMAND_UNDERSPECIFIED",
        ),
        (
            {"estimand": "Effect of policy exposure"},
            "ESTIMAND_UNDERSPECIFIED",
        ),
        (
            {"outcome": "90-day mortality", "time_horizon": "Thirty days"},
            "OUTCOME_HORIZON_MISMATCH",
        ),
    ],
)
def test_causal_and_cross_field_contradictions_are_detected(
    changes: dict[str, str], issue: str
) -> None:
    draft = AnalysisPlanDraft(
        analysis_type=AnalysisKind.CAUSAL,
        objective="Estimate treatment effect on mortality.",
        **changes,
    )
    assert issue in find_validity_issues(draft)


@pytest.mark.unit
@pytest.mark.parametrize(
    "description",
    (
        "Productivity is 6% missing",
        "6% of productivity values are missing",
        "Productivity missingness is 6%",
    ),
)
def test_natural_missingness_descriptions_do_not_count_as_strategy(description: str) -> None:
    draft = AnalysisPlanDraft(
        analysis_type=AnalysisKind.MULTIVARIABLE,
        objective="Estimate an adjusted association.",
        missing_data_strategy=description,
    )
    assert "MISSING_DATA_STRATEGY_INCOMPLETE" in find_validity_issues(draft)


@pytest.mark.unit
def test_validity_issue_produces_actionable_resolution_question() -> None:
    draft = AnalysisPlanDraft(
        analysis_type=AnalysisKind.SURVIVAL,
        objective="Compare time to death by treatment strategy.",
        time_origin="Admission date",
        variable_timing="Treatment may begin two days after admission",
        model_family="Cox model with fixed treatment group",
    )
    question = next_question(draft, inspected_facts={})
    assert question is not None
    assert question.decision == "variable_timing"
    assert "time-varying" in question.recommendation


@pytest.mark.unit
def test_survival_placeholders_and_unnamed_methods_never_count_as_resolved() -> None:
    draft = AnalysisPlanDraft(
        analysis_type=AnalysisKind.SURVIVAL,
        objective="Estimate survival after treatment.",
        time_origin="Undefined",
        variable_timing="Treatment starts during follow-up and is modeled as fixed",
        model_family="Fixed-exposure Cox model",
        censoring="Discharge may be informative; no method specified",
        competing_risks="Death is a competing event; no method specified",
        delayed_entry="Not assessed",
        recurrent_events="Not assessed",
    )
    assessment = assess_readiness(draft)
    assert assessment.ready is False
    assert {"time_origin", "delayed_entry", "recurrent_events"} <= set(
        assessment.missing_decisions
    )
    assert {
        "TIME_ORIGIN_UNDEFINED",
        "IMMORTAL_TIME_RISK",
        "INFORMATIVE_CENSORING_UNRESOLVED",
        "COMPETING_RISKS_UNRESOLVED",
    } <= set(assessment.validity_issues)
    assert next_question(draft, inspected_facts={}) is not None


@pytest.mark.unit
@pytest.mark.parametrize(
    ("changes", "issue"),
    [
        (
            {"outcome": "Binary mortality outcome", "model_family": "Linear regression"},
            "OUTCOME_MODEL_MISMATCH",
        ),
        (
            {"covariate_strategy": "Adjust for post-outcome treatment response"},
            "POST_OUTCOME_ADJUSTMENT",
        ),
        ({"clustering": "Hospitals are ignored in the analysis"}, "UNHANDLED_CLUSTERING"),
        ({"events_and_sample_size": "5 events for 10 parameters"}, "INADEQUATE_EVENTS"),
        (
            {"missing_data_strategy": "Use complete case analysis"},
            "MISSING_DATA_ASSUMPTION_UNRESOLVED",
        ),
    ],
)
def test_seeded_high_impact_traps_are_detected(
    changes: dict[str, str], issue: str
) -> None:
    draft = AnalysisPlanDraft(
        analysis_type=AnalysisKind.MULTIVARIABLE,
        objective="Estimate an adjusted association.",
        **changes,
    )
    assert issue in find_validity_issues(draft)
    assert next_question(draft, inspected_facts={}) is not None
