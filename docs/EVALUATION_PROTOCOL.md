# Optional evaluation protocol

No public CT dataset with verified fourteen-region original Hijdra labels was
available during this release. Public blood masks are not treated as Hijdra
ground truth, and physician corrections made while viewing suggestions are not
treated as blinded reference labels.

## Permitted future references

Before importing a cohort, document:

- permission and data-use restrictions;
- exact linkage between NCCT series and scores;
- original versus modified Hijdra rubric;
- fourteen regional fields versus cisternal/ventricular/total only;
- independent reader, consensus, averaged, adjudicated, or imputed status;
- repeated scans/reconstructions and patient identifiers used for grouping.

Known request-access leads include the Maryland/Kole 550-patient cohort,
Uppsala 888-patient cohort, Hong Kong/Woo four-reader cohort, and
Lianyungang/Wu 773-patient cohort. They are leads, not included assets.

## Leakage prevention

Freeze patient-level splits before fitting. Keep all repeat scans and
reconstructions for a patient in one split. Public cases used to choose rules,
regions, or QC are development data and cannot later become a locked test set.

## Comparisons and outcomes

Compare a majority baseline, occupancy cutpoints, and a regularized ordinal
model where data support it. Report regional MAE, exact agreement, severe error
rate, weighted kappa, subscore/total agreement, coverage, technical failures,
and all-case completeness with patient-clustered confidence intervals.

The included evaluation code provides deterministic patient splitting,
development-only occupancy fitting, and basic abstention-aware metrics. It does
not fabricate reference data.

## Reader study

A counterbalanced blinded manual-versus-assisted study is outside this release
and requires separate authorization. Blinded annotations must hide automated
suggestions, overlays derived from them, other readers' scores, and outcomes.
