# Methods summary

This page describes release 0.2.0. AutoHijdra is research software; none of
the methods below has been validated against expert Hijdra grades. Two
public-data evaluations exist: the first was run with release 0.1.1, whose
methods differ in the points marked "since 0.1.1", and the second, the v2
corrected rerun, with the methods described here
([VALIDATION_REPORT.md](VALIDATION_REPORT.md),
[LIMITATIONS.md](LIMITATIONS.md)).

AutoHijdra is a local Python application (3.11 or newer) with a shared
headless engine, a Typer command line, and an optional PySide6/pyqtgraph
desktop interface.

## Input

Noncontrast CT is loaded from a conventional single-frame DICOM series or
from NIfTI. DICOM slices are ordered in physical patient space and rescaled
to HU. Source geometry is represented by a 4×4 affine and is never altered:
a gantry-tilted series is stored with its sheared affine, and no pixel is
resampled on loading (since 0.1.1).

**NIfTI header.** When qform and sform are both set and disagree by more than
1% of the smallest voxel spacing at any corner voxel centre, a header policy
decides (since 0.1.1). `auto`, the default, uses the sform when the qform is
the shear-free quaternion storage of the same grid, and refuses every other
conflict, reporting the displacement and, when the transforms differ only in
voxel spacing, both spacings. `strict` refuses every conflict; `sform` and
`qform` use the named transform. The policy and the measured header facts are
recorded with the case.

**Intensity check.** A CT is refused when more than 5% of its voxels exceed
3071 HU (the top of the 12-bit CT scale) or when the median of the central
third of the volume exceeds 300 HU (since 0.1.1). Both bounds are physical
plausibility limits, not fitted to any cohort. The check
(`ct_intensity_domain`, case scope) is recorded as `input_qc`.

**Masks.** An imported mask must have the CT's shape and voxel grid: no
corner voxel centre may be displaced by more than 1% of the smallest voxel
spacing. A mask whose header is the quaternion (shear-free) storage of a
tilted CT's grid is accepted as the same voxel array, and the CT's affine is
used; the rule that established the match is recorded (`GridMatch.basis`).
Masks are never resampled.

## Segmentation

The optional Charité nnU-Net v2 model provides six-class aSAH segmentation
(SAH, IVH, ventricle, ICH, aneurysm, subdural). AutoHijdra verifies the
checkpoint and its `plans.json` and `dataset.json` against pinned SHA-256
values before running inference in a cancellable local subprocess. Weights
are not bundled; an explicit command downloads them after a licence
acknowledgement. No patient data are uploaded.

nnU-Net requires orthogonal voxel axes. For a scan whose axes are not
orthogonal, AutoHijdra derives an orthogonal working grid deterministically
from the native grid, resamples the CT onto it (linear interpolation), runs
the model there, and maps the labels back to the native grid by nearest
neighbour (since 0.1.1; `src/autohijdra/geometry.py`). For gantry tilt, where
only the stacking axis is sheared, each native slice maps onto exactly one
working slice and the label round trip is exact. The normalization applied is
recorded in the segmentation provenance as `geometry_normalization`. Blood is
the union of the SAH and IVH classes.

## Regions

Regional processing is performed on the native grid. A CT template is
registered to the scan, and a project-derived label volume with fourteen
search regions is transferred with nearest-neighbour interpolation
(`registered-derived-atlas-patient-refined-v3`). The regions are engineering
search compartments, not traced cisterns, and have not been reviewed by an
anatomist; see `ANATOMY_PROTOCOL.md`.

### Registration

The template is a skull-stripped brain; a clinical head CT also contains
skull, scalp and table. Registration therefore runs on an image derived
from the scan, and the stored CT is never modified
(`src/autohijdra/anatomy/localization.py`):

1. Values are clamped to -1024 to 3071 HU.
2. The scan is block-averaged to at most 2 mm and resampled linearly onto an
   isotropic 2 mm grid aligned with the scanner axes, together with a mask
   of the grid points that lie inside the scan. Thick, thin, oblique and
   gantry-tilted grids are all handled this way.
3. Candidate voxels are those strictly between 0 and 100 HU.
4. The candidates are opened by 4 mm (eroded, reduced to the largest
   connected component, dilated back within the candidates) and holes are
   filled. The result is the intracranial mask. It removes skull, scalp and
   table and leaves an already skull-stripped scan unchanged.
5. The registration image is the windowed intensity inside the mask and zero
   elsewhere, cropped to the mask plus 20 mm.

The transform is initialised by placing the centroid of the intracranial
mask on the centroid of the template's non-zero voxels. Five fixed pitch
angles (0, 20 and 40 degrees in both directions) are tried on the two
coarse levels, and the start with the best metric value continues. The
metric is Mattes mutual information with 32 bins, evaluated at every grid
point inside the scan, with no random sampling. A rigid stage is followed
by an affine stage, each at 8, 4 and 2 mm with 4, 2 and 0 mm smoothing,
optimised by regular-step gradient descent (first step one voxel of the
level, relaxation 0.5, minimum step 0.01 voxel, at most 200 iterations per
level). Each level keeps the best iterate it evaluated. Registration runs
on one thread, so the same scan gives the same labels on every run and
machine setting; other parts of the program are not restricted.

A result is accepted only if it is anatomically plausible. All four must
hold. The limits come from anatomical ranges (head size and shape, gantry
tilt, neck position; the derivation is in the source), not from evaluation
results. The scale, rotation and determinant limits were set before the
registration was run on any evaluation cohort; the overlap limit was raised
from 0.7 to 0.8 during development after a deliberately compressed
synthetic head passed at 0.7, which changed the outcome of no cohort scan:

| Check | Limit |
| --- | --- |
| Determinant of the transform | positive (no mirroring) |
| Scale factors (singular values) | each between 2/3 and 1.5 |
| Rotation | at most 60 degrees |
| Overlap of the warped template brain with the intracranial mask (Dice) | at least 0.8 |

A result outside these limits is rejected: the case has no regions and
fails with `registration rejected as anatomically implausible`, followed by
the measured values. The limits are deliberately loose. They catch gross
failures, such as an atlas compressed onto part of the head or a scan whose
header states a wrong slice spacing; they do not show that an accepted
placement is accurate. The complete record (preparation, starts, metric per
level, scale factors, rotation, overlap, verdict) is stored in the case
evidence under `localization.metadata.registration`.

### Ventricles from the segmentation

When the segmentation declares labels for ventricle or intraventricular
blood (the supported model does; an imported mask does only with
`--ventricle-labels`), each such voxel within 20 mm of a registered
ventricle is assigned to the nearest ventricular region. Voxels farther
away keep their registered label and are counted. A ventricle of which the
segmentation contains no part keeps its registered outline where no other
structure was segmented; its source is recorded as `atlas_fallback`.

Segmented ventricle takes precedence over registered cistern territory at
the same voxels. The evidence records, per cistern, how many voxels of its
registered territory were reassigned
(`ventricle_refinement.cistern_territory`). A cistern whose whole territory
is reassigned is unavailable with the reason `registered territory is
entirely occupied by the segmented ventricles`. This matters most for the
interhemispheric fissure, whose atlas territory is small (1.9 mL) and lies
within 8 mm of the atlas ventricles: when a patient's ventricles are larger
than the template's, much of that territory is reassigned. See
`LIMITATIONS.md`.

Availability is decided per region (since 0.1.1). A region that lies outside
the field of view, or that is not found near the scan after registration,
is recorded as unavailable with a reason and with the share of the registered
region inside the scan; the other regions are unaffected. Quality checks
carry a scope: a failed case-scope check withdraws every proposal, a failed
region-scope check withdraws that region. A case fails only when no region is
usable or the registration is rejected.

## Measurement and proposals

Per region, AutoHijdra computes blood and territory volume from the affine
determinant, mutually exclusive assigned burden, unassigned burden, slice
extent, and distribution descriptors.

The strict ruleset (`source-linked-hijdra-v2`) proposes grade 0 where no
blood is measured in a valid compartment and grade 1 for a narrow ventricular
sedimentation pattern. It abstains otherwise, after failed measurement
checks, and for an unavailable region, in which case the abstention states
the region's reason.

An optional, uncalibrated estimated mode
(`hybrid-estimated-hijdra-research-v2`) proposes grades 1 to 3 from
morphology; see `SCORING_PROTOCOL.md`. Its morphology is computed in
voxel-index space with per-axis spacing: axis-aligned and oblique grids are
used as stored, and a sheared grid is first resampled by nearest neighbour
onto its orthogonal working grid. A subtotal is given only when each of its
regions has an estimate. Neither ruleset is the clinical definition of Hijdra
grades.

## Review and export

Automated proposals and reviewed grades remain separate. Review supports
direct grade override, unknown and ungradable states, undo and redo,
append-only audit events, immutable finalized revisions, and invalidation
when dependencies change. The same operations are available in the desktop
and from the command line. Sums are computed from reviewed grades only, and a
missing grade is never counted as zero.

Exports contain machine-readable results, CSV, printable HTML and a manifest
with the hashes of the inputs and the model provenance. They leave out common
identifying fields, every local file path and all free-text notes.

See `PUBLIC_DATA_REPRODUCTION.md` for the public-data evaluation of release
0.1.1 and `VALIDATION_REPORT.md` for the development history and unsupported
claims.
