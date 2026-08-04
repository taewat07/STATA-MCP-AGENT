"""Validated, run-bound graph artifacts with bounded transport payloads."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from .model import RunRecord

GRAPH_MEDIA_TYPES = {
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".pdf": "application/pdf",
}
MAX_GRAPH_ARTIFACT_BYTES = 50 * 1024 * 1024
MAX_GRAPH_PAYLOAD_BYTES = 1024 * 1024
UNSAFE_SVG_RE = re.compile(
    rb"<(?:script|foreignObject)\b|\bon[a-z]+\s*=|javascript:|<!ENTITY",
    re.IGNORECASE,
)


class GraphArtifactError(ValueError):
    """A graph is unsafe, corrupt, unregistered, or outside its owning run."""


@dataclass(frozen=True)
class GraphArtifact:
    run_id: UUID
    relative_path: str
    path: Path
    media_type: str
    size: int
    sha256: str


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_graph_file(path: Path) -> str:
    """Validate supported graph format, signature, active SVG content, and size."""
    suffix = path.suffix.lower()
    try:
        media_type = GRAPH_MEDIA_TYPES[suffix]
    except KeyError as error:
        raise GraphArtifactError("graph format must be PNG, SVG, or PDF") from error
    size = path.stat().st_size
    if size < 1 or size > MAX_GRAPH_ARTIFACT_BYTES:
        raise GraphArtifactError("graph artifact exceeds the supported size boundary")
    content = path.read_bytes()
    if suffix == ".png" and not content.startswith(b"\x89PNG\r\n\x1a\n"):
        raise GraphArtifactError("PNG graph signature is invalid")
    if suffix == ".pdf" and not content.startswith(b"%PDF-"):
        raise GraphArtifactError("PDF graph signature is invalid")
    if suffix == ".svg":
        stripped = content.lstrip(b"\xef\xbb\xbf\t\r\n ")
        if b"<svg" not in stripped[:512].lower():
            raise GraphArtifactError("SVG graph root is invalid")
        if UNSAFE_SVG_RE.search(content):
            raise GraphArtifactError("SVG graph contains active content")
    return media_type


def _run_directory(artifact_root: Path, record: RunRecord) -> Path:
    return (
        artifact_root.resolve(strict=True)
        / "runs"
        / f"{record.created_at:%Y}"
        / f"{record.created_at:%m}"
        / f"{record.created_at:%d}"
        / record.stem
    )


def list_run_graphs(artifact_root: Path, record: RunRecord) -> tuple[GraphArtifact, ...]:
    """Load only manifest-registered graphs belonging to the supplied run identity."""
    run_directory = _run_directory(artifact_root, record)
    figures_directory = run_directory / "figures"
    manifest_path = run_directory / "manifest.json"
    if not (run_directory / ".immutable").is_file():
        raise GraphArtifactError("run is not finalized")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError) as error:
        raise GraphArtifactError("run manifest is unavailable or invalid") from error
    run_payload = manifest.get("run")
    if not isinstance(run_payload, dict) or run_payload.get("run_id") != str(record.run_id):
        raise GraphArtifactError("run manifest identity does not match graph owner")
    graphs: list[GraphArtifact] = []
    artifact_records = manifest.get("artifacts")
    if not isinstance(artifact_records, list):
        raise GraphArtifactError("run manifest artifact records are invalid")
    for item in artifact_records:
        if not isinstance(item, dict) or item.get("kind") != "graph":
            continue
        if item.get("run_id") != str(record.run_id):
            raise GraphArtifactError("graph manifest run identity does not match owner")
        relative_path = item.get("path")
        if not isinstance(relative_path, str):
            raise GraphArtifactError("graph manifest path is invalid")
        unresolved = run_directory / relative_path
        if unresolved.is_symlink():
            raise GraphArtifactError("graph cannot be a symbolic link")
        candidate = unresolved.resolve(strict=True)
        if not candidate.is_relative_to(figures_directory.resolve(strict=True)):
            raise GraphArtifactError("graph path escapes its owning run")
        media_type = validate_graph_file(candidate)
        size = candidate.stat().st_size
        digest = _sha256(candidate)
        if item.get("size") != size or item.get("sha256") != digest:
            raise GraphArtifactError("graph content differs from immutable manifest")
        graphs.append(
            GraphArtifact(
                run_id=record.run_id,
                relative_path=relative_path.removeprefix("figures/"),
                path=candidate,
                media_type=media_type,
                size=size,
                sha256=digest,
            )
        )
    return tuple(sorted(graphs, key=lambda graph: graph.relative_path))


def graph_payload(graph: GraphArtifact, *, max_bytes: int) -> dict[str, object]:
    """Encode one verified graph only when it fits the caller's bounded request."""
    if max_bytes < 1 or max_bytes > MAX_GRAPH_PAYLOAD_BYTES:
        raise ValueError("max_bytes is outside the bounded graph payload range")
    if graph.size > max_bytes:
        raise ValueError("graph exceeds the bounded payload limit")
    content = graph.path.read_bytes()
    if hashlib.sha256(content).hexdigest() != graph.sha256:
        raise GraphArtifactError("graph changed after manifest registration")
    return {
        "run_id": str(graph.run_id),
        "relative_path": graph.relative_path,
        "path": str(graph.path),
        "media_type": graph.media_type,
        "size": graph.size,
        "sha256": graph.sha256,
        "encoding": "base64",
        "content": base64.b64encode(content).decode("ascii"),
    }
