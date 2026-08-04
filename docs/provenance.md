# Provenance contract

## Run identity

Each run has a UUIDv7 and readable stem:

```text
YYYY-MM-DD_HHMMSS__descriptive-run-name__8charid
```

The immutable `RunRecord` records schema version, run/project IDs, normalized name and stem, lifecycle status, actor type/client, intent snapshot, working directory, timestamps, parent and plan IDs, plan approval/scope hashes, source/executed do-file paths, and source SHA-256. Allowed lifecycle is `prepared → running → completed|failed|cancelled|interrupted`; terminal states cannot transition.

## Human-readable tree

```text
analysis/stata/
├── RUNS.md
├── plans/<plan-id>/
│   ├── analysis-plan.md
│   ├── analysis-plan.json
│   └── dataset-profile.json
├── runs/YYYY/MM/DD/<stem>/
│   ├── <stem>.do
│   ├── <stem>.log
│   ├── <stem>.smcl
│   ├── figures/
│   ├── outputs/
│   ├── manifest.json
│   └── .immutable
└── .stata-mcp/runs.sqlite3
```

The managed do-file sets `$STATA_MCP_PROJECT_ROOT`, `$STATA_MCP_RUN_OUTPUTS`, and `$STATA_MCP_RUN_FIGURES`. Outputs and figures outside their owning run are rejected.

## Manifest schema

`manifest.json` contains `schema_version`, the complete run snapshot under `run`, and `artifacts`. Each artifact entry records a run-relative path, byte size, and SHA-256. Graph entries additionally record `kind=graph` and the owning `run_id`. Structured results are parsed only from a finalized log whose size and hash match the manifest. Graph payloads are served only after signature, path, type, run binding, size, and hash validation.

SQLite is the concurrency-safe index, not a substitute for readable evidence. `RUNS.md` is a human index. The global registry may contain project ID, name, path, last-opened time, and last-run summary only.

## Revisions and sessions

A rerun creates a new UUID and may reference a terminal `parent_run_id`. Approved plans bind through content and scope hashes. Exploratory session commands remain non-reproducible; only clean batch promotion can create a reproducible run, and declared result mismatch is recorded as failure.
