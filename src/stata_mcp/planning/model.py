"""Typed analysis-plan and aggregate dataset-profile models."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .gate import AnalysisKind

PlanText = Annotated[str | None, Field(default=None, max_length=20_000)]


class AnalysisPlanDraft(BaseModel):
    """Privacy-safe decisions whose readiness is evaluated by analysis profile."""

    model_config = ConfigDict(extra="forbid")

    analysis_type: AnalysisKind = AnalysisKind.AUTO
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
    variable_timing: PlanText = None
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
    clustering: PlanText = None
    repeated_measures: PlanText = None
    time_origin: PlanText = None
    censoring: PlanText = None
    competing_risks: PlanText = None
    delayed_entry: PlanText = None
    recurrent_events: PlanText = None
    causal_structure: PlanText = None
    events_and_sample_size: PlanText = None
    validation_strategy: PlanText = None
    calibration_and_discrimination: PlanText = None
    runtime_plan: PlanText = None


class AnalysisScope(BaseModel):
    """Declared material scope that every planned run must match exactly."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    analysis_type: AnalysisKind
    objective: str | None
    population: str | None
    eligibility: str | None
    outcome: str | None
    time_horizon: str | None
    estimand: str | None
    effect_measure: str | None
    exposure_or_intervention: str | None
    comparator: str | None
    variable_mapping: str | None
    variable_timing: str | None
    missing_data_strategy: str | None
    model_family: str | None
    covariate_strategy: str | None
    assumptions_and_diagnostics: str | None
    sensitivity_analyses: str | None
    multiplicity_policy: str | None
    clustering: str | None
    repeated_measures: str | None
    time_origin: str | None
    censoring: str | None
    competing_risks: str | None
    delayed_entry: str | None
    recurrent_events: str | None
    causal_structure: str | None
    events_and_sample_size: str | None
    validation_strategy: str | None
    calibration_and_discrimination: str | None

    @classmethod
    def from_draft(cls, draft: AnalysisPlanDraft) -> AnalysisScope:
        return cls(
            analysis_type=draft.analysis_type,
            objective=draft.objective,
            population=draft.population,
            eligibility=draft.eligibility,
            outcome=draft.outcome,
            time_horizon=draft.time_horizon,
            estimand=draft.estimand,
            effect_measure=draft.effect_measure,
            exposure_or_intervention=draft.exposure_or_intervention,
            comparator=draft.comparator,
            variable_mapping=draft.variable_mapping,
            variable_timing=draft.variable_timing,
            missing_data_strategy=draft.missing_data_strategy,
            model_family=draft.model_family,
            covariate_strategy=draft.covariate_strategy,
            assumptions_and_diagnostics=draft.assumptions_and_diagnostics,
            sensitivity_analyses=draft.sensitivity_analyses,
            multiplicity_policy=draft.multiplicity_policy,
            clustering=draft.clustering,
            repeated_measures=draft.repeated_measures,
            time_origin=draft.time_origin,
            censoring=draft.censoring,
            competing_risks=draft.competing_risks,
            delayed_entry=draft.delayed_entry,
            recurrent_events=draft.recurrent_events,
            causal_structure=draft.causal_structure,
            events_and_sample_size=draft.events_and_sample_size,
            validation_strategy=draft.validation_strategy,
            calibration_and_discrimination=draft.calibration_and_discrimination,
        )


class PlanStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    SUPERSEDED = "superseded"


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
    approval_statement: Literal["I approve this analysis plan"] | None = None
    supersedes_plan_id: UUID | None = None
    superseded_by_plan_id: UUID | None = None

    @property
    def missing_decisions(self) -> list[str]:
        from .gate import assess_readiness

        return list(assess_readiness(self.draft).missing_decisions)

    @property
    def ready(self) -> bool:
        from .gate import assess_readiness

        return assess_readiness(self.draft).ready


class DatasetProfile(BaseModel):
    """Aggregate metadata only; raw observations are rejected by strict schema."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: int = 1
    dataset: str = Field(min_length=1, max_length=1_000)
    observations: int = Field(ge=0)
    variables: int = Field(ge=0)
    variable_names: tuple[str, ...]
    missing_counts: dict[str, int]
    inspected_at: datetime | None = None

    @model_validator(mode="after")
    def validate_aggregate_consistency(self) -> DatasetProfile:
        names = set(self.variable_names)
        if len(names) != len(self.variable_names):
            raise ValueError("variable_names must be unique")
        if len(names) > self.variables:
            raise ValueError("variable_names cannot exceed the variable count")
        if not set(self.missing_counts).issubset(names):
            raise ValueError("missing_counts keys must be listed variable names")
        if any(count < 0 or count > self.observations for count in self.missing_counts.values()):
            raise ValueError("missing counts must be between zero and observations")
        return self
