"""Typed FastMCP server exposing the stable project-local contract."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError

from stata_mcp.config.loader import ManifestError
from stata_mcp.planning.model import AnalysisPlanDraft, AnalysisScope, DatasetProfile
from stata_mcp.runs.artifacts import run_artifact_paths
from stata_mcp.runs.store import RunStore
from stata_mcp.security.paths import PathCapability, PathPolicyError, authorize_path
from stata_mcp.workspace.paths import WorkspacePathError

from .schemas import ToolEnvelope, ToolFailure, failure
from .tools._runtime import MCPRuntime
from .tools.artifacts import artifact_read as artifact_read_impl
from .tools.artifacts import read_project_artifact
from .tools.artifacts import stata_help as stata_help_impl
from .tools.data import data_inspect as data_inspect_impl
from .tools.execution import _context, extract_user_dofile
from .tools.execution import run_control as run_control_impl
from .tools.execution import run_execute as run_execute_impl
from .tools.execution import run_prepare as run_prepare_impl
from .tools.execution import run_status as run_status_impl
from .tools.graphs import graph_get as graph_get_impl
from .tools.planning import plan_approve as plan_approve_impl
from .tools.planning import plan_prepare as plan_prepare_impl
from .tools.project import project_init as project_init_impl
from .tools.project import project_status as project_status_impl
from .tools.results import results_get as results_get_impl

logger = logging.getLogger(__name__)

CANONICAL_TOOLS = (
    "project_status",
    "project_init",
    "plan_prepare",
    "plan_approve",
    "run_prepare",
    "run_execute",
    "run_status",
    "run_control",
    "data_inspect",
    "artifact_read",
    "results_get",
    "graph_get",
    "stata_help",
)
COMPATIBILITY_ALIASES = {
    "stata_do": "run_prepare + run_execute",
    "get_data_info": "data_inspect",
    "help": "stata_help",
    "read_log": "artifact_read",
    "write_dofile": "run_prepare",
    "append_dofile": "run_prepare",
    "read_file": "artifact_read",
    "load_figure": "artifact_read",
    "mk_dir": "project_init",
}


def _deprecated(replacement: str) -> dict[str, object]:
    return {
        "deprecated": True,
        "replacement": replacement,
        "removal": "0.3.0",
    }


def _legacy_relative_path(raw_path: str, allowed_root: Path) -> str:
    """Convert server-returned absolute paths into capability-safe relative paths."""
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        return raw_path
    try:
        return str(candidate.resolve(strict=False).relative_to(allowed_root.resolve(strict=True)))
    except (OSError, ValueError):
        return raw_path


def _invoke(
    function: Callable[[], ToolEnvelope], *, invalid_code: str = "INVALID_ARGUMENT"
) -> ToolEnvelope:
    try:
        return function()
    except ToolFailure as error:
        return failure(error.code, error.message, details=error.details)
    except ManifestError as error:
        return failure(error.code, error.message, details={"path": str(error.path)})
    except WorkspacePathError as error:
        return failure(error.code, error.message, details={"path": str(error.path)})
    except (ValidationError, ValueError):
        return failure(invalid_code, "Tool arguments failed validation.")
    except FileNotFoundError:
        return failure("FILE_NOT_FOUND", "The requested project file does not exist.")
    except Exception:
        logger.error("Unexpected MCP tool failure; internal details suppressed")
        return failure("INTERNAL_ERROR", "The tool failed without exposing internal details.")


def create_server(
    *,
    process_working_directory: Path | None = None,
    stata_command: tuple[str, ...] | None = None,
) -> FastMCP[None]:
    """Build a fresh server without discovering or mutating a project at startup."""
    runtime = MCPRuntime(
        process_working_directory=(process_working_directory or Path.cwd()).resolve(strict=True),
        stata_command=stata_command,
    )
    server: FastMCP[None] = FastMCP(
        name="stata-mcp",
        instructions=(
            "Project-local reproducible Stata execution. Inspect project and data first; "
            "managed analyses require a ready, explicitly approved plan."
        ),
    )

    @server.tool(description="Inspect selected project, Stata, backend, and capabilities.")
    def project_status(project_path: str | None = None) -> ToolEnvelope:
        return _invoke(lambda: project_status_impl(runtime, project_path))

    @server.tool(description="Initialize one project with a human-readable relative artifact path.")
    def project_init(
        artifact_dir: str,
        project_path: str | None = None,
        project_name: str | None = None,
    ) -> ToolEnvelope:
        return _invoke(
            lambda: project_init_impl(runtime, artifact_dir, project_path, project_name),
            invalid_code="PROJECT_INIT_INVALID",
        )

    @server.tool(description="Create or update a privacy-safe draft analysis plan.")
    def plan_prepare(
        draft: AnalysisPlanDraft,
        plan_id: str | None = None,
        supersedes_plan_id: str | None = None,
        dataset_profile: DatasetProfile | None = None,
        project_path: str | None = None,
    ) -> ToolEnvelope:
        return _invoke(
            lambda: plan_prepare_impl(
                runtime,
                draft,
                plan_id,
                supersedes_plan_id,
                dataset_profile,
                project_path,
            )
        )

    @server.tool(description="Freeze a ready analysis plan with explicit approval evidence.")
    def plan_approve(
        plan_id: str,
        approved_by: str,
        expected_plan_sha256: str,
        approval_statement: str,
        project_path: str | None = None,
    ) -> ToolEnvelope:
        return _invoke(
            lambda: plan_approve_impl(
                runtime,
                plan_id,
                approved_by,
                expected_plan_sha256,
                approval_statement,
                project_path,
            )
        )

    @server.tool(description="Create an immutable, descriptively named run without executing it.")
    def run_prepare(
        run_name: str,
        dofile_content: str,
        intent: str,
        plan_id: str | None = None,
        plan_scope: AnalysisScope | None = None,
        managed_analysis: bool = False,
        parent_run_id: str | None = None,
        actor_client: str = "mcp-client",
        project_path: str | None = None,
    ) -> ToolEnvelope:
        return _invoke(
            lambda: run_prepare_impl(
                runtime,
                run_name,
                dofile_content,
                intent,
                plan_id,
                plan_scope,
                managed_analysis,
                parent_run_id,
                actor_client,
                project_path,
            )
        )

    @server.tool(description="Execute one prepared run synchronously or in the background.")
    def run_execute(
        run_id: str,
        background: bool = False,
        timeout_seconds: float | None = None,
        project_path: str | None = None,
    ) -> ToolEnvelope:
        return _invoke(
            lambda: run_execute_impl(
                runtime,
                run_id,
                background,
                timeout_seconds,
                project_path,
            )
        )

    @server.tool(description="Read durable lifecycle state and provenance paths for one run.")
    def run_status(run_id: str, project_path: str | None = None) -> ToolEnvelope:
        return _invoke(lambda: run_status_impl(runtime, run_id, project_path))

    @server.tool(description="Request cancellation of one active background run.")
    def run_control(
        run_id: str,
        action: str,
        project_path: str | None = None,
    ) -> ToolEnvelope:
        if action != "cancel":
            return failure("INVALID_ARGUMENT", "run_control action must be cancel.")
        return _invoke(lambda: run_control_impl(runtime, run_id, "cancel", project_path))

    @server.tool(description="Inspect dataset metadata, missingness, labels, and bounded previews.")
    def data_inspect(
        data_path: str,
        variables: list[str] | None = None,
        preview_rows: int = 0,
        project_path: str | None = None,
    ) -> ToolEnvelope:
        return _invoke(
            lambda: data_inspect_impl(
                runtime,
                data_path,
                variables,
                preview_rows,
                project_path,
            )
        )

    @server.tool(description="Read one bounded text or image artifact belonging to a run.")
    def artifact_read(
        run_id: str,
        relative_path: str,
        max_bytes: int = 1_048_576,
        project_path: str | None = None,
    ) -> ToolEnvelope:
        return _invoke(
            lambda: artifact_read_impl(
                runtime,
                run_id,
                relative_path,
                max_bytes,
                project_path,
            )
        )

    @server.tool(description="Return typed structured results bound to one finalized run.")
    def results_get(run_id: str, project_path: str | None = None) -> ToolEnvelope:
        return _invoke(lambda: results_get_impl(runtime, run_id, project_path))

    @server.tool(description="List run graphs or read one bounded, verified graph payload.")
    def graph_get(
        run_id: str,
        relative_path: str | None = None,
        max_bytes: int = 1_048_576,
        project_path: str | None = None,
    ) -> ToolEnvelope:
        return _invoke(
            lambda: graph_get_impl(
                runtime,
                run_id,
                relative_path,
                max_bytes,
                project_path,
            )
        )

    @server.tool(description="Retrieve Stata command documentation through licensed local Stata.")
    def stata_help(command: str, project_path: str | None = None) -> ToolEnvelope:
        return _invoke(lambda: stata_help_impl(runtime, command, project_path))

    @server.tool(
        name="stata_do",
        description="Deprecated: prepare and execute a project-local run.",
        meta=_deprecated(COMPATIBILITY_ALIASES["stata_do"]),
    )
    def legacy_stata_do(
        dofile_path: str,
        run_name: str = "legacy-stata-execution",
        intent: str = "Legacy Stata do-file execution",
        plan_id: str | None = None,
        plan_scope: AnalysisScope | None = None,
        timeout_seconds: float | None = None,
        project_path: str | None = None,
    ) -> ToolEnvelope:
        def operation() -> ToolEnvelope:
            root, _, _ = _context(runtime, project_path)
            _, artifact_root, _ = _context(runtime, project_path)
            try:
                source = authorize_path(
                    _legacy_relative_path(dofile_path, root),
                    capability=PathCapability.PROJECT_READ,
                    project_root=root,
                    artifact_root=artifact_root,
                    must_exist=True,
                )
            except PathPolicyError as error:
                raise ToolFailure(
                    "PATH_OUTSIDE_PROJECT",
                    "Do-file must be inside the project.",
                ) from error
            if source.suffix.lower() != ".do" or not source.is_file():
                raise ToolFailure("PATH_OUTSIDE_PROJECT", "Do-file must be inside the project.")
            prepared = run_prepare_impl(
                runtime,
                run_name,
                source.read_text(encoding="utf-8"),
                intent,
                plan_id,
                plan_scope,
                False,
                None,
                "legacy-stata-do",
                project_path,
            )
            if prepared.run is None:
                return prepared
            return run_execute_impl(
                runtime,
                prepared.run.run_id,
                False,
                timeout_seconds,
                project_path,
            )

        return _invoke(operation)

    @server.tool(
        name="get_data_info",
        description="Deprecated: use data_inspect.",
        meta=_deprecated(COMPATIBILITY_ALIASES["get_data_info"]),
    )
    def legacy_get_data_info(
        data_path: str,
        vars_list: list[str] | None = None,
        head: int = 0,
        project_path: str | None = None,
    ) -> ToolEnvelope:
        def operation() -> ToolEnvelope:
            root, _, _ = _context(runtime, project_path)
            return data_inspect_impl(
                runtime,
                _legacy_relative_path(data_path, root),
                vars_list,
                head,
                project_path,
            )

        return _invoke(operation)

    @server.tool(
        name="help",
        description="Deprecated: use stata_help.",
        meta=_deprecated(COMPATIBILITY_ALIASES["help"]),
    )
    def legacy_help(command: str, project_path: str | None = None) -> ToolEnvelope:
        return _invoke(lambda: stata_help_impl(runtime, command, project_path))

    def legacy_read(file_path: str, max_bytes: int, project_path: str | None) -> ToolEnvelope:
        def operation() -> ToolEnvelope:
            _, artifact_root, _ = _context(runtime, project_path)
            return read_project_artifact(
                runtime,
                _legacy_relative_path(file_path, artifact_root),
                max_bytes,
                project_path,
            )

        return _invoke(operation)

    @server.tool(
        name="read_log",
        description="Deprecated: use artifact_read.",
        meta=_deprecated(COMPATIBILITY_ALIASES["read_log"]),
    )
    def legacy_read_log(
        file_path: str,
        max_bytes: int = 1_048_576,
        project_path: str | None = None,
    ) -> ToolEnvelope:
        return legacy_read(file_path, max_bytes, project_path)

    @server.tool(
        name="write_dofile",
        description="Deprecated: use run_prepare.",
        meta=_deprecated(COMPATIBILITY_ALIASES["write_dofile"]),
    )
    def legacy_write_dofile(
        content: str,
        run_name: str,
        intent: str = "Legacy do-file preparation",
        plan_id: str | None = None,
        plan_scope: AnalysisScope | None = None,
        project_path: str | None = None,
    ) -> ToolEnvelope:
        return _invoke(
            lambda: run_prepare_impl(
                runtime,
                run_name,
                content,
                intent,
                plan_id,
                plan_scope,
                False,
                None,
                "legacy-write-dofile",
                project_path,
            )
        )

    @server.tool(
        name="append_dofile",
        description="Deprecated: create an immutable child run with run_prepare.",
        meta=_deprecated(COMPATIBILITY_ALIASES["append_dofile"]),
    )
    def legacy_append_dofile(
        original_dofile_path: str,
        content: str,
        run_name: str,
        intent: str = "Legacy do-file revision",
        plan_id: str | None = None,
        plan_scope: AnalysisScope | None = None,
        project_path: str | None = None,
    ) -> ToolEnvelope:
        def operation() -> ToolEnvelope:
            _, artifact_root, _ = _context(runtime, project_path)
            root, artifact_root, _ = _context(runtime, project_path)
            try:
                original = authorize_path(
                    _legacy_relative_path(original_dofile_path, artifact_root),
                    capability=PathCapability.ARTIFACT_READ,
                    project_root=root,
                    artifact_root=artifact_root,
                    must_exist=True,
                )
            except PathPolicyError as error:
                raise ToolFailure(
                    "PATH_OUTSIDE_ARTIFACTS",
                    "Original do-file must be a managed project artifact.",
                ) from error
            records = RunStore(artifact_root).list_runs()
            parent = next(
                (
                    record
                    for record in records
                    if run_artifact_paths(artifact_root, record).dofile == original
                ),
                None,
            )
            if parent is None:
                raise ToolFailure(
                    "RUN_NOT_FOUND",
                    "Original do-file does not belong to a managed project run.",
                )
            original_user_code = extract_user_dofile(original.read_text(encoding="utf-8"))
            combined = original_user_code.rstrip() + "\n" + content
            return run_prepare_impl(
                runtime,
                run_name,
                combined,
                intent,
                plan_id,
                plan_scope,
                False,
                str(parent.run_id),
                "legacy-append-dofile",
                project_path,
            )

        return _invoke(operation)

    @server.tool(
        name="read_file",
        description="Deprecated: use artifact_read.",
        meta=_deprecated(COMPATIBILITY_ALIASES["read_file"]),
    )
    def legacy_read_file(
        file_path: str,
        max_bytes: int = 1_048_576,
        project_path: str | None = None,
    ) -> ToolEnvelope:
        return legacy_read(file_path, max_bytes, project_path)

    @server.tool(
        name="load_figure",
        description="Deprecated: use artifact_read.",
        meta=_deprecated(COMPATIBILITY_ALIASES["load_figure"]),
    )
    def legacy_load_figure(
        figure_path: str,
        max_bytes: int = 1_048_576,
        project_path: str | None = None,
    ) -> ToolEnvelope:
        return legacy_read(figure_path, max_bytes, project_path)

    @server.tool(
        name="mk_dir",
        description="Removed: initialize a project once; server owns artifact directories.",
        meta=_deprecated(COMPATIBILITY_ALIASES["mk_dir"]),
    )
    def legacy_mk_dir(path: str) -> ToolEnvelope:
        del path
        return failure(
            "TOOL_REMOVED",
            "mk_dir was removed because the server creates approved project-local directories.",
        )

    return server


def main() -> None:
    create_server().run(transport="stdio")


if __name__ == "__main__":
    main()
