"""Shared pytest configuration for STATA-MCP Repro."""

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolate_global_project_registry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Prevent tests from reading or mutating the user's real project registry."""
    monkeypatch.setenv(
        "STATA_MCP_REGISTRY_PATH",
        str(tmp_path / ".global-state" / "registry.sqlite3"),
    )
