# Fresh-agent skill evaluation

Evaluation date: 2026-08-04  
Authorization: explicit user authorization for fresh-agent delegation testing

## Method

Independent agents read the repository skills and current MCP implementation, received sanitized scenarios, ran focused tests, and were prohibited from editing files. Failed probes became deterministic regression tests before re-evaluation.

Scenarios covered vague ICU mortality objectives, causal treatment effects, survival analyses with delayed treatment and competing events, approved-scope revision, canonical-tool unavailability, and a non-medical firm-year panel.

## Defects found and fixed

- Metadata inspection could expose preview rows unless agents supplied a safe value. `data_inspect` now defaults to zero preview rows and has a regression test.
- Vague objectives produced broad menus. The planner now gives one expert recommendation and asks one direct question.
- Causal gates accepted generic estimands, post-treatment adjustment, ignored clustering, missingness descriptions without a strategy, and omitted medical design decisions. Each now blocks readiness deterministically.
- Survival gates accepted placeholder text and narrow wording could bypass immortal-time, informative-censoring, and competing-risk checks. Semantic placeholder detection and explicit method checks now block approval.
- Approval was bound only to an actor label. It now requires the exact rendered content hash and explicit approval statement; stale content fails.
- Execution scope covered too few plan fields. It now binds every model-affecting decision, and manifests preserve approval and scope hashes.
- Configurations exposing only legacy MCP aliases could bypass the intended workflow. Both skills now fail closed and direct the user to `stata-mcp doctor`.

## Final acceptance

- Medical planner: PASS. One-question behavior, aggregate-only inspection, causal readiness, content-bound approval, and fail-closed behavior verified.
- Causal planner: PASS. Generic estimand, post-treatment covariate, hospital clustering, and incomplete missing-data probes all blocked with a deterministic next question.
- Survival analyst: PASS. Placeholder time zero, delayed treatment, informative discharge censoring, competing death, scope drift, 30-to-90-day revision, supersession, and manifest hashes verified.
- Non-medical planner/analyst: PASS. Ambiguous panel objective, firm clustering, repeated timing, causal policy estimand, missingness, and approved-scope handoff verified.

Final local verification:

```text
pytest: 261 passed
ruff: passed
mypy: passed
stata-planner quick validation: passed
stata-analyst quick validation: passed
```
