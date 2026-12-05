# AutoHijdra 0.2.0

Status: research software, not a medical device. Release date: 2026-12-05.
Release page: https://github.com/abachu2005/AutoHijdra/releases/tag/v0.2.0.
The package and citation version are 0.2.0. No DOI exists.

Release 0.2.0 corrects the defects that the public-data evaluation of
release 0.1.1 exposed, and reports a rerun of the same three public cohorts
with the corrected software (the "v2 corrected rerun"). The rerun is
post-correction evidence on cohorts that were used to find the defects. It
is not an untouched test and not clinical validation, and AutoHijdra remains
unvalidated: no expert Hijdra grades exist for these cohorts, so nothing
here measures grading accuracy, agreement with readers, time savings or
outcome prediction. The limitations of this release are listed in
[LIMITATIONS.md](LIMITATIONS.md).

## What changed

The complete list is in [CHANGELOG.md](../CHANGELOG.md). In short:

- Gantry-tilted (sheared) and oblique scans are read, from NIfTI and DICOM.
- The registration of the atlas was redesigned for raw head CT, is
  deterministic, and rejects a placement that fails stated plausibility
  bounds ([METHODS.md](METHODS.md)).
- Availability is decided per region, with a reason, and the share of each
  cistern's territory that ventricle refinement reassigns is reported.
- A scan that is not in Hounsfield units is refused before processing.
- New commands allow a case to be graded, finalized and exported without
  the desktop application, and fetch the model and build the atlas after a
  licence acknowledgement.
- The public-data evaluation tools no longer depend on files outside the
  repository, and two new tools compare two runs case by case and package
  the evidence.

## What was fixed

Each change answers a cause that was measured on the failures of the v0.1.1
run. The causes are stated in the protocol,
`research/protocols/public_ct_v2_corrected_rerun.md`; the outcomes are from
`research/reproducibility/v2/public_ct_v2_transitions.json`.

| Failure in the v0.1.1 run | Cases | Measured cause | Change in 0.2.0 | Outcome in the v2 corrected rerun |
| --- | --- | --- | --- | --- |
| Seg-CQ500: "nnU-Net exited with status 1" | 24 of 51 | Gantry-tilted scans stored as sheared grids, which the model's image reader rejects | The model is given an orthogonal working copy of the scan; its labels are mapped back to the scan's grid by nearest neighbour | 24 of 24 completed and scored |
| Seg-CQ500: "mask affine does not match image geometry" | 8 of 51 | The mask header stores the shear-free quaternion form of the tilted image grid | Such a mask is recognised as the same voxel grid; the basis of the match is recorded | 8 of 8 completed and scored |
| BHSD: "Unsupported oblique or sheared affine", no regional result | 60 of 109 | Rotated orthogonal grids were rejected by an axis-aligned-only rule | Oblique grids are processed on their own grid | 53 complete estimated totals, 1 partial, 5 rejected by registration, 1 refused by the intensity check |
| BHSD: "Localization QC did not pass" | 29 of 109 | Registration converged to a wrong scale on scans that include the skull | Registration redesigned | 27 complete estimated totals, 1 partial, 1 rejected by registration |
| BHSD: "registration lost required anatomy" | 2 of 109 | As above | As above | 1 complete estimated total, 1 rejected by registration |
| BHSD: conflicting qform and sform | 3 of 109 | The two header transforms state different voxel spacings | Still refused by default, with both spacings in the message; a header policy can be declared per case | 3 of 3 completed under a declared `qform` policy, each with a complete estimated total |
| Río Hortega: "registration lost required anatomy" | 4 of 100 | The registration result depended on thread scheduling | Registration is deterministic | 4 of 4 completed with a complete estimated total |
| All cohorts: one unusable region withdrew all fourteen | — | One failed region check invalidated the whole case | Each region abstains alone, with its reason; totals stay empty unless every region is available | — |
| All cohorts: uninformative failure text | — | The model's error output was not shown | The last line of the model's error output is part of the failure message | — |
| BHSD: a scan with wrapped intensities was processed | 1 of 109 | Air stored near +3072 instead of −1024 | A CT that is not in Hounsfield units is refused before inference | Refused, counted as failed |

The segmentation model, its inference settings (CPU, test-time augmentation
off, fold 0, four threads), the label semantics, the estimator thresholds,
the strict rules and the atlas files were deliberately left unchanged.

## Results of the v2 corrected rerun

Three fixed cohorts, the same case lists as in the v0.1.1 run, 260 scans
accounted for. The cohorts measure different things and are never pooled.
Failures and refusals stay in the denominators. Dice is rounded to three
decimals; exact values are in
`research/reproducibility/v2/public_ct_v2_summary.json`.

### BHSD, scans with annotated SAH (denominator 109)

CT-only nnU-Net inference, then localization, strict rules and estimates.
The overlap target is predicted SAH and IVH against BHSD labels 4 and 3.

| Measure | v0.1.1 | v2 corrected rerun |
| --- | --- | --- |
| Completed | 106 of 109 | 108 of 109 |
| Failed | 3 of 109 | 1 of 109 |
| Scans scored for overlap | 106 | 108 |
| Mean union Dice over scored scans | 0.245 | 0.243 |
| Median union Dice over scored scans | 0.211 | 0.211 |
| Mean precision, mean recall | 0.210, 0.377 | 0.209, 0.372 |
| Localization completed | 104 of 109 (see the correction below) | 101 of 109 |
| Localization failed or rejected | 2 | 7 |
| Full set of fourteen strict proposals | 4 | 3 |
| Complete estimated total | 14 | 99 |
| Partial estimated result | 90 | 2 |

The one failure is the scan refused by the intensity check. Without the
three scans that are the segmentation model's demonstration scans, mean
union Dice is 0.236 and the median 0.203 over 105 scans. Segmentation
overlap on this cohort is low and did not improve: the model is unchanged,
and on the 105 scans scored in both runs the union Dice is identical. The
predicted volume exceeds the reference volume in 91 of the 108 scored scans.
Per-class Dice over the scans that contain the class: SAH 0.167 (108
scans), IVH 0.471 (61), intraparenchymal 0.463 (76), subdural 0.078 (45).

A complete estimated total is a count of availability. It is not evidence
that the grades are right.

### Seg-CQ500 (denominator 51)

CT-only nnU-Net inference only; no regional stage. The reference is a binary
mask of all intracranial haemorrhage and the model has no epidural class, so
the figure is overlap on an incomplete task, not segmentation accuracy.

| Measure | v0.1.1 | v2 corrected rerun |
| --- | --- | --- |
| Completed | 19 of 51 | 51 of 51 |
| Failed | 32 of 51 | 0 of 51 |
| Scans scored for overlap | 19 | 51 |
| Mean union Dice over scored scans | 0.348 | 0.449 |
| Median union Dice over scored scans | 0.361 | 0.488 |

The two means are over different sets of scans. The 19 scans scored in both
runs have identical values; the 32 scans scored for the first time are the
gantry-tilted ones. The rise is not an improvement of the model. Union Dice
is exactly zero in 7 of the 51 scans.

### Río Hortega (denominator 100)

No segmentation was run. The stored blood predictions of an earlier
experiment with a different model (a research Swin model, training overlap
unknown) were replayed through localization, strict rules and estimates.

| Measure | v0.1.1 | v2 corrected rerun |
| --- | --- | --- |
| Localization completed | 96 of 100 | 100 of 100 |
| Failed | 4 of 100 | 0 of 100 |
| Full set of fourteen strict proposals | 3 | 2 |
| Complete estimated total | 96 | 100 |

### Regressions

`research.tools.compare_public_evaluations` compares the two runs case by
case. A regression is any of: completed before and failed after; scored
before and not after; scored in both with a union Dice that differs by more
than 1e-9; localization completed before and not after; a complete estimated
total before and none after.

- Unaccepted regressions: 0 in all three cohorts.
- Overlap changed: 0. On the scans scored in both runs (105 BHSD, 19
  Seg-CQ500) the union Dice is identical.
- Accepted regressions: 7, all in BHSD, each declared before the rerun in
  `research/protocols/public_ct_v2/accepted_regressions.json` with its
  measurement.
  - One scan (`ID_a429fd9a_ID_2eabc43f3d`) is refused because it is not in
    Hounsfield units (76.0% of voxels above 3071 HU). In the v0.1.1 run it
    was processed and counted as completed with a union Dice of zero.
  - Six scans whose headers state a slice spacing of about 2.5 mm are
    rejected by the registration: under that spacing the cranial cavity
    spans 80.0 to 98.4 mm and the atlas fits only with a stretch of 1.54 to
    1.85 along the slice axis, outside the limit of 1.5. They have no
    regions in the rerun. In the v0.1.1 run localization counted as
    completed for them on an implausible placement.
- A seventh BHSD scan is rejected by the registration (a 24 mm stack,
  overlap Dice 0.610). It had no localization in the v0.1.1 run either and
  is not a regression.

The number of full strict proposal sets fell by one in BHSD and in Río
Hortega. That is not one of the five regression kinds; it is reported here
so that it is not overlooked.

## Correction to the regional outputs of release 0.1.1

Development evidence, recorded in
`research/reproducibility/v2/registration_development_summary.json` and not
part of the v2 corrected rerun: when the registration of release 0.1.1 is
replayed and judged by the plausibility bounds of release 0.2.0, it places
the atlas implausibly, compressed onto part of the head, on all 108 replayed
BHSD scans, on all 51 Seg-CQ500 scans, and on 6 of 100 Río Hortega scans.
Release 0.1.1 did not detect this.

The regional counts published for BHSD with release 0.1.1 (localization
completed in 104 scans, full strict sets in 4, complete estimated totals in
14) therefore describe regions that were not on the anatomy. They stay in
the record as published and should not be used. Because the replay found the
same on every Seg-CQ500 scan, regional output that release 0.1.1 produced on
other raw (not skull-stripped) head CT is doubtful for the same reason and
should be recomputed with 0.2.0. The overlap figures of release 0.1.1 do not
depend on registration and are unaffected.

## Behaviour changes that users must know

- **Imported masks: ventricle labels must be declared.** Release 0.1.1 read
  labels 2 and 3 of any imported mask as intraventricular blood and
  ventricle. Release 0.2.0 reads no label as a ventricle unless it is named
  with `--ventricle-labels` (`run --mask`, `imported-mask`, `batch`).
  Without it the ventricular regions are the registered atlas outlines. The
  desktop **Import segmentation** action has no field for ventricle labels.
- **Scans not in Hounsfield units are refused.** A CT with more than 5% of
  its voxels above 3071 HU, or with a median above 300 HU in the central
  third of the volume, stops with "Intensities are not in Hounsfield units".
  Re-export the scan with its rescale slope and intercept applied.
- **NIfTI header policy.** `--header-policy auto|strict|sform|qform` (or
  `AUTOHIJDRA_NIFTI_HEADER_POLICY`) decides what happens when qform and sform
  disagree. The default, `auto`, accepts a disagreement that is explained by
  gantry-tilt shear and refuses every other, naming the measured values. A
  file whose two transforms state different voxel spacings needs an explicit
  `sform` or `qform`.
- **Registration can reject a scan.** A placement outside the plausibility
  bounds stops regional processing with "registration rejected as
  anatomically implausible" and the measured values. The case then has no
  regions and no proposals. Manual review of the CT, which needs no atlas,
  remains possible.
- **Region availability is per region.** A region outside the field of view
  has no proposal and a stated reason; proposed totals stay empty unless
  every required region is available.
- **Evaluation generators take arguments.**
  `research.tools.prepare_public_worker_evaluation` and
  `research.tools.prepare_seg_cq500_evaluation` require `--root` and
  `--model-config`, and accept `--header-policy`, `--case-header-policies`,
  `--flag-cases`, `--benchmark-id` and `--evaluation-name`. They no longer
  read fixed locations. See
  [PUBLIC_DATA_REPRODUCTION.md](PUBLIC_DATA_REPRODUCTION.md).
- **Version strings changed** with the behaviour: estimator
  `hybrid-estimated-hijdra-research-v2`, localization method
  `registered-derived-atlas-patient-refined-v3`, strict scorer
  `source-linked-hijdra-v2`.

## How to verify the published numbers

The evidence is pixel-free and is in `research/reproducibility/v2/`:
`public_ct_v2_summary.json`, `public_ct_v2_transitions.json`,
`public_ct_v2_records.zip`, `public_ct_v2_release_record.json` and
`registration_development_summary.json`. The same five files are in the
release assets `AutoHijdra-source.zip` and
`AutoHijdra-technical-evidence.zip`. Their SHA-256 values are in
[TECHNICAL_REPRODUCIBILITY.md](TECHNICAL_REPRODUCIBILITY.md).

Without any data, a reader can recompute every per-cohort figure of the v2
corrected rerun from the per-case records and compare it with the summary,
and can recount the transitions and regressions from the transitions file.
The commands are in
[PUBLIC_DATA_REPRODUCTION.md](PUBLIC_DATA_REPRODUCTION.md#check-the-published-numbers-without-any-data).
A reader cannot regenerate the transitions file or the summary from
scratch, because the unredacted results archives of the two runs and the
v0.1.1 Río Hortega records are not in the repository; the same page says
exactly which inputs are missing.

Identity of the rerun, as recorded in the summary:

| Item | Value |
| --- | --- |
| Protocol | `research/protocols/public_ct_v2_corrected_rerun.md`, SHA-256 as frozen with the run `b4d086a11861ed76070bb8f8a5878177c6a7abaffa629d7e5b2c5182a0bc05a5`. The published copy differs in one line, where a path of the evaluation machine is replaced ([TECHNICAL_REPRODUCIBILITY.md](TECHNICAL_REPRODUCIBILITY.md)) |
| Source archive staged for the run, SHA-256 | `18ea2e37179eaf7fa9d231759f1546067733a1cfe29918439c6f1e568154bbc5` |
| Pinned source files, combined SHA-256 in the run specification | `040e2984cd0de736e63351efcd7734f21004e2cd5f45cfc7e5c9e548cbfeecc4` |
| Model files, combined SHA-256 in the run specification | `277a1a5096a56bc368a67ab51caba716c0f03d34bcbf17fb4ae14b82c48aecaf` |
| Results archive (not public), SHA-256 | `cb99caf29b7a54809c0998c91a0f69875f54a1ee72d9e8c020d7a67ded336da2` |
| Benchmark identifiers | `PUBLIC-BHSD-SAH-20261204-v2`, `PUBLIC-SEGCQ500-PARTIAL-TRANSFER-20261204-v2` |
| Packages | SimpleITK 2.5.6, nibabel 5.4.2, numpy 2.4.6, pydantic 2.13.5, scipy 1.17.1 |
| Compute | a 16-vCPU cloud CPU worker, no GPU |

## Release verification

The release is assembled by the workflow
`.github/workflows/release-build.yml` from the tagged commit; no asset is
uploaded by hand. It installs the wheel into a clean environment and runs
the test suites against the installed package, builds and validates the
source and evidence archives, builds the three installers (checking the
bundled licence notices, an offscreen start of the desktop, and the
synthetic demo through the application's command line on each), requires
the six-environment test matrix and the installed-wheel quickstart to have
passed on the same commit, and publishes only after the digest of every
uploaded asset matches `SHA256SUMS.txt`. The run links and asset digests
are in the release asset `publication-attestation.json`; the test counts and
source hashes are in `verification-attestation.json`. This page does not
restate them.

To repeat the verification from a source checkout:

```console
python packaging/sync_version.py --check --expect 0.2.0
python research/tools/verify_assisted_workflow.py --profile public --clean-package --output .research-cache/release-0.2.0-NEW
```

Use Python 3.11 or newer. The output directory must not already exist.

The installers are unsigned. Their automated checks are software smoke
tests, not usability evidence; no person has reviewed a case with a 0.2.0
installer.

## Limitations

See [LIMITATIONS.md](LIMITATIONS.md). The ones that matter most for reading
the results above:

- the cohorts were used during development, so this is not held-out
  evidence;
- no expert regional Hijdra grades exist for them;
- segmentation overlap on BHSD is low, with over-segmentation and confusion
  between haemorrhage classes;
- the Seg-CQ500 figure is overlap on an incomplete task;
- the Río Hortega results replay another model's stored predictions;
- the regions come from an affine fit of one template, the plausibility
  bounds catch gross failures only, and ventricle refinement reassigns a
  median of 66.7% of the interhemispheric fissure's territory on BHSD;
- the estimated mode uses uncalibrated thresholds;
- run time was measured on one machine, on CPU only;
- the model, the atlas and the datasets are limited to noncommercial use.

## Distribution and claim boundaries

The source code is Apache-2.0. The segmentation model, the atlas and the
public datasets are third-party, are not part of the release, and are
limited to noncommercial use ([THIRD_PARTY_ASSETS.md](THIRD_PARTY_ASSETS.md)).
Only pixel-free numerical records and checksums are published; no image,
mask, prediction, model weight or atlas file is.

The v0.1.1 evidence is kept unchanged as a historical record
([RELEASE_NOTES_0.1.1.md](RELEASE_NOTES_0.1.1.md)); the results above are
reported beside it, not in place of it.

This release is software and technical evidence for a research workflow. It
does not establish clinical diagnostic accuracy, agreement with readers,
time savings or outcome prediction, and it makes no comparison with any
other tool.
