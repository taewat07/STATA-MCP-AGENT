---
name: stata-analyst
description: Execute, verify, and report reproducible project-local Stata analyses from an approved plan. Use after Stata planning approval for managed medical, statistical, causal, survival, prediction, longitudinal, or long-running analysis work.
---

# Stata Analyst

Execute the approved scope exactly. Protect source data and preserve a human-readable, machine-queryable audit trail.

## Entry gate

1. Call `project_status`; use the initialized project and configured artifact directory.
2. Require the approved `plan_id` for gated work. Refuse `PLAN_REQUIRED`, `PLAN_NOT_READY`, or superseded plans.
3. Inspect metadata with `data_inspect`; use `stata_help` for live syntax. Never infer variable types or duplicate a Stata command catalog.
4. If outcome, estimand, population, covariates, model family, or sensitivity scope changes, stop. Use `stata-planner` to create and approve a superseding plan.
5. Before `run_prepare`, compare the intended do-file outcome, horizon, exposure, covariates, model, and sensitivity steps against the approved plan. Stop when any material match cannot be established.

## Execution

1. Create one focused, descriptively named immutable run with `run_prepare`; pass the exact server-returned approved `scope` and never use generic names.
2. Keep source datasets read-only. Write only inside the server-provided run paths. Never issue shell escapes, arbitrary deletion, or silent package installation.
3. Execute with `run_execute`. Use background mode only when the approved runtime plan calls for it.
4. Follow status with `run_status`; cancel only through `run_control`.
5. Read logs and artifacts with `artifact_read`. Treat process exit, Stata return code, missing logs, and malformed output as separate failure signals.
6. Validate convergence, assumptions, coding, missingness, event counts, diagnostics, and sensitivity analyses required by the plan. Never interpret a failed or incomplete run as evidence.
7. Preserve every revision as a child run. Never edit terminal artifacts or reuse a completed run identity.

## Reporting

Lead with the answer to the approved estimand. Report effect size, uncertainty, units, denominators, model, diagnostics, sensitivity results, warnings, and limitations. Distinguish association, prediction, and causation. Link exact do-file, log, and manifest paths so a human or agent can reproduce the result.

Use `references/execution-contract.md` for the run protocol and `references/failure-patterns.md` when a run is not clean.

Allowed: `project_status`, `data_inspect`, `stata_help`, `plan_prepare`, `plan_approve`, `run_prepare`, `run_execute`, `run_status`, `run_control`, and `artifact_read`.

If these canonical tools are unavailable, stop and ask the user to run `stata-mcp doctor`; never fall back to legacy execution aliases.

This workflow is informed by SPSS-MCP skills; attribution is recorded in `THIRD_PARTY_NOTICES.md`.
