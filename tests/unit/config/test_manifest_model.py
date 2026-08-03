from __future__ import annotations

from datetime import datetime
from uuid import UUID

import pytest
from pydantic import ValidationError

from stata_mcp.config.model import ProjectManifest


def valid_manifest_data() -> dict[str, object]:
    return {
        "schema_version": 1,
        "project_id": "018f7284-7bed-7f37-a9a6-91fdca3b78c2",
        "project_name": "diabetes-survival-study",
        "artifact_dir": "analysis/stata-runs",
        "created_at": "2026-08-03T21:30:00+07:00",
        "stata": {"edition": "auto", "minimum_version": 17},
        "execution": {
            "backend": "batch",
            "timeout_seconds": 600,
            "max_parallel_runs": 1,
        },
        "security": {
            "profile": "safe",
            "allow_package_install": False,
            "allow_shell": False,
        },
    }


@pytest.mark.unit
def test_schema_version_one_is_valid() -> None:
    manifest = ProjectManifest.model_validate(valid_manifest_data())

    assert manifest.schema_version == 1
    assert manifest.project_id == UUID("018f7284-7bed-7f37-a9a6-91fdca3b78c2")
    assert manifest.created_at == datetime.fromisoformat("2026-08-03T21:30:00+07:00")
    assert manifest.artifact_dir.as_posix() == "analysis/stata-runs"


@pytest.mark.unit
@pytest.mark.parametrize(
    "artifact_dir",
    [
        "/tmp/stata-runs",
        "C:\\stata-runs",
        "\\\\server\\share\\stata-runs",
        "/",
    ],
)
def test_absolute_artifact_directory_is_rejected(artifact_dir: str) -> None:
    data = valid_manifest_data()
    data["artifact_dir"] = artifact_dir

    with pytest.raises(ValidationError, match="relative path inside the project"):
        ProjectManifest.model_validate(data)


@pytest.mark.unit
@pytest.mark.parametrize(
    "artifact_dir",
    ["", ".", "..", "../runs", "analysis/../runs", "analysis\\..\\runs", "~", "~/runs"],
)
def test_unsafe_artifact_directory_is_rejected(artifact_dir: str) -> None:
    data = valid_manifest_data()
    data["artifact_dir"] = artifact_dir

    with pytest.raises(ValidationError, match="safe non-empty relative path"):
        ProjectManifest.model_validate(data)


@pytest.mark.unit
def test_unknown_schema_version_is_rejected() -> None:
    data = valid_manifest_data()
    data["schema_version"] = 2

    with pytest.raises(ValidationError):
        ProjectManifest.model_validate(data)


@pytest.mark.unit
def test_naive_created_at_is_rejected() -> None:
    data = valid_manifest_data()
    data["created_at"] = "2026-08-03T21:30:00"

    with pytest.raises(ValidationError, match="timezone-aware"):
        ProjectManifest.model_validate(data)
