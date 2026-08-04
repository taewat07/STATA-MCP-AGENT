"""Deterministic readiness profiles and one-question planning policy."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .model import AnalysisPlanDraft


class AnalysisKind(StrEnum):
    AUTO = "auto"
    DESCRIPTIVE = "descriptive"
    MULTIVARIABLE = "multivariable"
    SURVIVAL = "survival"
    CAUSAL = "causal"
    PREDICTION = "prediction"
    LONGITUDINAL = "longitudinal"


BASE_REQUIRED = (
    "objective",
    "population",
    "outcome",
    "variable_mapping",
    "missing_data_strategy",
    "reporting_requirements",
    "privacy_limitations",
)
INFERENTIAL_REQUIRED = (
    "study_design",
    "intended_use",
    "eligibility",
    "exposure_or_intervention",
    "comparator",
    "time_horizon",
    "estimand",
    "covariate_strategy",
    "model_family",
    "assumptions_and_diagnostics",
)
PROFILE_REQUIRED: dict[AnalysisKind, tuple[str, ...]] = {
    AnalysisKind.DESCRIPTIVE: (),
    AnalysisKind.MULTIVARIABLE: ("events_and_sample_size", "clustering"),
    AnalysisKind.SURVIVAL: (
        "variable_timing",
        "time_origin",
        "censoring",
        "competing_risks",
        "delayed_entry",
        "recurrent_events",
        "events_and_sample_size",
    ),
    AnalysisKind.CAUSAL: (
        "effect_measure",
        "causal_structure",
        "variable_timing",
        "clustering",
        "sensitivity_analyses",
        "time_origin",
        "events_and_sample_size",
        "multiplicity_policy",
    ),
    AnalysisKind.PREDICTION: (
        "events_and_sample_size",
        "validation_strategy",
        "calibration_and_discrimination",
    ),
    AnalysisKind.LONGITUDINAL: ("repeated_measures", "clustering", "variable_timing"),
}
QUESTION_PRIORITY: dict[AnalysisKind, tuple[str, ...]] = {
    AnalysisKind.SURVIVAL: (
        "time_origin",
        "outcome",
        "censoring",
        "competing_risks",
        "estimand",
    ),
    AnalysisKind.CAUSAL: (
        "estimand",
        "causal_structure",
        "variable_timing",
        "outcome",
    ),
    AnalysisKind.PREDICTION: (
        "outcome",
        "time_horizon",
        "validation_strategy",
        "events_and_sample_size",
    ),
    AnalysisKind.LONGITUDINAL: (
        "repeated_measures",
        "variable_timing",
        "clustering",
        "outcome",
    ),
}


@dataclass(frozen=True)
class PlanReadiness:
    analysis_type: AnalysisKind
    ready: bool
    missing_decisions: tuple[str, ...]
    validity_issues: tuple[str, ...] = ()


@dataclass(frozen=True)
class PlanningQuestion:
    decision: str
    evidence: str
    impact: str
    recommendation: str
    question: str


def infer_analysis_kind(draft: AnalysisPlanDraft) -> AnalysisKind:
    if draft.analysis_type is not AnalysisKind.AUTO:
        return draft.analysis_type
    text = " ".join(
        str(value or "")
        for value in (draft.objective, draft.estimand, draft.model_family, draft.outcome)
    ).casefold()
    tokens = (
        (AnalysisKind.SURVIVAL, ("survival", "cox", "hazard", "time-to-event")),
        (AnalysisKind.PREDICTION, ("predict", "prognos", "calibration")),
        (AnalysisKind.CAUSAL, ("causal", "treatment effect", "counterfactual")),
        (
            AnalysisKind.LONGITUDINAL,
            ("longitudinal", "repeated", "mixed model", "gee", "panel", "firm-year"),
        ),
        (AnalysisKind.MULTIVARIABLE, ("multivariable", "adjusted", "regression")),
    )
    for kind, keywords in tokens:
        if any(keyword in text for keyword in keywords):
            return kind
    if any(
        keyword in text
        for keyword in ("describe", "summary", "summarize", "frequency", "prevalence")
    ):
        return AnalysisKind.DESCRIPTIVE
    return AnalysisKind.MULTIVARIABLE


def assess_readiness(draft: AnalysisPlanDraft) -> PlanReadiness:
    kind = infer_analysis_kind(draft)
    required: tuple[str, ...] = BASE_REQUIRED
    if kind is not AnalysisKind.DESCRIPTIVE:
        required = ("objective", *INFERENTIAL_REQUIRED[:6], *BASE_REQUIRED[1:])
        required += INFERENTIAL_REQUIRED[6:]
    required += PROFILE_REQUIRED[kind]
    payload = draft.model_dump()
    missing = tuple(field for field in required if not _decision_is_resolved(payload.get(field)))
    issues = find_validity_issues(draft, kind=kind)
    return PlanReadiness(kind, not missing and not issues, missing, issues)


def _decision_is_resolved(value: object) -> bool:
    if value is None:
        return False
    text = str(value).strip().casefold()
    if not text:
        return False
    unresolved_markers = (
        "undefined",
        "unknown",
        "not assessed",
        "not specified",
        "to be determined",
        "tbd",
    )
    return not any(marker in text for marker in unresolved_markers)


def find_validity_issues(
    draft: AnalysisPlanDraft,
    *,
    kind: AnalysisKind | None = None,
) -> tuple[str, ...]:
    """Detect compact, high-impact contradictions that must block approval."""
    resolved_kind = kind or infer_analysis_kind(draft)
    outcome = (draft.outcome or "").casefold()
    objective = (draft.objective or "").casefold()
    model = (draft.model_family or "").casefold()
    covariates = (draft.covariate_strategy or "").casefold()
    missing = (draft.missing_data_strategy or "").casefold()
    clustering = (draft.clustering or "").casefold()
    event_support = (draft.events_and_sample_size or "").casefold()
    variable_timing = (draft.variable_timing or "").casefold()
    time_origin = (draft.time_origin or "").casefold()
    censoring = (draft.censoring or "").casefold()
    competing = (draft.competing_risks or "").casefold()
    estimand = (draft.estimand or "").casefold().strip()
    issues: list[str] = []
    if any(
        marker in objective
        for marker in (
            "what improves",
            "what drives",
            "drivers of",
            "find factors",
            "explore predictors",
            "see what affects",
        )
    ):
        issues.append("OBJECTIVE_AMBIGUOUS")
    if "binary" in outcome and "linear regression" in model:
        issues.append("OUTCOME_MODEL_MISMATCH")
    if "post-outcome" in covariates or "after outcome" in covariates:
        issues.append("POST_OUTCOME_ADJUSTMENT")
    post_treatment = "post-treatment" in covariates or "after treatment" in covariates
    excludes_post_treatment = any(
        marker in covariates
        for marker in ("exclude", "do not adjust", "not adjust", "mediator analysis")
    )
    if post_treatment and not excludes_post_treatment:
        issues.append("POST_TREATMENT_ADJUSTMENT")
    if any(word in clustering for word in ("ignore", "unhandled", "not account")):
        issues.append("UNHANDLED_CLUSTERING")
    counts = [int(value) for value in re.findall(r"\b\d+\b", event_support)]
    if (
        "inadequate" in event_support
        or "insufficient" in event_support
        or (len(counts) >= 2 and counts[0] < counts[1])
    ):
        issues.append("INADEQUATE_EVENTS")
    if "complete case" in missing and not any(
        word in missing for word in ("justify", "mcar", "sensitivity")
    ):
        issues.append("MISSING_DATA_ASSUMPTION_UNRESOLVED")
    missing_is_description_only = bool(
        re.search(r"\b\d+(?:\.\d+)?%[^.;]*\bmissing\b", missing)
        or re.search(r"\bmissing(?:ness)?\b[^.;]*\b\d+(?:\.\d+)?%", missing)
    )
    missing_actions = (
        "imput",
        "complete case",
        "maximum likelihood",
        "inverse probability",
        "sensitivity",
        "no missing",
    )
    if missing_is_description_only and not any(marker in missing for marker in missing_actions):
        issues.append("MISSING_DATA_STRATEGY_INCOMPLETE")
    causal_estimand_markers = (
        "risk difference",
        "risk ratio",
        "odds ratio",
        "hazard ratio",
        "mean difference",
        "average treatment effect",
        "average causal effect",
        "cumulative incidence",
    )
    estimand_has_measure = any(marker in estimand for marker in causal_estimand_markers) or bool(
        re.search(r"\b(?:ate|att|atc)\b", estimand)
    )
    if resolved_kind is AnalysisKind.CAUSAL and estimand and not estimand_has_measure:
        issues.append("ESTIMAND_UNDERSPECIFIED")
    outcome_days = _day_horizons(outcome)
    horizon_days = _day_horizons((draft.time_horizon or "").casefold())
    if outcome_days and horizon_days and outcome_days.isdisjoint(horizon_days):
        issues.append("OUTCOME_HORIZON_MISMATCH")
    if resolved_kind is AnalysisKind.SURVIVAL and not _decision_is_resolved(draft.time_origin):
        issues.append("TIME_ORIGIN_UNDEFINED")
    if resolved_kind is AnalysisKind.SURVIVAL:
        delayed_treatment = any(
            marker in variable_timing
            for marker in (
                "after",
                "later",
                "delay",
                "days after",
                "post-baseline",
                "during follow-up",
                "during followup",
            )
        )
        timing_strategy = f"{time_origin} {model}"
        safe_timing = any(
            marker in timing_strategy
            for marker in ("time-varying", "time varying", "landmark", "grace period")
        )
        if delayed_treatment and not safe_timing:
            issues.append("IMMORTAL_TIME_RISK")
        censoring_risk = "discharge" in censoring and any(
            marker in censoring
            for marker in ("independent", "noninformative", "non-informative", "informative")
        )
        censoring_method = any(
            marker in censoring
            for marker in ("justify", "sensitivity", "weight", "ipcw", "joint model")
        )
        if censoring_risk and not censoring_method:
            issues.append("INFORMATIVE_CENSORING_UNRESOLVED")
        competing_present = any(
            marker in competing for marker in ("competing", "death", "transplant")
        ) and not any(marker in competing for marker in ("no competing", "none"))
        competing_method = any(
            marker in competing
            for marker in (
                "cause-specific",
                "cause specific",
                "fine-gray",
                "fine gray",
                "cumulative incidence",
                "multi-state",
                "multistate",
            )
        )
        if any(marker in competing for marker in ("ignore", "unhandled", "not address")) or (
            competing_present and not competing_method
        ):
            issues.append("COMPETING_RISKS_UNRESOLVED")
    return tuple(issues)


def _day_horizons(text: str) -> set[int]:
    values = {int(value) for value in re.findall(r"\b(\d+)\s*[- ]?day\b", text)}
    words = {
        "seven": 7,
        "fourteen": 14,
        "thirty": 30,
        "sixty": 60,
        "ninety": 90,
        "one hundred eighty": 180,
        "three hundred sixty five": 365,
    }
    values.update(value for word, value in words.items() if f"{word} day" in text)
    return values


def _issue_question(issue: str, evidence: str) -> PlanningQuestion | None:
    templates: dict[str, tuple[str, str, str, str]] = {
        "IMMORTAL_TIME_RISK": (
            "variable_timing",
            "Fixed treatment classification after follow-up begins creates guaranteed event-free time.",
            "Represent treatment as time-varying from its observed start date.",
            "Should treatment change from untreated to treated at the observed treatment date?",
        ),
        "INFORMATIVE_CENSORING_UNRESOLVED": (
            "censoring",
            "Assuming discharge is independent censoring can bias the risk set.",
            "Model the observation process or justify censoring with a sensitivity analysis.",
            "Should discharge be handled with an explicit informative-censoring sensitivity analysis?",
        ),
        "COMPETING_RISKS_UNRESOLVED": (
            "competing_risks",
            "Ignoring a competing event changes cumulative incidence interpretation.",
            "Define each competing event and use an estimand-compatible competing-risk method.",
            "Should the plan estimate cause-specific and cumulative-incidence effects for the named competing event?",
        ),
        "POST_TREATMENT_ADJUSTMENT": (
            "covariate_strategy",
            "Adjusting for a post-treatment variable can block mediation or induce collider bias.",
            "Exclude post-treatment ICU admission from the primary total-effect adjustment set.",
            "Should ICU admission be excluded from the primary total-effect adjustment set?",
        ),
        "MISSING_DATA_STRATEGY_INCOMPLETE": (
            "missing_data_strategy",
            "A missingness percentage describes the problem but does not define an analysis strategy.",
            "Use compatible multiple imputation under a justified MAR assumption plus sensitivity analysis.",
            "Should the primary plan use multiple imputation with a missing-not-at-random sensitivity analysis?",
        ),
        "ESTIMAND_UNDERSPECIFIED": (
            "estimand",
            "A generic causal-effect label omits population, contrast, horizon, and summary measure.",
            "Specify the population-average 30-day risk difference for treatment versus comparator.",
            "Should the primary estimand be the population-average 30-day mortality risk difference?",
        ),
        "OUTCOME_HORIZON_MISMATCH": (
            "time_horizon",
            "Outcome and time-horizon fields name different follow-up periods.",
            "Align every primary field to the newly intended horizon before approval.",
            "Should all primary fields use the outcome's stated follow-up horizon?",
        ),
    }
    template = templates.get(issue)
    if template is None:
        fallback_fields = {
            "OUTCOME_MODEL_MISMATCH": "model_family",
            "POST_OUTCOME_ADJUSTMENT": "covariate_strategy",
            "UNHANDLED_CLUSTERING": "clustering",
            "INADEQUATE_EVENTS": "events_and_sample_size",
            "MISSING_DATA_ASSUMPTION_UNRESOLVED": "missing_data_strategy",
            "OUTCOME_HORIZON_MISMATCH": "time_horizon",
            "TIME_ORIGIN_UNDEFINED": "time_origin",
        }
        decision = fallback_fields.get(issue)
        if decision is None:
            return None
        label = issue.casefold().replace("_", " ")
        return PlanningQuestion(
            decision=decision,
            evidence=evidence,
            impact=f"The detected {label} can invalidate the primary analysis.",
            recommendation=f"Resolve {decision.replace('_', ' ')} explicitly before approval.",
            question=f"Will you revise the {decision.replace('_', ' ')} to remove this conflict?",
        )
    decision, impact, recommendation, question = template
    return PlanningQuestion(decision, evidence, impact, recommendation, question)


def next_question(
    draft: AnalysisPlanDraft,
    *,
    inspected_facts: dict[str, object],
) -> PlanningQuestion | None:
    """Return only the highest-priority unresolved material decision."""
    readiness = assess_readiness(draft)
    if readiness.ready:
        return None
    if "OBJECTIVE_AMBIGUOUS" in readiness.validity_issues:
        decision = "objective"
        evidence = (
            ", ".join(f"{key}={value}" for key, value in sorted(inspected_facts.items()))
            or "The stated objective does not distinguish description, prediction, or causation."
        )
        return PlanningQuestion(
            decision=decision,
            evidence=evidence,
            impact="The objective determines the estimand, eligible variables, model, and valid interpretation.",
            recommendation="Reject open-ended factor fishing; define one clinically prespecified intervention and comparator, then estimate their total causal effect on the time-bounded outcome.",
            question="What single intervention and comparator should define that primary causal effect?",
        )
    issue_evidence = (
        ", ".join(f"{key}={value}" for key, value in sorted(inspected_facts.items()))
        or "The current draft contains a material internal validity conflict."
    )
    for issue in readiness.validity_issues:
        question = _issue_question(issue, issue_evidence)
        if question is not None:
            return question
    missing = readiness.missing_decisions
    priority = QUESTION_PRIORITY.get(readiness.analysis_type, ())
    ordered = (*[item for item in priority if item in missing], *missing)
    unresolved = tuple(
        decision
        for decision in dict.fromkeys(ordered)
        if not inspected_facts.get(decision)
    )
    if not unresolved:
        return None
    decision = unresolved[0]
    evidence = (
        ", ".join(f"{key}={value}" for key, value in sorted(inspected_facts.items()))
        or "Project and dataset metadata contain no answer for this decision."
    )
    return PlanningQuestion(
        decision=decision,
        evidence=evidence,
        impact=f"Without {decision.replace('_', ' ')}, the analysis may answer the wrong question or use an invalid model.",
        recommendation=f"Define {decision.replace('_', ' ')} before selecting or executing Stata code.",
        question=f"What is the prespecified {decision.replace('_', ' ')}?",
    )
