# Estimated Hijdra development and retrospective validation

## Intended output

The opt-in research estimator proposes a regional 0–3 grade when the strict
source-linked scorer lacks a qualitative category. Its numeric thresholds are
engineering starting values, not published Hijdra cutoffs or calibrated clinical
decisions. A complete estimated sum is a software output, not evidence of
accuracy. No outcome model is currently qualified by this work.

Keep the following separate in saved records:

- strict rule proposals and abstention reasons;
- unreviewed estimates, including the method, features, and configuration hash;
- independently assigned reference grades;
- subsequent reviewer corrections and finalized grades.

Failed image integrity, unusable geometry, or missing anatomical compartments
must not be bypassed to obtain a complete score. Atlas territory occupancy is
not a measurement of actual cisternal lumen filling. Predicted absence of blood
is also not proof of clinical absence.

### Initial uncalibrated configuration

The first estimator preserves eligible strict grades. For positive cisternal
regions without a qualitative grade, the fallback starts at 1. A thickness
proxy of at least 3 mm, or the joint presence of at least 10 mm spatial extent,
25% territory slice coverage, and 10 mm² peak blood slice area, gives an estimate
of 2. Grade 3 requires all higher cutoffs: 6 mm thickness, 20 mm extent,
60% slice coverage, and 30 mm² peak blood slice area. Ventricular fallback starts
at 2 after the strict sedimentation rule abstains.

These numbers are deliberately recorded as testable engineering hypotheses,
not claimed to reproduce the original qualitative rubric. Maximum thickness
uses a voxel-center distance-transform proxy and is resolution dependent;
extent can span disconnected blood. Both may overstate small scattered findings.
No claim of optimal feature weighting or diagnostic confidence is made.
Perturbing the thresholds by ±15% flags sensitivity but does not provide a
statistical confidence interval. Small territories and unsupported oblique
geometry remain unavailable.

## Two different validation questions

1. **Does the estimate reproduce expert Hijdra assessment?** Measure regional
   ordinal agreement and error in the cisternal, ventricular, and combined sums.
2. **Does the frozen score add prognostic information?** Evaluate a prespecified
   patient outcome at a defined horizon, with calibration as well as discrimination.

Outcome association cannot establish that the regional grades are valid Hijdra
grades. If outcome optimization changes the score definition, name and evaluate
the result as a separate prognostic model rather than silently redefining Hijdra.

## Before obtaining retrospective scans

Obtain institutional approval and permitted data access. Prespecify eligibility,
the index CT and its timing relative to treatment, and handling of repeat scans.
Define SAH etiology, exclusions, outcome definitions and ascertainment windows.
Record acquisition and reconstruction parameters and missing-data reasons.
Do not reuse the public segmentation cohort as an independent clinical test set:
its training overlap is unknown and its blood masks are not expert regional grades.

## Reference assessment

Qualified readers should score the index CT independently while blinded to
automated estimates and patient outcomes. Save their individual 14-region grades
before adjudication. Measure interreader agreement and retain the adjudication
record. Evaluate assisted review separately: corrections made after seeing a
proposal are not an independent reference for that proposal.

## Development and lock

Split by patient before selecting features or cutoffs; all scans from one patient
belong to one partition. Prefer a temporal or external-site test cohort when
feasible. Use only the development partition (with internal cross-validation)
to tune segmentation processing, anatomy, estimator thresholds, and any learned
classifier. Preserve a held-out test set that is never used to adjust them.

Freeze source, model weights, preprocessing, atlas, feature definitions, and
estimator configuration by hash before testing. Save every attempted case,
including failures, abstentions, and excluded cases with reasons.

## Grading evaluation

Report exact and within-one-grade agreement by compartment, an ordinal agreement
measure such as weighted kappa, and total-score MAE with bias/agreement plots.
Use patient-level confidence intervals; the 14 compartments are not independent
patients. Report complete-score coverage over all eligible cases and analyze
performance by acquisition/site and hemorrhage burden where sample size permits.
Compare strict proposals, hybrid estimates, and clinician-confirmed results
without pooling these distinct outputs.

## Outcome evaluation

Select a primary clinical outcome and horizon before modeling (for example, an
appropriately defined functional outcome at a fixed follow-up time). Define
secondary outcomes separately. Ensure predictors use only information available
at the intended prediction time; avoid post-treatment information leakage.

Compare a prespecified clinical baseline model with the same model plus the frozen
estimated score, and where possible with expert Hijdra. Assess incremental value,
not merely a significant univariable association. Report calibration intercept
and slope, discrimination, and an appropriate overall prediction error measure.
Handle censoring if using time-to-event endpoints. Prespecify missing-data handling,
perform imputation within training folds, and justify sample size using event
counts and model complexity.

Use held-out patients for the final evaluation. Repeatedly adjusting the estimator
after inspecting their outcomes converts that cohort into development data and
requires a new independent test. No clinical deployment or FDA status follows from
a successful retrospective association alone.
