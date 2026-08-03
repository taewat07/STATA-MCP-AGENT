"""Project discovery and explicit initialization tool behavior."""

from __future__ import annotations

from pathlib import Path

from stata_mcp.cli.project import project_init as cli_project_init
from stata_mcp.cli.project import project_status as cli_project_status
from stata_mcp.execution.batch import BatchBackend
from stata_mcp.stata.stata_finder import StataFinder

from ..schemas import ToolEnvelope, success
from ._runtime import MCPRuntime


def _explicit(runtime: MCPRuntime, project_path: str | None) -> Path:
    return runtime.process_working_directory if project_path is None else Path(project_path)


def project_status(runtime: MCPRuntime, project_path: str | None = None) -> ToolEnvelope:
    payload = cli_project_status(_explicit(runtime, project_path))
    backend = BatchBackend()
    stata_cli = runtime.stata_command[0] if runtime.stata_command else StataFinder().STATA_CLI
    payload["stata"] = {"available": stata_cli is not None, "executable": stata_cli}
    payload["execution"] = {
        "backend": "batch",
        "capabilities": {
            "cancellation": backend.capabilities.supports_cancellation,
            "process_group_isolation": backend.capabilities.isolates_process_group,
            "smcl_capture": backend.capabilities.captures_smcl,
        },
    }
    payload.pop("ok", None)
    return success(payload)


def project_init(
    runtime: MCPRuntime,
    artifact_dir: str,
    project_path: str | None = None,
    project_name: str | None = None,
) -> ToolEnvelope:
    payload = cli_project_init(
        artifact_dir,
        explicit_project=_explicit(runtime, project_path),
        project_name=project_name,
    )
    payload.pop("ok", None)
    return success(payload)
