"""Generated-source HTTP contract shared by dashboard and editor clients."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from stata_mcp.planning.model import AnalysisScope


class WebModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RunCreateRequest(WebModel):
    run_name: str = Field(min_length=1, max_length=120)
    dofile_content: str = Field(min_length=1, max_length=2_000_000)
    intent: str = Field(min_length=1, max_length=2_000)
    plan_id: str | None = None
    plan_scope: AnalysisScope | None = None
    managed_analysis: bool = False
    parent_run_id: str | None = None
    execute: bool = False
    background: bool = True
    timeout_seconds: float | None = Field(default=None, gt=0, le=86_400)


class DataPreviewRequest(WebModel):
    data_path: str = Field(min_length=1, max_length=4_096)
    variables: list[str] | None = None
    preview_rows: int = Field(default=10, ge=0, le=20)


class RunView(WebModel):
    run_id: str
    project_id: str
    run_name: str
    stem: str
    status: str
    actor_type: str
    actor_client: str
    intent_snapshot: str | None
    created_at: str
    started_at: str | None
    finished_at: str | None
    parent_run_id: str | None
    plan_id: str | None


class FileView(WebModel):
    relative_path: str
    size: int


class WebContract(WebModel):
    """Schema aggregator; runtime responses retain MCP ToolEnvelope shape."""

    create_run: RunCreateRequest
    data_preview: DataPreviewRequest
    run: RunView
    file: FileView
    envelope: dict[str, Any]


def shared_json_schema() -> dict[str, Any]:
    return WebContract.model_json_schema()
