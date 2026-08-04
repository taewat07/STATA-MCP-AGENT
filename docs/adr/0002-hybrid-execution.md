# ADR 0002: Hybrid execution with batch authority

Status: accepted — 2026-08-04

## Context

Clean batch runs maximize reproducibility but are slower for exploration. Persistent sessions improve feedback but retain hidden state and cannot independently prove a clean result.

## Decision

Support isolated optional official PyStata sessions for exploration and canonical subprocess batch runs for reproducible evidence. Session output is always labeled non-reproducible. Promotion replays recorded commands in a clean batch process and compares declared structured results before creating a reproducible terminal run.

## Consequences

Users gain fast exploration without weakening provenance. Session managers require isolation, cancellation, idle cleanup, and bounded history. Promotion may fail when hidden state or nondeterminism changes results; that failure is evidence, not an error to suppress. Batch behavior and MCP contracts remain stable when PyStata is unavailable.
