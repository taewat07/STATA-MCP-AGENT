# Stata failure patterns

- Nonzero process return: distinguish launch/crash failure from Stata `r()` failure.
- `r(#)` in log: identify the first causal error; later messages may be cascading noise.
- Missing or truncated log: mark failed or interrupted; never infer success.
- Timeout/cancel: verify process-group termination and retain partial provenance.
- Convergence, separation, singularity, empty cells, or insufficient events: stop interpretation and return to plan if scope must change.
- Unexpected observations, coding, missingness, or follow-up: inspect metadata and compare with the approved population and variable map.
- Any material estimand/model change: supersede and reapprove the plan before another run.
