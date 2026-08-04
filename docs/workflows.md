# Human and agent workflows

## Human workflow

1. Enter the original research project and initialize it once.
2. Put source datasets inside the project; choose a readable artifact path such as `analysis/stata`.
3. For material inference, review objective, population, outcomes, estimand, timing, missing data, model, diagnostics, and reporting in the analysis plan.
4. Approve the exact plan hash.
5. Prepare and execute a descriptively named run.
6. Review the run's do-file, text log, SMCL log, outputs, figures, typed results, and manifest together.
7. Revise by creating a child run; never edit a terminal run.

The browser dashboard exposes history, selection, file reads, live logs, cancellation, results, graphs, bounded previews, and run comparison. Start it with `stata-mcp dashboard --project .`; copy its expiring token into the tab. VS Code uses the same URL and token.

## Agent workflow

The agent starts with `project_status`, then uses `data_inspect` without observation previews unless rows are necessary and authorized. `stata-planner` inspects facts, identifies material unknowns, asks one decision at a time, writes a draft, validates readiness, and requests explicit hash-bound approval. It cannot execute.

After approval, `stata-analyst` calls `run_prepare` with the exact plan ID and scope, then `run_execute`. It monitors with `run_status`, cancels only an active run through `run_control`, and reads evidence through `artifact_read`, `results_get`, and `graph_get`. Failures produce a new child run linked by `parent_run_id`; agents never rewrite old evidence.

Simple help, project status, metadata inspection, and descriptive exploration may occur before plan approval. A `PLAN_REQUIRED`, `PLAN_NOT_READY`, `PLAN_SCOPE_REQUIRED`, `PLAN_SCOPE_MISMATCH`, or `PLAN_SUPERSEDED` response is a hard gate—not an invitation to bypass planning.

## Shared mental model

Human and agent interfaces are different clients over one domain model. Every action resolves the same project manifest, ledger, run directory, lifecycle, security policy, and provenance schema. `actor_type` and `actor_client` preserve who acted; all other evidence fields have identical meaning.
