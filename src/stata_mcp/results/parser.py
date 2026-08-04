"""Parse the bounded NDJSON protocol emitted by the Stata result collector."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

PREFIX = "STATA_MCP_RESULT "
Namespace = Literal["r", "e", "s", "global"]
ValueType = Literal["scalar", "macro", "matrix"]
Scalar: TypeAlias = int | float
MatrixCell: TypeAlias = int | float | str


class _WireResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    namespace: Namespace
    name: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    type: ValueType
    value: Scalar | str | list[list[MatrixCell]]
    row_names: list[str] | None = None
    column_names: list[str] | None = None

    @model_validator(mode="after")
    def validate_value_shape(self) -> _WireResult:
        if self.type == "scalar":
            if isinstance(self.value, bool) or not isinstance(self.value, (int, float)):
                raise ValueError("scalar result requires a number")
            if self.row_names is not None or self.column_names is not None:
                raise ValueError("scalar result cannot have matrix labels")
        elif self.type == "macro":
            if not isinstance(self.value, str):
                raise ValueError("macro result requires text")
            if self.row_names is not None or self.column_names is not None:
                raise ValueError("macro result cannot have matrix labels")
        else:
            if not isinstance(self.value, list) or any(
                not isinstance(row, list) for row in self.value
            ):
                raise ValueError("matrix result requires rows")
            widths = {len(row) for row in self.value}
            if len(widths) > 1:
                raise ValueError("matrix rows must have equal widths")
            width = next(iter(widths), 0)
            if self.row_names is not None and len(self.row_names) != len(self.value):
                raise ValueError("matrix row labels do not match row count")
            if self.column_names is not None and len(self.column_names) != width:
                raise ValueError("matrix column labels do not match column count")
        return self


@dataclass(frozen=True)
class ResultValue:
    namespace: Namespace
    name: str
    type: ValueType
    value: Scalar | str | tuple[tuple[MatrixCell, ...], ...]
    row_names: tuple[str, ...] | None = None
    column_names: tuple[str, ...] | None = None


def validate_result_value(payload: Any) -> ResultValue:
    """Validate one decoded protocol object and freeze nested matrix values."""
    wire = _WireResult.model_validate(payload)
    value: Scalar | str | tuple[tuple[MatrixCell, ...], ...]
    if wire.type == "matrix":
        assert isinstance(wire.value, list)
        value = tuple(tuple(row) for row in wire.value)
    else:
        assert isinstance(wire.value, (int, float, str))
        value = wire.value
    return ResultValue(
        namespace=wire.namespace,
        name=wire.name,
        type=wire.type,
        value=value,
        row_names=None if wire.row_names is None else tuple(wire.row_names),
        column_names=None if wire.column_names is None else tuple(wire.column_names),
    )


@dataclass(frozen=True)
class ParsedResults:
    values: tuple[ResultValue, ...]
    warnings: tuple[str, ...] = ()


def parse_result_stream(content: str) -> ParsedResults:
    values: list[ResultValue] = []
    warnings: list[str] = []
    for line in content.splitlines():
        if not line.startswith(PREFIX):
            continue
        try:
            payload = json.loads(line.removeprefix(PREFIX))
            values.append(validate_result_value(payload))
        except (json.JSONDecodeError, TypeError, ValidationError):
            warnings.append("MALFORMED_STRUCTURED_RESULT")
    return ParsedResults(tuple(values), tuple(warnings))
