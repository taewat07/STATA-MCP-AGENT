from __future__ import annotations

import json
from pathlib import Path

import pytest

from stata_mcp.mcp.server import create_server

READY_PLAN = {
    "analysis_type": "multivariable",
    "objective": "Estimate adjusted association between exposure and outcome.",
    "intended_use": "Primary clinical cohort inference for publication.",
    "study_design": "Retrospective cohort with baseline exposure measurement.",
    "population": "Eligible adult cohort participants.",
    "eligibility": "Adults meeting prespecified baseline eligibility criteria.",
    "exposure_or_intervention": "Baseline exposure category.",
    "comparator": "Unexposed baseline category.",
    "outcome": "Binary 30-day outcome.",
    "time_horizon": "Thirty days from cohort entry.",
    "estimand": "Adjusted odds ratio at 30 days.",
    "variable_mapping": "Outcome, exposure, age, and baseline confounders are mapped.",
    "model_family": "Multivariable logistic regression.",
    "missing_data_strategy": "Multiple imputation under MAR with sensitivity analysis.",
    "covariate_strategy": "Baseline confounders chosen from subject-matter knowledge.",
    "assumptions_and_diagnostics": "Check functional form, separation, and calibration.",
    "reporting_requirements": "Adjusted odds ratios with 95% confidence intervals.",
    "privacy_limitations": "Aggregate results only; suppress small cells.",
    "events_and_sample_size": "Event count supports prespecified model complexity.",
    "clustering": "No clustering beyond individual participant.",
}


def structured(result: object) -> dict[str, object]:
    assert isinstance(result, tuple)
    payload = result[1]
    assert isinstance(payload, dict)
    return payload


@pytest.mark.contract
@pytest.mark.asyncio
async def test_managed_run_requires_ready_approved_plan(tmp_path: Path) -> None:
    server = create_server(process_working_directory=tmp_path)
    await server.call_tool("project_init", {"artifact_dir": "analysis/stata"})

    missing = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": "adjusted-primary-model",
                "dofile_content": "logit outcome exposure age",
                "intent": "Medical cohort multivariable analysis",
            },
        )
    )
    draft = structured(
        await server.call_tool(
            "plan_prepare",
            {"draft": {"objective": READY_PLAN["objective"]}},
        )
    )
    not_ready = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": "adjusted-primary-model",
                "dofile_content": "logit outcome exposure age",
                "intent": "Medical cohort multivariable analysis",
                "plan_id": draft["data"]["plan_id"],
            },
        )
    )

    assert missing["error"]["code"] == "PLAN_REQUIRED"
    assert draft["data"]["ready"] is False
    assert "outcome" in draft["data"]["missing_decisions"]
    assert not_ready["error"]["code"] == "PLAN_NOT_READY"

    revised = structured(
        await server.call_tool(
            "plan_prepare",
            {"plan_id": draft["data"]["plan_id"], "draft": READY_PLAN},
        )
    )
    mismatched_approval = structured(
        await server.call_tool(
            "plan_approve",
            {
                "plan_id": draft["data"]["plan_id"],
                "approved_by": "research-lead",
                "expected_plan_sha256": "0" * 64,
                "approval_statement": "I approve this analysis plan",
            },
        )
    )
    missing_statement = structured(
        await server.call_tool(
            "plan_approve",
            {
                "plan_id": draft["data"]["plan_id"],
                "approved_by": "research-lead",
                "expected_plan_sha256": revised["data"]["content_sha256"],
                "approval_statement": "approved",
            },
        )
    )
    approved = structured(
        await server.call_tool(
            "plan_approve",
            {
                "plan_id": draft["data"]["plan_id"],
                "approved_by": "research-lead",
                "expected_plan_sha256": revised["data"]["content_sha256"],
                "approval_statement": "I approve this analysis plan",
            },
        )
    )
    prepared = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": "adjusted-primary-model",
                "dofile_content": "logit outcome exposure age",
                "intent": "Medical cohort multivariable analysis",
                "plan_id": draft["data"]["plan_id"],
                "plan_scope": approved["data"]["scope"],
            },
        )
    )

    assert revised["data"]["ready"] is True
    assert mismatched_approval["error"]["code"] == "PLAN_APPROVAL_MISMATCH"
    assert missing_statement["error"]["code"] == "APPROVAL_REQUIRED"
    assert approved["data"]["status"] == "approved"
    assert prepared["ok"] is True
    assert prepared["run"]["status"] == "prepared"
    manifest = json.loads(
        (Path(prepared["run"]["artifact_dir"]) / "manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["run"]["plan_approval_sha256"] == approved["data"]["approved_sha256"]
    assert len(manifest["run"]["plan_scope_sha256"]) == 64
    human_plan = Path(approved["data"]["plan_markdown"]).read_text(encoding="utf-8")
    assert "Approval statement: I approve this analysis plan" in human_plan
    assert approved["data"]["approved_sha256"] in human_plan


@pytest.mark.contract
@pytest.mark.asyncio
async def test_approved_plan_is_frozen(tmp_path: Path) -> None:
    server = create_server(process_working_directory=tmp_path)
    await server.call_tool("project_init", {"artifact_dir": "analysis/stata"})
    draft = structured(await server.call_tool("plan_prepare", {"draft": READY_PLAN}))
    await server.call_tool(
        "plan_approve",
        {
            "plan_id": draft["data"]["plan_id"],
            "approved_by": "research-lead",
            "expected_plan_sha256": draft["data"]["content_sha256"],
            "approval_statement": "I approve this analysis plan",
        },
    )

    changed = structured(
        await server.call_tool(
            "plan_prepare",
            {"plan_id": draft["data"]["plan_id"], "draft": READY_PLAN},
        )
    )

    assert changed["error"]["code"] == "PLAN_IMMUTABLE"


@pytest.mark.contract
@pytest.mark.asyncio
async def test_material_change_creates_revision_and_supersedes_approved_plan(
    tmp_path: Path,
) -> None:
    server = create_server(process_working_directory=tmp_path)
    await server.call_tool("project_init", {"artifact_dir": "analysis/stata"})
    first = structured(await server.call_tool("plan_prepare", {"draft": READY_PLAN}))
    await server.call_tool(
        "plan_approve",
        {
            "plan_id": first["data"]["plan_id"],
            "approved_by": "research-lead",
            "expected_plan_sha256": first["data"]["content_sha256"],
            "approval_statement": "I approve this analysis plan",
        },
    )

    revised = structured(
        await server.call_tool(
            "plan_prepare",
            {
                "draft": {
                    **READY_PLAN,
                    "outcome": "Revised 90-day binary outcome.",
                    "time_horizon": "Ninety days from cohort entry.",
                    "estimand": "Adjusted odds ratio at 90 days.",
                },
                "supersedes_plan_id": first["data"]["plan_id"],
            },
        )
    )
    old_execution = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": "obsolete-approved-model",
                "dofile_content": "logit outcome exposure age",
                "intent": "Medical cohort multivariable analysis",
                "plan_id": first["data"]["plan_id"],
            },
        )
    )

    assert revised["data"]["status"] == "draft"
    assert revised["data"]["ready"] is True
    assert old_execution["error"]["code"] == "PLAN_SUPERSEDED"


@pytest.mark.contract
@pytest.mark.asyncio
async def test_run_scope_must_match_every_material_approved_field(tmp_path: Path) -> None:
    server = create_server(process_working_directory=tmp_path)
    await server.call_tool("project_init", {"artifact_dir": "analysis/stata"})
    draft = structured(await server.call_tool("plan_prepare", {"draft": READY_PLAN}))
    approved = structured(
        await server.call_tool(
            "plan_approve",
            {
                "plan_id": draft["data"]["plan_id"],
                "approved_by": "research-lead",
                "expected_plan_sha256": draft["data"]["content_sha256"],
                "approval_statement": "I approve this analysis plan",
            },
        )
    )
    missing = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": "undeclared-primary-scope",
                "dofile_content": "logit death30 tx age",
                "intent": "Run approved primary model",
                "plan_id": draft["data"]["plan_id"],
            },
        )
    )
    mismatched_scope = {**approved["data"]["scope"], "time_horizon": "Ninety days"}
    mismatch = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": "mismatched-primary-scope",
                "dofile_content": "logit death90 tx age",
                "intent": "Change primary outcome to 90-day mortality",
                "plan_id": draft["data"]["plan_id"],
                "plan_scope": mismatched_scope,
            },
        )
    )
    assert missing["error"]["code"] == "PLAN_SCOPE_REQUIRED"
    assert mismatch["error"]["code"] == "PLAN_SCOPE_MISMATCH"
    assert "time_horizon" in mismatch["error"]["details"]["mismatched_fields"]

    survival_scope = {
        **approved["data"]["scope"],
        "time_origin": "Hospital admission rather than cohort entry",
    }
    survival_mismatch = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": "mismatched-survival-origin",
                "dofile_content": "stset time, failure(death)",
                "intent": "Change survival time origin",
                "plan_id": draft["data"]["plan_id"],
                "plan_scope": survival_scope,
            },
        )
    )
    assert survival_mismatch["error"]["code"] == "PLAN_SCOPE_MISMATCH"
    assert "time_origin" in survival_mismatch["error"]["details"]["mismatched_fields"]


@pytest.mark.contract
@pytest.mark.asyncio
async def test_plan_writes_aggregate_only_dataset_profile(tmp_path: Path) -> None:
    server = create_server(process_working_directory=tmp_path)
    await server.call_tool("project_init", {"artifact_dir": "analysis/stata"})
    prepared = structured(
        await server.call_tool(
            "plan_prepare",
            {
                "draft": READY_PLAN,
                "dataset_profile": {
                    "dataset": "cohort.dta",
                    "observations": 250,
                    "variables": 12,
                    "variable_names": ["outcome", "exposure", "age"],
                    "missing_counts": {"outcome": 2},
                },
            },
        )
    )
    profile_path = Path(prepared["data"]["dataset_profile_json"])
    payload = json.loads(profile_path.read_text(encoding="utf-8"))
    assert payload["observations"] == 250
    assert "rows" not in payload
    assert (profile_path.parents[2] / "PLANS.md").is_file()


@pytest.mark.contract
@pytest.mark.asyncio
async def test_policy_blocks_data_mutation_and_gate_blocks_multistage_work(
    tmp_path: Path,
) -> None:
    server = create_server(process_working_directory=tmp_path)
    await server.call_tool("project_init", {"artifact_dir": "analysis/stata"})
    mutation = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": "mutating-source-request",
                "dofile_content": "save cohort, replace",
                "intent": "Update cohort dataset",
            },
        )
    )
    simple = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": "simple-descriptive-summary",
                "dofile_content": "summarize age",
                "intent": "Describe age",
            },
        )
    )
    child = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": "followup-descriptive-summary",
                "dofile_content": "summarize age, detail",
                "intent": "Extend descriptive summary",
                "parent_run_id": simple["run"]["run_id"],
            },
        )
    )
    assert mutation["error"]["code"] == "COMMAND_POLICY_VIOLATION"
    assert simple["ok"] is True
    assert child["error"]["code"] == "PLAN_REQUIRED"
