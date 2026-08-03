"""Human-readable run naming and project metadata for the central adapter."""

from __future__ import annotations

import json
import re
import secrets
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

GENERIC_RUN_NAMES = {
    "analysis",
    "do-file",
    "dofile",
    "run",
    "stata",
    "stata-run",
    "test",
    "untitled",
}
RUN_STEM_RE = re.compile(
    r"^(?P<timestamp>\d{4}-\d{2}-\d{2}_\d{6})__(?P<slug>[a-z0-9][a-z0-9-]{2,59})__(?P<run_id>[a-f0-9]{8})$"
)
DATASET_RE = re.compile(
    r"(?im)^\s*(?:use|import\s+(?:delimited|excel)|merge[^\n]*?using|append\s+using)\s+[\"']?([^\"'\n,]+)"
)
RESULT_RE = re.compile(
    r"(?im)^\s*(?:save|export\s+\w+|graph\s+export)\s+[\"']?([^\"'\n,]+)"
)


def normalize_run_name(run_name: str) -> str:
    """Validate and normalize a descriptive run name to safe kebab-case."""
    if not isinstance(run_name, str):
        raise ValueError("run_name must be text")
    ascii_name = (
        unicodedata.normalize("NFKD", run_name)
        .encode("ascii", "ignore")
        .decode("ascii")
        .lower()
    )
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)[:60].rstrip("-")
    if len(slug) < 3:
        raise ValueError("run_name must contain at least three readable ASCII characters")
    if slug in GENERIC_RUN_NAMES:
        raise ValueError(
            "run_name must describe the task, for example descriptive-summary or cox-survival-model"
        )
    return slug


def create_run_stem(run_name: str, *, now: datetime | None = None, run_id: str | None = None) -> str:
    """Create a sortable, readable, collision-resistant run stem."""
    timestamp = now or datetime.now(ZoneInfo("Asia/Bangkok"))
    identifier = run_id or secrets.token_hex(4)
    if not re.fullmatch(r"[a-f0-9]{8}", identifier):
        raise ValueError("run_id must be eight lowercase hexadecimal characters")
    return f"{timestamp:%Y-%m-%d_%H%M%S}__{normalize_run_name(run_name)}__{identifier}"


def slug_from_stem(stem: str) -> str | None:
    match = RUN_STEM_RE.fullmatch(stem)
    return match.group("slug") if match else None


def extract_references(content: str) -> tuple[list[str], list[str]]:
    """Extract compact dataset and result references from Stata source."""
    datasets = list(dict.fromkeys(item.strip() for item in DATASET_RE.findall(content)))[:8]
    results = list(dict.fromkeys(item.strip() for item in RESULT_RE.findall(content)))[:8]
    return datasets, results


def _metadata_dir(output_base_path: Path) -> Path:
    path = output_base_path / ".runs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def record_run(
    output_base_path: Path,
    stem: str,
    *,
    dofile_path: Path,
    status: str,
    log_paths: list[Path] | None = None,
    datasets: list[str] | None = None,
    results: list[str] | None = None,
    return_code: str = "",
    original_name: str = "",
) -> None:
    """Upsert per-run metadata and regenerate the human-readable run index."""
    metadata_path = _metadata_dir(output_base_path) / f"{stem}.json"
    current: dict[str, Any] = {}
    if metadata_path.exists():
        try:
            current = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            current = {}
    current.update(
        {
            "stem": stem,
            "run_name": slug_from_stem(stem) or stem,
            "dofile": str(dofile_path),
            "status": status,
            "logs": [str(path) for path in (log_paths or [])],
            "datasets": datasets if datasets is not None else current.get("datasets", []),
            "results": results if results is not None else current.get("results", []),
            "return_code": return_code,
            "original_name": original_name or current.get("original_name", ""),
            "updated_at": datetime.now(ZoneInfo("Asia/Bangkok")).isoformat(timespec="seconds"),
        }
    )
    temporary = metadata_path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(metadata_path)
    refresh_runs_index(output_base_path)


def _relative_link(path_text: str, output_base_path: Path) -> str:
    if not path_text:
        return ""
    path = Path(path_text)
    try:
        label = path.name
        return f"[{label}]({path.relative_to(output_base_path).as_posix()})"
    except ValueError:
        return f"`{path}`"


def refresh_runs_index(output_base_path: Path) -> None:
    """Regenerate RUNS.md from atomic per-run metadata documents."""
    rows: list[dict[str, Any]] = []
    for metadata_path in sorted(_metadata_dir(output_base_path).glob("*.json"), reverse=True):
        try:
            rows.append(json.loads(metadata_path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    lines = [
        "# Stata MCP Runs",
        "",
        "Generated automatically. Matching stems connect each do-file to its logs.",
        "",
        "| Run | Status | Do-file | Logs | Datasets | Results | Return code |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        logs = "<br>".join(_relative_link(item, output_base_path) for item in row.get("logs", []))
        datasets = "<br>".join(f"`{item}`" for item in row.get("datasets", []))
        results = "<br>".join(f"`{item}`" for item in row.get("results", []))
        lines.append(
            "| {run} | {status} | {dofile} | {logs} | {datasets} | {results} | {code} |".format(
                run=row.get("run_name", ""),
                status=row.get("status", ""),
                dofile=_relative_link(row.get("dofile", ""), output_base_path),
                logs=logs,
                datasets=datasets,
                results=results,
                code=row.get("return_code", ""),
            )
        )
    target = output_base_path / "RUNS.md"
    temporary = output_base_path / ".RUNS.md.tmp"
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    temporary.replace(target)
