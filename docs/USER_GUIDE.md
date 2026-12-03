# AutoHijdra user guide

AutoHijdra is a local-first research application for reviewing automated
Hijdra score proposals. It is not a diagnostic device. A proposal remains
separate from the reviewed grade until a reviewer explicitly acts on it.

## Install and check

Install the package and run:

```console
python -m autohijdra doctor
```

The review, persistence, CLI, and export modules do not require GUI packages.
For the desktop application, install the `desktop` optional extra and run
`python -m autohijdra desktop [CASE.json]`.

## CT-only and imported-mask workflows

### Desktop manual and assisted review

Launch `autohijdra desktop`, choose **Open CT**, and select manual CT-only
review when no compatible mask/model is available. DICOM intake also supports
manual review without a configured model. Each case receives a unique local
directory; manual intake keeps a managed CT copy.

Select a region in the 14-row worksheet, enter a grade 0–3, and use the override
action to record it. An automatic proposal can instead be explicitly accepted.
Use unknown/ungradable when a numeric decision cannot be made.

For corrections, choose blood brush/erase or an available anatomy brush/erase,
set the physical brush diameter, and edit the displayed slice. Select the
anatomical region before painting its territory. Mask undo/redo is separate
from grade undo/redo. **Apply Corrections** persists the versioned masks; merely
painting does not update proposals or finalize a score. Resolve note drafts
with a review action before leaving the case.

Enter a pseudonymous reviewer identifier and any local notes. Start or pause
the review timer explicitly. Once all regions have a current disposition,
finalize and save. Select a finalized revision for desktop export; later
amendments do not rewrite earlier revisions. The final score summary is
displayed as cisternal /30, ventricular /12, and combined /42.

### Configured-model CLI

For a NIfTI CT and an authorized local research-model checkpoint:

```console
python3 -m autohijdra run scan.nii.gz \
  --model-file /authorized/path/3d_checkpoint_best.pth \
  --model-sha256 8ae5593ec4cca45a5797fa8c8bb6d2af09e8ee7b1b38c3dbe08a79cdbbf54c9b \
  --output cases
```

The Charité weights are noncommercial research assets and are not bundled or
downloaded automatically. The configured nnU-Net v2 runtime must be available.
CT-only output remains a research-stage proposal: verify overlays and every
regional grade before finalization. Do not interpret a completed run as
validated anatomy or a clinically final Hijdra score.
For an existing expert or externally generated mask:

```console
python3 -m autohijdra run scan.nii.gz --mask mask.nii.gz --output cases
```

Binary masks treat every nonzero label as blood. Multiclass model output keeps
SAH/IVH blood separate from normal ventricle and other labels.

## Review semantics

### Required final output

AutoHijdra calculates the Hijdra sums from **reviewer-confirmed** regional
grades: cisternal **0–30**, ventricular **0–12**, and combined **0–42**.
The same finalized revision must supply the displayed and exported scores.
An unknown or ungradable region makes its affected subtotal and the combined
total unavailable. A complete disposition of all regions is not necessarily
a complete numeric score.

Each region begins as `pending`, even when automation proposed a grade.
A reviewer can:

- accept the proposal;
- directly override it with 0, 1, 2, or 3 without editing a mask;
- mark it `unknown`; or
- mark it `ungradable`.

Changes support undo and redo. Finalization requires every region to have a
current disposition, with no pending or stale regions. A changed finalized
review creates a new immutable revision; unchanged repeated finalization does
not create duplicate revisions. Prior revisions are never rewritten. Any
later review edit, undo/redo, or dependency
fingerprint change invalidates the current approval. The audit log only
appends events, including undo and redo events.

Cases are JSON documents stored atomically as `<case-id>.json`. Reopen them
with `CaseStore.load()` and `ReviewSession.from_dict()`.

The desktop viewer supports all fourteen review decisions, undo/redo, save,
and finalization. It displays the CT and overlays when the saved artifact paths
remain available.

Long-running inference runs on a background worker. Closing a case does not
make an unreviewed proposal final. If the CT, segmentation, atlas, model, or
ruleset dependency fingerprint changes, prior approval becomes stale and every
region requires re-review.

### Corrected masks and reproducibility

Blood corrections remain binary; available anatomical territory labels retain
their distinct region identities. Applying corrections saves new mask artifacts
without replacing the source masks and recomputes available measurements and
proposals. It does not make those proposals clinically validated. Review every
stale region again before finalizing the corrected version.

Brush sizes refer to physical millimetres. Canonical display transformations
must map edits back to the original voxel grid without interpolation. Unsupported
oblique/sheared geometry must not be edited as if it were ordinary axial data.
NIfTI files with conflicting qform/sform geometry are rejected; resolve the
source ambiguity rather than guessing orientation.

Review timing is explicitly started, paused, and resumed. Saved elapsed review
time excludes application downtime and is separate from processing duration.
These logs support a future study; they do not demonstrate clinical time savings.

## Export

```console
python -m autohijdra export cases/anonymous-001.json --output results
```

This writes:

- `review.json`, with an explicit export schema version;
- `review.csv`, with regional rows and a summary total;
- `manifest.json`, with dependency fingerprint, model metadata, runtime, and
  package versions; and
- `review.html`, a simple printable report.

Exports omit common PHI fields and source-path fields by default. Use
pseudonymous case identifiers and inspect any data added by integrations
before sharing an export. The CLI intentionally provides no switch to include
sensitive fields.

Finalized exports refer to a selected immutable revision; an unfinished working
review must be labeled as a draft. Reopening and exporting must not substitute
newly edited masks or grades into an older finalized record.

## Other commands

- `inspect CASE.json` prints review status counts.
- `models` reports model-registry availability.
- `run INPUT` accepts a NIfTI image or supported DICOM directory.
- `batch DIRECTORY` processes paired `*_ct`/`*_seg` NIfTI research files.
