# AutoHijdra

Local-first human-in-the-loop research software for assisted Hijdra
scoring from noncontrast head CT.

This engineering-alpha package provides:

- a typed model of the original 14 Hijdra regions;
- separate automated and reviewed grades, with missing observations kept explicit;
- reviewer-confirmed cisternal (0–30), ventricular (0–12), and combined (0–42)
  sums; missing grades never become zero;
- NIfTI I/O that preserves affine geometry;
- conservative conventional CT DICOM inspection and loading;
- imported blood-mask measurements and provisional regional suggestions;
- configured local nnU-Net CT-only inference with explicit model checksums;
- direct grade acceptance/correction with undo, audit, immutable revisions, and
  stale-approval invalidation;
- JSON, CSV, HTML and reproducibility exports with sensitive fields redacted;
- optional PySide6/pyqtgraph desktop review and a Typer CLI;
- a local nnU-Net command adapter and documented Charité model registry; and
- synthetic fixtures plus a reproducible Azure research workflow.

The active hybrid localizer derives a patient-specific intracranial frame and
can use model-predicted ventricular anatomy. Its cisternal territories and the
transparent rubric operationalization remain explicitly **unvalidated**. They
prefill a worksheet and may abstain. They do not become a final score until
reviewed.

Historical verification status: `ct-only-recovery-v3` was stopped following poor
segmentation overlap and confirmed input-domain incompatibility. Río Hortega
images are skull-stripped, resampled, and normalized, not untouched clinical
CTs matching the Charité model's training inputs. Existing outputs are retained
as failed validation evidence; automated segmentation is not quality-qualified.
The benchmark now requires explicit domain and reference-label contracts.
The historical imported-mask benchmark is downstream engineering evidence,
not CT-only segmentation or Hijdra-grade validation.

The current development target is a **clinician-assisted research tool**.
Manual regional grading remains useful without a qualified segmentation model.
A separate 100-case Swin segmentation replication and rejected decoder-adaptation
experiment are documented in `research/protocols/`; they do not establish
clinical Hijdra agreement or a reduction in review time. See the validation
report for the evidence associated with each software snapshot.

## Development

Requires Python 3.11 or newer.

```bash
python -m pip install -e '.[test]'
pytest
autohijdra doctor
autohijdra models
```

Optional desktop:

```bash
python -m pip install -e '.[desktop]'
autohijdra desktop path/to/case.json
```

Imported-mask end-to-end flow:

```bash
autohijdra run ct.nii.gz --mask blood_mask.nii.gz --output cases
autohijdra export cases/ct.json --output export
```

CT-only local inference requires an authorized Charité model file and SHA-256:

```bash
autohijdra run ct.nii.gz \
  --model-file /authorized/path/3d_checkpoint_best.pth \
  --model-sha256 8ae5593ec4cca45a5797fa8c8bb6d2af09e8ee7b1b38c3dbe08a79cdbbf54c9b \
  --output cases
```

The model is CC BY-NC 4.0 and is not bundled or downloaded automatically.

Source and pixel-free evidence are released after software verification and
terminal public-cohort accounting pass. Native installers have separate build,
launch, and checksum checks; their availability is reported independently.
A source release does not imply that a macOS, Windows, or Linux installer is
available. See `docs/TECHNICAL_REPRODUCIBILITY.md` for the reproducibility route.

See `docs/USER_GUIDE.md`, `docs/SCORING_PROTOCOL.md`,
`docs/VALIDATION_REPORT.md`, and `docs/AZURE_RESEARCH.md`.

This software is not a medical device and is not a substitute for clinical
judgment.
