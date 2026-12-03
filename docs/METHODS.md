# Methods summary

AutoHijdra is a local-capable Python 3.11 application with a shared headless
engine, Typer CLI, and optional PySide6/pyqtgraph desktop interface.

NCCT data are loaded from conventional single-frame DICOM series or NIfTI.
DICOM slices are ordered in physical patient space and rescaled to HU; source
geometry is represented by a 4x4 affine. Imported masks must match shape and
affine exactly.

The optional Charité nnU-Net v2 model provides six-class aSAH segmentation.
AutoHijdra records model checksums and executes inference in a cancellable local
worker; it does not bundle weights or upload patient data.

Regional processing is performed on the native measurement grid. This release
contains deterministic normalized fourteen-region territories for engineering
navigation and correction only. It computes blood and territory volume from
the affine determinant, mutually exclusive assigned burden, unassigned burden,
slice extent, and distribution descriptors. A transparent ruleset may propose
0–3 grades and abstains after invalid localization/measurement QC. These rules
are not the clinical definition of Hijdra grades.

Automated proposals and reviewed grades remain separate. Review supports direct
grade override, unknown/ungradable states, undo/redo, append-only audit events,
immutable finalized revisions, and invalidation when dependencies change.
Exports redact common identifying fields by default and include machine-readable
results, CSV, printable HTML, and a reproducibility manifest.

See `VALIDATION_REPORT.md` for completed tests and unsupported claims.
