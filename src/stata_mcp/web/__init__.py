"""Loopback-only human interface for the canonical STATA-MCP runtime."""

from .app import create_dashboard_app
from .auth import TokenAuthority
from .server import DashboardConfig, serve_dashboard

__all__ = ["DashboardConfig", "TokenAuthority", "create_dashboard_app", "serve_dashboard"]
