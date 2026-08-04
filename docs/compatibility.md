# Compatibility evidence

Support means automated no-Stata contracts plus a licensed batch smoke test and sanitized acceptance benchmark on the named Stata/platform combination. A discovery assumption is not support.

| Stata | Platform | Evidence date | Result |
|---|---|---|---|
| StataNow MP (17-compatible syntax) | macOS arm64 | 2026-08-04 | Local licensed E2E and six-task benchmark pass |
| Stata 17 | macOS/Windows/Linux | — | Pending self-hosted runner evidence |
| Stata 18 | macOS/Windows/Linux | — | Pending self-hosted runner evidence |
| Stata 19 | macOS/Windows/Linux | — | Pending self-hosted runner evidence |
| StataNow | Windows/Linux | — | Pending self-hosted runner evidence |

Python 3.11, 3.12, and 3.13 run no-Stata CI on Ubuntu, macOS, and Windows. The release workflow exposes explicit self-hosted jobs for Stata 17, 18, 19, and StataNow; a row changes to supported only after its artifact is reviewed. Proprietary Stata and licenses never enter public CI artifacts.

Machine-readable benchmark evidence lives under `benchmarks/results/`. Tasks cover bounded data inspection, regression, survival, graph ownership, failure finalization, and rerun lineage. Each record reports completion, tool errors, elapsed time, and provenance completeness.
