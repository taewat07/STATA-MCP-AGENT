"""Project configuration plus lazy compatibility access to legacy settings."""

from __future__ import annotations

from importlib import import_module
from typing import Any


def __getattr__(name: str) -> Any:
    """Load inherited configuration symbols only when requested."""
    legacy = import_module("stata_mcp.config.legacy")
    try:
        return getattr(legacy, name)
    except AttributeError as error:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from error
