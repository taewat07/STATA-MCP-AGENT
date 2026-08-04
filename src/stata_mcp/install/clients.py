"""Supported MCP client configuration contracts."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal


@dataclass(frozen=True)
class ClientSpec:
    """One client config plus its global Agent Skills directory."""

    name: str
    config_path: Path
    config_format: Literal["json", "toml"]
    server_key_path: tuple[str, ...]
    skills_root: Path


def default_client_specs(home: Path, platform: str) -> tuple[ClientSpec, ...]:
    """Return deterministic user-level targets without embedding a username."""
    specs = [
        ClientSpec(
            "codex", home / ".codex/config.toml", "toml", ("mcp_servers",), home / ".codex/skills"
        ),
        ClientSpec(
            "claude-code", home / ".claude.json", "json", ("mcpServers",), home / ".claude/skills"
        ),
        ClientSpec(
            "gemini",
            home / ".gemini/settings.json",
            "json",
            ("mcpServers",),
            home / ".gemini/skills",
        ),
        ClientSpec(
            "cursor", home / ".cursor/mcp.json", "json", ("mcpServers",), home / ".cursor/skills"
        ),
    ]
    if platform == "darwin":
        specs.append(
            ClientSpec(
                "claude-desktop",
                home / "Library/Application Support/Claude/claude_desktop_config.json",
                "json",
                ("mcpServers",),
                home / ".claude/skills",
            )
        )
    elif platform == "win32":
        specs.append(
            ClientSpec(
                "claude-desktop",
                home / "AppData/Roaming/Claude/claude_desktop_config.json",
                "json",
                ("mcpServers",),
                home / ".claude/skills",
            )
        )
    return tuple(specs)
