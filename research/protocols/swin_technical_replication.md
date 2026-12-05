# Swin UNETR technical replication — September 30, 2026

## Scope and permissions

The user confirmed eligible institutional academic noncommercial research and
accepted the upstream Academic Non Commercial Source Code License Agreement on
September 30, 2026. This is a separate research evaluation, not an Apache-licensed
product dependency. Do not redistribute the checkpoint or upstream source with
AutoHijdra, its installers, or its public release.

- Upstream: https://github.com/smcch/Subarachnoid_Hemorrhage_segmentation_and_mortality_prediction
- Inspected revision: `3fbd7a9282287a719aff5f603e9539b7a886b373`
- License: https://github.com/smcch/Subarachnoid_Hemorrhage_segmentation_and_mortality_prediction/blob/3fbd7a9282287a719aff5f603e9539b7a886b373/LICENSE
- Inference specification: `inference_2.py` at that revision.
- Checkpoint: `SWIN_UNETR_48_100_best_metric_model.pth`
- Author-linked Drive file ID: `1ChgWWranUdj6w3NXXy_RDP2gRQTMNc35`.
- Downloaded checkpoint SHA-256:
  `e9089fa11a75ce6c5e36ff5ab85303b3717216f37e21be5ddad0184f668e2b15`

## Fixed smoke protocol

Case `sah_rhuh_001` is an integration check, selected before observing Swin
outputs. It is not a held-out evaluation. Cohort membership in model training,
selection/validation, or testing must be resolved before any independence claim.
No result threshold establishes independence or Hijdra validity.

Model execution uses strict state-dictionary loading with `weights_only=True`;
one input channel, two output channels, feature size 48, batch normalization;
spacing 1.5 × 1.5 × 2 mm; nonzero channel-wise intensity normalization; foreground
crop; 128 × 128 × 64 sliding windows, 25% overlap, constant blending; inverse
spatial transforms on logits followed by argmax. Unlike the upstream final
writer, this runner preserves and verifies the actual input affine rather than
hard-coding a template affine. Window batch size is 1 for CPU memory constraints
(upstream uses 4). Evaluation mode is enabled. No reference enters inference.

The initial environment is isolated: Python 3.11.16, PyTorch 2.14.1+cpu,
MONAI 1.3.2, NumPy 1.26.4, nibabel 5.4.2, einops 0.8.2.
The upstream requirements do not pin the MONAI weekly version; this is a
documented compatibility reproduction, not a bitwise reproduction.

Inference is capped at 40 minutes and 13 GB on the existing four-vCPU
`Standard_D4as_v7` worker. Do not launch the full cohort based only on strict
checkpoint loading; inspect actual completion, geometry, overlap, and runtime.
Failing and timed-out attempts remain in the attempted denominator.

The smoke record captures input, reference, checkpoint, and runner digests,
runtime, package versions, output digest, and binary-mask overlap. Those
measurements are diagnostic only. Binary blood overlap is not anatomical
accuracy, regional Hijdra agreement, reviewer benefit, or clinical validation.

Submission remains gated pending completed, audited evidence and author review.

## Executed smoke result and frozen cohort extension

The first smoke completed with strict checkpoint loading, verified source
geometry, Dice 0.7957065405, precision 0.8163212346, recall 0.7761073737,
reference volume 60.797 mL, predicted volume 57.802 mL, and 16.0709 seconds
runner runtime (14.1924 seconds inference). These are case-001 diagnostic
measurements, not a held-out estimate or a submission result.

The full extension was fixed to IDs `sah_rhuh_001` through `sah_rhuh_100`
inclusive, in ascending order, after the smoke and before cohort execution.
The prior observation of case 001 is explicitly disclosed. No settings were
tuned using overlap. Each case runs in a fresh process, with a 120-second
timeout, within a one-hour systemd job cap. All failed cases remain in the
100-case denominator; completed-case overlap and a failed-as-zero sensitivity
summary are both reported. The full extension has identifier
`SWIN-REPLICATION-20261001-V1` and specification SHA-256
`b91fd73589b3f52cc19bec271da55cec61476c38553f8f52a0c76cf0b2a92cd2`.

Frozen records and specification are stored privately under
`artifacts/swin-replication-v1` in the existing research storage account.
Runner runtime excludes Python import/startup, initial checkpoint hashing,
source/archive download, external preprocessing, human review, and downstream
AutoHijdra processing. Inference time is reported separately.

Correction diagnostics ran concurrently on the same worker for part of this
batch, under separate CPU/memory limits. This introduces variable resource
contention. Recorded timings describe this execution only and are not clean
dedicated-machine speed benchmarks or evidence of clinical time savings.
Prediction settings and baseline checkpoint remained unchanged.

The visual diagnostic uses fixed cases 001–003. One axial slice per case is
selected by maximal reference-mask burden solely for display; this display
selection is not an input to inference or evaluation. A single-slice montage
cannot substitute for full-volume qualified review.

## Completed baseline and artifact audit

All 100 attempted cases completed with zero execution failures. Mean Dice was
0.73315814 (sample SD 0.14459958), median 0.76186593, minimum 0.00452745, maximum
0.94456563. Successful execution is not successful clinical segmentation;
the near-total failure at the lower end prohibits treating mean performance
as evidence of reliability for unreviewed use.

An independent computation over saved masks verified input/reference/output
digests, spatial geometry, and the recorded Dice, precision, recall, and
volumes for all 100 cases. This is an artifact/metric audit, NOT independent
patient-cohort validation. Records SHA-256:
`5800b2e6ae6de396eaad1b8af1176e6cc4e1728785f80c21f65c7871c58b0e89`.
Audit verifier SHA-256:
`a10e1c284f383d83f348af5d466ff76112c7bbc192a0ccddf942ed5e91ee9375`.

The recorded median runner time was 13.6583 seconds, subject to the exclusions
and concurrent-resource-contention limitation above. It is not end-to-end
application throughput or physician time savings. Submission and clinical
accuracy gates remain closed.
