"""Fail-closed Stata command policy for the default safe profile."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from .paths import PathCapability, PathPolicyError, authorize_path

PREFIX_RE = re.compile(r"^(?:(?:capture|cap|quietly|qui|noisily|noi)\s*:?[ \t]*)+", re.I)
VERSION_RE = re.compile(r"^version\s+\d+(?:\.\d+)?\s*:\s*", re.I)
FRAME_RE = re.compile(r"^frame\s+[A-Za-z_][A-Za-z0-9_]*\s*:\s*", re.I)
BY_RE = re.compile(r"^by(?:sort)?\b[^:]*:\s*", re.I)
QUOTED_PATH_RE = re.compile(r'"([^"]+)"')
USING_PATH_RE = re.compile(r"\b(?:using|set|save)\s+(?:\"([^\"]+)\"|([^,\s]+))", re.I)
TRUSTED_PROJECT_MACRO = "$STATA_MCP_PROJECT_ROOT"
TRUSTED_OUTPUT_MACRO = "$STATA_MCP_RUN_OUTPUTS"
TRUSTED_FIGURE_MACRO = "$STATA_MCP_RUN_FIGURES"

SHELL_COMMANDS = {"!", "!!", "shell", "sh", "xshell", "xsh", "winexec", "winex", "unixcmd", "unixc"}
PACKAGE_COMMANDS = {"ssc", "net", "github", "adoupdate", "update", "ado", "uninstall"}
EMBEDDED_COMMANDS = {"python", "mata", "java", "plugin"}
DESTRUCTIVE_COMMANDS = {"erase", "era", "rm", "rmdir", "rmd", "copy"}
EXTERNAL_CODE_COMMANDS = {"do", "run", "include"}
CONTEXT_COMMANDS = {"cd", "chdir"}
INPUT_COMMANDS = {"use", "import", "merge", "append", "joinby", "infile", "infix", "insheet"}
OUTPUT_COMMANDS = {
    "save",
    "saveold",
    "export",
    "outsheet",
    "outfile",
    "graph",
    "putexcel",
    "putdocx",
}
BLOCKED_FILE_COMMANDS = {"file", "log", "translate"}
COMMAND_ALIASES = {
    "u": "use",
    "us": "use",
    "mer": "merge",
    "merg": "merge",
    "ap": "append",
    "app": "append",
    "appe": "append",
    "appen": "append",
    "joinb": "joinby",
}


class PrivilegedOperation(StrEnum):
    PACKAGE_INSTALL = "package_install"
    SHELL_EXECUTION = "shell_execution"


def authorize_privileged_operation(
    operation: PrivilegedOperation,
    *,
    policy_enabled: bool,
    explicitly_approved: bool,
) -> PrivilegedOperation:
    if not policy_enabled:
        raise PermissionError(
            f"Privileged operation {operation.value} is disabled by project policy."
        )
    if not explicitly_approved:
        raise PermissionError(
            f"Privileged operation {operation.value} requires explicit user approval."
        )
    return operation


@dataclass(frozen=True)
class PolicyViolation:
    code: str
    line: int
    command: str


@dataclass(frozen=True)
class CommandPolicyReport:
    allowed: bool
    violations: tuple[PolicyViolation, ...] = ()


def _statements(source: str) -> tuple[list[tuple[int, str]], bool]:
    statements: list[tuple[int, str]] = []
    buffer: list[str] = []
    line = 1
    statement_line = 1
    quote = False
    block_comment = False
    index = 0
    while index < len(source):
        character = source[index]
        following = source[index : index + 2]
        if block_comment:
            if following == "*/":
                block_comment = False
                index += 2
                continue
            if character == "\n":
                line += 1
            index += 1
            continue
        if not quote and following == "/*":
            block_comment = True
            index += 2
            continue
        if not quote and following == "//":
            while index < len(source) and source[index] != "\n":
                index += 1
            continue
        if character == '"':
            quote = not quote
            buffer.append(character)
            index += 1
            continue
        if not quote and character in {"\n", ";"}:
            value = "".join(buffer).strip()
            if value and not value.startswith("*"):
                statements.append((statement_line, value))
            buffer = []
            if character == "\n":
                line += 1
            statement_line = line
            index += 1
            continue
        buffer.append(character)
        index += 1
    value = "".join(buffer).strip()
    if value and not value.startswith("*"):
        statements.append((statement_line, value))
    return statements, quote or block_comment


def _command(statement: str) -> tuple[str, str]:
    cleaned = statement.strip()
    while True:
        updated = PREFIX_RE.sub("", cleaned)
        updated = VERSION_RE.sub("", updated)
        updated = FRAME_RE.sub("", updated)
        updated = BY_RE.sub("", updated)
        if updated == cleaned:
            break
        cleaned = updated.strip()
    if cleaned.startswith("!!"):
        return "!!", cleaned
    if cleaned.startswith("!"):
        return "!", cleaned
    token = re.match(r"([A-Za-z_][A-Za-z0-9_]*)", cleaned)
    return (token.group(1).lower() if token else "", cleaned)


def _path_argument(command: str, statement: str) -> str | None:
    if command in {"merge", "append", "joinby", "export"}:
        match = USING_PATH_RE.search(statement)
        return (match.group(1) or match.group(2)) if match else None
    quoted = QUOTED_PATH_RE.search(statement)
    if quoted:
        return quoted.group(1)
    remainder = statement.split(maxsplit=1)
    if len(remainder) < 2:
        return None
    return remainder[1].split(",", 1)[0].strip() or None


class CommandPolicy:
    """Validate user-authored code before any run record or file is created."""

    def __init__(
        self,
        *,
        project_root: Path,
        artifact_root: Path,
        run_root: Path,
        figures_root: Path | None = None,
    ) -> None:
        self.project_root = project_root
        self.artifact_root = artifact_root
        self.run_root = run_root
        self.figures_root = figures_root

    @staticmethod
    def _violation(code: str, line: int, command: str) -> PolicyViolation:
        return PolicyViolation(code=code, line=line, command=command or "unparsed")

    def _authorize_input(self, raw: str) -> None:
        candidate = raw
        if candidate.startswith(f"{TRUSTED_PROJECT_MACRO}/"):
            candidate = candidate.removeprefix(f"{TRUSTED_PROJECT_MACRO}/")
        elif "$" in candidate or "`" in candidate:
            raise PathPolicyError(
                "UNRESOLVED_PATH_MACRO", "Input path uses an untrusted macro.", raw
            )
        authorize_path(
            candidate,
            capability=PathCapability.PROJECT_READ,
            project_root=self.project_root,
            artifact_root=self.artifact_root,
            run_root=self.run_root,
            must_exist=True,
        )

    def _authorize_output(self, raw: str, *, graph: bool) -> None:
        if raw.startswith(f"{TRUSTED_OUTPUT_MACRO}/"):
            if graph:
                raise PathPolicyError(
                    "GRAPH_PATH_TOKEN_REQUIRED",
                    "Graphs must use the trusted run-figures macro.",
                    raw,
                )
            candidate = raw.removeprefix(f"{TRUSTED_OUTPUT_MACRO}/")
            authorized_root = self.run_root
        elif raw.startswith(f"{TRUSTED_FIGURE_MACRO}/") and self.figures_root is not None:
            if not graph:
                raise PathPolicyError(
                    "FIGURE_PATH_GRAPH_ONLY",
                    "The run-figures macro is reserved for graph exports.",
                    raw,
                )
            candidate = raw.removeprefix(f"{TRUSTED_FIGURE_MACRO}/")
            authorized_root = self.figures_root
        elif "$" in raw or "`" in raw:
            raise PathPolicyError(
                "UNRESOLVED_PATH_MACRO", "Output path uses an untrusted macro.", raw
            )
        elif not Path(raw).is_absolute():
            raise PathPolicyError(
                "OUTPUT_PATH_TOKEN_REQUIRED",
                "Relative outputs must use the trusted run-output macro.",
                raw,
            )
        else:
            candidate = raw
            authorized_root = self.run_root
        authorize_path(
            candidate,
            capability=PathCapability.RUN_WRITE,
            project_root=self.project_root,
            artifact_root=self.artifact_root,
            run_root=authorized_root,
        )

    def validate(self, source: str) -> CommandPolicyReport:
        violations: list[PolicyViolation] = []
        normalized_source = unicodedata.normalize("NFKC", source)
        statements, malformed = _statements(normalized_source)
        if malformed:
            violations.append(
                self._violation("PARSE_ERROR", normalized_source.count("\n") + 1, "parse")
            )
        for line, statement in statements:
            if statement.lower().startswith("#delimit"):
                continue
            command, cleaned = _command(statement)
            command = COMMAND_ALIASES.get(command, command)
            if not command or cleaned.startswith(("`", "$")):
                violations.append(self._violation("DYNAMIC_COMMAND", line, command))
                continue
            if command in SHELL_COMMANDS:
                violations.append(self._violation("SHELL_ESCAPE", line, command))
                continue
            if command in PACKAGE_COMMANDS:
                violations.append(self._violation("PACKAGE_INSTALL", line, command))
                continue
            if command in EMBEDDED_COMMANDS:
                violations.append(self._violation("EMBEDDED_RUNTIME", line, command))
                continue
            if command in DESTRUCTIVE_COMMANDS:
                violations.append(self._violation("DESTRUCTIVE_FILE_COMMAND", line, command))
                continue
            if command in EXTERNAL_CODE_COMMANDS:
                violations.append(self._violation("EXTERNAL_CODE_EXECUTION", line, command))
                continue
            if command in CONTEXT_COMMANDS:
                violations.append(self._violation("WORKING_DIRECTORY_CHANGE", line, command))
                continue
            if command in BLOCKED_FILE_COMMANDS:
                violations.append(self._violation("UNMANAGED_FILE_COMMAND", line, command))
                continue
            if command in INPUT_COMMANDS:
                path = _path_argument(command, cleaned)
                if path is None:
                    violations.append(self._violation("READ_PATH_REQUIRED", line, command))
                    continue
                try:
                    self._authorize_input(path)
                except PathPolicyError as error:
                    code = (
                        "UNRESOLVED_PATH_MACRO"
                        if error.code == "UNRESOLVED_PATH_MACRO"
                        else "READ_PATH_DENIED"
                    )
                    violations.append(self._violation(code, line, command))
                continue
            if command in OUTPUT_COMMANDS:
                path = _path_argument(command, cleaned)
                if path is None:
                    violations.append(self._violation("WRITE_PATH_REQUIRED", line, command))
                    continue
                try:
                    self._authorize_output(path, graph=command == "graph")
                except PathPolicyError as error:
                    code = (
                        "UNRESOLVED_PATH_MACRO"
                        if error.code == "UNRESOLVED_PATH_MACRO"
                        else "WRITE_PATH_DENIED"
                    )
                    violations.append(self._violation(code, line, command))
        return CommandPolicyReport(allowed=not violations, violations=tuple(violations))
