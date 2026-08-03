"""Project-local locks for atomic run artifact finalization."""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from filelock import FileLock, Timeout

LOCK_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,99}$")


class ArtifactLockError(RuntimeError):
    """An artifact finalization lock is invalid or unavailable."""


@contextmanager
def artifact_finalization_lock(
    artifact_root: Path,
    lock_key: str,
    *,
    timeout: float,
) -> Iterator[None]:
    """Serialize finalization for one run using a lock inside its project."""
    if LOCK_KEY_RE.fullmatch(lock_key) is None:
        raise ArtifactLockError("artifact lock key contains unsafe characters")
    canonical_root = artifact_root.resolve(strict=True)
    control_directory = canonical_root / ".stata-mcp"
    if control_directory.exists() and not control_directory.resolve(strict=True).is_relative_to(
        canonical_root
    ):
        raise ArtifactLockError("artifact lock directory escapes the project artifact root")
    locks_directory = control_directory / "locks"
    locks_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not locks_directory.resolve(strict=True).is_relative_to(canonical_root):
        raise ArtifactLockError("artifact lock directory escapes the project artifact root")

    lock = FileLock(locks_directory / f"{lock_key}.lock", timeout=timeout)
    try:
        with lock:
            yield
    except Timeout as error:
        raise ArtifactLockError(f"timed out waiting for artifact lock {lock_key}") from error
