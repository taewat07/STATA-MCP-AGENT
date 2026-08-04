"""CLI argument parser definitions."""

from __future__ import annotations

import argparse
import math
import sys
from collections.abc import Callable
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import NoReturn

BoolConverter = Callable[[str], bool]
CONFIG_HELP = (
    "Debug-only config.toml path. Note: not recommended for normal use; "
    "intended for developer debugging and ignores the user/project config stack."
)


def _parse_bool(value: str) -> bool:
    """Convert CLI boolean input to a Python bool."""
    return str(value).lower() == "true"


def _parse_positive_float(value: str) -> float:
    """Convert CLI input to a positive, finite float."""
    try:
        parsed_value = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be a number") from error
    if not math.isfinite(parsed_value) or parsed_value <= 0:
        raise argparse.ArgumentTypeError("must be a positive, finite number")
    return parsed_value


def add_bool_argument(
    parser: argparse.ArgumentParser,
    name: str,
    default: bool,
    help_text: str,
    *,
    converter: BoolConverter = _parse_bool,
) -> None:
    """Add a CLI boolean flag that accepts explicit true or false values."""
    parser.add_argument(
        name,
        type=converter,
        choices=[True, False],
        default=default,
        metavar="{true,false}",
        help=f"{help_text} (default: {str(default).lower()})",
    )


def add_config_argument(
    parser: argparse.ArgumentParser,
    *,
    include_short: bool = False,
    default=None,
) -> None:
    """Add the developer-only config override argument."""
    flags = ["--config"]
    if include_short:
        flags.insert(0, "-c")
    parser.add_argument(
        *flags,
        dest="config_file",
        type=Path,
        default=default,
        help=CONFIG_HELP,
    )


def create_root_parser() -> argparse.ArgumentParser:
    """Create the root parser with global options."""
    try:
        package_version = version("stata-mcp-repro")
    except PackageNotFoundError:
        package_version = "0.0.0"

    parser = argparse.ArgumentParser(
        prog="stata-mcp",
        description="Stata-MCP command line interface",
        add_help=True,
    )
    add_config_argument(parser, include_short=True, default=None)
    parser.add_argument(
        "-v",
        "--version",
        action="version",
        version=f"%(prog)s {package_version}",
        help="show version information",
    )
    parser.add_argument(
        "-t",
        "--transport",
        choices=["stdio", "sse", "http"],
        default="stdio",
        help="MCP server transport method (default: stdio)",
    )
    parser.add_argument(
        "-u",
        "--usable",
        action="store_true",
        help="(Deprecated) Check whether Stata-MCP can be used on this computer",
    )
    return parser


def add_server_parser(subparsers: argparse._SubParsersAction) -> argparse.ArgumentParser:
    """Add the server subcommand parser."""
    server_parser = subparsers.add_parser(
        "server",
        help="Start MCP server (default behavior when no subcommand is given)",
    )
    add_config_argument(server_parser, default=argparse.SUPPRESS)
    profile_group = server_parser.add_mutually_exclusive_group()
    profile_group.add_argument(
        "--core",
        action="store_true",
        dest="core_profile",
        help="Register only core tools (stata_do, get_data_info, help)",
    )
    profile_group.add_argument(
        "--all",
        action="store_true",
        dest="all_profile",
        help="Register all standard tools (default; excludes high-risk tools)",
    )
    profile_group.add_argument(
        "--unsafe",
        action="store_true",
        dest="unsafe_profile",
        help="Register standard and high-risk tools",
    )
    server_parser.add_argument(
        "-t",
        "--transport",
        choices=["stdio", "sse", "http"],
        default="stdio",
        help="MCP server transport method (default: stdio)",
    )
    return server_parser


def add_project_parser(subparsers: argparse._SubParsersAction) -> argparse.ArgumentParser:
    """Add read-only project status and explicit initialization commands."""
    project_parser = subparsers.add_parser(
        "project",
        help="Inspect or initialize the project-local Stata workspace",
    )
    project_subparsers = project_parser.add_subparsers(dest="project_action", required=True)

    status_parser = project_subparsers.add_parser("status", help="Show project workspace status")
    status_parser.add_argument("--project", type=Path, default=None)

    init_parser = project_subparsers.add_parser("init", help="Initialize this Stata project")
    init_parser.add_argument("--project", type=Path, default=None)
    init_parser.add_argument(
        "--artifact-dir",
        required=True,
        metavar="RELATIVE_PATH",
        help="Human-readable artifact directory inside the project",
    )
    init_parser.add_argument("--name", default=None, help="Project display name")
    return project_parser


def add_projects_parser(subparsers: argparse._SubParsersAction) -> argparse.ArgumentParser:
    """Add cross-project pointer registry commands."""
    projects_parser = subparsers.add_parser(
        "projects",
        help="List known project pointers without copying project artifacts",
    )
    projects_subparsers = projects_parser.add_subparsers(
        dest="projects_action",
        required=True,
    )
    projects_subparsers.add_parser("list", help="List registered Stata projects")
    return projects_parser


def add_dashboard_parser(subparsers: argparse._SubParsersAction) -> argparse.ArgumentParser:
    """Add the loopback-only shared human interface command."""
    parser = subparsers.add_parser("dashboard", help="Start local STATA-MCP run dashboard")
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--token-ttl-minutes", type=int, default=30)
    return parser


def add_migrate_central_parser(
    subparsers: argparse._SubParsersAction,
) -> argparse.ArgumentParser:
    """Add explicit, copy-first legacy central archive migration commands."""
    parser = subparsers.add_parser(
        "migrate-central",
        help="Plan or apply a non-destructive legacy central workspace migration",
    )
    actions = parser.add_subparsers(dest="migration_action", required=True)
    plan = actions.add_parser("plan", help="Inventory archive and write an editable map")
    plan.add_argument("--source", type=Path, required=True)
    plan.add_argument("--output", type=Path, required=True)
    apply = actions.add_parser("apply", help="Copy and verify a fully reviewed map")
    apply.add_argument("--map", dest="map_path", type=Path, required=True)
    return parser


def add_tool_parser(subparsers: argparse._SubParsersAction) -> argparse.ArgumentParser:
    """Add the tool subcommand parser."""
    tool_parser = subparsers.add_parser("tool", help="Run local Stata tools through the API module")
    add_config_argument(tool_parser, default=argparse.SUPPRESS)
    tool_subparsers = tool_parser.add_subparsers(dest="tool_action")

    tool_ado_install_parser = tool_subparsers.add_parser(
        "ado-install",
        help="Install an ado package through the API module",
    )
    add_config_argument(tool_ado_install_parser, default=argparse.SUPPRESS)
    tool_ado_install_parser.add_argument("package_name", help="Ado package name")
    tool_ado_install_parser.add_argument(
        "--source",
        choices=["ssc", "net", "github"],
        default="ssc",
        help="Package source (default: ssc)",
    )
    tool_ado_install_parser.add_argument(
        "--package-source-from",
        default=None,
        help="Net install source URL used when --source net",
    )
    add_bool_argument(
        tool_ado_install_parser,
        "--is-replace",
        default=False,
        help_text="Replace existing package files when supported",
    )
    tool_ado_install_parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Skip the interactive third-party installation confirmation",
    )

    tool_do_parser = tool_subparsers.add_parser("do", help="Run a do-file through the API module")
    add_config_argument(tool_do_parser, default=argparse.SUPPRESS)
    tool_do_parser.add_argument("dofile_path", help="Path to the do-file")
    tool_do_parser.add_argument(
        "--log-file-name",
        default=None,
        help="Optional log file name without extension",
    )
    add_bool_argument(
        tool_do_parser,
        "--is-read-log",
        default=True,
        help_text="Read log content after execution",
    )
    add_bool_argument(
        tool_do_parser,
        "--is-replace-log",
        default=True,
        help_text="Replace the existing log file",
    )
    add_bool_argument(
        tool_do_parser,
        "--enable-smcl",
        default=True,
        help_text="Generate the SMCL log file",
    )
    tool_do_parser.add_argument(
        "--timeout",
        type=_parse_positive_float,
        default=None,
        metavar="SECONDS",
        help="Maximum execution time in seconds (default: no timeout)",
    )

    tool_help_parser = tool_subparsers.add_parser(
        "help",
        help="Read Stata help output through the API module",
    )
    add_config_argument(tool_help_parser, default=argparse.SUPPRESS)
    tool_help_parser.add_argument("stata_command", help="Stata command name")
    add_bool_argument(
        tool_help_parser,
        "--replace",
        default=False,
        help_text="Skip caches and refresh help from Stata",
    )

    tool_data_info_parser = tool_subparsers.add_parser(
        "data-info",
        help="Read dataset metadata through the API module",
    )
    add_config_argument(tool_data_info_parser, default=argparse.SUPPRESS)
    tool_data_info_parser.add_argument("data_path", help="Path to the data file")
    tool_data_info_parser.add_argument(
        "--encoding",
        default="utf-8",
        help="Text encoding for supported text-based data files (default: utf-8)",
    )
    tool_data_info_parser.add_argument(
        "--vars-list",
        nargs="+",
        default=None,
        help="Optional variable names to inspect",
    )
    tool_data_info_parser.add_argument(
        "--heads",
        type=int,
        default=None,
        metavar="ROWS",
        help=(
            "Preview rows: positive values show the first rows, negative values "
            "show the last rows, and 0 disables previews "
            "(default: CLI.TOOLS.DATA_INFO.heads or 5)"
        ),
    )

    tool_read_log_parser = tool_subparsers.add_parser(
        "read-log",
        help="Read a Stata log through the API module",
    )
    add_config_argument(tool_read_log_parser, default=argparse.SUPPRESS)
    tool_read_log_parser.add_argument("file_path", help="Path to the log file")
    tool_read_log_parser.add_argument(
        "--encoding",
        default="utf-8",
        help="Log file encoding (default: utf-8)",
    )
    tool_read_log_parser.add_argument(
        "--output-format",
        choices=["full", "core", "dict"],
        default="core",
        help="Output format for supported .log and .smcl files (default: core)",
    )
    return tool_parser


def add_doctor_parser(subparsers: argparse._SubParsersAction) -> argparse.ArgumentParser:
    """Add the doctor subcommand parser."""
    doctor_parser = subparsers.add_parser(
        "doctor",
        help="Run diagnostics to check stata-mcp health status",
    )
    add_config_argument(doctor_parser, default=argparse.SUPPRESS)
    doctor_parser.add_argument(
        "--json",
        action="store_true",
        dest="output_json",
        help="Output report in JSON format",
    )
    doctor_parser.add_argument(
        "--verbose",
        action="store_true",
        help="Show detailed information for each check",
    )
    doctor_parser.add_argument(
        "--check",
        action="append",
        dest="checks",
        default=None,
        help="Run only specified check names (repeatable)",
    )
    doctor_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview cleanup actions without deleting files",
    )
    return doctor_parser


def add_config_parser(subparsers: argparse._SubParsersAction) -> argparse.ArgumentParser:
    """Add the config subcommand parser."""
    config_parser = subparsers.add_parser("config", help="Show and manage Stata-MCP configuration")
    add_config_argument(config_parser, default=argparse.SUPPRESS)
    config_subparsers = config_parser.add_subparsers(dest="config_action")

    config_set_parser = config_subparsers.add_parser("set", help="Set a config value")
    add_config_argument(config_set_parser, default=argparse.SUPPRESS)
    config_set_parser.add_argument(
        "key",
        choices=["cli"],
        help="Config key to set",
    )
    config_set_parser.add_argument(
        "value",
        nargs="?",
        default=None,
        help="Value to set. If omitted, auto-detect from StataFinder.",
    )

    config_show_parser = config_subparsers.add_parser("show", help="Show a config value")
    add_config_argument(config_show_parser, default=argparse.SUPPRESS)
    config_show_parser.add_argument(
        "dot_key",
        help="Config key to show. Use 'cli' as shorthand for STATA.STATA_CLI, or Section.Key notation.",
    )

    config_edit_parser = config_subparsers.add_parser(
        "edit",
        help="Edit a config value by section.key",
    )
    add_config_argument(config_edit_parser, default=argparse.SUPPRESS)
    config_edit_parser.add_argument(
        "dot_key",
        help="Dot-notation key, e.g. STATA.STATA_CLI",
    )
    config_edit_parser.add_argument(
        "value",
        help="New value",
    )
    return config_parser


def add_install_parser(subparsers: argparse._SubParsersAction) -> argparse.ArgumentParser:
    """Add the install subcommand parser."""
    install_parser = subparsers.add_parser("install", help="Install Stata-MCP to MCP clients")
    target = install_parser.add_mutually_exclusive_group()
    target.add_argument(
        "-a",
        "--all",
        action="store_true",
        help="Install to all supported clients",
    )
    target.add_argument(
        "--client",
        choices=["codex", "claude-code", "claude-desktop", "gemini", "cursor"],
        default="codex",
        help="Install to one client (default: codex)",
    )
    return install_parser


def add_lifecycle_parsers(subparsers: argparse._SubParsersAction) -> None:
    for command in ("repair", "upgrade", "rollback", "uninstall"):
        parser = subparsers.add_parser(command, help=f"{command.title()} managed MCP and skill installation")
        parser.add_argument("--all", action="store_true", help="Apply to all supported clients")


def add_update_parser(subparsers: argparse._SubParsersAction) -> argparse.ArgumentParser:
    """Add the update subcommand parser."""
    update_parser = subparsers.add_parser("update", help="Update stata-mcp to latest version")
    add_config_argument(update_parser, default=argparse.SUPPRESS)
    update_parser.add_argument(
        "--method",
        choices=["auto", "pip", "uv-tool", "homebrew"],
        default="auto",
        help="Force specific update method (default: auto-detect)",
    )
    update_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show detected method and available update without executing",
    )
    update_parser.add_argument(
        "--check",
        action="store_true",
        help="Only check if a newer version is available",
    )
    return update_parser


def add_verify_parser(subparsers: argparse._SubParsersAction) -> argparse.ArgumentParser:
    """Add the verify subcommand parser."""
    verify_parser = subparsers.add_parser(
        "verify",
        help=(
            "Check whether stata-mcp is installed in a target MCP client "
            "or config file (read-only)."
        ),
    )
    add_config_argument(verify_parser, default=argparse.SUPPRESS)

    def _error(message: str) -> NoReturn:
        verify_parser.print_usage(sys.stderr)
        sys.stderr.write(
            f"{verify_parser.prog}: error: {message}\n"
        )
        raise SystemExit(5)

    verify_parser.error = _error  # type: ignore[assignment]

    verify_parser.add_argument(
        "-c",
        "--client",
        choices=[
            "claude", "cc", "claude-code", "gemini", "cursor", "cline",
            "codex", "opencode", "openclaw", "hermes", "hermes-agent",
        ],
        default=None,
        help="Target client to check. Omit -c (and -f) to error.",
    )
    verify_parser.add_argument(
        "-f",
        "--file",
        dest="file",
        type=Path,
        default=None,
        help="Custom config file path. Must have .json or .toml extension.",
    )
    verify_parser.add_argument(
        "--index",
        default=None,
        help=(
            "Dot-separated nested key path (e.g. 'mcp.servers'). "
            "Only used with -f."
        ),
    )
    verify_parser.add_argument(
        "--key",
        default="stata-mcp",
        help="Entry key inside the target dict (default: stata-mcp).",
    )
    return verify_parser
