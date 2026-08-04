# ADR 0001: Project-local storage

Status: accepted — 2026-08-04

## Context

A forced central workspace separates logs and do-files from source data, creates naming collisions, obscures ownership, and makes agent output hard for humans to trace.

## Decision

Each project owns a `.stata-mcp.toml` with a user-selected relative `artifact_dir`. All plans, runs, outputs, figures, and ledger state live there. Startup is read-only and creates nothing. A global registry stores pointers and summaries only. Legacy central archives migrate copy-first into explicitly mapped initialized projects.

## Consequences

Moving a complete project preserves its analysis. Humans can navigate date/name/ID run trees without MCP. Tools must resolve and validate the manifest for every operation. Cross-project discovery cannot become an artifact store. This invariant outweighs convenience of one global output folder.
