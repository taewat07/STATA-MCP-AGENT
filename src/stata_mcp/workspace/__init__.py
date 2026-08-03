"""Project-local workspace discovery and initialization."""

from .discovery import DiscoverySource, ProjectLocation, discover_project
from .manifest import (
    InitializedProject,
    ProjectNotInitializedError,
    initialize_project,
    require_project_manifest,
)

__all__ = [
    "DiscoverySource",
    "InitializedProject",
    "ProjectLocation",
    "ProjectNotInitializedError",
    "discover_project",
    "initialize_project",
    "require_project_manifest",
]
