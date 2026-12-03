# Swin error-correction development log

The frozen 100-case replication remains the unchanged baseline. Remaining
false-positive and false-negative blood are not resolved by a successful
checkpoint load or improved cohort-average overlap. No clinically accurate
segmentation or Hijdra accuracy is established.

## First diagnostic experiment

Fixed development cases: 001, 002, 003, already visually inspected. These are
not held-out cases. `research/tools/diagnose_swin_errors.py` freezes its
configuration before running:

1. Author-style DataLoader batching, batch-four sliding windows, decollation,
   inverse spatial transforms. Compare every output voxel with the baseline.
2. Gaussian blending with 50% window overlap, without changing the checkpoint
   or selecting a threshold from the reference labels.

The reference masks are used for evaluation only. Saved source, reference,
baseline, checkpoint and diagnostic-output hashes preserve traceability.
The diagnostic runs separately with bounded memory, CPU and execution time.
Do not overwrite baseline predictions or combine diagnostic results into its
frozen cohort summary.

## Interpretation and acceptance

- Exact mask agreement tests adapter equivalence for the tested cases; it does
  not establish accuracy of the upstream model.
- A small Dice increase does not establish correction of clinically relevant
  misses or false positives.
- A variant selected with these cases becomes a development choice. Qualifying
  it requires a frozen, source-verified independent evaluation cohort. The
  unknown original checkpoint training split remains a limitation.
- No connected-component deletion, blanket dilation, hole filling, or
  intensity threshold is deployed simply to improve these references:
  legitimate small hemorrhages and normal hyperdense structures are at risk.
- If implementation equivalence holds and inference changes do not materially
  improve errors, the remaining work is model adaptation with licensed,
  appropriately annotated development data, plus independent testing and
  qualified full-volume review. A deadline does not remove that requirement.

All pending experimental results must stay out of the submission abstract.

## Completed first comparison

Author-style reconstruction produced zero changed voxels for all three
development cases, including identical saved-mask SHA-256 digests. This rules
out the tested batch-size and reconstruction-path differences as explanations
for their remaining errors in this runtime.

Baseline → Gaussian/50%-overlap Dice:

- 001: 0.79570654 → 0.79802260
- 002: 0.68468539 → 0.68428127
- 003: 0.83037573 → 0.83169254

Gaussian blending increased false-positive voxels in all three cases while
reducing false-negative voxels. Mean Dice increased by only approximately
0.00108 absolute; one case worsened. This variant is not promoted as a
meaningful accuracy correction. The unchanged baseline remains authoritative
for the frozen replication run. These three-case results do not rule out
other preprocessing/runtime problems or establish a ceiling on accuracy.

## Completed crop-support check

`research/tools/check_swin_crop.py` reconstructed the CT-derived crop support
on the source grid before comparing it with annotations. No reference was
used to construct or change the crop. Artifacts were checked against baseline
input, reference, and prediction digests.

Annotated blood outside the crop:

- 001: 0 of 60,797 voxels; 0 of 13,612 false negatives.
- 002: 0 of 13,426 voxels; 0 of 4,623 false negatives.
- 003: 4 of 36,878 voxels; 4 of 6,556 false negatives.

Only 4 of 24,791 false-negative voxels across these cases lie completely
outside the crop. Another 162 annotated voxels in case 001 fall in its
interpolated crop-support boundary. Crop exclusion therefore does not explain
the bulk of the observed misses on these three cases. No crop modification
was promoted. This does not rule out resampling loss, other runtime differences,
or crop problems in other cases.

The diagnostic JSON is retained privately as
`swin-evaluation/crop-check-v1.json`; diagnostic source SHA-256:
`48acd514d8204dc3aeb4e3de0ee036331f20ea2f7250d94842acb33f023c8466`.

## Completed left-right averaging experiment

Original and left-right reflected logits were equally averaged after undoing
the reflection, before spatial inversion and argmax. The left-right tensor
axis was identified from physical orientation.

Baseline → averaged Dice:

- 001: 0.79570654 → 0.79043691
- 002: 0.68468539 → 0.66087306
- 003: 0.83037573 → 0.83121268

Missed blood increased in all three cases (13,849; 5,213; 6,599 false-negative
voxels respectively). Two cases had worse Dice. Reject this variant as a
correction for the tested development cases; do not modify the baseline.
Bounded output-layer adaptation is the next experiment, described in
`swin_head_adaptation.md`.

## Reference-only resampling diagnostic

Fixed diagnostic cases 001–003 plus baseline-error-selected 066, 069, and 078
were used to measure annotation loss from resampling to 1.5 × 1.5 × 2 mm and
back. This uses reference masks, not model predictions, and is neither an
inference method nor an accuracy upper bound.

Bilinear round-trip thresholded at 0.5 yielded Dice 0.9585, 0.9380, 0.9545,
0.8621, 0.7682, and 0.8442 respectively. On the severe failures 066, 069, and
078, baseline model Dice was 0.4099, 0.1285, and 0.4985. Resampling can lose
small structures, but the model's additional errors cannot be explained
solely by this round-trip diagnostic. No label-derived reconstruction is
substituted for predictions. Results are preserved privately under
`swin-evaluation/resampling-v1.json`.
