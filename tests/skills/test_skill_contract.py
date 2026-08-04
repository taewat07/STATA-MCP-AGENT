from __future__ import annotations

import re
from pathlib import Path

import pytest

from stata_mcp.mcp.server import CANONICAL_TOOLS

SKILLS = Path(__file__).parents[2] / "skills"


def skill_text(name: str) -> str:
    return (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")


@pytest.mark.contract
@pytest.mark.parametrize("name", ["stata-planner", "stata-analyst"])
def test_skill_is_minimal_and_has_exactly_two_references(name: str) -> None:
    text = skill_text(name)
    assert len(text.splitlines()) <= 150
    assert len(list((SKILLS / name / "references").glob("*.md"))) == 2
    assert text.startswith(f"---\nname: {name}\ndescription:")


@pytest.mark.contract
@pytest.mark.parametrize("name", ["stata-planner", "stata-analyst"])
def test_agent_metadata_matches_skill(name: str) -> None:
    metadata = (SKILLS / name / "agents" / "openai.yaml").read_text(encoding="utf-8")
    assert "interface:" in metadata
    assert "short_description:" in metadata
    assert f"${name}" in metadata


@pytest.mark.contract
@pytest.mark.parametrize("name", ["stata-planner", "stata-analyst"])
def test_allowed_skill_tools_exist_in_live_mcp_contract(name: str) -> None:
    text = skill_text(name)
    [allowed_line] = [line for line in text.splitlines() if line.startswith("Allowed:")]
    declared = set(re.findall(r"`([a-z_]+)`", allowed_line))
    assert declared
    assert declared <= set(CANONICAL_TOOLS)


@pytest.mark.contract
def test_planner_has_no_execution_permission_and_core_is_self_contained() -> None:
    text = skill_text("stata-planner")
    [allowed_line] = [line for line in text.splitlines() if line.startswith("Allowed:")]
    assert all(tool not in allowed_line for tool in ("run_prepare", "run_execute", "run_control"))
    for behavior in (
        "Ask exactly one question per turn",
        "at most five user questions",
        "Never ask the user for facts these tools can establish",
        "post-outcome covariates",
        "undefined time zero",
        "explicitly approves",
    ):
        assert behavior in text


@pytest.mark.contract
def test_analyst_requires_approval_and_material_revision() -> None:
    text = skill_text("stata-analyst")
    assert "Require the approved `plan_id`" in text
    assert "superseding plan" in text
    assert "source datasets read-only" in text
    assert "exact server-returned approved `scope`" in text


@pytest.mark.contract
@pytest.mark.parametrize("name", ["stata-planner", "stata-analyst"])
def test_skill_fails_closed_when_canonical_tools_are_unavailable(name: str) -> None:
    text = skill_text(name)
    assert "canonical" in text
    assert "stata-mcp doctor" in text
    assert "legacy" in text
