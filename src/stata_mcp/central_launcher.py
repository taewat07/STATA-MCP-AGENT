"""One-release compatibility alias for the former central launcher."""

from __future__ import annotations

import sys


def main() -> None:
    """Warn and delegate to the project-local CLI without modifying routing."""
    print(
        "stata-mcp-central is deprecated; use 'stata-mcp project init --artifact-dir "
        "<relative-path>' once, then run 'stata-mcp server'.",
        file=sys.stderr,
    )
    from .cli import main as cli_main

    cli_main()


if __name__ == "__main__":
    main()
