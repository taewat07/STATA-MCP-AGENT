"""Stable project-local MCP contract."""

from typing import Any


def create_server(*args: Any, **kwargs: Any) -> Any:
    """Load the server lazily so domain modules do not trigger the MCP runtime."""
    from .server import create_server as implementation

    return implementation(*args, **kwargs)


__all__ = ["create_server"]
