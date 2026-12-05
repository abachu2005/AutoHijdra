# AutoHijdra product scope

## Current purpose

AutoHijdra is an open-source, local-first research assistant for original
fourteen-region Hijdra scoring on noncontrast head CT. It combines optional
local hemorrhage segmentation, provisional patient-derived regional
localization, transparent rubric operationalization, human review, and
reproducible export.

The intended workflow is:

```text
CT -> optional local segmentation/imported mask -> provisional proposals
   -> reviewer mask corrections and regional grading
   -> reviewer-confirmed Hijdra sums -> finalized research export
```

An existing compatible mask may replace segmentation. Automated proposals
remain distinct from reviewed grades.

CT-only **manual review** does not require a model, blood mask, or atlas.
The required output is the reviewer-confirmed cisternal sum (10 regions, 0–30),
ventricular sum (4 regions, 0–12), and separately labeled combined sum (0–42).
The application calculates these from current reviewed grades, not unaccepted
model proposals. Unknown or ungradable regions make their affected subtotal
and combined total unavailable; they are never imputed as zero.

Corrections preserve original artifacts and finalized revisions. Changes to
the masks invalidate dependent review and require confirmation again before a
new finalized research export. The goal of this milestone is verifiable
reviewer control and reproducible scoring arithmetic, not improved model Dice.

## Current boundaries

- Research use only; not a medical device or autonomous diagnostic system.
- The Charité segmentation weights are noncommercial research assets and are
  not bundled or downloaded automatically.
- The hybrid localizer derives a patient-specific CT frame and may use
  ventricular model labels, but its Hijdra compartment boundaries have not
  received independent expert anatomical validation.
- The 0–3 rules are transparent computational interpretations of qualitative
  Hijdra terms, not official filling-percentage thresholds.
- A passed software/QC check does not establish clinical accuracy.
- No patient outcome risk prediction is part of this release.
- The research Swin checkpoint is qualified only for the separately evaluated
  preprocessed input domain, not arbitrary native clinical CT. Its restricted
  weights and upstream source are not bundled with this product.
- Review-duration instrumentation is not a physician reader study or evidence
  of time savings. Human usability and correction effort remain to be measured.

## Evidence tracks

Internal technical evaluation uses permitted public CTs and compatible expert
blood masks to assess segmentation, processing, reproducibility, failure
handling, and downstream sensitivity. Those masks are not fourteen-region
Hijdra reference grades.

The public-data evaluation of release 0.1.1 is described in
[PUBLIC_DATA_REPRODUCTION.md](PUBLIC_DATA_REPRODUCTION.md).

Future institutional work may evaluate the assisted workflow on institutional
data and study associations with clinical outcomes under appropriate approvals.
No such study has been done.
Risk-prediction development and clinical deployment are separate later
projects.
