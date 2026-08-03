"""Conservative parsing for Stata text logs and SMCL output."""

from __future__ import annotations

import re
from dataclasses import dataclass

RETURN_CODE_RE = re.compile(r"^\s*r\((\d+)\);\s*$", re.MULTILINE)
SMCL_DIRECTIVE_RE = re.compile(r"\{[^{}]*\}")


@dataclass(frozen=True)
class ParsedSmcl:
    """Human-readable rendering plus non-fatal parse warnings."""

    text: str
    warnings: tuple[str, ...] = ()


def parse_stata_return_code(log_content: str) -> int | None:
    """Return the final standalone Stata return code in a text log."""
    matches = RETURN_CODE_RE.findall(log_content)
    return int(matches[-1]) if matches else None


def parse_smcl(smcl_content: str) -> ParsedSmcl:
    """Remove balanced SMCL directives without inventing missing syntax."""
    if smcl_content.count("{") != smcl_content.count("}"):
        return ParsedSmcl(smcl_content, ("MALFORMED_SMCL",))
    rendered = SMCL_DIRECTIVE_RE.sub("", smcl_content)
    if "{" in rendered or "}" in rendered:
        return ParsedSmcl(smcl_content, ("MALFORMED_SMCL",))
    if rendered.startswith("\n"):
        rendered = rendered[1:]
    return ParsedSmcl(rendered)
