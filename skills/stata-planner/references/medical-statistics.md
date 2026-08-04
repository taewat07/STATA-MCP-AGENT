# Medical-statistics validity checks

Anchor every estimate to a clinical question, population, treatment/exposure strategy, comparator, outcome, time horizon, and summary measure. Separate etiologic, prognostic, diagnostic, and descriptive aims.

Check temporal ordering. Baseline must precede exposure assignment and outcome risk. Define eligibility, treatment assignment, and follow-up start at a common time zero. Treat post-baseline covariates as potential mediators or colliders unless a longitudinal strategy justifies them.

For survival work, define event, origin, scale, censoring, competing events, delayed entry, recurrent events, and proportional-hazards diagnostics. Do not treat competing events as ordinary independent censoring without justification.

For prediction, prespecify target population, prediction horizon, candidate features, leakage prevention, effective sample size, resampling, calibration, discrimination, and clinical utility. Internal performance is not external validity.

For missing data, distinguish structural missingness from nonresponse, report missingness by key groups, justify MCAR/MAR/MNAR assumptions, and align imputation with analysis and outcome models.

Protect privacy: plans and profiles use aggregate metadata only; suppress or combine unsafe small cells under the project's policy.
