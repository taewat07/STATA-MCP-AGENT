"""Export the canonical Python HTTP schema for non-Python clients."""

from __future__ import annotations

import json
from pathlib import Path

from stata_mcp.web.models import shared_json_schema

TARGET = Path(__file__).parents[1] / "clients/vscode/schema/stata-mcp-web.schema.json"


def main() -> None:
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(
        json.dumps(shared_json_schema(), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
