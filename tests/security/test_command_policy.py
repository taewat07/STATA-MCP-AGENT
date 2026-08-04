from __future__ import annotations

import sys
from pathlib import Path

import pytest

from stata_mcp.mcp.server import create_server
from stata_mcp.security.policy import (
    CommandPolicy,
    PrivilegedOperation,
    authorize_privileged_operation,
)

FAKE_STATA = Path(__file__).parents[1] / "fixtures" / "fake_stata.py"


def structured(result: object) -> dict[str, object]:
    assert isinstance(result, tuple)
    payload = result[1]
    assert isinstance(payload, dict)
    return payload


@pytest.fixture
def policy(tmp_path: Path) -> CommandPolicy:
    project = tmp_path / "project"
    artifact = project / "analysis" / "stata"
    run = artifact / "runs" / "one"
    (project / "data").mkdir(parents=True)
    run.mkdir(parents=True)
    figures = run / "figures"
    figures.mkdir()
    (project / "data" / "cohort.dta").touch()
    return CommandPolicy(
        project_root=project,
        artifact_root=artifact,
        run_root=run,
        figures_root=figures,
    )


@pytest.mark.security
def test_safe_project_read_and_run_owned_write_are_allowed(policy: CommandPolicy) -> None:
    report = policy.validate(
        'use "data/cohort.dta", clear\n'
        'save "$STATA_MCP_RUN_OUTPUTS/model.dta"\n'
        'graph export "$STATA_MCP_RUN_FIGURES/forest.png", replace\n'
    )

    assert report.allowed is True
    assert report.violations == ()


@pytest.mark.security
@pytest.mark.parametrize(
    ("source", "code"),
    [
        ("! rm -rf data", "SHELL_ESCAPE"),
        ("capture quietly shell rm file", "SHELL_ESCAPE"),
        ("ｓｈｅｌｌ rm file", "SHELL_ESCAPE"),  # noqa: RUF001 - confusable attack fixture
        ("#delimit ;\ndisplay 1; shell rm file;", "SHELL_ESCAPE"),
        ("ssc install outreg2", "PACKAGE_INSTALL"),
        ("net install package, from(https://example.org)", "PACKAGE_INSTALL"),
        ("python:\nimport os\nend", "EMBEDDED_RUNTIME"),
        ('erase "data/cohort.dta"', "DESTRUCTIVE_FILE_COMMAND"),
        ('do "unreviewed.do"', "EXTERNAL_CODE_EXECUTION"),
        ('cd ".."', "WORKING_DIRECTORY_CHANGE"),
        ('save "../source.dta", replace', "WRITE_PATH_DENIED"),
        ('save "/tmp/source.dta", replace', "WRITE_PATH_DENIED"),
        ('save "unscoped-output.dta"', "WRITE_PATH_DENIED"),
        ("`constructed_command' file", "DYNAMIC_COMMAND"),
        ('save "$UNTRUSTED/output.dta"', "UNRESOLVED_PATH_MACRO"),
        ('graph export "$STATA_MCP_RUN_OUTPUTS/plot.png"', "WRITE_PATH_DENIED"),
        ('save "$STATA_MCP_RUN_FIGURES/data.dta"', "WRITE_PATH_DENIED"),
    ],
)
def test_safe_policy_fails_closed_on_dangerous_stata(
    policy: CommandPolicy,
    source: str,
    code: str,
) -> None:
    report = policy.validate(source)

    assert report.allowed is False
    assert code in {violation.code for violation in report.violations}


@pytest.mark.security
@pytest.mark.parametrize("command", ["u", "us", "mer", "app", "joinb"])
def test_upstream_data_command_abbreviations_cannot_bypass_path_policy(
    policy: CommandPolicy,
    command: str,
) -> None:
    source = (
        f'{command} "/etc/passwd"' if command in {"u", "us"} else f'{command} using "/etc/passwd"'
    )

    report = policy.validate(source)

    assert report.allowed is False
    assert "READ_PATH_DENIED" in {violation.code for violation in report.violations}


@pytest.mark.security
def test_upstream_unbalanced_quote_fails_closed(policy: CommandPolicy) -> None:
    report = policy.validate('display "unterminated')

    assert report.allowed is False
    assert "PARSE_ERROR" in {violation.code for violation in report.violations}


@pytest.mark.security
def test_comments_and_quoted_words_do_not_trigger_false_shell_detection(
    policy: CommandPolicy,
) -> None:
    report = policy.validate(
        "* shell rm file\n"
        "// ssc install package\n"
        'display "shell and ssc are words"\n'
        "/* erase data */\n"
    )

    assert report.allowed is True


@pytest.mark.security
def test_privileged_operations_require_policy_flag_and_explicit_approval() -> None:
    with pytest.raises(PermissionError, match="disabled"):
        authorize_privileged_operation(
            PrivilegedOperation.PACKAGE_INSTALL,
            policy_enabled=False,
            explicitly_approved=True,
        )
    with pytest.raises(PermissionError, match="explicit"):
        authorize_privileged_operation(
            PrivilegedOperation.PACKAGE_INSTALL,
            policy_enabled=True,
            explicitly_approved=False,
        )
    assert (
        authorize_privileged_operation(
            PrivilegedOperation.PACKAGE_INSTALL,
            policy_enabled=True,
            explicitly_approved=True,
        )
        is PrivilegedOperation.PACKAGE_INSTALL
    )


@pytest.mark.security
@pytest.mark.asyncio
async def test_public_run_prepare_rejects_policy_violation_before_creating_run(
    tmp_path: Path,
) -> None:
    server = create_server(
        process_working_directory=tmp_path,
        stata_command=(sys.executable, str(FAKE_STATA)),
    )
    initialized = structured(
        await server.call_tool("project_init", {"artifact_dir": "analysis/stata"})
    )

    rejected = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": "unsafe-shell-check",
                "dofile_content": "capture shell env",
                "intent": "Simple command check",
            },
        )
    )

    assert rejected["error"]["code"] == "COMMAND_POLICY_VIOLATION"
    assert not (Path(initialized["data"]["artifact_root"]) / "runs").exists()


@pytest.mark.security
@pytest.mark.asyncio
async def test_security_policy_precedes_managed_analysis_plan_gate(tmp_path: Path) -> None:
    server = create_server(process_working_directory=tmp_path)
    initialized = structured(
        await server.call_tool("project_init", {"artifact_dir": "analysis/stata"})
    )

    rejected = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": "unsafe-managed-output",
                "dofile_content": 'save "/tmp/stolen.dta", replace',
                "intent": "Create a derived analysis dataset",
            },
        )
    )

    assert rejected["error"]["code"] == "COMMAND_POLICY_VIOLATION"
    assert not (Path(initialized["data"]["artifact_root"]) / "runs").exists()


@pytest.mark.security
@pytest.mark.asyncio
async def test_run_name_metacharacters_cannot_inject_code_or_paths(tmp_path: Path) -> None:
    server = create_server(process_working_directory=tmp_path)
    initialized = structured(
        await server.call_tool("project_init", {"artifact_dir": "analysis/stata"})
    )

    prepared = structured(
        await server.call_tool(
            "run_prepare",
            {
                "run_name": 'quality-check"; ! shell ../escape',
                "dofile_content": "display 1",
                "intent": "Simple naming boundary check",
            },
        )
    )

    run_directory = Path(prepared["run"]["artifact_dir"])
    assert prepared["ok"] is True
    assert run_directory.is_relative_to(Path(initialized["data"]["artifact_root"]))
    assert all(character not in run_directory.name for character in ('"', ";", "!", "/"))
    assert not (tmp_path / "escape").exists()
