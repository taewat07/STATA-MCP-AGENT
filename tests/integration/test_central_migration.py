from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import tomlkit

from stata_mcp.migration.central import (
    MigrationCollisionError,
    MigrationPlanError,
    apply_migration_plan,
    inventory_central,
    load_migration_plan,
    write_migration_plan,
)
from stata_mcp.runs.model import RunStatus
from stata_mcp.runs.store import RunStore
from stata_mcp.workspace.manifest import initialize_project

FIXTURE = Path(__file__).parents[1] / "fixtures" / "legacy-central"


def source_snapshot(root: Path) -> dict[str, tuple[int, int]]:
    return {
        path.relative_to(root).as_posix(): (path.stat().st_size, path.stat().st_mtime_ns)
        for path in root.rglob("*")
        if path.is_file()
    }


@pytest.mark.integration
def test_inventory_is_read_only_and_matches_legacy_layout() -> None:
    before = source_snapshot(FIXTURE)

    inventory = inventory_central(FIXTURE)

    assert source_snapshot(FIXTURE) == before
    assert inventory.source_root == FIXTURE.resolve()
    assert inventory.project_count == 1
    [project] = inventory.projects
    assert project.project_name == "Synthetic Study"
    assert project.original_path == Path("/synthetic/original/project")
    assert project.run_record_count == 1
    assert project.file_count == 6
    assert project.total_bytes > 0
    assert len(project.tree_sha256) == 64


@pytest.mark.integration
def test_nested_projects_assign_each_file_to_exactly_one_owner(tmp_path: Path) -> None:
    source = tmp_path / "central"
    parent = source / "projects" / "parent"
    child = parent / "child"
    child.mkdir(parents=True)
    metadata = {
        "project_name": "Parent",
        "original_path": "/original/parent",
        "central_path": "/central/parent",
        "first_seen": "2026-01-01T00:00:00+07:00",
        "last_launched": "2026-01-01T00:00:00+07:00",
    }
    (parent / ".project.json").write_text(json.dumps(metadata), encoding="utf-8")
    (parent / "parent.do").write_text("display 1", encoding="utf-8")
    child_metadata = {**metadata, "project_name": "Child", "original_path": "/original/child"}
    (child / ".project.json").write_text(json.dumps(child_metadata), encoding="utf-8")
    (child / "child.do").write_text("display 2", encoding="utf-8")

    inventory = inventory_central(source)

    by_name = {project.project_name: project for project in inventory.projects}
    assert by_name["Parent"].file_count == 2
    assert by_name["Child"].file_count == 2


@pytest.mark.integration
def test_migration_requires_explicit_validated_target_mapping(tmp_path: Path) -> None:
    source = tmp_path / "legacy-central"
    shutil.copytree(FIXTURE, source)
    target = tmp_path / "original-project"
    target.mkdir()
    initialize_project(target, "analysis/stata-imports", project_name="Synthetic Study")
    plan_path = tmp_path / "migration-map.toml"
    write_migration_plan(inventory_central(source), plan_path)

    document = tomlkit.parse(plan_path.read_text(encoding="utf-8"))
    [entry] = document["projects"]
    assert entry["action"] == "pending"
    assert entry["artifact_dir"] == ""
    with pytest.raises(MigrationPlanError, match="pending"):
        load_migration_plan(plan_path, require_decisions=True)

    entry["action"] = "migrate"
    entry["target_project"] = str(target)
    entry["artifact_dir"] = "analysis/stata-imports"
    plan_path.write_text(tomlkit.dumps(document), encoding="utf-8")

    plan = load_migration_plan(plan_path, require_decisions=True)
    [mapping] = plan.projects
    assert mapping.target_project == target.resolve()
    assert mapping.artifact_dir == Path("analysis/stata-imports")


def decided_plan(source: Path, target: Path, plan_path: Path) -> None:
    write_migration_plan(inventory_central(source), plan_path)
    document = tomlkit.parse(plan_path.read_text(encoding="utf-8"))
    [entry] = document["projects"]
    entry["action"] = "migrate"
    entry["target_project"] = str(target)
    entry["artifact_dir"] = "analysis/stata-imports"
    plan_path.write_text(tomlkit.dumps(document), encoding="utf-8")


@pytest.mark.integration
def test_copy_first_migration_verifies_hashes_converts_ledger_and_resumes(
    tmp_path: Path,
) -> None:
    source = tmp_path / "legacy-central"
    shutil.copytree(FIXTURE, source)
    target = tmp_path / "original-project"
    target.mkdir()
    initialized = initialize_project(
        target, "analysis/stata-imports", project_name="Synthetic Study"
    )
    plan_path = tmp_path / "migration-map.toml"
    decided_plan(source, target, plan_path)
    before = source_snapshot(source)

    [result] = apply_migration_plan(plan_path)
    [second] = apply_migration_plan(plan_path)

    assert source_snapshot(source) == before
    assert result.verified_tree_sha256 == inventory_central(source).projects[0].tree_sha256
    assert result.copied_files == 6
    assert second.copied_files == 0
    assert second.unchanged_files == 6
    assert result.converted_runs == 1
    [record] = RunStore(initialized.artifact_root).list_runs()
    assert record.run_name == "synthetic-summary"
    assert record.status is RunStatus.INTERRUPTED
    assert "unverified legacy status" in (record.intent_snapshot or "")
    assert (result.destination / "source-tree" / ".project.json").is_file()
    assert (result.destination / "migration-report.json").is_file()


@pytest.mark.integration
def test_migration_refuses_destination_collision_without_touching_source(
    tmp_path: Path,
) -> None:
    source = tmp_path / "legacy-central"
    shutil.copytree(FIXTURE, source)
    target = tmp_path / "original-project"
    target.mkdir()
    initialized = initialize_project(
        target, "analysis/stata-imports", project_name="Synthetic Study"
    )
    plan_path = tmp_path / "migration-map.toml"
    decided_plan(source, target, plan_path)
    plan = load_migration_plan(plan_path, require_decisions=True)
    migration_id = plan.projects[0].migration_id
    collision = (
        initialized.artifact_root
        / "legacy-import"
        / migration_id
        / "source-tree"
        / ".project.json"
    )
    collision.parent.mkdir(parents=True)
    collision.write_text("different", encoding="utf-8")
    before = source_snapshot(source)

    with pytest.raises(MigrationCollisionError, match="different content"):
        apply_migration_plan(plan_path)

    assert source_snapshot(source) == before


@pytest.mark.integration
def test_interrupted_copy_resumes_without_overwriting_verified_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "legacy-central"
    shutil.copytree(FIXTURE, source)
    target = tmp_path / "original-project"
    target.mkdir()
    initialize_project(target, "analysis/stata-imports")
    plan_path = tmp_path / "migration-map.toml"
    decided_plan(source, target, plan_path)
    import stata_mcp.migration.central as central

    real_convert = central._convert_legacy_runs
    monkeypatch.setattr(
        central,
        "_convert_legacy_runs",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("simulated interruption")),
    )
    with pytest.raises(RuntimeError, match="simulated interruption"):
        apply_migration_plan(plan_path)
    monkeypatch.setattr(central, "_convert_legacy_runs", real_convert)

    [result] = apply_migration_plan(plan_path)
    assert result.copied_files == 0
    assert result.unchanged_files == 6
    assert result.converted_runs == 1


@pytest.mark.integration
def test_migrate_central_plan_cli_writes_pending_map_without_copying(tmp_path: Path) -> None:
    output = tmp_path / "migration-map.toml"
    before = source_snapshot(FIXTURE)
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from stata_mcp.cli import main; main()",
            "migrate-central",
            "plan",
            "--source",
            str(FIXTURE),
            "--output",
            str(output),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "1-project" in result.stdout
    assert source_snapshot(FIXTURE) == before
    assert tomlkit.parse(output.read_text(encoding="utf-8"))["projects"][0]["action"] == "pending"
