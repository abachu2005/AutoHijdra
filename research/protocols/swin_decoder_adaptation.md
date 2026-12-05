# Spatial decoder adaptation — development only

This separately versioned experiment starts from the original author checkpoint.
It does not replace baseline predictions or deploy any fitted model.

## Runtime qualification

The exact `adapt_swin_decoder.py --pilot` path completed ten backward steps,
verified disk-cached two-input decoder replay, and preserved frozen parameter
and normalization-buffer digests. Mean step time was 1.17263 seconds and peak
RSS was 1,391,411,200 bytes. The 210,050 trainable parameters are restricted
to `decoder1` and `out`. Training-patch loss is not accuracy evidence.

Based on those measurements, the full run was launched with a 1,800-second
systemd wall limit and 7,800-MiB hard memory cap on the existing four-vCPU
worker. Expected runtime is an estimate, not a guarantee.

## Frozen experiment

- Training cases 004–013; two 64³ patches per patient: one foreground-centered
  and one CT-nonzero-centered, with fixed seed. Label-guided sampling occurs
  only in training.
- Selection cases 014–018; full-volume evaluation at 100, 200, and 300 steps.
- Cases 019–023 are reused development assessment after selection, NOT an
  untouched test set: they were already evaluated in the head-only experiment.
- Adam learning rate 0.0001; original inference preprocessing and decoding;
  all modules remain in evaluation mode to freeze normalization buffers.
- Selection includes unchanged baseline. Candidate eligibility requires
  complete comparisons, mean Dice gain at least 0.01, no case Dice loss over
  0.02, and nonincreasing total false-positive and false-negative counts.
  These are engineering gates, not clinical validation criteria.
- Selection is locked before reused assessment. If no candidate passes,
  baseline is retained and assessment is not run.

Original pretrained patient overlap remains unknown. Neither the disjoint
new-training groups nor a passing development gate establishes independent
validation, anatomical accuracy, Hijdra agreement, or clinical suitability.

Worker artifacts: `[local-path]`.
The source, dependencies, frozen specification, source masks, candidate
weights, selection decision, and outputs have recorded digests.

## Completed negative experiment

The full worker run completed in approximately 581 seconds. All three candidates
failed the prespecified engineering gates; the original baseline was retained.
On the five selection cases, baseline mean Dice was `0.7904856024086003`.
Candidate mean Dice was `0.7492367447177638` at step 100,
`0.7208035754686876` at step 200, and `0.742734578195694` at step 300.
Mean paired changes were respectively `−0.04124885769083653`,
`−0.06968202693991277`, and `−0.047751024212906334`.
False-positive voxel counts increased by 13,908, 20,049, and 14,952;
false-negative counts decreased by 3,498, 5,073, and 3,459.
These are selection-set development observations, not independent test outcomes.
The five reused development-assessment cases were not evaluated because no
candidate passed. Do not report them as failures or as completed test cases.

No candidate is promoted or bundled; no further training is authorized by this
report. The negative result does not invalidate the preserved baseline measurement
or establish baseline clinical reliability.

### Frozen provenance and audit distinction

The decision and file digests were retrieved read-only from the Azure worker
`autohijdra-worker` in `autohijdra-research`, with first-party source retained in
the private `[private-identifier]` account. No weights are in the abstract evidence
package.

- Complete record SHA-256:
  `8d6e7ddfefe1e4349714a6aedeb4747ed8bf6c05cd41b2a118a2923359195cfa`
- Specification SHA-256:
  `ff995ad8fbc156f9e71cec05a0c81b4bbe7737144ba61458d82d6084164818ea`
- Input/dependency manifest SHA-256:
  `5e0998d06f28bf3b55fc86b0088808e11732c3e220978014fe20ca7b1ba6ed6e`
- Selection decision SHA-256:
  `e523b9da84cb5286c75f84aa37eed398936957bd601c031d4877c79b05d2befe`
- Frozen decoder source SHA-256:
  `cec5468acb9ddd14a5313684b4e92dca8aacbe6ba9b3448180a28a320150254a`

The author-review generator recomputes confusion-count Dice, paired deltas, and
selection gates from transported numerical records and checks anchored payload
hashes. It does not reload decoder weights or remeasure source/candidate masks.
The baseline's existing 100-mask artifact audit is a distinct retained attestation;
its original verifier source is hash-reconciled, not silently replaced by a newer
local verifier. Neither audit is independent clinical validation.
