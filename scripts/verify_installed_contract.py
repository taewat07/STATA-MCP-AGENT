"""Smoke-test MCP discovery from an installed wheel, outside its source tree."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

EXPECTED = {
    "artifact_read",
    "data_inspect",
    "graph_get",
    "plan_approve",
    "plan_prepare",
    "project_init",
    "project_status",
    "results_get",
    "run_control",
    "run_execute",
    "run_prepare",
    "run_status",
    "stata_help",
}


async def verify() -> None:
    with tempfile.TemporaryDirectory() as directory:
        executable_name = "stata-mcp.exe" if sys.platform == "win32" else "stata-mcp"
        executable = Path(sys.executable).parent / executable_name
        parameters = StdioServerParameters(command=str(executable), args=["server"], cwd=directory)
        async with (
            stdio_client(parameters) as (reader, writer),
            ClientSession(reader, writer) as session,
        ):
            await session.initialize()
            tools = await session.list_tools()
        names = {tool.name for tool in tools.tools}
        missing = EXPECTED - names
        if missing:
            raise RuntimeError(f"installed wheel is missing canonical MCP tools: {sorted(missing)}")
        if list(Path(directory).iterdir()):
            raise RuntimeError("installed MCP startup created workspace artifacts")

        home = Path(directory) / "home"
        home.mkdir()
        environment = os.environ.copy()
        environment.update(
            {
                "HOME": str(home),
                "USERPROFILE": str(home),
                "XDG_CONFIG_HOME": str(home / ".config"),
                "XDG_DATA_HOME": str(home / ".local/share"),
                "STATA_CLI": sys.executable,
            }
        )
        install = subprocess.run(
            [str(executable), "install", "--all"],
            check=True,
            capture_output=True,
            text=True,
            env=environment,
        )
        install_payload = json.loads(install.stdout)
        if not install_payload.get("ok"):
            raise RuntimeError(f"installed-wheel installer failed: {install_payload}")

        doctor = subprocess.run(
            [str(executable), "doctor", "--json"],
            check=True,
            capture_output=True,
            text=True,
            env=environment,
        )
        doctor_payload = json.loads(doctor.stdout)
        if not doctor_payload.get("healthy"):
            raise RuntimeError(f"installed-wheel doctor failed: {doctor_payload}")

        for client_root in (home / ".codex/skills", home / ".claude/skills"):
            for skill_name in ("stata-planner", "stata-analyst"):
                if not (client_root / skill_name / "SKILL.md").is_file():
                    raise RuntimeError(
                        f"installed-wheel installer omitted {skill_name} from {client_root}"
                    )

    print("Installed-wheel MCP, installer, skills, and doctor contracts passed.")


if __name__ == "__main__":
    asyncio.run(verify())
