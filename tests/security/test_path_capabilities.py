from __future__ import annotations

import unicodedata
from pathlib import Path

import pytest

from stata_mcp.security.paths import PathCapability, PathPolicyError, authorize_path


@pytest.fixture
def roots(tmp_path: Path) -> tuple[Path, Path, Path]:
    project = tmp_path / "Research Project"
    artifact = project / "analysis" / "stata"
    run = artifact / "runs" / "one"
    (project / "data").mkdir(parents=True)
    run.mkdir(parents=True)
    return project, artifact, run


@pytest.mark.security
def test_capability_roots_are_explicit_and_canonical(
    roots: tuple[Path, Path, Path],
) -> None:
    project, artifact, run = roots
    dataset = project / "data" / "cohort.dta"
    dataset.touch()

    assert (
        authorize_path(
            "data/cohort.dta",
            capability=PathCapability.PROJECT_READ,
            project_root=project,
            artifact_root=artifact,
            run_root=run,
            must_exist=True,
        )
        == dataset.resolve()
    )
    assert (
        authorize_path(
            "model.dta",
            capability=PathCapability.RUN_WRITE,
            project_root=project,
            artifact_root=artifact,
            run_root=run,
        )
        == run / "model.dta"
    )


@pytest.mark.security
@pytest.mark.parametrize(
    "raw",
    [
        "../outside.txt",
        "runs/../../outside.txt",
        "/tmp/outside.txt",
        "C:\\Windows\\outside.txt",
        "\\\\server\\share\\outside.txt",
        "~/.ssh/id_rsa",
        "safe\x00escape.txt",
        "safe\noutput.txt",
    ],
)
def test_cross_platform_traversal_and_control_characters_are_rejected(
    roots: tuple[Path, Path, Path],
    raw: str,
) -> None:
    project, artifact, run = roots
    with pytest.raises(PathPolicyError):
        authorize_path(
            raw,
            capability=PathCapability.RUN_WRITE,
            project_root=project,
            artifact_root=artifact,
            run_root=run,
        )


@pytest.mark.security
def test_symlink_escape_and_sibling_prefix_are_rejected(
    roots: tuple[Path, Path, Path],
    tmp_path: Path,
) -> None:
    project, artifact, run = roots
    outside = tmp_path / "Research Project Evil"
    outside.mkdir()
    (run / "linked").symlink_to(outside, target_is_directory=True)

    for raw in ("linked/stolen.txt", str(outside / "stolen.txt")):
        with pytest.raises(PathPolicyError, match=r"outside|unsupported platform syntax"):
            authorize_path(
                raw,
                capability=PathCapability.RUN_WRITE,
                project_root=project,
                artifact_root=artifact,
                run_root=run,
            )


@pytest.mark.security
def test_unicode_normalization_resolves_same_authorized_file(
    roots: tuple[Path, Path, Path],
) -> None:
    project, artifact, run = roots
    composed = "café.dta"
    decomposed = unicodedata.normalize("NFD", composed)
    dataset = project / "data" / decomposed
    dataset.touch()

    authorized = authorize_path(
        f"data/{decomposed}",
        capability=PathCapability.PROJECT_READ,
        project_root=project,
        artifact_root=artifact,
        run_root=run,
        must_exist=True,
    )

    assert authorized.samefile(dataset)
