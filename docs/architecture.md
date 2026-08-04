# Architecture

## One project, one authority

`.stata-mcp.toml` is the project identity and storage authority. The manifest points to one relative artifact root. A SQLite ledger under that root indexes immutable `RunRecord` snapshots; human-readable run directories remain the durable evidence. The global registry stores pointers and summaries only—never data, code, logs, results, or graphs.

```text
AI client ──stdio MCP──┐
                      ├── canonical tools ── run ledger ── run artifacts
Browser ──loopback────┤                         │
VS Code ──loopback────┘                         └── Stata batch/session backend
```

The dashboard and VS Code facade call the same preparation, execution, artifact, result, and graph functions as MCP. Human actions set `actor_type=human`; they do not create a second record format. VS Code is an HTTP client and never owns server lifecycle.

## Execution

Batch execution is the reproducibility authority. Each run launches Stata in a dedicated process group, records process and Stata return codes separately, supports bounded timeout and cancellation, then atomically finalizes artifacts. Terminal runs are sealed.

Persistent PyStata sessions support exploration. Session history is explicitly non-reproducible until promotion re-executes declared commands in a clean batch process and compares declared structured outputs. A mismatch cannot be promoted.

## Planning

The deterministic planning gate classifies material work. Metadata inspection and simple description remain available before approval. Medical, causal, survival, predictive, multivariable, longitudinal, data-mutating, background, and multi-stage work require a ready approved plan. The server enforces approval and scope hashes; skills improve interaction but are not the security boundary.

## Boundaries

Canonical path policy controls reads and writes. Command policy blocks shell escapes, destructive operations, external do-files, unmanaged output, and silent installation. The dashboard binds exactly to loopback with expiring in-memory credentials. See [security](security.md) and the architecture decisions for [project-local storage](adr/0001-project-local-storage.md) and [hybrid execution](adr/0002-hybrid-execution.md).
