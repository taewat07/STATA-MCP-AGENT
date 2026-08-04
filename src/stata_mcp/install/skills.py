"""Locate the repository's canonical paired skill source."""

from pathlib import Path


def canonical_skills_source() -> Path:
    package_root = Path(__file__).resolve().parents[1]
    candidates = (package_root / "_skills", package_root.parents[1] / "skills")
    for source in candidates:
        if all(
            (source / name / "SKILL.md").is_file() for name in ("stata-planner", "stata-analyst")
        ):
            return source
    raise FileNotFoundError("canonical Stata skills are not bundled; reinstall stata-mcp")
