"""Read-only installation health report."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import tomlkit

from .clients import ClientSpec


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class DoctorReport:
    checks: tuple[Check, ...]

    @property
    def healthy(self) -> bool:
        return all(check.ok for check in self.checks)

    def to_dict(self) -> dict[str, object]:
        return {"healthy": self.healthy, "checks": [asdict(check) for check in self.checks]}


def run_install_doctor(
    clients: tuple[ClientSpec, ...], skills_source: Path, stata_cli: Path | None
) -> DoctorReport:
    checks = [Check("stata", stata_cli is not None, str(stata_cli or "not found"))]
    checks.append(
        Check(
            "bundled-skills",
            all(
                (skills_source / name / "SKILL.md").is_file()
                for name in ("stata-planner", "stata-analyst")
            ),
            str(skills_source),
        )
    )
    for client in clients:
        ok = False
        detail = str(client.config_path)
        try:
            if client.config_path.is_file():
                text = client.config_path.read_text(encoding="utf-8")
                payload = (
                    json.loads(text) if client.config_format == "json" else tomlkit.parse(text)
                )
                cursor = payload
                for key in client.server_key_path:
                    cursor = cursor[key]
                ok = "stata-mcp" in cursor
        except (OSError, KeyError, TypeError, json.JSONDecodeError, tomlkit.exceptions.ParseError):
            ok = False
        skills_ok = all(
            (client.skills_root / name / "SKILL.md").is_file()
            for name in ("stata-planner", "stata-analyst")
        )
        checks.append(Check(f"client:{client.name}", ok and skills_ok, detail))
    return DoctorReport(tuple(checks))
