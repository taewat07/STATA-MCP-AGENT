# Configuration

## Project manifest

Run initialization from the real project root:

```console
stata-mcp project init --artifact-dir "analysis/stata" --name "Readable study name"
```

This atomically creates `.stata-mcp.toml` and the selected relative artifact directory. Initialization refuses an existing manifest. `artifact_dir` cannot be absolute, contain `..`, start with `~`, use a drive path, or escape through a symlink.

```toml
schema_version = 1
project_id = "018f0000-0000-7000-8000-000000000000"
project_name = "Readable study name"
artifact_dir = "analysis/stata"
created_at = "2026-08-04T09:00:00+07:00"

[stata]
edition = "auto"
minimum_version = 17

[execution]
backend = "batch"
timeout_seconds = 600
max_parallel_runs = 1

[security]
profile = "safe"
allow_package_install = false
allow_shell = false
```

Unknown fields fail validation. Current production contract supports batch as canonical backend and safe security profile only. `allow_package_install` and `allow_shell` remain false for ordinary execution.

## Stata discovery

Discovery checks `STATA_CLI`, executable search path, then platform-standard locations. `stata-mcp doctor` reports the chosen executable, version evidence, client entries, and installed skills. Keep credentials out of configuration and use the operating system's normal license mechanism.

## Dashboard

```console
stata-mcp dashboard --project . --port 8765 --token-ttl-minutes 30
```

Host is deliberately not configurable: it is always `127.0.0.1`. Port range is 1–65535; token lifetime is 1–480 minutes. Tokens live only in server memory and are printed once for the current local user.
