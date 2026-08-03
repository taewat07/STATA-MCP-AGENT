from __future__ import annotations

from pathlib import Path

import pytest

from stata_mcp.execution.base import ExecutionRequest
from stata_mcp.execution.parser import parse_smcl, parse_stata_return_code


@pytest.mark.unit
def test_stata_return_code_is_parsed_separately_from_process_code() -> None:
    log = ". regress outcome exposure\nvariable exposure not found\nr(111);\n"

    assert parse_stata_return_code(log) == 111
    assert parse_stata_return_code("display \"r(198)\"\ncompleted\n") is None
    assert parse_stata_return_code("r(111);\nr(198);\n") == 198


@pytest.mark.unit
def test_valid_smcl_is_rendered_to_readable_text() -> None:
    parsed = parse_smcl("{smcl}\n{txt}Outcome {res}42{txt}\n")

    assert parsed.text == "Outcome 42\n"
    assert parsed.warnings == ()


@pytest.mark.unit
def test_malformed_smcl_returns_raw_text_with_warning() -> None:
    parsed = parse_smcl("{txt unclosed")

    assert parsed.text == "{txt unclosed"
    assert parsed.warnings == ("MALFORMED_SMCL",)


@pytest.mark.unit
def test_execution_request_rejects_empty_command_and_nonpositive_timeout() -> None:
    common = {
        "dofile": Path("analysis.do"),
        "working_directory": Path("."),
        "log_path": Path("analysis.log"),
        "smcl_path": Path("analysis.smcl"),
    }

    with pytest.raises(ValueError, match="command"):
        ExecutionRequest(command=(), timeout_seconds=1, **common)
    with pytest.raises(ValueError, match="positive"):
        ExecutionRequest(command=("stata",), timeout_seconds=0, **common)
