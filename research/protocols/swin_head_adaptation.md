# Bounded Swin output-layer adaptation

This is source-cohort development, not independent validation or a clinical
release. User authorized exploring fine-tuning on September 30, 2026.
Original checkpoint training/validation/test identities remain unknown.

## Feasibility

On previously observed case 001, a CT-centered 64³ patch with 2,511 foreground
voxels supported 20 Adam steps on the 98-parameter final output layer with
the entire backbone and batch-normalization statistics frozen. Feature
extraction took 4.684 seconds; optimization took 2.004 seconds; total recorded
runtime was 9.782 seconds on the existing CPU worker. Training loss fell from
0.573747 to 0.536388. No adapted checkpoint was saved or deployed.

These measurements establish computational feasibility for this limited
experiment only. They do not demonstrate generalization, full-network
fine-tuning feasibility, or improved segmentation.

## Multi-case development experiment

Before fitting, freeze the script, model digest, transforms, optimizer,
learning rate, iteration count, and case identities in an immutable run spec.

- Training: cases 004–013.
- Selection: cases 014–018.
- Confirmation: cases 019–023, never used for candidate selection.
- Cases 001–003 remain previously observed diagnostic cases.

These groups are disjoint for new adaptation but are NOT established as
held out from original pretraining. They have also been processed in the
source-cohort baseline. No independent-validation claim is permitted.

Start with a frozen backbone and output-layer-only adaptation to bound CPU
cost and avoid destabilizing batch-normalization statistics. CT-derived
patch locations must not depend on labels. Segmentation labels supervise
training only, with nearest-neighbor label resampling and verified geometry.

Selection and confirmation use full-volume inference with unchanged baseline
preprocessing, patch size, overlap, and decoding. Preserve individual cases,
failures, Dice, false-positive and false-negative counts, and source hashes.
Report errors in both directions, not just average Dice.

A selection result may reject a candidate; confirmation results must not be
used to retune that candidate and still be reported as untouched confirmation.
No fitted model is installed in the application. Even successful development
results require separate independent evaluation and qualified clinical review.

Use fresh output directories and bounded runtime/memory on the existing
worker. No GPU purchase, budget expansion, full-network training, or deployment
is implied by this experiment.

## Executed v1 configuration

The launched experiment uses three epochs, 20 steps per training case per
epoch, Adam at 0.0001, and one fixed 64³ CT-centered patch per case. All
backbone weights and batch-normalization buffers are checked unchanged.
Full-volume baseline predictions are rerun and required to match previously
verified masks exactly before interpreting candidate differences.

The predeclared selection rule requires complete paired results, a positive
mean Dice difference, no case-level Dice regression, and nonincreasing total
false-positive and false-negative counts. This is a conservative development
gate, not a clinical acceptance criterion. The selection decision is saved
before confirmation is evaluated. Confirmation is reported even if selection
rejects the candidate, to preserve the prespecified experiment.

Runtime cap: 1,200 seconds; memory cap: 6 GB; CPU cap: two cores. Actual
execution shares the existing worker with the frozen baseline for part of
the run. Timings are therefore not dedicated-machine performance estimates.

## Completed v1 outcome: rejected

All 10 training cases and 10 paired full-volume comparisons completed.
Selection mean Dice change was +0.00166643, but one case regressed and total
false-positive voxels increased by 228; false-negative voxels decreased by
258. The frozen selection gate rejected the candidate before confirmation.

The five confirmation cases had mean Dice change +0.00178444, with 144
additional false-positive voxels and 577 fewer false-negative voxels. This
small trade-off does not establish a sufficient correction. The rejected
candidate remains research-only and was not installed or used to replace
the baseline.

Original backbone and BatchNorm state were verified unchanged. Candidate
checkpoint SHA-256:
`903a1b62166beaed89a9cec877ea37589ec6d692f7c33eea1da38d80284fd7e8`.
Private evidence: `swin-evaluation/adapt-head-v1-record.json` and
`swin-evaluation/adapt-head-v1-spec.json`.

This result rejects this limited one-patch-per-case, output-layer-only
adaptation as a sufficient fix. It does not test or rule out multi-patch,
decoder, or full-network retraining, and it does not establish independent
clinical accuracy.
