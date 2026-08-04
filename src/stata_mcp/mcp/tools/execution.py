"""Managed run preparation, execution, status, and cancellation."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import UUID

from stata_mcp.config.model import ProjectManifest
from stata_mcp.execution.base import CancellationToken, ExecutionRequest, ExecutionResult
from stata_mcp.execution.batch import BatchBackend
from stata_mcp.execution.controller import ExecutionController
from stata_mcp.planning.model import AnalysisScope
from stata_mcp.runs.artifacts import prepare_run_artifacts, run_artifact_paths
from stata_mcp.runs.index import write_runs_index
from stata_mcp.runs.model import RunRecord, RunStatus
from stata_mcp.runs.naming import create_run_identity
from stata_mcp.runs.store import RunStore
from stata_mcp.security.policy import CommandPolicy
from stata_mcp.stata.stata_finder import StataFinder
from stata_mcp.workspace.discovery import discover_project
from stata_mcp.workspace.manifest import require_project_manifest
from stata_mcp.workspace.paths import resolve_project_path
from stata_mcp.workspace.registry import REGISTRY_UNAVAILABLE_WARNING, ProjectRegistry

from ..schemas import RunSummary, ToolEnvelope, ToolFailure, success
from ._runtime import MCPRuntime
from .planning import PlanStatus, plan_store

MANAGED_ANALYSIS_RE = re.compile(
    r"\b(logit|logistic|regress|glm|mixed|melogit|xt\w*|stset|stcox|streg|"
    r"survival|causal|predict(?:ion|ive)?|diagnostic|longitudinal|multivariable|"
    r"multiple\s+imputation|mi\s+estimate|sensitivity|publication|clinical|medical|"
    r"epidemiolog|biostat|save\b|replace\b|collapse\b|reshape\b|merge\b)",
    re.IGNORECASE,
)
USER_CODE_START = "* >>> STATA-MCP USER CODE >>>"
USER_CODE_END = "* <<< STATA-MCP USER CODE <<<"


def _context(
    runtime: MCPRuntime,
    project_path: str | None,
) -> tuple[Path, Path, ProjectManifest]:
    root = discover_project(
        explicit_project=Path(project_path) if project_path else runtime.process_working_directory,
        process_working_directory=runtime.process_working_directory,
    ).root
    manifest = require_project_manifest(root)
    artifact_root = resolve_project_path(root, manifest.artifact_dir)
    return root, artifact_root, manifest


def _run_summary(record: RunRecord, artifact_root: Path) -> RunSummary:
    return RunSummary(
        run_id=str(record.run_id),
        status=record.status.value,
        artifact_dir=str(run_artifact_paths(artifact_root, record).run_directory),
    )


def _stata_quote(path: Path) -> str:
    return str(path).replace('"', '""')


def _managed_dofile(
    content: str,
    *,
    project_root: Path,
    outputs_directory: Path,
    figures_directory: Path,
    log_path: Path,
    smcl_path: Path,
) -> str:
    body = content if content.endswith("\n") else f"{content}\n"
    return "\n".join(
        (
            "* Managed by STATA-MCP; edit by creating a revision run.",
            "set more off",
            f'global STATA_MCP_PROJECT_ROOT "{_stata_quote(project_root)}"',
            f'global STATA_MCP_RUN_OUTPUTS "{_stata_quote(outputs_directory)}"',
            f'global STATA_MCP_RUN_FIGURES "{_stata_quote(figures_directory)}"',
            'cd "$STATA_MCP_PROJECT_ROOT"',
            "capture log close _all",
            f'log using "{_stata_quote(log_path)}", text replace name(mcp_text)',
            f'log using "{_stata_quote(smcl_path)}", smcl replace name(mcp_smcl)',
            USER_CODE_START,
            body.rstrip("\n"),
            USER_CODE_END,
            "capture log close mcp_text",
            "capture log close mcp_smcl",
            "",
        )
    )


def extract_user_dofile(managed_content: str) -> str:
    """Recover user-authored code from one managed do-file for immutable revisions."""
    if USER_CODE_START not in managed_content or USER_CODE_END not in managed_content:
        return managed_content
    return managed_content.split(USER_CODE_START, 1)[1].split(USER_CODE_END, 1)[0].strip("\n")


def _requires_plan(intent: str, dofile_content: str, explicit: bool) -> bool:
    return explicit or MANAGED_ANALYSIS_RE.search(f"{intent}\n{dofile_content}") is not None


def run_prepare(
    runtime: MCPRuntime,
    run_name: str,
    dofile_content: str,
    intent: str,
    plan_id: str | None = None,
    plan_scope: AnalysisScope | None = None,
    managed_analysis: bool = False,
    parent_run_id: str | None = None,
    actor_client: str = "mcp-client",
    project_path: str | None = None,
    *,
    actor_type: Literal["human", "agent"] = "agent",
) -> ToolEnvelope:
    root, artifact_root, manifest = _context(runtime, project_path)
    parsed_plan_id = UUID(plan_id) if plan_id else None
    requires_plan = (
        _requires_plan(intent, dofile_content, managed_analysis) or parent_run_id is not None
    )
    identity = create_run_identity(run_name, now=datetime.now(UTC))
    parsed_parent_id = UUID(parent_run_id) if parent_run_id else None
    record = RunRecord(
        run_id=identity.run_id,
        project_id=manifest.project_id,
        run_name=identity.run_name,
        stem=identity.stem,
        actor_type=actor_type,
        actor_client=actor_client,
        intent_snapshot=intent,
        working_directory=root,
        created_at=identity.created_at,
        parent_run_id=parsed_parent_id,
        plan_id=parsed_plan_id,
        source_sha256=hashlib.sha256(dofile_content.encode("utf-8")).hexdigest(),
    )
    paths = run_artifact_paths(artifact_root, record)
    policy_report = CommandPolicy(
        project_root=root,
        artifact_root=artifact_root,
        run_root=paths.outputs_directory,
        figures_root=paths.figures_directory,
    ).validate(dofile_content)
    if not policy_report.allowed:
        raise ToolFailure(
            "COMMAND_POLICY_VIOLATION",
            "Stata code violates the active safe execution policy.",
            details={
                "violations": [
                    {
                        "code": violation.code,
                        "line": violation.line,
                        "command": violation.command,
                    }
                    for violation in policy_report.violations
                ]
            },
        )
    if requires_plan and parsed_plan_id is None:
        raise ToolFailure(
            "PLAN_REQUIRED",
            "This managed analysis requires an approved analysis plan.",
        )
    if parsed_plan_id is not None:
        plan = plan_store(runtime, project_path).load(parsed_plan_id)
        if plan.project_id != manifest.project_id:
            raise ToolFailure("PLAN_PROJECT_MISMATCH", "Analysis plan belongs to another project.")
        if not plan.ready:
            raise ToolFailure(
                "PLAN_NOT_READY",
                "The analysis plan still has unresolved material decisions.",
                details={"missing_decisions": plan.missing_decisions},
            )
        if plan.status is not PlanStatus.APPROVED:
            code = "PLAN_SUPERSEDED" if plan.status is PlanStatus.SUPERSEDED else "PLAN_REQUIRED"
            raise ToolFailure(code, "Approve the ready analysis plan before execution.")
        expected_scope = AnalysisScope.from_draft(plan.draft)
        if plan_scope is None:
            raise ToolFailure(
                "PLAN_SCOPE_REQUIRED",
                "Declare the intended run scope from the approved analysis plan.",
                details={"expected_scope": expected_scope.model_dump()},
            )
        if plan_scope != expected_scope:
            mismatched = [
                field
                for field in AnalysisScope.model_fields
                if getattr(plan_scope, field) != getattr(expected_scope, field)
            ]
            raise ToolFailure(
                "PLAN_SCOPE_MISMATCH",
                "Intended run scope differs from the approved analysis plan.",
                details={"mismatched_fields": mismatched},
            )
        scope_payload = json.dumps(
            expected_scope.model_dump(),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        record = record.model_copy(
            update={
                "plan_approval_sha256": plan.approved_sha256,
                "plan_scope_sha256": hashlib.sha256(scope_payload).hexdigest(),
            }
        )
    elif plan_scope is not None:
        raise ToolFailure(
            "INVALID_ARGUMENT",
            "plan_scope is valid only with an approved plan_id.",
        )

    store = RunStore(artifact_root)
    if parsed_parent_id is not None:
        parent = store.get(parsed_parent_id)
        if parent is None:
            raise ToolFailure("RUN_NOT_FOUND", "The requested parent run does not exist.")
        if parent.status not in {
            RunStatus.COMPLETED,
            RunStatus.FAILED,
            RunStatus.CANCELLED,
            RunStatus.INTERRUPTED,
        }:
            raise ToolFailure("PARENT_RUN_NOT_TERMINAL", "A revision parent must be terminal.")
    record = record.model_copy(update={"executed_dofile": paths.dofile})
    managed_content = _managed_dofile(
        dofile_content,
        project_root=root,
        outputs_directory=paths.outputs_directory,
        figures_directory=paths.figures_directory,
        log_path=paths.log,
        smcl_path=paths.smcl,
    )
    store.create(record)
    artifacts = prepare_run_artifacts(artifact_root, record, managed_content)
    write_runs_index(artifact_root, store.list_runs())
    return success(
        {
            "intent": intent,
            "requires_plan": requires_plan,
            "plan_id": plan_id,
            "dofile": str(artifacts.dofile),
            "log": str(artifacts.log),
            "smcl": str(artifacts.smcl),
        },
        run=_run_summary(record, artifact_root),
    )


def _stata_command(runtime: MCPRuntime) -> tuple[str, ...]:
    if runtime.stata_command:
        return runtime.stata_command
    configured = os.environ.get("STATA_CLI") or StataFinder().STATA_CLI
    if not configured:
        raise ToolFailure(
            "STATA_NOT_FOUND",
            "No licensed Stata executable was discovered. Configure STATA_CLI.",
        )
    return (configured,)


def _execute_and_index(
    controller: ExecutionController,
    store: RunStore,
    artifact_root: Path,
    run_id: UUID,
    request: ExecutionRequest,
    token: CancellationToken,
) -> ExecutionResult:
    result = controller.execute(run_id, request, cancellation=token)
    records = store.list_runs()
    write_runs_index(artifact_root, records)
    terminal = next(record for record in records if record.run_id == run_id)
    try:
        registry = ProjectRegistry()
        registry.register_project(terminal.working_directory)
        registry.update_last_run(terminal.project_id, run_id, terminal.status)
    except (OSError, sqlite3.Error):
        logging.warning("Global project pointer registry update failed")
        result = replace(
            result,
            warnings=(*result.warnings, REGISTRY_UNAVAILABLE_WARNING),
        )
    return result


def _result_payload(result: ExecutionResult) -> dict[str, object]:
    return {
        "process_return_code": result.process_return_code,
        "stata_return_code": result.stata_return_code,
        "error_code": result.error_code,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }


def run_execute(
    runtime: MCPRuntime,
    run_id: str,
    background: bool = False,
    timeout_seconds: float | None = None,
    project_path: str | None = None,
) -> ToolEnvelope:
    _, artifact_root, manifest = _context(runtime, project_path)
    parsed_id = UUID(run_id)
    store = RunStore(artifact_root)
    record = store.get(parsed_id)
    if record is None:
        raise ToolFailure("RUN_NOT_FOUND", "The requested run does not exist.")
    if record.status is not RunStatus.PREPARED:
        raise ToolFailure(
            "RUN_NOT_PREPARED",
            f"Run execution requires prepared state; current state is {record.status.value}.",
        )
    if background and record.plan_id is None:
        raise ToolFailure(
            "PLAN_REQUIRED",
            "Background execution requires an approved runtime plan.",
        )
    if record.plan_id is not None:
        plan = plan_store(runtime, project_path).load(record.plan_id)
        if plan.status is not PlanStatus.APPROVED or not plan.ready:
            raise ToolFailure(
                "PLAN_REQUIRED",
                "Run plan is no longer approved and executable.",
            )
        if background and not plan.draft.runtime_plan:
            raise ToolFailure(
                "PLAN_NOT_READY",
                "Background execution requires a documented runtime plan.",
                details={"missing_decisions": ["runtime_plan"]},
            )
    paths = run_artifact_paths(artifact_root, record)
    timeout = timeout_seconds or manifest.execution.timeout_seconds
    request = ExecutionRequest(
        command=_stata_command(runtime),
        dofile=paths.dofile,
        working_directory=paths.run_directory,
        log_path=paths.log,
        smcl_path=paths.smcl,
        timeout_seconds=timeout,
    )
    controller = ExecutionController(store, BatchBackend(), artifact_root=artifact_root)
    token = CancellationToken()
    if not background:
        result = _execute_and_index(controller, store, artifact_root, parsed_id, request, token)
        terminal = store.get(parsed_id)
        if terminal is None:
            raise ToolFailure("RUN_NOT_FOUND", "Run disappeared from its project ledger.")
        payload = _result_payload(result)
        payload.update(
            {
                "dofile": str(paths.dofile),
                "log": str(paths.log),
                "smcl": str(paths.smcl),
            }
        )
        return success(
            payload,
            warnings=list(result.warnings),
            run=_run_summary(terminal, artifact_root),
        )

    future = runtime.executor.submit(
        _execute_and_index,
        controller,
        store,
        artifact_root,
        parsed_id,
        request,
        token,
    )
    runtime.register(parsed_id, token, future)
    deadline = time.monotonic() + 2
    current = record
    while current.status is RunStatus.PREPARED and time.monotonic() < deadline:
        time.sleep(0.01)
        current = store.get(parsed_id) or current
    if current.status is RunStatus.PREPARED:
        token.cancel()
        raise ToolFailure("RUN_START_TIMEOUT", "Run did not enter running state in time.")
    return success({"background": True}, run=_run_summary(current, artifact_root))


def run_status(
    runtime: MCPRuntime,
    run_id: str,
    project_path: str | None = None,
) -> ToolEnvelope:
    _, artifact_root, _ = _context(runtime, project_path)
    record = RunStore(artifact_root).get(UUID(run_id))
    if record is None:
        raise ToolFailure("RUN_NOT_FOUND", "The requested run does not exist.")
    return success(
        {
            "created_at": record.created_at.isoformat(),
            "started_at": record.started_at.isoformat() if record.started_at else None,
            "finished_at": record.finished_at.isoformat() if record.finished_at else None,
            "plan_id": str(record.plan_id) if record.plan_id else None,
            "parent_run_id": str(record.parent_run_id) if record.parent_run_id else None,
        },
        run=_run_summary(record, artifact_root),
    )


def run_control(
    runtime: MCPRuntime,
    run_id: str,
    action: Literal["cancel"],
    project_path: str | None = None,
) -> ToolEnvelope:
    _, artifact_root, _ = _context(runtime, project_path)
    parsed_id = UUID(run_id)
    token = runtime.cancellation_token(parsed_id)
    record = RunStore(artifact_root).get(parsed_id)
    if record is None:
        raise ToolFailure("RUN_NOT_FOUND", "The requested run does not exist.")
    if token is None or record.status is not RunStatus.RUNNING:
        raise ToolFailure("RUN_NOT_RUNNING", "Only an active running job can be cancelled.")
    token.cancel()
    return success(
        {"action": action, "cancellation_requested": True}, run=_run_summary(record, artifact_root)
    )
