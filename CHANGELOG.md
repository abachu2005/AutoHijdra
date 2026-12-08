# Changelog

Notable changes by release. AutoHijdra is research software and not a medical
device; no entry here is a claim of clinical accuracy.

## 0.2.1

Patch changes below describe source behavior, not observed publication.
The versioned release's `publication-attestation.json`,
`verification-attestation.json` and `SHA256SUMS.txt` establish release identity,
CI results and asset digests. See
[release verification](docs/RELEASE_NOTES_0.2.1.md#verification-and-publication)
and the engineering [technical handoff](docs/TECHNICAL_HANDOFF_0.2.1.md).

- Estimator detects dominant-direction ties within `1e-12` and
  deterministically withholds estimates at exact 45 degrees. The v0.2.0
  issue below remains a historical record, not a current patch bug claim.
- Separate pixel-free closure bridge retains historical source/configuration
  hashes and rebuild inputs; release attestations identify verified archives.
  Frozen `research/reproducibility/v2/` evidence and v0.1.1 figures are
  unchanged; separately labeled real-data workflow results do not replace them.
- Six verified historical registration-development timing samples (eight
  cases each, three cohorts × new/old modes) are recorded separately from
  whole-pipeline run times; no reader-time savings claim.
- Setup guidance uses explicit nnU-Net `--disable_tta -npp 1 -nps 1`
  arguments. The public-source real-data route acquires permitted assets
  and records separate cohort accounting, correction/review/export checks
  and processing-source equivalence for the release gate.
- Component-level installer attribution inventories and source/replacement
  notices replace basename-only coverage. Build records, not this entry,
  establish platform packaging and deployed-download verification.
- Zenodo is user-deferred. Historical Valkyrie v0.1.1 job `11625` completed;
  authorized independent artifact intake remains outstanding, separate from
  v2/v0.2.1 evidence. PyPI, signing and clinical work are outside scope.

## 0.2.0 — 2026-12-05

Changes since 0.1.1. Release 0.2.0 corrects the defects that the public-data
evaluation of 0.1.1 exposed and was run again on the same three public
cohorts (the "v2 corrected rerun"). That rerun is post-correction evidence
on cohorts that were used to find the defects; it is not an untouched test
and not clinical validation. The 0.1.1 evaluation numbers describe release
0.1.1 only and are kept unchanged. Details are in
[docs/RELEASE_NOTES_0.2.0.md](docs/RELEASE_NOTES_0.2.0.md); known
limitations are in [docs/LIMITATIONS.md](docs/LIMITATIONS.md).

### Public-data results

Three cohorts, never pooled; failures and refusals stay in the denominators.
No expert regional Hijdra grades exist for these cohorts, so regional
results are counts of availability, not of correctness.

- BHSD scans with annotated SAH, 109 scans: 108 segmented and scored, 1
  refused (not in Hounsfield units); mean union Dice 0.243, median 0.211,
  over 108 scans (0.1.1: 0.245 over 106). Atlas registration accepted for
  101 scans and rejected for 7. Complete estimated total for 99 of 109
  (0.1.1: 14), partial for 2.
- Seg-CQ500, 51 scans: 51 segmented and scored (0.1.1: 19); mean union Dice
  0.449, median 0.488, as overlap on an incomplete task (the model has no
  epidural class). The mean rose because 32 gantry-tilted scans are scored
  for the first time; the model is unchanged. No regional stage was run.
- Río Hortega, 100 scans: a replay of another model's stored predictions
  through the regional stages, with no segmentation run; registration
  accepted and a complete estimated total for 100 of 100 (0.1.1: 96).
- Case-by-case comparison with the 0.1.1 run: no unaccepted regression.
  Seven BHSD scans are accepted regressions, declared before the rerun. On
  the scans scored in both runs (105 BHSD, 19 Seg-CQ500) the union Dice is
  identical.
- Correction: replaying the 0.1.1 registration shows that it placed the
  atlas implausibly on every replayed BHSD and Seg-CQ500 scan and on 6 of
  100 Río Hortega scans (development evidence, not part of the rerun). The
  regional outputs published for BHSD with 0.1.1 should not be used.

Tables, denominators and the records are in
[docs/VALIDATION_REPORT.md](docs/VALIDATION_REPORT.md) and
`research/reproducibility/v2/`; how to check them is in
[docs/PUBLIC_DATA_REPRODUCTION.md](docs/PUBLIC_DATA_REPRODUCTION.md).

### Input handling

- Gantry-tilted (sheared) and oblique scans load, from NIfTI and from DICOM.
  nnU-Net and the estimator run on a derived orthogonal working grid and
  labels are mapped back to the scan's own grid; the segmentation provenance
  records this under `geometry_normalization`.
- NIfTI files whose qform and sform disagree are handled by a header policy:
  `auto` (default), `strict`, `sform` or `qform`, set with `--header-policy`
  on `run`, `imported-mask` and `batch` or with
  `AUTOHIJDRA_NIFTI_HEADER_POLICY`. `auto` accepts a disagreement that is
  explained by shear and refuses any other, naming the measured displacement;
  two transforms that state different voxel spacings are refused with both
  spacings named.
- A mask is matched to its image by physical position (grid corners within
  1 % of the smallest voxel dimension). A mask whose header is the shear-free
  quaternion form of its tilted image's grid is accepted as the same voxel
  array. Masks are never resampled.
- No label of an imported mask is read as a ventricle unless it is named
  with the new `--ventricle-labels` option (`run --mask`, `imported-mask`,
  `batch`). Earlier releases read labels 2 and 3 of any imported mask as
  intraventricular blood and ventricle, which misread masks that use those
  numbers for other classes. The CT-only route declares the model's labels
  itself and is unchanged. The evaluation runner takes ventricle labels from
  the documented class names of a label mapping.
- An image whose intensities are not in Hounsfield units is refused before
  any processing (case-level check `ct_intensity_domain`: more than 5 % of
  voxels above 3071 HU, or a median above 300 HU in the central third of the
  volume). The message begins "Intensities are not in Hounsfield units" and
  says how to re-export. The check is recorded in the case evidence under
  `input_qc`.

### Regions, proposals and quality control

- Region availability is per region. A region that lies outside the field of
  view, or is not found near the scan after registration, is marked
  unavailable with a reason and gets no proposal; the other regions are
  unaffected. Proposed totals are empty unless every required region is
  available. A ventricle that cannot be refined from the patient's own
  anatomy falls back to the atlas region and is marked `atlas_fallback`.
  Quality-control checks state whether they apply to the case or to a region.
- Version strings changed with the behaviour: estimator
  `hybrid-estimated-hijdra-research-v2`, localisation method
  `registered-derived-atlas-patient-refined-v3`, strict scorer
  `source-linked-hijdra-v2`.
- A failed nnU-Net run reports its cause in one line, for example "nnU-Net
  exited with status 1: RuntimeError: ...", with the full error output kept
  in the failure details.

### Registration

The registration of the atlas was redesigned for raw (not skull-stripped)
head CT. The full description is in `docs/METHODS.md`.

- Registration runs on an image derived from the scan; the stored CT is
  never modified. Values are clamped to -1024 to 3071 HU, the scan is
  resampled onto an isotropic 2 mm grid, voxels strictly between 0 and
  100 HU are opened by 4 mm and reduced to the largest connected component
  to give an intracranial mask, and the registration image is the windowed
  intensity inside that mask. Thick, thin, oblique and gantry-tilted grids
  are handled the same way, and an already skull-stripped scan is left
  unchanged.
- The transform starts with the centroid of the intracranial mask on the
  centroid of the template. Five fixed pitch angles (0, 20 and 40 degrees
  in both directions) are tried on the two coarse levels and the best
  continues. The metric is Mattes mutual information with 32 bins,
  evaluated at every grid point inside the scan, with no random sampling. A
  rigid stage is followed by an affine stage, each at 8, 4 and 2 mm.
- Registration runs on one thread, so the same scan gives the same labels
  on every run and machine setting.
- A result is accepted only if the determinant of the transform is positive
  (no mirroring), every scale factor lies between 2/3 and 1.5, the rotation
  is at most 60 degrees, and the warped template brain overlaps the scan's
  intracranial mask with a Dice of at least 0.8. A result outside these
  limits is rejected: the case has no regions and fails with `registration
  rejected as anatomically implausible`, followed by the measured values.
  The limits catch gross failures; they do not show that an accepted
  placement is accurate.
- The complete record (preparation, starts, metric per level, scale
  factors, rotation, overlap, verdict) is stored in the case evidence under
  `localization.metadata.registration`.
- In 0.1.1, registration on scans that include the skull often compressed
  the atlas onto part of the head without failing any check.

### Ventricle refinement and per-cistern reporting

- Ventricle refinement from the segmentation is limited to 20 mm from the
  registered ventricles. Segmented ventricle voxels farther away keep their
  registered label and are counted.
- Segmented ventricle takes precedence over registered cistern territory at
  the same voxels. The case evidence records, for each of the ten cisterns
  and fissures, how many voxels of its registered territory were reassigned
  to ventricles (`ventricle_refinement.cistern_territory`), and the
  evaluation summary reports the share per cistern and cohort. A cistern
  whose whole territory is reassigned is unavailable with the reason
  `registered territory is entirely occupied by the segmented ventricles`.
- This affects the interhemispheric fissure most: on BHSD a median of 66.7%
  of its registered territory was reassigned (more than half in 68 of 101
  localized scans). See `docs/LIMITATIONS.md`.

### Command line

- New commands: `autohijdra grade` (enter, accept or correct grades, mark
  regions unknown or ungradable, add notes) and `autohijdra finalize`, so a
  case can be reviewed and finalised without the desktop application;
  `autohijdra atlas build` and `autohijdra atlas verify`;
  `autohijdra models verify` and `autohijdra models fetch`;
  `autohijdra demo synthetic` and `autohijdra demo verify`;
  `autohijdra --version`.
- `autohijdra export` works on finalised cases (in 0.1.1 it failed) and takes
  `--revision`.
- `autohijdra run` takes `--device` (`cpu`, `cuda` or `mps`; when not given,
  `cuda` if PyTorch reports a CUDA device and `cpu` otherwise),
  repeatable `--nnunet-arg`, `--configuration`, `--fold`, `--model-sha256`
  and `--companion-sha256`. Checksums of the registered model's companion
  files are looked up in the registry.
- `autohijdra imported-mask` and `autohijdra batch` take `--blood-labels`.
  The default case id of a `.nii.gz` file no longer keeps `.nii`.
- A case made with `run --mask` can be given estimated grades.
- The atlas is looked up in `--atlas-directory`, then `AUTOHIJDRA_ATLAS_DIR`,
  then the `.autohijdra/atlas` folder in the user's home directory; a missing
  atlas is reported with the command that builds one. Model files default to
  `AUTOHIJDRA_MODELS_DIR` or the `.autohijdra/models` folder.
- `autohijdra doctor` reports SimpleITK, the atlas, the nnU-Net executable
  and the registered model files.
- A user error prints one line beginning `Error:` and exits with status 1.
  `--debug` or `AUTOHIJDRA_DEBUG=1` shows the traceback.

### Desktop application

- "Atlas setup" on the toolbar and in a new Setup menu chooses the atlas
  folder; a dialog, not only a status-bar line, explains a missing atlas and
  how to build one.
- A `~` in the nnU-Net executable of a model profile is expanded.
- Finalised cases record input checksums and model provenance in the same way
  as cases finalised from the command line.

### Export

- Export removes, by value, absolute file-system paths and home-directory
  names anywhere in the exported content and writes `[redacted-path]` in
  their place. This also cleans cases created with 0.1.1, whose evidence
  recorded the absolute atlas location.
- The export manifest carries `input_hashes` and `models` where the case
  recorded them, and the revision number.

### Model, atlas and licences

- One model registry, shipped inside the package
  (`src/autohijdra/resources/models.json`); the second copy under
  `resources/` is gone. The SHA-256 of the 3D checkpoint, mistyped in 0.1.1
  (66 characters), is corrected, which is what made CT-only runs from the
  command line stop with "Expected checksum required for selected model
  metadata: plans.json". The 2D checkpoint has no SHA-256 and is marked
  unverified.
- `autohijdra models fetch --accept-noncommercial-license` downloads the
  registered third-party files from their pinned sources and verifies them;
  `autohijdra atlas build --accept-noncommercial-license` downloads the
  template files and builds the atlas. Neither runs without the flag, and
  neither asset is bundled. At the time these 0.2.0 notes were written, the
  real model download had not been run through the new command; current
  acquisition verification belongs to the separate real-data release record.
- Optional `nnunet` extra (`pip install '.[nnunet]'` from source) declaring
  nnunetv2 and torch.
- `LICENSE` is the complete Apache-2.0 text; new `NOTICE` and
  `THIRD_PARTY_NOTICES.md`. The installer build collects third-party licence
  texts, including the LGPL and GPL texts for Qt and PySide6, into a
  `licenses` folder. Published 0.2.0 installer build results are recorded in
  that release's attestations; 0.2.1 strengthens component-level coverage.
- The frozen application passes command-line arguments to the command-line
  interface, so installer users can run `demo`, `atlas` and `models`
  commands.
- `docs/THIRD_PARTY_ASSETS.md` and `resources/datasets.json` state the
  licence reading applied to BHSD (CC BY-NC-ND 4.0, against an MIT statement
  on the dataset card) and to CQ500 (CC BY-NC-SA 4.0 plus its end-user
  agreement, from archived copies of the offline original host), with the
  evidence.
- Atlas manifest (`resources/atlases/manifest.json`): the template licence is
  stated once, as CC BY-NC-SA 4.0, with the upstream commit and checksums.

### Public-data evaluation tools

- `prepare_public_worker_evaluation`, `prepare_seg_cq500_evaluation`,
  `stage_public_archives`, `correct_seg_manifest` and
  `summarize_public_freeze` take their directories, model description and
  output names as options and no longer depend on files that are not in the
  repository. Example configurations are in `research/examples/`.
- `stage_public_archives` pins the BHSD archive to a repository revision and
  requires `--accept-dataset-terms`.
- `summarize_public_freeze` derives its counts from the results;
  `--expect v0.1.1` reproduces the committed 0.1.1 summary byte for byte.
- The generators can write the header policy (`--header-policy`,
  `--case-header-policies`), per-case flags (`--flag-cases`) and class names
  into the frozen configuration. With class names on both sides the runner
  adds a descriptive `class_confusion` block per case and
  `class_confusion_by_dataset` to the summary.
- Declaration files fix case-level decisions before a run. The per-case
  header policies, the descriptive flags and the accepted regressions of
  the v2 corrected rerun are in `research/protocols/public_ct_v2/`, and its
  protocol is `research/protocols/public_ct_v2_corrected_rerun.md`.
- New `compare_public_evaluations` compares two runs of the same cohorts
  case by case. It refuses runs whose case lists or CT checksums differ,
  lists every case that completed before and failed after, lost its
  segmentation score, changed its union Dice by more than 1e-9, lost its
  localization or lost a complete estimated total, and exits with status 1
  unless each such case is covered by `--accepted-regressions`, a file of
  written reasons.
- New `build_v2_evidence` turns a worker's pixel-free results archive into
  the published evidence: a per-cohort summary, the transitions file and
  the per-case records, with the worker's paths shortened. It refuses a
  smoke run and a protocol file that differs from the one frozen with the
  run.
- The evaluation runner records the input check, the registration record
  and each region's availability per case.
- `public_dataset_ingest audit` accepts a dataset root reached through a
  symbolic link and still rejects links inside the dataset.
- The publication builder (`build_technical_evidence`) keeps public
  documentation and dataset links intact and still removes local paths,
  account names, private endpoints and signed query strings. It now includes
  the community files, issue forms, example configurations,
  `docs/RELATED_WORK.md`, the v2 declarations and the v2 evidence, including
  the per-case record archive, whose members it parses and checks before
  publishing it byte for byte.
- The publication builder reads an optional, unpublished list of private
  names (`infra/private-identifiers.txt`), replaces a listed name in
  Markdown and refuses to write an archive in which another file contains
  one. Reason: the 0.1.1 repository names the project's private storage
  account in three files (`docs/AZURE_RESEARCH.md`, a protocol and
  `research/tools/run_swin_replication.py`). A name is not a credential and
  the account allows neither anonymous nor shared-key access, but it did not
  need to be published. Release 0.2.0 no longer contains it;
  `run_swin_replication.py`, a historical upload script for that account, is
  no longer published and remains in the 0.1.1 source.

### Known issue in the historical 0.2.0 release

- On a grid rotated in-plane by exactly 45 degrees the estimated mode either
  estimates as on the unrotated grid or withholds all estimates ("Grid is
  too oblique to identify a slice axis"), depending on the platform's
  rounding; Windows withholds, Linux and macOS estimate. No grade differs.
  Left unchanged so that the released source is the source of the v2
  corrected rerun ([docs/LIMITATIONS.md](docs/LIMITATIONS.md), section 5.3).
  The 0.2.1 patch changes this to deterministic abstention;
  it does not change the historical source or evidence.

### Release process

- The release is assembled by `.github/workflows/release-build.yml` from the
  tagged commit: verification of the installed wheel, source and evidence
  archives, three installers, download manifest, attestation and checksums.
  Assets go to a draft release, every uploaded digest is compared with the
  checksum list, and only then is the release published. Started by hand on
  a branch, the workflow builds and checks everything and publishes
  nothing.
- Every installer build now runs the synthetic demo through the
  application's command line (`packaging/verify_build.py --command-line`),
  in addition to the licence-notice check and the offscreen start.
- `research/golden/` is regenerated for the release
  (`commit_golden_verification --replace`) from a passing run of the
  published source.

### Documentation and project files

- `README.md`, `docs/QUICKSTART.md`, `docs/USER_GUIDE.md`,
  `docs/MODEL_AND_ATLAS_SETUP.md`, `docs/TROUBLESHOOTING.md`,
  `docs/METHODS.md` and `docs/PUBLIC_DATA_REPRODUCTION.md` describe release
  0.2.0. New: `docs/LIMITATIONS.md` (all known limitations,
  each with its measurement), `docs/RELEASE_NOTES_0.2.0.md`,
  `docs/RELATED_WORK.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`,
  `SECURITY.md`, issue forms and a pull-request template.
- `docs/VALIDATION_REPORT.md`, `docs/PUBLIC_DATA_REPRODUCTION.md` and
  `docs/TECHNICAL_REPRODUCIBILITY.md` report the v2 corrected rerun beside
  the 0.1.1 evaluation, which is kept as published.
- `.github/workflows/quickstart.yml` builds the wheel, installs it into a
  fresh environment and runs the synthetic walkthrough (demo, import, grade,
  finalise, export) on Linux, macOS and Windows, on every push.
- `CITATION.cff` names version 0.2.0 and its release date. No DOI exists.
- `docs/RELEASE_NOTES_0.1.1.md`: the status line now says the release is
  published.

## 0.1.1 — 2026-12-03

First public release: source, a pixel-free technical-evidence archive, and
unsigned desktop installers for macOS, Windows and Linux. Details are in
[docs/RELEASE_NOTES_0.1.1.md](docs/RELEASE_NOTES_0.1.1.md).

- Reviewer-controlled scoring of the fourteen Hijdra regions with separate
  proposals and reviewed grades, undo, audit log, immutable revisions and
  export.
- Manual review without a model; imported-mask processing with a registered
  fourteen-region atlas; optional CT-only processing through a local nnU-Net
  model.
- Mask correction in the desktop application; optional uncalibrated
  estimated-score mode.
- Verification that builds and tests an installed wheel on Linux, macOS and
  Windows.
- Public-data technical evaluation, never pooled across cohorts: BHSD 109
  scans attempted, 106 completed, 3 failed, mean SAH/IVH Dice 0.245;
  Seg-CQ500 51 attempted, 19 completed, 32 failed, transfer overlap 0.348 on
  an incomplete task; an audit of 100 historical Río Hortega results from a
  different model (mean Dice 0.733, training overlap unknown, no new
  inference). No expert Hijdra grades were involved. See
  [docs/PUBLIC_DATA_REPRODUCTION.md](docs/PUBLIC_DATA_REPRODUCTION.md).

Known problems in 0.1.1 are listed in
[docs/USER_GUIDE.md](docs/USER_GUIDE.md) and
[docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

## 0.1.0

Internal engineering alpha; not published. See
[docs/RELEASE_NOTES_0.1.0.md](docs/RELEASE_NOTES_0.1.0.md).
