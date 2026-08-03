#!/usr/bin/env python3
"""Route Stata MCP artifacts into a central, human-readable project tree."""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

DEFAULT_CENTRAL_ROOT = Path.home() / "Documents" / "Stata MCP Workspaces"
DEFAULT_RUNTIME = Path.home() / "Library" / "Application Support" / "Stata MCP Central" / "venv" / "bin" / "stata-mcp"


def project_relative_path(project: Path, home: Path, central_root: Path) -> Path:
    """Map a canonical project path into a unique readable central branch."""
    project = project.resolve()
    home = home.resolve()
    central_root = central_root.resolve()
    try:
        project.relative_to(central_root)
        return Path("_central-admin")
    except ValueError:
        pass
    if project == home:
        return Path("Home")
    try:
        return project.relative_to(home)
    except ValueError:
        parts = [part for part in project.parts if part not in {project.anchor, "/"}]
        return Path("External", *parts)


def _now() -> str:
    return datetime.now(ZoneInfo("Asia/Bangkok")).isoformat(timespec="seconds")


def _write_atomic(path: Path, content: str) -> None:
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def refresh_index(central_root: Path) -> None:
    """Regenerate a readable project index from project metadata."""
    projects_root = central_root / "projects"
    rows: list[dict[str, str]] = []
    if projects_root.exists():
        for metadata_path in projects_root.rglob(".project.json"):
            try:
                rows.append(json.loads(metadata_path.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                continue
    rows.sort(key=lambda row: row.get("last_launched", ""), reverse=True)
    lines = [
        "# Stata MCP Project Index",
        "",
        "Every project keeps its own do-files, logs, results, and run index.",
        "",
        "| Project | Original path | Last launched | Runs |",
        "|---|---|---|---|",
    ]
    for row in rows:
        branch = Path(row["central_path"])
        relative = branch.relative_to(central_root)
        project_link = quote((relative / "PROJECT.md").as_posix(), safe="/")
        runs_link = quote((relative / "stata-mcp-folder" / "RUNS.md").as_posix(), safe="/")
        lines.append(
            f"| [{row['project_name']}]({project_link}) | `{row['original_path']}` | "
            f"{row['last_launched']} | [RUNS.md]({runs_link}) |"
        )
    _write_atomic(central_root / "INDEX.md", "\n".join(lines) + "\n")


def write_project_metadata(project: Path, branch: Path, central_root: Path) -> None:
    """Write machine and human-readable provenance for one project branch."""
    branch.mkdir(parents=True, exist_ok=True)
    metadata_path = branch / ".project.json"
    first_seen = _now()
    if metadata_path.exists():
        try:
            first_seen = json.loads(metadata_path.read_text(encoding="utf-8")).get("first_seen", first_seen)
        except (OSError, json.JSONDecodeError):
            pass
    metadata = {
        "project_name": project.name or "Home",
        "original_path": str(project),
        "central_path": str(branch),
        "first_seen": first_seen,
        "last_launched": _now(),
    }
    _write_atomic(metadata_path, json.dumps(metadata, ensure_ascii=False, indent=2) + "\n")
    project_doc = "\n".join(
        [
            f"# {metadata['project_name']}",
            "",
            f"- Original project: `{metadata['original_path']}`",
            f"- Central branch: `{metadata['central_path']}`",
            f"- First seen: {metadata['first_seen']}",
            f"- Last launched: {metadata['last_launched']}",
            "",
            "Generated Stata artifacts are stored in [stata-mcp-folder](stata-mcp-folder/).",
            "",
        ]
    )
    _write_atomic(branch / "PROJECT.md", project_doc)
    refresh_index(central_root)


def ensure_readme(central_root: Path) -> None:
    central_root.mkdir(parents=True, exist_ok=True)
    readme = central_root / "README.md"
    if not readme.exists():
        _write_atomic(
            readme,
            "# Stata MCP Workspaces\n\n"
            "Central storage for generated Stata MCP artifacts. Original datasets and project files stay "
            "in their original project folders.\n\n"
            "Start at [INDEX.md](INDEX.md). Select a project, then open its `RUNS.md` to trace matching "
            "do-files, logs, datasets, and results.\n\n"
            "```text\n"
            "Stata MCP Workspaces/\n"
            "├── README.md\n"
            "├── INDEX.md\n"
            "├── MIGRATION.md\n"
            "└── projects/\n"
            "    └── <original project path>/\n"
            "        ├── PROJECT.md\n"
            "        └── stata-mcp-folder/\n"
            "            ├── RUNS.md\n"
            "            ├── stata-mcp-dofile/\n"
            "            │   └── YYYY-MM-DD_HHMMSS__descriptive-run-name__8char-id.do\n"
            "            ├── stata-mcp-log/\n"
            "            │   ├── YYYY-MM-DD_HHMMSS__descriptive-run-name__8char-id.log\n"
            "            │   └── YYYY-MM-DD_HHMMSS__descriptive-run-name__8char-id.smcl\n"
            "            ├── stata-mcp-result/\n"
            "            └── stata-mcp-tmp/\n"
            "```\n\n"
            "Matching filename stems mean one do-file and its logs belong to the same run. New runs require "
            "a meaningful name; generic names such as `test`, `run`, and `analysis` are rejected.\n",
        )


def build_environment(project: Path, central_root: Path) -> tuple[dict[str, str], Path]:
    """Build the child environment and return its central project branch."""
    relative = project_relative_path(project, Path.home(), central_root)
    branch = central_root / "projects" / relative
    ensure_readme(central_root)
    write_project_metadata(project.resolve(), branch, central_root)
    environment = os.environ.copy()
    environment["STATA_MCP__CWD"] = str(project.resolve())
    environment["STATA_MCP__OUTPUT_ROOT"] = str(branch)
    environment["STATA_MCP__FOLDER_TAG"] = "stata-mcp-folder"
    environment["STATA_MCP_CENTRAL_ROOT"] = str(central_root)
    return environment, branch


def main() -> None:
    project = Path.cwd().resolve()
    central_root = Path(os.environ.get("STATA_MCP_CENTRAL_ROOT", DEFAULT_CENTRAL_ROOT)).expanduser().resolve()
    runtime = Path(os.environ.get("STATA_MCP_CENTRAL_RUNTIME", DEFAULT_RUNTIME)).expanduser().resolve()
    environment, branch = build_environment(project, central_root)
    if "--print-routing" in sys.argv[1:]:
        print(json.dumps({"project": str(project), "branch": str(branch)}, ensure_ascii=False, indent=2))
        return
    if not runtime.is_file():
        raise SystemExit(f"Stata MCP central runtime not found: {runtime}")
    arguments = [str(runtime), *sys.argv[1:]] if len(sys.argv) > 1 else [str(runtime), "server", "--all"]
    os.execve(str(runtime), arguments, environment)


if __name__ == "__main__":
    main()
