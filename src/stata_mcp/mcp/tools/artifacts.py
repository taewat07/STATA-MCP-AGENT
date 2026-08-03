"""Bounded project-local artifact and Stata help access."""

from __future__ import annotations

import base64
import re
import tempfile
from pathlib import Path
from uuid import UUID

from stata_mcp.execution.base import CancellationToken, ExecutionRequest
from stata_mcp.execution.batch import BatchBackend
from stata_mcp.runs.artifacts import run_artifact_paths
from stata_mcp.runs.store import RunStore
from stata_mcp.security.paths import PathCapability, PathPolicyError, authorize_path

from ..schemas import ToolEnvelope, ToolFailure, success
from ._runtime import MCPRuntime
from .execution import _context, _stata_command, _stata_quote

MAX_ARTIFACT_BYTES = 1_048_576
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
HELP_COMMAND_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")


def _read_path(path: Path, *, max_bytes: int) -> dict[str, object]:
    if max_bytes < 1 or max_bytes > MAX_ARTIFACT_BYTES:
        raise ToolFailure(
            "INVALID_ARGUMENT",
            f"max_bytes must be between 1 and {MAX_ARTIFACT_BYTES}.",
        )
    size = path.stat().st_size
    if size > max_bytes:
        raise ToolFailure(
            "ARTIFACT_TOO_LARGE",
            "Artifact exceeds the bounded read limit.",
            details={"size": size, "max_bytes": max_bytes},
        )
    content = path.read_bytes()
    if path.suffix.lower() in IMAGE_SUFFIXES:
        return {
            "path": str(path),
            "encoding": "base64",
            "media_type": f"image/{'jpeg' if path.suffix.lower() in {'.jpg', '.jpeg'} else path.suffix[1:]}",
            "content": base64.b64encode(content).decode("ascii"),
        }
    return {
        "path": str(path),
        "encoding": "utf-8",
        "media_type": "text/plain",
        "content": content.decode("utf-8", errors="replace"),
    }


def artifact_read(
    runtime: MCPRuntime,
    run_id: str,
    relative_path: str,
    max_bytes: int = MAX_ARTIFACT_BYTES,
    project_path: str | None = None,
) -> ToolEnvelope:
    _, artifact_root, _ = _context(runtime, project_path)
    record = RunStore(artifact_root).get(UUID(run_id))
    if record is None:
        raise ToolFailure("RUN_NOT_FOUND", "The requested run does not exist.")
    run_directory = run_artifact_paths(artifact_root, record).run_directory
    try:
        candidate = authorize_path(
            relative_path,
            capability=PathCapability.RUN_READ,
            project_root=record.working_directory,
            artifact_root=artifact_root,
            run_root=run_directory,
            must_exist=True,
        )
    except PathPolicyError as error:
        raise ToolFailure(
            "PATH_OUTSIDE_RUN", "Artifact path must name a file inside its run."
        ) from error
    if not candidate.is_file():
        raise ToolFailure("PATH_OUTSIDE_RUN", "Artifact path must name a file inside its run.")
    return success(_read_path(candidate, max_bytes=max_bytes))


def read_project_artifact(
    runtime: MCPRuntime,
    file_path: str,
    max_bytes: int = MAX_ARTIFACT_BYTES,
    project_path: str | None = None,
) -> ToolEnvelope:
    root, artifact_root, _ = _context(runtime, project_path)
    try:
        resolved = authorize_path(
            file_path,
            capability=PathCapability.ARTIFACT_READ,
            project_root=root,
            artifact_root=artifact_root,
            must_exist=True,
        )
    except PathPolicyError as error:
        code = "ARTIFACT_NOT_FOUND" if error.code == "PATH_NOT_FOUND" else "PATH_OUTSIDE_ARTIFACTS"
        raise ToolFailure(code, "Artifact must be an existing file inside this project.") from error
    if not resolved.is_file():
        raise ToolFailure(
            "PATH_OUTSIDE_ARTIFACTS",
            "Artifact reads are restricted to the selected project artifact root.",
        )
    return success(_read_path(resolved, max_bytes=max_bytes))


def stata_help(
    runtime: MCPRuntime,
    command: str,
    project_path: str | None = None,
) -> ToolEnvelope:
    if HELP_COMMAND_RE.fullmatch(command) is None:
        raise ToolFailure("INVALID_STATA_COMMAND", "Stata help command name is invalid.")
    _, artifact_root, manifest = _context(runtime, project_path)
    control = artifact_root / ".stata-mcp"
    control.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=control, prefix="help-") as temporary_name:
        temporary = Path(temporary_name)
        dofile = temporary / "stata-help.do"
        log = temporary / "stata-help.log"
        smcl = temporary / "stata-help.smcl"
        dofile.write_text(
            "\n".join(
                (
                    "set more off",
                    "capture log close _all",
                    f'log using "{_stata_quote(log)}", text replace name(mcp_text)',
                    f'log using "{_stata_quote(smcl)}", smcl replace name(mcp_smcl)',
                    f"help {command}",
                    "capture log close _all",
                    "",
                )
            ),
            encoding="utf-8",
        )
        result = BatchBackend().execute(
            ExecutionRequest(
                command=_stata_command(runtime),
                dofile=dofile,
                working_directory=temporary,
                log_path=log,
                smcl_path=smcl,
                timeout_seconds=manifest.execution.timeout_seconds,
            ),
            cancellation=CancellationToken(),
        )
        if result.error_code:
            raise ToolFailure(
                "STATA_HELP_FAILED",
                "Stata could not return help for the requested command.",
                details={
                    "process_return_code": result.process_return_code,
                    "stata_return_code": result.stata_return_code,
                },
            )
        return success(
            {"command": command, "content": result.log_content},
            warnings=list(result.warnings),
        )
