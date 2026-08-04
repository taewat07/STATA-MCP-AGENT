# Plan readiness schema

Every plan records objective, population, outcome, variable mapping, missing-data strategy, reporting requirements, privacy limits, and analysis type.

Inferential plans also record intended use, study design, eligibility, exposure/intervention or candidate predictors, comparator/reference strategy, time horizon, estimand, covariate strategy, model family, assumptions, and diagnostics.

Profile requirements:

- Multivariable: clustering and events/sample-size support.
- Survival: variable timing, time origin, censoring, competing risks, delayed entry, recurrent events, and event count.
- Causal: effect measure, causal structure, variable timing, clustering, sensitivity analysis, time origin, event/sample-size support, and multiplicity handling.
- Prediction: sample/event support, internal/external validation, calibration, and discrimination.
- Longitudinal: repeated-measure structure, clustering, and variable timing.

Use explicit negative findings such as “no clustering beyond participant” rather than leaving relevant fields blank. A server `ready=false` response is authoritative.

Approval requires the exact rendered `content_sha256` plus the server's explicit approval statement. Approved responses include a frozen `scope` containing every model-affecting planning decision. The analyst must return that exact scope to `run_prepare`.
