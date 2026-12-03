# Hijdra Scoring Protocol

AutoHijdra represents the original semiquantitative Hijdra score as 14 separate
observations:

- ten basal cistern/fissure regions, each graded 0–3 (subtotal 0–30);
- four ventricular regions, each graded 0–3 (subtotal 0–12).

The cisternal/fissural regions are frontal interhemispheric; left/right lateral
Sylvian; left/right basal Sylvian; left/right suprasellar (including the
interpeduncular space by project convention); left/right ambient; and
quadrigeminal. The ventricular regions are left/right lateral, third, and
fourth ventricles. Boundary conventions remain provisional and are documented
in `ANATOMY_PROTOCOL.md`; prepontine is not an additional scored compartment.

The complete score is 0–42. A grade of 0 means blood is absent; it is not a
placeholder for an unassessed region. Every region therefore has an explicit
status:

- `missing`: no usable observation;
- `automated`: an algorithm supplied the active grade;
- `reviewed`: a reviewer supplied the active grade.

A subtotal is emitted only when every constituent region has an active grade.
The overall total is emitted only when all 14 regions are graded. Automated
grades may be retained when a region is reviewed, but the reviewed grade is the
effective value.

This document defines data behavior, not image-reading instructions or clinical
validation. Grade interpretation and use require the governing study protocol
and qualified clinical oversight.

## Computational operationalization

The research proposal generator reserves grade 0 for no detected blood in a
valid compartment estimate. It does not convert cisternal occupancy fractions
into grades 1–3: the source rubric defines these as small, moderately filled,
and completely filled without numerical cutoffs. Positive cisternal regions
therefore require an explicit qualitative category or abstain.

For ventricles, posterior sedimentation occupying less than 25% can support
grade 1 when physical orientation and compartment geometry pass QC. Partly
versus completely filled remains a qualitative distinction and requires an
explicit category. Invalid denominators, unsupported orientation, and ambiguous
morphology produce abstention. Every proposal remains subject to reviewer
confirmation.

## Opt-in estimated-score research mode

The desktop action **Generate research estimates** is a separate experimental
mode. It preserves usable strict-rule grades and estimates qualitative categories
where the strict scorer abstains, using a versioned morphology-based configuration.
The original strict proposals remain in the evidence record.

These are uncalibrated engineering estimates. Their thresholds are not published
Hijdra cutoffs, and atlas-territory measurements are proxies rather than actual
cisternal filling measurements. Estimated totals must be labeled **unreviewed**
and must never replace the reviewed totals or finalize a case automatically.
Failed integrity or unusable anatomy cannot be repaired by score imputation.

Mask corrections invalidate the estimates; regenerate them on corrected artifacts
before using the new proposals. Configuration and source hashes must accompany
exports so later retrospective calibration does not silently change earlier scores.

The development and held-out validation design is specified in
`research/protocols/estimated_hijdra_validation.md`. Expert grade agreement and
outcome prediction are separate endpoints; neither has been established for this
estimator.
