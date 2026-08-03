from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from pydantic import ValidationError

from stata_mcp.cli.project import project_error, project_init, project_status
from stata_mcp.config.loader import ManifestError
from stata_mcp.config.model import ProjectManifest
from stata_mcp.workspace.paths import WorkspacePathError
from stata_mcp.workspace.registry import ProjectRegistry


@pytest.mark.unit
def test_status_then_init_then_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)

    before = project_status()
    initialized = project_init("analysis/stata runs", project_name="Readable Study")
    after = project_status()

    assert before["initialized"] is False
    assert initialized["artifact_dir"] == "analysis/stata runs"
    assert after["initialized"] is True
    assert after["project_name"] == "Readable Study"


@pytest.mark.unit
def test_explicit_project_status(tmp_path: Path) -> None:
    payload = project_status(tmp_path)

    assert payload["workspace"] == str(tmp_path.resolve())
    assert payload["discovery_source"] == "explicit"


@pytest.mark.unit
def test_known_project_errors_have_stable_envelopes(tmp_path: Path) -> None:
    manifest_error = ManifestError("MANIFEST_TEST", "manifest failed", tmp_path)
    path_error = WorkspacePathError("PATH_TEST", "path failed", tmp_path)

    assert project_error(manifest_error)["ok"] is False
    assert project_error(path_error) == {
        "ok": False,
        "error": {"code": "PATH_TEST", "message": "path failed", "path": str(tmp_path)},
    }


@pytest.mark.unit
def test_validation_and_unknown_project_errors() -> None:
    with pytest.raises(ValidationError) as captured:
        ProjectManifest.model_validate({})

    payload = project_error(captured.value)
    assert payload["ok"] is False
    assert isinstance(payload["error"], dict)
    assert payload["error"]["code"] == "PROJECT_INIT_INVALID"

    unknown = RuntimeError("unexpected")
    with pytest.raises(RuntimeError, match="unexpected"):
        project_error(unknown)


@pytest.mark.unit
def test_registry_failure_does_not_invalidate_project_initialization(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        ProjectRegistry,
        "register_project",
        lambda self, project_root: (_ for _ in ()).throw(sqlite3.OperationalError("locked")),
    )

    payload = project_init("analysis/stata", explicit_project=tmp_path)

    assert payload["ok"] is True
    assert payload["initialized"] is True
    assert payload["registry_warning"] == "Global project registry is temporarily unavailable."
    assert (tmp_path / ".stata-mcp.toml").is_file()
