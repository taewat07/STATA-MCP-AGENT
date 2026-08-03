"""Deterministic subprocess used to test the batch backend without Stata."""

from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path


def main() -> int:
    dofile = Path(sys.argv[-1])
    source = dofile.read_text(encoding="utf-8")
    sleep_match = re.search(r"FAKE:SLEEP=([0-9.]+)", source)
    if sleep_match:
        time.sleep(float(sleep_match.group(1)))
    exit_match = re.search(r"FAKE:PROCESS_EXIT=(\d+)", source)
    if exit_match:
        return int(exit_match.group(1))

    log_path = Path(os.environ["STATA_MCP_LOG_PATH"])
    smcl_path = Path(os.environ["STATA_MCP_SMCL_PATH"])
    if "FAKE:NO_LOG" not in source:
        stata_error = re.search(r"FAKE:STATA_ERROR=(\d+)", source)
        content = ". fake stata execution\n"
        if stata_error:
            content += f"r({stata_error.group(1)});\n"
        else:
            content += "completed\n"
        log_path.write_text(content, encoding="utf-8")
    if "FAKE:MALFORMED_SMCL" in source:
        smcl_path.write_text("{txt unclosed", encoding="utf-8")
    elif "FAKE:NO_SMCL" not in source:
        smcl_path.write_text("{txt}fake stata execution", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
