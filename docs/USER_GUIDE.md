# AutoHijdra user guide

AutoHijdra is local research software for recording Hijdra scores on
noncontrast head CT with optional machine assistance. It is not a medical
device and must not be used for patient care. Its regional proposals are
unvalidated. A proposal stays separate from the reviewed grade until a
reviewer explicitly acts on it.

This guide describes the 0.2.1 source and its compatible 0.2.0 workflow. What differs from release 0.1.1 is
listed in
[CHANGELOG.md](../CHANGELOG.md). For a first run, start with the
[quickstart](QUICKSTART.md). Error messages are explained in
[TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## Three ways to work

| Route | You supply | Extra setup | What you get |
| --- | --- | --- | --- |
| Manual CT-only review | CT | none | An empty fourteen-region worksheet. Desktop only. |
| Imported mask | CT and a blood mask on the same grid | anatomy atlas | Regional blood measurements and sparse grade proposals to review |
| CT only with a local model | CT | anatomy atlas, nnU-Net, model files | The same, from a model-predicted mask |

The atlas and the model are third-party, noncommercial assets that are not
part of AutoHijdra. `autohijdra atlas build` and `autohijdra models fetch`
set them up after you accept their licences:
[MODEL_AND_ATLAS_SETUP.md](MODEL_AND_ATLAS_SETUP.md). Nothing is uploaded;
all processing is local.

## Command line

```console
autohijdra --version
autohijdra doctor
autohijdra demo synthetic --output DIR
autohijdra demo verify DIR/synthetic_demo.json
autohijdra atlas build --accept-noncommercial-license [--destination DIR] [--source DIR]
autohijdra atlas verify [DIR]
autohijdra models
autohijdra models fetch --accept-noncommercial-license [--destination DIR] [--model-id ID]
autohijdra models verify [DIR] [--model-id ID]
autohijdra imported-mask CT.nii.gz MASK.nii.gz [--blood-labels 1,2] [--ventricle-labels 2,3] [--case-id ID] [--output CASES]
autohijdra run CT.nii.gz --mask MASK.nii.gz [--blood-labels 1,2] [--case-id ID] [--output CASES]
autohijdra run CT [--device auto|cpu|cuda|mps] [--nnunet-arg=ARG ...] [--case-id ID] [--output CASES]
autohijdra batch DIRECTORY [--blood-labels 1,2] [--output CASES]
autohijdra inspect CASES/ID.json
autohijdra estimate CASES/ID.json --research-unvalidated
autohijdra grade CASES/ID.json [--accept-all] [--set REGION=GRADE ...] [--grades-file FILE] ...
autohijdra finalize CASES/ID.json [--reviewer ID] [--amendment-reason TEXT]
autohijdra export CASES/ID.json [--revision ID|NUMBER|latest] [--output EXPORT]
autohijdra desktop [CASES/ID.json]
```

`autohijdra COMMAND --help` lists every option.

- `doctor` prints versions and, for the desktop packages, the atlas, the
  nnU-Net program and the registered model files, whether each is ready and
  what to do if not. It only reports; it does not fail when an optional piece
  is missing.
- `demo synthetic` writes a tiny synthetic case and checks the scoring
  arithmetic; `demo verify` re-checks its record. See the quickstart.
- `atlas build` builds the anatomy atlas; `atlas verify` checks one.
- `models` lists the registered third-party checkpoints. `models fetch`
  downloads one; `models verify` checks the SHA-256 of every registered file
  in a results directory and reports what is missing.
- `imported-mask` creates a case from a CT and an existing blood mask.
  `run --mask` does the same and also accepts a DICOM folder as the CT.
  `--proposals FILE` on `imported-mask` takes regional proposals from a JSON
  file instead of measuring; it needs no atlas.
- `run` without `--mask` is the CT-only route. It uses the registered 3D
  model under `~/.autohijdra/models` unless `--nnunet-results`,
  `--model-id`, `--model-file`, `--model-sha256`, `--configuration` or
  `--fold` say otherwise. `--device auto` (the default) selects `cuda` only
  when PyTorch reports a CUDA device and `cpu` otherwise. `--nnunet-arg`
  passes one extra argument to nnU-Net and can be repeated.
- `batch` processes every `NAME_ct.nii[.gz]` that has a `NAME_seg.nii[.gz]`
  beside it, prints one line per case, and exits with status 2 if no pair was
  found or any case failed.
- `inspect` prints each region's proposal, reviewed grade and status, and the
  reviewed totals.
- `estimate` adds experimental estimated proposals; see below.
- `grade` enters, accepts or corrects grades; `finalize` records them as an
  immutable revision; `export` writes the export files. See
  [Review rules](#review-rules) and [Export](#export).
- `desktop` opens the review application, optionally on a saved case.

Common options and settings:

- **Atlas location.** `--atlas-directory DIR`, otherwise the environment
  variable `AUTOHIJDRA_ATLAS_DIR`, otherwise `~/.autohijdra/atlas` if an
  atlas is there. The desktop uses the same order.
- **Model location.** `--nnunet-results DIR`, otherwise
  `AUTOHIJDRA_MODELS_DIR`, otherwise `~/.autohijdra/models`.
- **Case identifier.** `--case-id`; by default the input file name without
  `.nii` or `.nii.gz`. Use pseudonymous identifiers.
- **Blood labels.** `--blood-labels 1,2` names the labels of a multi-label
  mask that are blood. By default every nonzero label is.
- **Ventricle labels.** `--ventricle-labels 2,3` names the labels of an
  imported mask that mark a ventricle or blood inside one. By default none.
- **NIfTI header policy.** `--header-policy auto|strict|sform|qform` on
  `run`, `imported-mask` and `batch`, or the environment variable
  `AUTOHIJDRA_NIFTI_HEADER_POLICY`; see [Input geometry](#input-geometry).
- **Errors.** A failed command prints one line starting with `Error:` and
  exits with a non-zero status. `autohijdra --debug COMMAND ...`, or
  `AUTOHIJDRA_DEBUG=1`, shows the full Python traceback instead.

With a 0.2.0 installer, the same commands are arguments of the application's
executable (for example
`AutoHijdra atlas build --accept-noncommercial-license`); started without
arguments it opens the desktop. The 0.1.1 installers contain the desktop
only.

## Inputs

A CT is a NIfTI file, or a folder with one conventional single-frame CT DICOM
series. A blood mask is a NIfTI label image.

**Intensities must be Hounsfield units.** Before measuring or running the
model, AutoHijdra checks the CT and stops with
`Intensities are not in Hounsfield units: ...` when more than 5% of the
voxels exceed 3071 HU, or when the median of the central third of the volume
exceeds 300 HU. Both are signs of an export without its rescale slope and
intercept. Re-export the scan with them applied. The result of this check is
stored with the case as `input_qc`.

**Masks are never resampled.** A mask must have the CT's shape, and its voxel
grid must be the CT's: no corner voxel centre may differ by more than 1% of
the smallest voxel spacing. One further case is accepted: when the CT is
gantry-tilted and the mask's header holds the same grid without the shear
(which is what a tool that stores only a quaternion writes), the two describe
the same voxel array and the CT's geometry is used. Anything else is refused
with the measured displacement.

**Label conventions.** With `--blood-labels`, only the named labels are
measured as blood. Label numbers carry no other meaning by themselves: no
label of an imported mask is read as a ventricle unless `--ventricle-labels`
names it. Named labels mark a ventricle or blood inside one and are used to
outline the ventricular regions on the patient, within 20 mm of the
registered ventricles. A mask written by the supported segmentation model
uses `--blood-labels 1,2 --ventricle-labels 2,3`. The CT-only route declares
these labels itself. The desktop's **Import segmentation** does not declare
ventricle labels; use the command line when you need them.

### Input geometry

- **Gantry-tilted and oblique scans** are read as they are, from NIfTI and
  from DICOM; no image is resampled when it is loaded. Steps that need
  orthogonal voxel axes run on an orthogonal working grid derived from the
  scan: nnU-Net segments a resampled copy of the CT and its labels are mapped
  back to the original grid by nearest neighbour, and the estimated-score
  morphology does the same with the masks. The case records this as
  `geometry_normalization` in the segmentation provenance and as `grid` in
  its `geometry` block. Measurements are reported on the original grid.
- **NIfTI qform and sform.** When both transforms are present and agree
  (within 1% of a voxel at every corner), there is nothing to decide. When
  they disagree, the header policy decides:

  | Policy | Behaviour on a conflict |
  | --- | --- |
  | `auto` (default) | Uses the sform when the qform is the same grid without its shear, which is how standard writers store a tilted scan. Refuses any other conflict and states the displacement between the two transforms. When they share an orientation but state different voxel spacings, the message names both spacings. |
  | `strict` | Refuses every conflict. |
  | `sform` | Uses the sform. |
  | `qform` | Uses the qform. |

  Choose `sform` or `qform` only after checking which one describes the scan,
  for example against the slice spacing in the original DICOM. The policy and
  the measured header facts are stored with the case, and later steps reload
  the files with the same policy.
- **Mask editing** in the desktop works on any view whose two in-plane axes
  are orthogonal, which includes the acquired slices of a tilted scan. A view
  whose plane is itself sheared is read-only.

## Desktop review

Start `autohijdra desktop`.

- **Open** opens a saved case.
- **Open CT** takes a NIfTI file and asks for a workflow: **Manual CT-only
  review**, **Import segmentation** or **Run configured local model**. When an
  imported mask has labels other than 1, you are asked which labels are blood.
- **Open DICOM** takes a folder, asks which series to use if there are
  several, and offers manual review or the configured model.
- **Atlas setup** (toolbar and **Setup** menu) selects the atlas folder and
  checks it. If a workflow needs the atlas and none is configured, a dialog
  says so, explains how to build one, and offers to select a folder.
- **Model setup** (toolbar and **Setup** menu) loads a model profile,
  described in the setup page.

Cases created from the desktop are stored under `~/.autohijdra/cases`, each in
its own directory with a managed copy of the CT.

Select a region in the 14-row worksheet. Then either press **Accept proposal**,
or set a grade from 0 to 3 and press **Override**, or press **Unknown** or
**Ungradable** when no grade can be given. A note typed in the region note
field is stored with that action. **Undo** and **Redo** in the toolbar apply
to grade decisions.

For mask corrections, choose a blood or anatomy brush or eraser, set the brush
diameter in millimetres, and edit the displayed slice. Select the region
before painting its territory. **Undo mask** and **Redo mask** are separate
from grade undo and redo. **Apply Corrections** saves the corrected masks as
new files and recomputes measurements and proposals; painting alone changes
nothing.

Enter a pseudonymous reviewer identifier and any notes. **Start timing**
starts and pauses a review clock; it records time for later study and is not
evidence of time savings. When every region has a disposition, press
**Finalize and save**. To export, pick a finalized revision or the current
draft in the list above **Export selected revision / draft**, press the
button and choose a parent folder.

Problems during processing are reported in the status bar at the bottom of
the window; a missing or unusable atlas also opens a dialog.

## Review rules

AutoHijdra calculates the Hijdra sums from **reviewer-confirmed** regional
grades: cisternal **0–30**, ventricular **0–12**, and combined **0–42**.
The same finalized revision supplies the displayed and exported scores.
An unknown or ungradable region makes its subtotal and the combined total
unavailable; a missing grade is never counted as zero. A complete set of
dispositions is therefore not necessarily a complete numeric score.

Each region begins as `pending`, even when a grade was proposed. A reviewer
can:

- accept the proposal;
- override it with 0, 1, 2, or 3, without editing a mask;
- mark it `unknown`; or
- mark it `ungradable`.

Finalization requires every region to have a current disposition, with no
pending or stale regions. A changed finalized review creates a new immutable
revision; unchanged repeated finalization does not create duplicates. Earlier
revisions are never rewritten. Any later edit, undo or redo, or change to the
CT, mask, atlas, model or ruleset fingerprint invalidates the current
approval, and every stale region must be reviewed again. The audit log only
appends events, including undo and redo.

### Reviewing from the command line

`autohijdra grade` edits the same review state as the desktop:

| Option | Effect |
| --- | --- |
| `--accept-all` | Accept the proposal of every pending region that has one. Applied before the other options of the same command. |
| `--accept REGION` | Accept that region's proposal. |
| `--set REGION=GRADE` | Enter or correct a grade, 0 to 3. |
| `--unknown REGION`, `--ungradable REGION` | Record that no grade can be given. |
| `--note REGION=TEXT` | Note stored with the disposition given to that region in the same command. |
| `--grades-file FILE` | JSON object mapping regions to 0–3, `"accept"`, `"unknown"` or `"ungradable"`. |
| `--reviewer ID`, `--notes TEXT` | Reviewer identifier; case-level note. |
| `--amendment-reason TEXT` | Why an already finalized case is being changed. |

All options except the last three can be repeated. Region names are the
fourteen identifiers that `inspect` prints, such as `left_ambient_cistern`.
A command that names an unknown region, an invalid grade, or the same region
twice changes nothing and says what was wrong.

`autohijdra finalize CASE.json` records a revision and prints its number and
the totals. While any region is pending or stale it changes nothing and lists
those regions.

Cases are JSON documents stored atomically as `<case-id>.json` beside a lock
file. From Python, the same operations are `CaseStore.load_versioned()`,
`ReviewSession.from_dict()`, the session's `accept`, `override`,
`mark_unknown`, `mark_ungradable` and `finalize` methods, and
`autohijdra.export.export_review_bundle()`.

### What the proposals are

The strict rules (`source-linked-hijdra-v2`) propose grade 0 where no blood
is measured in a valid compartment, and grade 1 for a ventricle with a small
posterior layer. They do not turn a filling fraction into grades 1 to 3 for
cisterns, because the original rubric gives no numerical cut-offs. Most
positive regions therefore have no proposal and wait for the reviewer. See
[SCORING_PROTOCOL.md](SCORING_PROTOCOL.md).

**Generate research estimates** in the desktop, or
`autohijdra estimate CASE.json --research-unvalidated`, fills more regions
with morphology-based estimates (`hybrid-estimated-hijdra-research-v2`).
Their thresholds are uncalibrated engineering choices, not published Hijdra
cut-offs. Estimated totals are labelled unreviewed and never become reviewed
grades by themselves. Mask corrections invalidate them. `estimate` works on
any case that was created from a mask or a model, including `run --mask`.

### Regions that are not available

The anatomical regions come from registering a template to the scan
(`registered-derived-atlas-patient-refined-v3`). They are search compartments
defined by this project, not validated anatomy; see
[ANATOMY_PROTOCOL.md](ANATOMY_PROTOCOL.md).

Availability is decided per region:

- A region that lies outside the scan's field of view, or that was not found
  near the scan after registration, has no proposal and no estimate. Its
  entry states the reason, for example "outside the scan field of view". The
  other regions keep their proposals.
- Each region's `region_availability` entry in the case records whether it is
  present, its voxel count, the share of the registered region that falls
  inside the scan (`fov_coverage`), and its source. For ventricles the source
  is `patient_ventricle` when the outline comes from the segmentation,
  `atlas` when it comes from registration alone, and `atlas_fallback` when a
  segmentation was available but contained no part of that ventricle, so the
  registered outline was kept where nothing else was segmented. If other
  segmented structures cover that outline completely, the ventricle is
  unavailable with the reason "registered ventricle territory is entirely
  occupied by other segmented structures".
- Quality checks have a scope. A failed `case` check (for example a label
  image that is not three-dimensional, or CT intensities that are not
  Hounsfield units) withdraws every proposal. A failed `region` check
  withdraws only that region.
- An estimated subtotal is empty unless each of its regions has an estimate,
  and the estimated total is empty unless both subtotals exist. A reviewer
  can still grade an unavailable region from the image, or mark it
  ungradable.
- If no region at all lies inside the scan, or the registration is rejected
  as implausible, the case fails with a message that says which.

## Export

An export directory contains:

- `review.json`, with an explicit export schema version;
- `review.csv`, one row per region plus summary rows;
- `review.html`, a simple printable report; and
- `manifest.json`, with the dependency fingerprint, the selected revision,
  checksums of the three review files, the runtime and package versions, the
  SHA-256 of the CT, the mask and the localization (`input_hashes`), and the
  model provenance when a model produced the mask (`models`).

`autohijdra export CASE.json` exports the approved revision of a finalized
case, or a labelled draft of unfinished work. `--revision` selects a
finalized revision by number, by identifier, or as `latest`. The desktop
button does the same for the revision selected in its list. A finalized
export refers to one immutable revision.

Before sharing an export, read it. Exports leave out:

- fields with common identifying names (patient name, record number, birth
  date, accession number, source and DICOM paths);
- every absolute file path and home-directory name, wherever it occurs, also
  inside messages. Each is replaced by `[redacted-path]`. The atlas is
  identified by file name and SHA-256;
- all notes and amendment reasons. There is no switch to include them; they
  stay in the case file only.

Exports keep the case identifier and the reviewer identifier you entered.
Use pseudonymous identifiers. The case file itself (`CASES/ID.json`) is not
an export: it contains local paths and notes.

## Known limitations

- The regional proposals, the estimated-score mode and the atlas regions are
  unvalidated. No expert Hijdra grades have been compared with any of them.
- Only the registered 3D checkpoint is supported for CT-only processing. The
  2D checkpoint has no pinned SHA-256 and `models fetch` refuses it.
- The public-data results of release 0.2.0 come from a rerun on the cohorts
  that were used to find the defects it corrects. They are not an untouched
  test. The full list is in [LIMITATIONS.md](LIMITATIONS.md).
- Manual CT-only review has no command-line entry point; `run` needs either a
  mask or the model. Use the desktop for manual review.
- A general shear, where no two voxel axes are orthogonal, is mapped to and
  from the working grid by nearest neighbour, so single-voxel differences at
  label boundaries are possible. Gantry tilt, where only the stacking axis is
  sheared, maps back exactly.
- On Windows the installed application is a windowed program: output of
  commands given to it is visible only when redirected to a file.
- Installers and the wheel build are produced by CI; installers are unsigned.

Measured behaviour of release 0.1.1 on public data, including failure counts,
is in [PUBLIC_DATA_REPRODUCTION.md](PUBLIC_DATA_REPRODUCTION.md).
