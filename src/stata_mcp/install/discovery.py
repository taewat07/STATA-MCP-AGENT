"""Cross-platform Stata executable discovery."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def discover_stata(
    *, platform: str | None = None, environ: dict[str, str] | None = None
) -> Path | None:
    env = environ if environ is not None else dict(os.environ)
    configured = env.get("STATA_CLI")
    if configured and _executable(Path(configured)):
        return Path(configured).resolve()
    current = platform or sys.platform
    names = ("stata-mp", "stata-se", "stata", "StataMP", "StataSE")
    for name in names:
        found = shutil.which(name)
        if found and _executable(Path(found)):
            return Path(found).resolve()
    candidates: tuple[Path, ...] = ()
    if current == "darwin":
        candidates = tuple(Path("/Applications").glob("Stata*/Stata*.app/Contents/MacOS/Stata*"))
    elif current == "win32":
        roots = (
            Path(env.get("ProgramFiles", "C:/Program Files")),
            Path(env.get("ProgramFiles(x86)", "C:/Program Files (x86)")),
        )
        candidates = tuple(path for root in roots for path in root.glob("Stata*/Stata*.exe"))
    elif current.startswith("linux"):
        candidates = tuple(Path("/usr/local").glob("stata*/stata*"))
    valid = [path for path in candidates if _executable(path)]
    return max(valid, key=lambda path: path.name.casefold()).resolve() if valid else None


def _executable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)
