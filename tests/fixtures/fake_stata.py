"""Deterministic subprocess used to test the batch backend without Stata."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path


def main() -> int:
    dofile = Path(sys.argv[-1])
    source = dofile.read_text(encoding="utf-8")
    if "FAKE:SPAWN_CHILD" in source:
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
        )
        Path(os.environ["STATA_MCP_CHILD_PID_PATH"]).write_text(
            str(child.pid),
            encoding="utf-8",
        )
        time.sleep(30)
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
        if "FAKE:STRUCTURED_RESULTS" in source:
            content += (
                'STATA_MCP_RESULT {"namespace":"r","name":"N","type":"scalar",'
                '"value":74}\n'
                'STATA_MCP_RESULT {"namespace":"e","name":"cmd","type":"macro",'
                '"value":"regress"}\n'
                'STATA_MCP_RESULT {"namespace":"e","name":"b","type":"matrix",'
                '"value":[[-0.25,1.5]],"row_names":["outcome"],'
                '"column_names":["age","_cons"]}\n'
            )
        secret = re.search(r"FAKE:LOG_SECRET=([^\s]+)", source)
        if secret:
            content += f"token={secret.group(1)}\n"
        log_path.write_text(content, encoding="utf-8")
    if "FAKE:MALFORMED_SMCL" in source:
        smcl_path.write_text("{txt unclosed", encoding="utf-8")
    elif "FAKE:NO_SMCL" not in source:
        smcl_path.write_text("{txt}fake stata execution", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
