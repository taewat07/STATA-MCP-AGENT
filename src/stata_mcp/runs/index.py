"""Deterministic human-readable project run index."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from urllib.parse import quote

from filelock import FileLock

from .model import RunRecord

INDEX_LOCK_TIMEOUT_SECONDS = 10


def _relative_run_directory(record: RunRecord) -> Path:
    return (
        Path("runs")
        / f"{record.created_at:%Y}"
        / f"{record.created_at:%m}"
        / f"{record.created_at:%d}"
        / record.stem
    )


def _link(label: str, path: Path) -> str:
    return f"[{label}]({quote(path.as_posix(), safe='/')})"


def render_runs_index(records: list[RunRecord]) -> str:
    """Render newest-first run history using only relative artifact links."""
    ordered = sorted(records, key=lambda record: (record.created_at, record.run_id), reverse=True)
    by_id = {record.run_id: record for record in records}
    lines = [
        "# Stata MCP Runs",
        "",
        "Project-local immutable run history. Newest runs appear first.",
        "",
        "| Created | Run | Status | Do-file | Logs | Parent |",
        "|---|---|---|---|---|---|",
    ]
    for record in ordered:
        directory = _relative_run_directory(record)
        dofile = _link("do", directory / f"{record.stem}.do")
        logs = " · ".join(
            (
                _link("log", directory / f"{record.stem}.log"),
                _link("smcl", directory / f"{record.stem}.smcl"),
            )
        )
        parent = "—"
        if record.parent_run_id is not None:
            parent_record = by_id.get(record.parent_run_id)
            if parent_record is None:
                parent = f"`{record.parent_run_id}`"
            else:
                parent_directory = _relative_run_directory(parent_record)
                parent = _link(
                    parent_record.run_name,
                    parent_directory / f"{parent_record.stem}.do",
                )
        lines.append(
            f"| {record.created_at:%Y-%m-%d %H:%M:%S %z} | {record.run_name} | "
            f"{record.status.value} | {dofile} | {logs} | {parent} |"
        )
    return "\n".join(lines) + "\n"


def write_runs_index(artifact_root: Path, records: list[RunRecord]) -> Path:
    """Atomically replace the generated project run index."""
    canonical_root = artifact_root.resolve(strict=True)
    target = canonical_root / "RUNS.md"
    control_directory = canonical_root / ".stata-mcp"
    control_directory.mkdir(mode=0o700, exist_ok=True)
    lock = FileLock(
        control_directory / "runs-index.lock",
        timeout=INDEX_LOCK_TIMEOUT_SECONDS,
    )
    with lock:
        descriptor, temporary_name = tempfile.mkstemp(
            dir=canonical_root,
            prefix=".RUNS.md.tmp-",
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
                handle.write(render_runs_index(records))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
    return target
