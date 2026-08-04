from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).parents[2]


def test_ci_verifies_built_wheel_installation_lifecycle() -> None:
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "uv run python scripts/verify_built_distribution.py" in workflow


def test_release_workflow_builds_verifies_signs_and_publishes_github_release() -> None:
    workflow = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    required_contracts = (
        "Build twice and prove reproducibility",
        "verify_installed_contract.py",
        "cyclonedx-py",
        "sigstore sign",
        "softprops/action-gh-release@v3",
        "prerelease: ${{ startsWith(github.ref_name, 'v0.') }}",
        "licensed-stata",
    )
    assert all(contract in workflow for contract in required_contracts)
    assert "test.pypi.org" not in workflow
    assert "gh-action-pypi-publish" not in workflow


def test_sanitized_acceptance_evidence_covers_every_required_workflow() -> None:
    tasks = {
        json.loads(path.read_text(encoding="utf-8"))["id"]
        for path in (ROOT / "benchmarks/tasks").glob("*.json")
    }
    assert tasks == {
        "data-inspection",
        "regression",
        "survival",
        "graph",
        "failure-recovery",
        "rerun-lineage",
    }
    evidence = json.loads((ROOT / "benchmarks/results/latest.json").read_text(encoding="utf-8"))
    assert evidence["summary"] == {
        "applicable": 6,
        "completed": 6,
        "completion_rate": 1.0,
        "provenance_complete": 6,
        "tasks": 6,
        "tool_errors": 0,
    }
    assert all(item["completed"] for item in evidence["results"])
    assert all(item["provenance_complete"] for item in evidence["results"])
