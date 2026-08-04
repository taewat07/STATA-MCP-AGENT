"""Run sanitized acceptance workflows and publish machine-readable evidence."""

from __future__ import annotations

import argparse
import json
import platform
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pandas as pd

from stata_mcp.execution.base import ExecutionRequest
from stata_mcp.execution.batch import BatchBackend
from stata_mcp.execution.controller import ExecutionController
from stata_mcp.mcp.tools._runtime import MCPRuntime
from stata_mcp.mcp.tools.data import data_inspect
from stata_mcp.runs.artifacts import (
    prepare_run_artifacts,
    run_artifact_paths,
    sha256_file,
)
from stata_mcp.runs.model import RunRecord, RunStatus
from stata_mcp.runs.naming import create_run_identity
from stata_mcp.runs.store import RunStore
from stata_mcp.stata.stata_finder import StataFinder
from stata_mcp.workspace.manifest import initialize_project

ROOT = Path(__file__).parent
PROJECT_ID = UUID("018f7284-7bed-7f37-a9a6-91fdca3b78c2")


def _record(root: Path, name: str, *, parent: UUID | None = None) -> RunRecord:
    identity = create_run_identity(name, now=datetime.now(UTC))
    return RunRecord(
        run_id=identity.run_id,
        project_id=PROJECT_ID,
        run_name=identity.run_name,
        stem=identity.stem,
        actor_type="human",
        actor_client="acceptance-benchmark",
        intent_snapshot=f"Sanitized {name} acceptance benchmark",
        working_directory=root,
        created_at=identity.created_at,
        parent_run_id=parent,
    )


def _dofile(code: str, log: Path, smcl: Path) -> str:
    return "\n".join(
        (
            "version 17",
            "set more off",
            "capture log close _all",
            f'log using "{log}", text replace name(mcp_text)',
            f'log using "{smcl}", smcl replace name(mcp_smcl)',
            code,
            "capture log close _all",
            "exit 0",
            "",
        )
    )


def _provenance_complete(
    store: RunStore, record: RunRecord, *, graph: bool = False
) -> bool:
    persisted = store.get(record.run_id)
    paths = run_artifact_paths(store.artifact_root, record)
    if persisted is None or persisted.status not in {
        RunStatus.COMPLETED,
        RunStatus.FAILED,
    }:
        return False
    if (
        not (paths.run_directory / ".immutable").is_file()
        or not paths.manifest.is_file()
    ):
        return False
    manifest = json.loads(paths.manifest.read_text(encoding="utf-8"))
    if manifest["run"]["run_id"] != str(record.run_id):
        return False
    for item in manifest["artifacts"]:
        path = paths.run_directory / item["path"]
        if (
            not path.is_file()
            or path.stat().st_size != item["size"]
            or sha256_file(path) != item["sha256"]
        ):
            return False
    return not graph or any(
        item.get("kind") == "graph" for item in manifest["artifacts"]
    )


def _execute(
    root: Path, stata: str, name: str, code: str, *, parent: UUID | None = None
) -> tuple[RunRecord, RunStatus, bool]:
    artifact_root = root / "artifacts"
    artifact_root.mkdir(exist_ok=True)
    store = RunStore(artifact_root)
    record = _record(root, name, parent=parent)
    store.create(record)
    paths = prepare_run_artifacts(artifact_root, record, "")
    paths.dofile.write_text(_dofile(code, paths.log, paths.smcl), encoding="utf-8")
    result = ExecutionController(
        store, BatchBackend(), artifact_root=artifact_root
    ).execute(
        record.run_id,
        ExecutionRequest(
            command=(stata,),
            dofile=paths.dofile,
            working_directory=paths.run_directory,
            log_path=paths.log,
            smcl_path=paths.smcl,
            timeout_seconds=60,
        ),
    )
    return (
        record,
        result.status,
        _provenance_complete(store, record, graph="graph" in name),
    )


def _data_inspection(root: Path) -> tuple[bool, bool]:
    project = root / "inspection"
    project.mkdir()
    initialized = initialize_project(project, "analysis/stata", project_id=uuid4())
    pd.DataFrame({"outcome": [0, 1, None], "age": [40, 51, 62]}).to_csv(
        project / "cohort.csv", index=False
    )
    response = data_inspect(
        MCPRuntime(process_working_directory=project),
        "cohort.csv",
        None,
        2,
        str(project),
    )
    valid = bool(
        response.ok
        and response.data
        and response.data["rows"] == 3
        and len(response.data["preview"]) == 2
    )
    return valid, initialized.artifact_root.is_dir()


def _run_task(
    task_id: str, root: Path, stata: str | None
) -> tuple[bool, bool, str | None]:
    if task_id == "data-inspection":
        completed, provenance = _data_inspection(root)
        return completed, provenance, None
    if stata is None:
        return False, False, "STATA_NOT_FOUND"
    if task_id == "regression":
        _, status, provenance = _execute(
            root,
            stata,
            "regression-benchmark",
            "sysuse auto, clear\nregress price mpg weight",
        )
        return status is RunStatus.COMPLETED, provenance, None
    if task_id == "survival":
        code = "clear\ninput time event x\n5 1 0\n8 0 1\n3 1 1\n10 1 0\nend\nstset time, failure(event)\nstcox x"
        _, status, provenance = _execute(root, stata, "survival-benchmark", code)
        return status is RunStatus.COMPLETED, provenance, None
    if task_id == "graph":
        code = 'sysuse auto, clear\nscatter price mpg\ngraph export "figures/scatter.png", replace'
        _, status, provenance = _execute(root, stata, "graph-benchmark", code)
        return status is RunStatus.COMPLETED, provenance, None
    if task_id == "failure-recovery":
        _, status, provenance = _execute(
            root, stata, "failure-recovery-benchmark", "command_that_does_not_exist"
        )
        return status is RunStatus.FAILED, provenance, None
    if task_id == "rerun-lineage":
        parent, first, first_provenance = _execute(
            root, stata, "lineage-parent", "display 1"
        )
        child, second, second_provenance = _execute(
            root, stata, "lineage-child", "display 2", parent=parent.run_id
        )
        store = RunStore(root / "artifacts")
        linked = store.get(child.run_id)
        return (
            first is second is RunStatus.COMPLETED,
            first_provenance
            and second_provenance
            and linked is not None
            and linked.parent_run_id == parent.run_id,
            None,
        )
    raise ValueError(f"unknown benchmark task: {task_id}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--require-stata", action="store_true")
    parser.add_argument("--no-stata", action="store_true")
    parser.add_argument("--output", type=Path, default=ROOT / "results/latest.json")
    args = parser.parse_args()
    if args.require_stata and args.no_stata:
        parser.error("--require-stata and --no-stata cannot be combined")
    stata = None if args.no_stata else StataFinder().STATA_CLI
    if args.require_stata and not stata:
        raise SystemExit("licensed Stata executable required")
    tasks = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted((ROOT / "tasks").glob("*.json"))
    ]
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="stata-mcp-benchmark-") as directory:
        root = Path(directory)
        for task in tasks:
            started = time.perf_counter()
            completed, provenance, error = _run_task(task["id"], root, stata)
            results.append(
                {
                    **task,
                    "completed": completed,
                    "provenance_complete": provenance,
                    "tool_errors": 0 if error is None else 1,
                    "error_code": error,
                    "elapsed_seconds": round(time.perf_counter() - started, 4),
                }
            )
    applicable = [
        item for item in results if not (item["requires_stata"] and stata is None)
    ]
    payload = {
        "schema_version": 1,
        "generated_at": datetime.now(UTC).isoformat(),
        "environment": {
            "os": platform.system(),
            "architecture": platform.machine(),
            "python": platform.python_version(),
            "stata_available": stata is not None,
        },
        "summary": {
            "tasks": len(results),
            "applicable": len(applicable),
            "completed": sum(bool(item["completed"]) for item in applicable),
            "completion_rate": sum(bool(item["completed"]) for item in applicable)
            / len(applicable),
            "tool_errors": sum(int(item["tool_errors"]) for item in applicable),
            "provenance_complete": sum(
                bool(item["provenance_complete"]) for item in applicable
            ),
        },
        "results": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(payload["summary"], sort_keys=True))
    if any(
        not item["completed"] or not item["provenance_complete"] for item in applicable
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
