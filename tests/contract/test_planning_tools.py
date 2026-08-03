from __future__ import annotations

from pathlib import Path

import pytest

from stata_mcp.mcp.server import create_server

READY_PLAN = {
    "objective": "Estimate adjusted association between exposure and outcome.",
    "population": "Eligible adult cohort participants.",
    "outcome": "Binary 30-day outcome.",
    "estimand": "Adjusted odds ratio at 30 days.",
    "model_family": "Multivariable logistic regression.",
    "missing_data_strategy": "Multiple imputation under MAR with sensitivity analysis.",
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
    approved = structured(
        await server.call_tool(
            "plan_approve",
            {"plan_id": draft["data"]["plan_id"], "approved_by": "research-lead"},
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
            },
        )
    )

    assert revised["data"]["ready"] is True
    assert approved["data"]["status"] == "approved"
    assert prepared["ok"] is True
    assert prepared["run"]["status"] == "prepared"


@pytest.mark.contract
@pytest.mark.asyncio
async def test_approved_plan_is_frozen(tmp_path: Path) -> None:
    server = create_server(process_working_directory=tmp_path)
    await server.call_tool("project_init", {"artifact_dir": "analysis/stata"})
    draft = structured(await server.call_tool("plan_prepare", {"draft": READY_PLAN}))
    await server.call_tool(
        "plan_approve",
        {"plan_id": draft["data"]["plan_id"], "approved_by": "research-lead"},
    )

    changed = structured(
        await server.call_tool(
            "plan_prepare",
            {"plan_id": draft["data"]["plan_id"], "draft": READY_PLAN},
        )
    )

    assert changed["error"]["code"] == "PLAN_IMMUTABLE"
