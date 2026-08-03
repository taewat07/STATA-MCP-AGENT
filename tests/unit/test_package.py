from __future__ import annotations

import stata_mcp


def test_public_version_matches_distribution_version() -> None:
    assert stata_mcp.__version__ == "0.1.0"

