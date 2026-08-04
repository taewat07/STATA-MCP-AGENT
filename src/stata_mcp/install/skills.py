"""Locate the repository's canonical paired skill source."""

from pathlib import Path


def canonical_skills_source() -> Path:
    source = Path(__file__).resolve().parents[3] / "skills"
    if all((source / name / "SKILL.md").is_file() for name in ("stata-planner", "stata-analyst")):
        return source
    raise FileNotFoundError("canonical Stata skills are not bundled; reinstall stata-mcp")
