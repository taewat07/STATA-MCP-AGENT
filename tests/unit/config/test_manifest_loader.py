from __future__ import annotations

from pathlib import Path

import pytest

from stata_mcp.config.loader import (
    MANIFEST_FILENAME,
    ManifestError,
    create_manifest,
    load_manifest,
    update_manifest,
)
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
def test_malformed_toml_has_stable_error(tmp_path: Path) -> None:
    manifest_path = tmp_path / MANIFEST_FILENAME
    manifest_path.write_text('schema_version = "unterminated', encoding="utf-8")

    with pytest.raises(ManifestError) as captured:
        load_manifest(manifest_path)

    assert captured.value.code == "MANIFEST_INVALID_TOML"
    assert captured.value.path == manifest_path
    error = captured.value.as_dict()["error"]
    assert isinstance(error, dict)
    assert error["code"] == "MANIFEST_INVALID_TOML"


@pytest.mark.unit
def test_manifest_update_preserves_human_comments(tmp_path: Path) -> None:
    manifest_path = tmp_path / MANIFEST_FILENAME
    manifest_path.write_text(
        """# Human project note
schema_version = 1
project_id = "018f7284-7bed-7f37-a9a6-91fdca3b78c2"
project_name = "diabetes-survival-study" # keep this note
artifact_dir = "analysis/stata-runs"
created_at = 2026-08-03T21:30:00+07:00

[stata]
edition = "auto"
minimum_version = 17

[execution]
backend = "batch"
timeout_seconds = 600
max_parallel_runs = 1

[security]
profile = "safe"
allow_package_install = false
allow_shell = false
""",
        encoding="utf-8",
    )

    updated = update_manifest(manifest_path, {"execution": {"timeout_seconds": 900}})
    rendered = manifest_path.read_text(encoding="utf-8")

    assert updated.execution.timeout_seconds == 900
    assert "# Human project note" in rendered
    assert "# keep this note" in rendered


@pytest.mark.unit
def test_manifest_creation_is_exclusive(tmp_path: Path) -> None:
    manifest_path = tmp_path / MANIFEST_FILENAME
    manifest = ProjectManifest.model_validate(valid_manifest_data())

    create_manifest(manifest_path, manifest)
    original = manifest_path.read_bytes()

    with pytest.raises(ManifestError) as captured:
        create_manifest(manifest_path, manifest)

    assert captured.value.code == "PROJECT_ALREADY_INITIALIZED"
    assert manifest_path.read_bytes() == original


@pytest.mark.unit
def test_manifest_round_trip(tmp_path: Path) -> None:
    manifest_path = tmp_path / MANIFEST_FILENAME
    expected = ProjectManifest.model_validate(valid_manifest_data())

    create_manifest(manifest_path, expected)

    assert load_manifest(manifest_path) == expected
