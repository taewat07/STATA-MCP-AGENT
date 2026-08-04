"""Secure uvicorn launcher for the local human interface."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import uvicorn

from .app import create_dashboard_app
from .auth import TokenAuthority


@dataclass(frozen=True)
class DashboardConfig:
    host: str = "127.0.0.1"
    port: int = 8765
    token_ttl_minutes: int = 30

    def __post_init__(self) -> None:
        if self.host != "127.0.0.1":
            raise ValueError("dashboard must bind exclusively to 127.0.0.1")
        if not 1 <= self.port <= 65_535:
            raise ValueError("dashboard port must be between 1 and 65535")
        if not 1 <= self.token_ttl_minutes <= 480:
            raise ValueError("token TTL must be between 1 and 480 minutes")


def serve_dashboard(project_path: Path, config: DashboardConfig | None = None) -> None:
    settings = config or DashboardConfig()
    authority = TokenAuthority(ttl=timedelta(minutes=settings.token_ttl_minutes))
    token = authority.issue()
    print(f"Dashboard: http://{settings.host}:{settings.port}")
    print(f"Bearer token (expires {token.expires_at.isoformat()}): {token.value}")
    uvicorn.run(
        create_dashboard_app(project_path=project_path, authority=authority),
        host=settings.host,
        port=settings.port,
        access_log=False,
    )
