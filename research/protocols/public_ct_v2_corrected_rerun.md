# Public CT corrected rerun (v2): frozen protocol

Written 2026-12-04, before any v2 cohort result existed. This document states
what will be run, what counts as a result, and what would block the release.
It contains no v2 results. Results are packaged separately under
`research/reproducibility/` when the runs are terminal.

## What this experiment is

AutoHijdra v0.1.1 was evaluated on three fixed public cohorts. Many cases
failed or returned no regional result, and each failure class was then traced
to a measured cause (see "Defects addressed"). v2 reruns the corrected
software on the same three cohorts with the same case lists.

v2 is post-correction evidence on cohorts that were used to find the defects.
It shows whether the corrections work on the scans that exposed them and
whether anything that worked before stopped working. It is not an untouched
test set, not clinical validation, and not evidence of Hijdra grading accuracy,
reader agreement, time savings or outcome prediction. No cohort has expert
regional Hijdra grades, so regional grades are reported as available or
unavailable, never as correct or incorrect.

The v0.1.1 evidence is immutable. Its tag, release assets, files under
`research/reproducibility/` dated 2026-12-03 and earlier, and the worker
directories that hold its outputs are not edited. v2 writes to new
directories and is reported next to v0.1.1, not in place of it.

## Cohorts and denominators

The denominators are the v0.1.1 case lists, unchanged. Every listed case gets
one terminal attempt and stays in the denominator whatever happens.

| Cohort | Cases | Route | Reference | What is measured |
| --- | --- | --- | --- | --- |
| Río Hortega | 100 | replay of the stored v0.1.1 blood predictions through localization, strict rules and estimates | public blood masks | availability of regional results; no new segmentation |
| BHSD, SAH-positive | 109 | CT-only nnU-Net inference, then localization, strict rules and estimates | subtype labels (SAH 4, IVH 3) | blood-mask overlap for SAH/IVH; class confusion; availability of regional results |
| Seg-CQ500 | 51 | CT-only nnU-Net inference; no downstream | binary all-haemorrhage masks | overlap on an incomplete task (the model has no epidural class) |

Identity of the cohorts is checked, not assumed: the comparison tool refuses
to compare two runs unless the case lists are identical and every CT file has
the same SHA-256 in both.

Cohorts are never pooled. Metrics of different targets are never averaged
together.

## Software under test

The working tree at the time of the freeze, staged on the worker as one
source archive. The run configuration pins the SHA-256 of every `.py` and
`.json` file under `src/autohijdra`, of the runner, of the model files and of
the atlas files, and refuses to start or resume if any of them differ.

Unchanged from v0.1.1, deliberately:

- the segmentation model (same checkpoint, plans and dataset files by
  SHA-256), the same inference arguments (CPU, test-time augmentation off,
  fold 0) and the same thread settings;
- the label semantics of the model and of each reference;
- the estimator thresholds (`EstimateConfig` defaults) and the strict rules;
- the atlas files.

## Defects addressed

Each change answers a cause that was measured on the v0.1.1 failures. The
measurements are in `.research-cache/closure-diagnostics-20261203/`
(pixel-free) and will be packaged with the v2 evidence.

| v0.1.1 failure | Cases | Measured cause | Change |
| --- | --- | --- | --- |
| Seg-CQ500 "nnU-Net exited with status 1" | 24 | gantry-tilted scans stored as sheared grids; the image reader used by the model rejects them | the model is given an orthogonal working copy of the scan and its labels are mapped back to the native grid by nearest neighbour |
| Seg-CQ500 "mask affine does not match" | 8 | the mask header stores the quaternion approximation of the sheared image grid | a mask on the quaternion approximation of the image grid is recognised as the same voxel grid; the match basis is recorded. Checked against CT values: read voxel for voxel, 34% to 99% of each mask lies on 40 to 100 HU; read through the two affines, 9% to 61%; voxel for voxel is higher in 8 of 8 |
| BHSD "Unsupported oblique or sheared affine" | 60 | rotated orthogonal grids were rejected by an axis-aligned-only rule | oblique grids are processed on their native grid |
| BHSD "Localization QC did not pass" and "registration lost required anatomy" | 31 | atlas registration converged to a wrong scale on skull-on scans | registration redesigned; described in `docs/METHODS.md` at the frozen source |
| Río "registration lost required anatomy" | 4 | registration outcome depended on thread scheduling | registration made deterministic |
| whole case abstains when one region is unusable | all cohorts | one failed region check invalidated all fourteen regions | each region abstains alone, with its reason; totals stay empty unless every region is available |
| BHSD qform/sform conflict | 3 | the two header transforms state different voxel spacings | still refused by default, with the two spacings in the message; see "Declared case decisions" |
| uninformative failure text | all | the model's error output was not surfaced | the last line of the model's error output is part of the failure message |
| wrapped intensities processed as if valid | 1 | one BHSD scan stores air near +3072 instead of -1024 | a CT that is not in Hounsfield units is refused before inference; see "Input check" |

## Input check

A CT is refused when more than 5% of its voxels exceed 3071 HU or when the
median of the central third of the volume exceeds 300 HU. The rule reads the
image only. Before the freeze it was applied to the images (not the
reference masks) of all 260 scans: 259 pass, with central medians between 22
and 41 HU and at most 0.11% of voxels above 3071 HU; one BHSD scan
(`ID_a429fd9a_ID_2eabc43f3d`, 76.0% of voxels above 3071 HU) is refused.

In v0.1.1 that scan was processed and counted as completed, with an overlap
of zero and 13.9 mL of predicted blood against 0.11 mL in the reference. In
v2 it fails with the measured reason and stays in the denominator. This is
the one planned change from completed to failed; it is listed in the
transition table with this reason and is not removed from any count.

## Registration and regions

The atlas is registered to a registration image derived from the scan (an
intracranial mask from the 0 to 100 HU window on a 2 mm grid; the stored CT
is not modified), starting from the mask centroid, rigid then affine, with
one thread and no random sampling, so the same input gives the same labels.
The full description is in `docs/METHODS.md` at the frozen source.

A registration is rejected, with the measured values in the reason, unless
all of the following hold. The limits are stated here and are not changed
after a v2 result has been seen:

- the transform has a positive determinant;
- its three scale factors (singular values) lie between 2/3 and 1.5;
- its rotation is at most 60 degrees;
- the warped template brain and the scan's intracranial mask overlap with a
  Dice of at least 0.8.

The scale, rotation and determinant limits were set before the registration
was run on any cohort. The overlap limit was raised from 0.7 to 0.8 during
development, after a deliberately compressed synthetic head passed at 0.7;
in the development runs no scan of the three cohorts had an overlap between
0.7 and 0.8, so the change moved no case.

The registration was developed on these three cohorts, and the old and new
registrations were compared on them during development. v2 is therefore a
rerun on development data for this component as for the others.

Ventricular regions. Where the segmentation model labels ventricle or
intraventricular blood within 20 mm of a registered ventricle, those voxels
are assigned to the nearest ventricular region. This takes precedence over
registered cistern territory at the same voxels. The share of each
cistern's registered territory that is reassigned in this way is recorded
per case and reported per cohort. In development runs it was large for the
interhemispheric fissure (median about two thirds of the territory on BHSD),
whose atlas territory lies within 8 mm of the atlas ventricles. This rule
is not changed for v2; it is reported as a limitation of the regions.

One further BHSD scan, `ID_56faaf6f_ID_dd8f688dff`, is expected to be
rejected on overlap (its header states a 24 mm stack). It had no
localization in v0.1.1 either, so it is not a regression.

## Declared case decisions

These are fixed here, from header facts and dataset documentation only. No
prediction, overlap value or downstream result was used to make them.

Header policy. The run policy is `auto` for all three cohorts. Three BHSD
scans are read under `qform`:

| Case | Voxel spacing in pixdim and qform (mm) | Voxel spacing implied by sform (mm) |
| --- | --- | --- |
| `ID_727c946e_ID_e1fd84171a` | 0.684, 0.684, 5.019 | 0.684, 0.789, 4.620 |
| `ID_88dbe13f_ID_01c5078fbf` | 0.488, 0.488, 5.000 | 0.488, 0.552, 4.668 |
| `ID_cb4c887c_ID_ec2a4643f3` | 0.488, 0.488, 5.009 | 0.488, 0.509, 4.900 |

Rationale, identical for the three: the qform is orthogonal and agrees with
the voxel sizes stored in the header, the sform does not, and the dataset's
own reference mask for the scan is stored with a qform only. Reading the
image under `qform` therefore puts image and annotation on the grid the
annotation was released on. Which transform describes the acquisition is not
known; physical volumes for these three scans rest on the qform spacing and
the cases are flagged `header_policy_declared`.

Flags. Flags describe cases and never change selection. Three BHSD scans
(`ID_0c6b97a9_ID_6011bb9ce8`, `ID_02b882cc_ID_a4892e60ae`,
`ID_5adb32dc_ID_35dd6d3d56`) have the same shape, grid and slice-by-slice
tissue-area profile as the three demonstration scans distributed with the
segmentation model. They are treated as the same scans and flagged
`model_demonstration_scan`; whether they were also training cases is not
documented. BHSD overlap is reported for all scored cases and again without
these three.

## What is not allowed

- No threshold, label mapping, estimator cut-off, registration bound or
  input-check limit may be changed after a v2 case result has been seen. If a
  defect is found during the run, the run is stopped, the defect is fixed,
  the change is written under "Deviations" with its reason, and all three
  cohorts are rerun from the start into new directories.
- No case is removed, replaced or retried selectively. A failed attempt is
  terminal for that run.
- Reference haemorrhage masks are used only to score predictions. They are
  not used to choose parameters, to select cases or to decide header policy.
- No result is zero-imputed. A missing total stays missing.

## What is reported

Per cohort, with the frozen denominator in every statement:

1. cases completed and failed, with every failure reason and its count;
2. segmentation (BHSD, Seg-CQ500): cases scored; mean and median of Dice,
   precision, recall and volume error over scored cases; for Seg-CQ500
   always labelled as overlap on an incomplete task;
3. class confusion (BHSD, Seg-CQ500): voxels of every predicted class
   against every reference class, summed within the cohort, and per-class
   overlap for classes named on both sides;
4. localization: cases completed, rejected (with the measured reason) and,
   per region, available or unavailable with the reason; per cistern, the
   share of registered territory reassigned to ventricular regions;
5. estimates: cases with a complete estimated total, cases with a partial
   result, and the number of regions with a grade;
6. geometry: grid class of every scan, working-grid mode, header policy and
   its scope, and the basis on which each mask matched its image;
7. the per-case transition table from v0.1.1 to v2.

## Regressions and the release rule

`research.tools.compare_public_evaluations` compares v0.1.1 and v2 case by
case. For one case, a regression is any of:

- completed in v0.1.1, failed in v2;
- prediction scored in v0.1.1, not scored in v2;
- scored in both and union Dice differs by more than 1e-9 (the model and its
  settings are unchanged, so overlap on a scan that was already processed
  must not move);
- localization completed in v0.1.1, not in v2;
- a complete estimated total in v0.1.1, none in v2.

A regression blocks the release unless it is a refusal that this protocol
states in advance or that is justified, case by case, by a measurement
showing that the v0.1.1 output for that case was invalid (for example a
region that lies outside the scan, or an atlas placement that fails a stated
physical check). Every such case stays in the table with its written reason.
The acceptances are a file committed with the evidence, so the list can be
audited.

Accepted in advance, before any v2 result exists:

- `bhsd:ID_a429fd9a_ID_2eabc43f3d` (input check, above).
- Six BHSD files whose header states a 2.5 mm slice spacing:
  `ID_199b0a56_ID_09e623e993`, `ID_3bda60be_ID_067209cc9a`,
  `ID_3be7cc35_ID_cf2643c5a8`, `ID_8d914da6_ID_b4eb9c8234`,
  `ID_9ba3be10_ID_1c4e9f3c40`, `ID_c1e1c4ef_ID_521bc36497`. Under that
  spacing the whole cranial cavity, vertex to skull base, spans 80 to 98 mm
  (two 5 mm scans of the same cohort measured as controls: 125 and 151 mm),
  and the atlas fits only with a stretch of 1.54 to 1.85 along the slice
  axis. The registration bound on scale is 1.5, so these scans are expected
  to be rejected with the measured scale in the reason, and to have no
  regions. In v0.1.1 localization counted as completed for them: replaying
  the v0.1.1 registration gives a smallest scale of 0.52 to 0.66, an atlas
  compressed along one axis. On that placement the strict rule graded 0 to
  12 regions per scan, the estimator graded none, and no total was reported.
  Their segmentation overlap is unaffected and stays scored. These
  measurements come from development runs of the registration on this
  cohort; the scale bound was fixed before those runs and was not changed to
  admit or exclude any case. Whether the header spacing is wrong for these
  files is an inference from the measurements; no DICOM source was
  available.

The file `research/protocols/public_ct_v2/accepted_regressions.json` holds
one entry per case. An entry whose case does not regress in the frozen run
is reported as such, not removed.

Expected and to be examined, not accepted in advance: in v0.1.1 the Río
replay reported a complete estimated total for 96 of 100 cases because a
region that failed its check was still graded. Under per-region abstention
some of those totals may become partial. Each such case will be listed with
the region and the reason. If the reason is a defect, it is fixed and the
cohorts are rerun.

## Execution

Azure worker `autohijdra-worker` (CPU inference; resized from 4 to 16 vCPU
for this run so the three cohorts do not compete for processors, with the
model's thread settings unchanged at 4 threads), new directory
`[local-path]`. Configurations are
generated by `research.tools.prepare_public_worker_evaluation` and
`research.tools.prepare_seg_cq500_evaluation` from the staged source, with
`--expect-bhsd-cases 192` and `--expect-pairs 51`, the flag file and the
case header policy file described above. The Río replay uses
`research.tools.run_swin_downstream` on the unchanged v0.1.1 cohort file and
stored predictions, followed by `research.tools.run_estimated_hijdra`.

Before the configurations are accepted, the worker checks them against the
v0.1.1 run specifications and refuses to continue on any difference in the
case lists, CT and reference file hashes, model files, inference settings,
atlas files or label mappings.

Harness smoke test. Before the freeze, six cases (Seg-CQ500 `CQ500-CT-10`,
`CQ500-CT-125`, `CQ500-CT-13`; BHSD `ID_727c946e_ID_e1fd84171a`,
`ID_a429fd9a_ID_2eabc43f3d`, `ID_02b882cc_ID_a4892e60ae`) are run in a
separate directory to confirm that the harness executes on real files. The
cases were chosen by their v0.1.1 failure class, one per class. The smoke
outputs are marked as not evidence and are not reported; these six cases are
run again, with all others, in the frozen run.

Only pixel-free JSON leaves the worker. Images, masks, predictions, weights
and atlas files stay there.

## Deviations

None at the time of writing. Any deviation is appended here with its date,
reason and effect before the affected results are reported.
