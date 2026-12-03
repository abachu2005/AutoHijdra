# AutoHijdra 0.1.0 engineering alpha (historical)

This describes the original alpha, not the current verification freeze. See
[`RELEASE_NOTES_0.1.1.md`](RELEASE_NOTES_0.1.1.md) for the updated technical release.

## Included

- Original fourteen-slot Hijdra score contract with explicit missing values
- Geometry-safe conventional DICOM and NIfTI ingestion
- Imported-mask workflow and local nnU-Net adapter
- Provisional fourteen-territory navigation and abstaining grade suggestions
- Physician review state, direct correction, audit, undo/redo, and revisions
- Redacted JSON/CSV/HTML and reproducibility exports
- CLI, optional desktop shell, and standalone Apple-silicon CLI artifact
- Synthetic tests and reproducible private Azure research infrastructure

## Evidence

- The original alpha reported 30 automated tests; current executed counts and
  source hashes are recorded separately in the v0.1.1 verification evidence.
- Charité 3D checkpoint verified and run on all three demo CTs
- Río Hortega archive verified; 100 CT/mask pairs inventoried remotely
- 20 public cases passed geometry eligibility
- One real public case completed the application/export flow

## Limitations

This is not a clinical-accuracy release. The regional territories and grade
rules are unvalidated, no independent fourteen-region Hijdra reference cohort
was available, and no physician workload study was performed. Every proposal
requires review. See `VALIDATION_REPORT.md`.
