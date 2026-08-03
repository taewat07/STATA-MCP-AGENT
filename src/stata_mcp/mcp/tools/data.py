"""Bounded metadata-first dataset inspection within one project."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from stata_mcp.security.paths import PathCapability, PathPolicyError, authorize_path

from ..schemas import ToolEnvelope, ToolFailure, success
from ._runtime import MCPRuntime
from .execution import _context

SUPPORTED_SUFFIXES = {".csv", ".tsv", ".psv", ".dta", ".xlsx", ".xls", ".sav", ".zsav"}


def _load_data(path: Path) -> tuple[pd.DataFrame, dict[str, str]]:
    suffix = path.suffix.lower()
    labels: dict[str, str] = {}
    if suffix == ".dta":
        with pd.io.stata.StataReader(path) as reader:
            labels = reader.variable_labels()
        return pd.read_stata(path, convert_categoricals=False), labels
    if suffix == ".csv":
        return pd.read_csv(path), labels
    if suffix == ".tsv":
        return pd.read_csv(path, sep="\t"), labels
    if suffix == ".psv":
        return pd.read_csv(path, sep="|"), labels
    if suffix in {".xlsx", ".xls"}:
        return pd.read_excel(path), labels
    if suffix in {".sav", ".zsav"}:
        return pd.read_spss(path), labels
    raise ToolFailure(
        "DATA_FORMAT_UNSUPPORTED",
        f"Supported dataset formats: {', '.join(sorted(SUPPORTED_SUFFIXES))}.",
    )


def data_inspect(
    runtime: MCPRuntime,
    data_path: str,
    variables: list[str] | None = None,
    preview_rows: int = 0,
    project_path: str | None = None,
) -> ToolEnvelope:
    if preview_rows < 0 or preview_rows > 20:
        raise ToolFailure("INVALID_ARGUMENT", "preview_rows must be between 0 and 20.")
    root, artifact_root, _ = _context(runtime, project_path)
    try:
        resolved = authorize_path(
            data_path,
            capability=PathCapability.PROJECT_READ,
            project_root=root,
            artifact_root=artifact_root,
            must_exist=True,
        )
    except PathPolicyError as error:
        code = "DATA_NOT_FOUND" if error.code == "PATH_NOT_FOUND" else "PATH_OUTSIDE_PROJECT"
        raise ToolFailure(code, "Dataset must be an existing file inside the project.") from error
    if not resolved.is_file():
        raise ToolFailure("PATH_OUTSIDE_PROJECT", "Dataset must be a file inside the project.")
    if resolved.suffix.lower() not in SUPPORTED_SUFFIXES:
        raise ToolFailure("DATA_FORMAT_UNSUPPORTED", "Dataset format is not supported.")
    frame, labels = _load_data(resolved)
    selected = variables or [str(column) for column in frame.columns]
    unknown = sorted(set(selected) - {str(column) for column in frame.columns})
    if unknown:
        raise ToolFailure(
            "VARIABLE_NOT_FOUND",
            "One or more requested variables do not exist.",
            details={"variables": unknown},
        )
    subset = frame[selected]
    columns = [
        {
            "name": name,
            "dtype": str(subset[name].dtype),
            "label": labels.get(name, ""),
            "non_missing": int(subset[name].notna().sum()),
            "missing": int(subset[name].isna().sum()),
            "unique": int(subset[name].nunique(dropna=True)),
        }
        for name in selected
    ]
    preview: list[dict[str, object]] = []
    if preview_rows:
        preview = json.loads(subset.head(preview_rows).to_json(orient="records", date_format="iso"))
    warnings = (
        ["Preview rows may contain sensitive data; request them only when necessary."]
        if preview_rows
        else []
    )
    return success(
        {
            "path": str(resolved),
            "rows": len(frame.index),
            "columns": columns,
            "preview": preview,
        },
        warnings=warnings,
    )
