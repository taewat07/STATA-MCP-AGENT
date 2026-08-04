from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

from stata_mcp.mcp.server import COMPATIBILITY_ALIASES, create_server

FAKE_STATA = Path(__file__).parents[1] / "fixtures" / "fake_stata.py"


def structured(result: object) -> dict[str, object]:
    assert isinstance(result, tuple)
    payload = result[1]
    assert isinstance(payload, dict)
    return payload


@pytest.mark.contract
@pytest.mark.asyncio
async def test_removed_directory_alias_never_creates_arbitrary_path(tmp_path: Path) -> None:
    server = create_server(process_working_directory=tmp_path)
    target = tmp_path / "stata-mcp-folder"

    raw_result = await server.call_tool("mk_dir", {"path": str(target)})
    assert isinstance(raw_result, tuple)
    result = raw_result[1]
    assert isinstance(result, dict)

    assert COMPATIBILITY_ALIASES["mk_dir"] == "project_init"
    assert result["error"]["code"] == "TOOL_REMOVED"
    assert not target.exists()


@pytest.mark.contract
@pytest.mark.asyncio
async def test_legacy_aliases_delegate_to_managed_project_contract(tmp_path: Path) -> None:
    pd.DataFrame({"value": [1, 2]}).to_csv(tmp_path / "sample.csv", index=False)
    source = tmp_path / "legacy.do"
    source.write_text("* FAKE:SUCCESS\ndisplay 1\n", encoding="utf-8")
    server = create_server(
        process_working_directory=tmp_path,
        stata_command=(sys.executable, str(FAKE_STATA)),
    )
    structured(await server.call_tool("project_init", {"artifact_dir": "analysis/stata"}))
    plan = structured(
        await server.call_tool(
            "plan_prepare",
            {
                "draft": {
                    "analysis_type": "descriptive",
                    "objective": "Verify legacy compatibility aliases.",
                    "population": "Synthetic contract-test observations.",
                    "outcome": "Deterministic displayed values.",
                    "variable_mapping": "Synthetic value field.",
                    "missing_data_strategy": "No missing values.",
                    "reporting_requirements": "Confirm generated artifacts.",
                    "privacy_limitations": "No patient data.",
                }
            },
        )
    )
    structured(
        await server.call_tool(
            "plan_approve",
            {
                "plan_id": plan["data"]["plan_id"],
                "approved_by": "contract-test",
                "expected_plan_sha256": plan["data"]["content_sha256"],
                "approval_statement": "I approve this analysis plan",
            },
        )
    )

    executed = structured(
        await server.call_tool(
            "stata_do",
            {"dofile_path": "legacy.do", "run_name": "legacy-execution-check"},
        )
    )
    written = structured(
        await server.call_tool(
            "write_dofile",
            {"content": "* FAKE:SUCCESS\ndisplay 2", "run_name": "legacy-write-check"},
        )
    )
    written_execution = structured(
        await server.call_tool("run_execute", {"run_id": written["run"]["run_id"]})
    )
    revised = structured(
        await server.call_tool(
            "append_dofile",
            {
                "original_dofile_path": written["data"]["dofile"],
                "content": "display 3",
                "run_name": "legacy-revision-check",
                "plan_id": plan["data"]["plan_id"],
                "plan_scope": plan["data"]["scope"],
            },
        )
    )
    data = structured(await server.call_tool("get_data_info", {"data_path": "sample.csv"}))
    log = structured(await server.call_tool("read_log", {"file_path": executed["data"]["log"]}))
    dofile = structured(
        await server.call_tool("read_file", {"file_path": revised["data"]["dofile"]})
    )
    help_result = structured(await server.call_tool("help", {"command": "display"}))

    assert executed["run"]["status"] == "completed"
    assert written_execution["run"]["status"] == "completed"
    assert revised["run"]["status"] == "prepared"
    assert data["data"]["rows"] == 2
    assert "completed" in log["data"]["content"]
    assert "display 3" in dofile["data"]["content"]
    assert help_result["ok"] is True


@pytest.mark.contract
@pytest.mark.asyncio
async def test_load_figure_alias_returns_bounded_base64(tmp_path: Path) -> None:
    server = create_server(process_working_directory=tmp_path)
    initialized = structured(
        await server.call_tool("project_init", {"artifact_dir": "analysis/stata"})
    )
    figure = Path(initialized["data"]["artifact_root"]) / "preview.png"
    figure.write_bytes(b"\x89PNG\r\n\x1a\n")

    loaded = structured(await server.call_tool("load_figure", {"figure_path": str(figure)}))

    assert loaded["data"]["encoding"] == "base64"
    assert loaded["data"]["media_type"] == "image/png"
