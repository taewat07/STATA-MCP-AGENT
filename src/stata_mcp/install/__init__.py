"""Transactional installation for MCP client configuration and paired skills."""

from .clients import ClientSpec
from .manager import InstallManager, InstallResult

__all__ = ["ClientSpec", "InstallManager", "InstallResult"]
