"""Uniform public MCP response models and stable tool failures."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ContractModel(BaseModel):
    """Strict base for versioned MCP response structures."""

    model_config = ConfigDict(extra="forbid")


class ErrorDetail(ContractModel):
    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]*$")
    message: str
    details: dict[str, Any] | None = None


class RunSummary(ContractModel):
    run_id: str
    status: str
    artifact_dir: str


class ToolEnvelope(ContractModel):
    ok: bool
    data: dict[str, Any] | None = None
    warnings: list[str] = Field(default_factory=list)
    run: RunSummary | None = None
    error: ErrorDetail | None = None


class ToolFailure(RuntimeError):
    """Expected public failure whose code and message form the API contract."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


def success(
    data: dict[str, Any] | None = None,
    *,
    warnings: list[str] | None = None,
    run: RunSummary | None = None,
) -> ToolEnvelope:
    return ToolEnvelope(ok=True, data=data or {}, warnings=warnings or [], run=run)


def failure(
    code: str,
    message: str,
    *,
    details: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
) -> ToolEnvelope:
    return ToolEnvelope(
        ok=False,
        warnings=warnings or [],
        error=ErrorDetail(code=code, message=message, details=details),
    )
