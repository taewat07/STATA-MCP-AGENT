# Planning before Stata execution

STATA-MCP separates statistical planning from execution. `stata-planner` may inspect metadata and write project-local planning records, but it cannot execute Stata or mutate datasets. `stata-analyst` executes only an approved plan.

Readiness is deterministic. All plans define objective, population, outcome, variable map, missing-data strategy, reporting, and privacy. Inferential and profile-specific analyses add the decisions that materially protect validity, such as estimand, time zero, clustering, causal timing, event support, or prediction validation.

The planner inspects discoverable facts first and asks one unresolved decision per turn. Five user questions is the default ceiling. The server—not prompt wording—blocks missing fields, seeded high-impact contradictions, unapproved work, superseded plans, multistage work, and background execution without a runtime plan.

Each plan is stored beneath `<artifact_dir>/plans/<plan-id>/` as:

- `analysis-plan.md` for humans;
- `analysis-plan.json` for agents and validation;
- `dataset-profile.json` when aggregate metadata was supplied.

`PLANS.md` links all plans. Dataset profiles reject unknown fields and never accept observation rows. Approved plan content is hashed and immutable. Approval must acknowledge the current rendered content hash and explicit approval statement; stale approval fails. A material change creates a new draft linked to the superseded plan and requires fresh approval.

Approval returns a frozen material `scope` covering every model-affecting planning decision, including causal and survival design. `run_prepare` requires that exact scope and records both approval and scope hashes in the run manifest. Missing or changed scope fails before execution; superseded plans return `PLAN_SUPERSEDED`.
