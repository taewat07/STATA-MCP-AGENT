from __future__ import annotations

import importlib
import sys
from types import ModuleType
from typing import Any

import pytest

import stata_mcp


def test_public_version_matches_distribution_version() -> None:
    assert stata_mcp.__version__ == "0.1.0"


def test_default_server_is_registered_once(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_module = ModuleType("stata_mcp.mcp_servers")
    fake_server = object()
    registrations: list[tuple[object, str]] = []

    def register_tools(server: object, profile: str) -> None:
        registrations.append((server, profile))

    fake_module.register_tools = register_tools  # type: ignore[attr-defined]
    fake_module.stata_mcp = fake_server  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "stata_mcp.mcp_servers", fake_module)
    monkeypatch.setattr(stata_mcp, "_default_server_cache", None)

    assert stata_mcp._get_default_server() is fake_server
    assert stata_mcp._get_default_server() is fake_server
    assert registrations == [(fake_server, "all")]


def test_default_server_wraps_internal_attribute_error(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_module = ModuleType("stata_mcp.mcp_servers")
    fake_module.stata_mcp = object()  # type: ignore[attr-defined]

    def register_tools(server: object, profile: str) -> None:
        del server, profile
        raise AttributeError("broken registration")

    fake_module.register_tools = register_tools  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "stata_mcp.mcp_servers", fake_module)
    monkeypatch.setattr(stata_mcp, "_default_server_cache", None)

    with pytest.raises(RuntimeError, match="Failed to initialize"):
        stata_mcp._get_default_server()


def test_lazy_public_attributes(monkeypatch: pytest.MonkeyPatch) -> None:
    sentinel = object()
    fake_cli = ModuleType("stata_mcp.cli")
    fake_cli.main = sentinel  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "stata_mcp.cli", fake_cli)
    monkeypatch.setattr(stata_mcp, "_get_default_server", lambda: sentinel)

    assert stata_mcp.__getattr__("stata_mcp") is sentinel
    assert stata_mcp.__getattr__("main") is sentinel
    with pytest.raises(AttributeError, match="has no attribute 'missing'"):
        stata_mcp.__getattr__("missing")


def test_source_checkout_uses_fallback_version(monkeypatch: pytest.MonkeyPatch) -> None:
    metadata = importlib.import_module("importlib.metadata")
    real_version = metadata.version

    def missing_distribution(name: str) -> Any:
        del name
        raise metadata.PackageNotFoundError

    monkeypatch.setattr(metadata, "version", missing_distribution)
    reloaded = importlib.reload(stata_mcp)
    assert reloaded.__version__ == "0.0.0"

    monkeypatch.setattr(metadata, "version", real_version)
    importlib.reload(stata_mcp)
