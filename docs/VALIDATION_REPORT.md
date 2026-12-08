# AutoHijdra validation report

Status: research software. Historical evaluation baseline: 0.2.0.
Publication and verification are established by versioned release
attestations, not this source page. Not a medical device. Not validated.

This page is a chronological record of what was tested during development,
including experiments that failed or were stopped. Dates are as recorded at
the time. It is kept because the negative results matter; the earlier
sections describe the software as it was at their dates and are not a
summary of the current source. The historical section,
[v2 corrected rerun of the public cohorts](#v2-corrected-rerun-of-the-public-cohorts-2026-12-04),
reports the evaluation of release 0.2.0 beside that of release 0.1.1. For
how to check either evaluation see
[PUBLIC_DATA_REPRODUCTION.md](PUBLIC_DATA_REPRODUCTION.md) and
[TECHNICAL_REPRODUCIBILITY.md](TECHNICAL_REPRODUCIBILITY.md); for the
consolidated limitations see [LIMITATIONS.md](LIMITATIONS.md). Nothing here
establishes clinical accuracy, agreement with expert readers, time savings or
outcome prediction.

The final section records 0.2.1 technical changes and release-verification
requirements. Historical result counts below are not substitutes for
fresh integrated patch verification.

Some records named below are not in the public repository:
`research/assisted_workflow_verification.md`, `research/aans/evidence/`, and
the files kept on the maintainers' evaluation machine.

## Assisted-review implementation milestone (October 1, 2026 UTC)

The completion target is reviewer-controlled scoring, not autonomous clinical
segmentation. Manual CT intake does not require a model or atlas. A reviewer can
correct available masks, enter all fourteen regional grades, finalize a revision,
and export the corresponding cisternal /30, ventricular /12, and combined /42
sums. An unavailable grade prevents the affected total rather than becoming zero.

Targeted Qt and backend tests exercise source-grid correction persistence,
dependency invalidation, revision-consistent export, zero and maximum totals,
missing grades, and reopen integrity. A visible, automated Qt walkthrough used
an explicitly synthetic volume and confirmed 13/30 + 6/12 = 19/42 through save,
export, and reopen. Its 12-second clock was simulated to check persistence, not
measured clinician effort.

The frozen full-suite verification record and exact source hashes are produced
by `research/tools/verify_assisted_workflow.py`. Current test counts must come
from that record, not the historical 53-test snapshot below. No configured-model
native clinical CT qualification or physician reader study is implied.

`assisted-verification-v1` completed with **339 passed, 1 skipped, 0 failures**;
all desktop acceptance tests ran. The optional real-Torch decoder regression
was skipped because Torch is absent locally. Source hashes were unchanged
during the run. The reproduction notes and the evidence bundle for that run
(`research/assisted_workflow_verification.md`) are maintainer records and are
not published; `research/tools/verify_assisted_workflow.py` is.

The next paragraph describes that milestone. The current source tree handles
conflicting transforms through a header policy and supports tilted and oblique
scans; see [USER_GUIDE.md](USER_GUIDE.md#input-geometry).

Geometry restrictions are deliberate: conflicting NIfTI qform/sform transforms
are rejected; declared metre/micron affines are converted to millimetres.
Unspecified units retain the legacy millimetre assumption. Oblique/sheared
volumes are not eligible for planar mask editing in this milestone.

## Completed before the current frozen benchmark

- Fifty-three synthetic and integration tests pass for score semantics, affine and
  DICOM handling, mask alignment, native-space volume conservation,
  provisional anatomy, abstaining rules, review revisions, privacy-conscious
  exports, annotation contracts, patient-level splits, and evaluation metrics.
- Río Hortega archive checksum matched its published MD5. It contains 100 CT
  and 100 paired expert blood-mask NIfTI files.
- Twenty public CTs passed basic 3D finite-affine/positive-voxel-volume geometry
  eligibility. This is not anatomical validation.
- The Charité 3D checkpoint matched its published MD5 and recorded SHA-256.
  All three BHSD demo CTs and references are present on the worker. An earlier
  claim that two were missing was incorrect. BHSD reference labels differ from
  the model: SAH/IVH are reference labels 4/3 versus model labels 1/2.
- A real public CT plus expert blood mask completed the application pipeline,
  producing fourteen unreviewed proposals, persisted state, JSON/CSV/HTML, and
  a reproducibility manifest in Azure.
- At that historical checkpoint, Azure jobs ended with the VM deallocated;
  this is not a statement of current VM power state.

## CT-only benchmark paused: input-domain incompatibility

The 14 preserved historical records are frozen in
[`research/reproducibility/paused_ct_only_failure.json`](../research/reproducibility/paused_ct_only_failure.json),
with the retrieved canonical-record hash. This path-redacted snapshot is failure
evidence, not a completed cohort or a successful model validation.

Benchmark `ct-only-recovery-v3` was stopped after very poor partial-cohort
segmentation overlap was observed. Completed outputs are preserved, not
deleted or relabeled as successful validation. The batch service is disabled
to prevent an unattended restart.

The [dataset source](https://doi.org/10.5281/zenodo.8228847) explicitly documents
resampling, skull stripping, and intensity normalization in its pipeline.
This alone does not establish whether normalization was applied to the released
archive or later during inference. Inspected intensities (approximately -4 to
130 across two cases) do not demonstrate 0–1 scaling or loss of HU. These images
are nonetheless not established as untouched clinical CT inputs matching the
Charité training domain. Inspected
CT/reference/prediction grids agree, and the deployed model label map matches
the integration. Input-domain mismatch is a verified eligibility problem;
it is not proof that it alone explains all segmentation error.

The benchmark runner now requires source-linked input-domain declarations
matching the model and explicit reference label mappings. It rejects ambiguous
or incompatible cases before inference. No reference masks may be used to
tune a prediction or silently select a favorable transformation.

Fresh model-adapter testing on BHSD demo 001 used source-correct reference
labels 3/4 and model labels 1/2. Blood Dice against the expert reference was
0.36619 (precision 0.34967, recall 0.38434). The fresh and existing stored
predictions had blood Dice agreement 0.99342; they were not bitwise identical
(464 multiclass voxels differed). This single control argues against gross
adapter corruption, not for adequate segmentation or exact reproducibility.
The stored prediction is not a controlled fresh direct-upstream run under
identical settings; a paired direct-versus-staged comparison remains necessary
to isolate staging effects conclusively.

The adapter now verifies `plans.json` and `dataset.json` as well as checkpoint
weights before launching inference. The registered Charité 3D model uses
checksums from upstream commit `269f4724fde89515eac8dbdac648925dc24bf492`;
other models require explicit companion checksums. This closes an integrity
gap but does not show that the previously deployed files were incorrect.

NIfTI loading applies slope/intercept scaling before staging, so missing raw
header scaling fields are not evidence of destroyed HU. Spatial units and
qform/sform metadata are not fully retained by the current volume abstraction.
The inspected grids agree numerically; non-mm units, conflicting transforms,
and network-axis orientation still require dedicated checks. No automatic
intensity inversion or orientation change is justified by the current evidence.
(This paragraph describes the software at the time of the paused benchmark.
Release 0.2.0 records the measured header facts and the header policy with
each case, handles conflicting transforms through that policy, and refuses a
scan that is not in Hounsfield units; see [METHODS.md](METHODS.md).)

Fourteen completed v3 records remain preserved on the worker disk. They denote
execution completion, not successful validation. The VM was confirmed
deallocated after the bounded diagnostic control. Neither demonstration
performance nor this interrupted cohort establishes clinical Hijdra accuracy.
That interrupted benchmark cannot support a successful-validation abstract.
The separate completed Swin technical replication has its own evidence and
submission assessment; it does not retroactively validate this benchmark.

## Not established

- The project-derived fourteen-territory atlas has not been expert-validated.
- Suggested 0–3 grades have not been compared with independent regional Hijdra
  reference labels.
- No claim is made for weighted kappa, ICC, Bland–Altman agreement, clinical
  accuracy, low correction frequency, or workload reduction.
- No counterbalanced physician reader study was performed.
- The public Río Hortega masks validate blood-mask handling, not Hijdra grades.

## Separate completed Swin evidence

The frozen segmentation-only baseline completed 100/100 cases with mean Dice
0.73315814, sample SD 0.14459958, median 0.76186593, and range
0.00452745–0.94456563. The original saved-mask audit covered all 100 outputs.
The current author-review package recomputes the transported record statistics
and reconciles the retained artifact audit and original verifier source hashes;
it does not represent a new mask-level remeasurement.

The completed 10-patient decoder-development experiment evaluated three
checkpoints on five selection cases. Baseline selection mean Dice was 0.7904856;
candidate means were 0.7492367, 0.7208036, and 0.7427346. All candidates failed
prespecified gates and none replaced baseline. The five reused assessment cases
were intentionally not evaluated after selection rejection.

These are separate historical model experiments, not accuracy measurements of
the changed desktop workflow. Pretraining overlap is unknown. The Swin
protocols under `research/protocols/` give denominators and provenance; the
underlying evidence directory (`research/aans/evidence/`) is not published. No clinical qualification follows from these
results, and severe low-overlap failures remain.

## Deferred external evaluation

No accessible CT cohort paired with retained fourteen-region original Hijdra
ratings was obtained during implementation. The code includes blinded reference
records, patient-grouped splitting, development-only cutpoint fitting, and
abstention-aware task metrics so a permitted cohort can be evaluated without
redesign. Contacting investigators or recruiting readers requires separate
authorization.

## v2 corrected rerun of the public cohorts (2026-12-04)

This section reports the evaluation of release 0.2.0. The figures published
with release 0.1.1 (terminal evidence dated 2026-12-03) are shown beside it
and are not changed.

**What it is.** Release 0.1.1 was evaluated on three fixed public cohorts.
Many cases failed or returned no regional result. Each failure class was
traced to a cause, the software was corrected, and the corrected source was
run on the same three cohorts with the same case lists, under a protocol
written on 2026-12-04 before any result of the rerun existed
(`research/protocols/public_ct_v2_corrected_rerun.md`). This is called the
v2 corrected rerun. The protocol records no deviation.

**What it is not.** It is post-correction evidence on cohorts that were used
to find the defects, and the registration was developed on the same scans.
It is not an untouched test and not clinical validation. No expert regional
Hijdra grades exist for these cohorts, so regional grades are reported only
as available or unavailable, never as correct; a complete estimated total is
not evidence of grading accuracy. The cohorts and their targets are never
pooled, and failures and refusals stay in every denominator.

**Where it is recorded.** `research/reproducibility/v2/`:
`public_ct_v2_summary.json` (per-cohort results),
`public_ct_v2_transitions.json` (every case in both runs),
`public_ct_v2_records.zip` (one pixel-free record per case),
`public_ct_v2_release_record.json` (case accounting per cohort) and
`registration_development_summary.json` (development evidence on the
registration, not part of the rerun). Dice is rounded to three decimals and
volumes to one decimal below; the exact values are in those files.

**Unchanged between the runs, deliberately:** the segmentation model and its
inference settings (CPU, test-time augmentation off, fold 0, four threads),
the label semantics, the estimator thresholds, the strict rules and the
atlas files. The v0.1.1 run used 4 virtual CPUs and the rerun a 16-vCPU
cloud CPU worker, so run times are not comparable.

### BHSD, scans with annotated SAH (denominator 109)

Route: CT-only nnU-Net inference, then localization, strict rules and
estimates. Overlap target: predicted SAH and IVH against BHSD labels 4 and 3.

| Measure | v0.1.1 (2026-12-03) | v2 corrected rerun (2026-12-04) |
| --- | --- | --- |
| Completed | 106 of 109 | 108 of 109 |
| Failed | 3 of 109 (conflicting qform and sform) | 1 of 109 (not in Hounsfield units) |
| Scans scored for overlap | 106 | 108 |
| Union Dice over scored scans, mean | 0.245 | 0.243 |
| Union Dice over scored scans, median | 0.211 | 0.211 |
| Precision, mean | 0.210 | 0.209 |
| Recall, mean | 0.377 | 0.372 |
| Localization completed | 104 of 109 | 101 of 109 |
| Localization failed or rejected | 2 | 7 |
| Full set of fourteen strict proposals | 4 | 3 |
| Complete estimated total | 14 | 99 |
| Partial estimated result | 90 | 2 |

The v0.1.1 localization, strict and estimate counts in this table describe
atlas placements that were later found to be implausible; see "Correction to
the regional outputs of release 0.1.1" below.

Segmentation in the rerun, over the 108 scored scans:

| Measure | Mean | Median | Minimum | Maximum |
| --- | --- | --- | --- | --- |
| Union Dice | 0.243 | 0.211 | 0.000 | 0.701 |
| Precision | 0.209 | 0.144 | | |
| Recall | 0.372 | 0.403 | | |
| Volume error, predicted minus reference (mL) | 7.2 | 4.6 | −61.4 | 51.0 |
| Absolute volume error (mL) | 9.9 | 5.8 | | 61.4 |

Without the three scans that are the segmentation model's demonstration
scans (105 scans): mean union Dice 0.236, median 0.203; mean precision
0.201, mean recall 0.369; mean volume error 7.3 mL, median 4.5 mL.

The overlap is low and the model over-segments: union Dice is exactly zero
in 16 of the 108 scans and below 0.1 in 41, and the predicted volume exceeds
the reference volume in 91. On the 105 scans scored in both runs the union
Dice is identical (largest difference 0.0), as expected of an unchanged
model. The mean over scored scans moved from 0.245 to 0.243 only because the
set of scored scans changed: the three header-conflict scans were added and
the refused scan removed.

Class confusion in the rerun (descriptive, secondary to the union target;
classes are matched by documented name). Dice over the scans in which the
reference contains the class:

| Reference class | Scans with the class | Mean Dice | Median Dice |
| --- | --- | --- | --- |
| Subarachnoid (SAH) | 108 | 0.167 | 0.081 |
| Intraventricular (IVH) | 61 | 0.471 | 0.585 |
| Intraparenchymal (model class ICH) | 76 | 0.463 | 0.523 |
| Subdural | 45 | 0.078 | 0.000 |
| All blood classes together | 108 | 0.438 | 0.401 |

Summed over the 108 scans, 25.6% of the voxels predicted as SAH lie on
reference SAH and 62.3% on reference background; 49.8% of the reference SAH
voxels are predicted as SAH. The model has no epidural class.

What happened to each v0.1.1 outcome:

| v0.1.1 outcome | Scans | In the v2 corrected rerun |
| --- | --- | --- |
| Complete estimated total | 14 | 14 complete |
| Partial: "Unsupported oblique or sheared affine" | 60 | 53 complete, 1 partial, 5 rejected by registration, 1 refused (not in Hounsfield units) |
| Partial: "Localization QC did not pass" | 29 | 27 complete, 1 partial, 1 rejected by registration |
| Partial: "Anatomy territory is too small for estimation" | 1 | 1 complete |
| Segmentation only: "registration lost required anatomy" | 2 | 1 complete, 1 rejected by registration |
| Failed: conflicting qform and sform | 3 | 3 complete, read under a declared `qform` policy |

Registration in the rerun (108 scans attempted, 101 accepted, 7 rejected):

| Measurement over the 101 accepted scans | Minimum | Median | Maximum |
| --- | --- | --- | --- |
| Smallest scale factor | 0.717 | 0.915 | 1.076 |
| Largest scale factor | 0.993 | 1.144 | 1.289 |
| Rotation (degrees) | 2.5 | 20.8 | 52.0 |
| Overlap of the warped template brain with the intracranial mask (Dice) | 0.843 | 0.948 | 0.965 |

Six scans were rejected because a scale factor left the range 2/3 to 1.5
(largest scale factor 1.538 to 1.854) and one because the overlap Dice was
0.610, below 0.8. These bounds catch gross failures; an accepted placement
is not thereby shown to be accurate.

Regions in the rerun, over the 101 localized scans: twelve of the fourteen
regions were available in all 101; the third ventricle and the fourth
ventricle were each available in 100 and unavailable in 1 ("Anatomy
territory is too small for estimation."). The estimated mode gave 1,412
regional grades and the strict rules 856.

Ventricle refinement in the rerun reassigned a median of 66.7% of the
registered territory of the interhemispheric fissure to ventricular regions
(more than half in 68 of the 101 scans, never all of it). For the other nine
cisterns and fissures the median share was between 0.0% and 8.2% and no scan
exceeded 50%. The full table is in [LIMITATIONS.md](LIMITATIONS.md).

Declared before the rerun, from header facts only: three scans read under
the `qform` policy, and three scans flagged as the model's demonstration
scans (`research/protocols/public_ct_v2/`).

### Seg-CQ500 (denominator 51)

Route: CT-only nnU-Net inference; no regional stage. The reference is a
binary mask of all intracranial haemorrhage; the model has no epidural
class. The figure is overlap on an incomplete task, not accuracy.

| Measure | v0.1.1 (2026-12-03) | v2 corrected rerun (2026-12-04) |
| --- | --- | --- |
| Completed | 19 of 51 | 51 of 51 |
| Failed | 32 of 51 (24 "nnU-Net exited with status 1", 8 "mask affine does not match image geometry") | 0 of 51 |
| Scans scored for overlap | 19 | 51 |
| Union Dice over scored scans, mean | 0.348 | 0.449 |
| Union Dice over scored scans, median | 0.361 | 0.488 |

Segmentation in the rerun, over the 51 scored scans:

| Measure | Mean | Median | Minimum | Maximum |
| --- | --- | --- | --- | --- |
| Union Dice | 0.449 | 0.488 | 0.000 | 0.904 |
| Precision | 0.443 | 0.502 | | |
| Recall | 0.552 | 0.670 | | |
| Volume error, predicted minus reference (mL) | −13.0 | 0.8 | −441.3 | 27.2 |
| Absolute volume error (mL) | 20.9 | 4.6 | | 441.3 |

The two columns of the first table are over different sets of scans. The 19
scans scored in the v0.1.1 run are the axis-aligned ones and have identical
values in the rerun (mean 0.348). The 32 scans scored for the first time are
the gantry-tilted ones (mean 0.509, median 0.606). The model did not change.
Union Dice is exactly zero in 7 of the 51 scans; in three of them the model
predicted 1.3 mL or less where the reference holds 22.0 mL or more.

Geometry: 32 scans are on sheared grids and were segmented on an orthogonal
working grid; 19 are axis-aligned and were segmented as stored. Eight masks
were matched to their image as the quaternion storage of the sheared grid
and 43 by corner position.

### Río Hortega (denominator 100)

Route: replay of stored blood predictions through localization, strict
rules and estimates. No segmentation was run in the rerun. The predictions
come from a different model (a research Swin model) in an earlier
experiment; its training overlap with these scans is unknown, and the
dataset's images are skull-stripped and normalized.

| Measure | v0.1.1 | v2 corrected rerun (2026-12-04) |
| --- | --- | --- |
| Localization completed | 96 of 100 | 100 of 100 |
| Failed ("registration lost required anatomy") | 4 of 100 | 0 of 100 |
| Full set of fourteen strict proposals | 3 | 2 |
| Complete estimated total | 96 | 100 |

All fourteen regions were available in all 100 scans and the estimated mode
gave 1,400 regional grades. All 100 registrations were accepted (overlap
Dice 0.935 to 0.978, median 0.974). The predictions are binary and carry no
ventricle label, so ventricle refinement ran in none of the 100 scans. The
protocol expected that some of the 96 totals that were complete in the
v0.1.1 run might become partial under per-region abstention; none did.

### Regressions

The comparison is made case by case by
`research.tools.compare_public_evaluations`. A regression is any of:
completed before and failed after; scored before and not after; scored in
both with a union Dice that differs by more than 1e-9; localization
completed before and not after; a complete estimated total before and none
after.

| Cohort | Completed to failed | Segmentation lost | Overlap changed | Localization lost | Estimate lost | Regressed scans | Unaccepted |
| --- | --- | --- | --- | --- | --- | --- | --- |
| BHSD (109) | 1 | 1 | 0 | 7 | 0 | 7 | 0 |
| Seg-CQ500 (51) | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Río Hortega (100) | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

The seven regressed BHSD scans were declared as accepted before the rerun
(`research/protocols/public_ct_v2/accepted_regressions.json`):

- `ID_a429fd9a_ID_2eabc43f3d` is not in Hounsfield units (76.0% of voxels
  above 3071 HU) and is refused before inference. In the v0.1.1 run it was
  processed and counted as completed, with a union Dice of zero and 13.9 mL
  of predicted blood against 0.1 mL in the reference. It accounts for three
  of the counts in the table.
- Six scans whose headers state a slice spacing of about 2.5 mm are rejected
  by the registration. Under that spacing the cranial cavity spans 80.0 to
  98.4 mm and the atlas fits only with a stretch of 1.54 to 1.85 along the
  slice axis, outside the limit of 1.5. Whether the header spacing is wrong
  is an inference; no DICOM source was available.

A further BHSD scan, a 24 mm stack, is rejected on overlap. It had no
localization in the v0.1.1 run and is not a regression.

The fall of one in the number of full strict proposal sets, in BHSD and in
Río Hortega, is not one of the five regression kinds and is reported as
observed.

### Correction to the regional outputs of release 0.1.1

Development evidence, from `registration_development_summary.json`; not part
of the v2 corrected rerun. The registration of release 0.1.1 was replayed on
the cohorts and judged by the plausibility bounds of release 0.2.0:

| Cohort | Scans replayed | Implausible by the 0.2.0 bounds | Smallest scale factor of the 0.1.1 placement, median (range) | Overlap Dice, 0.1.1 median | Overlap Dice, 0.2.0 median |
| --- | --- | --- | --- | --- | --- |
| BHSD | 108 | 108 | 0.470 (0.141 to 0.660) | 0.411 | 0.948 |
| Seg-CQ500 | 51 | 51 | 0.443 (0.123 to 0.605) | 0.358 | 0.952 |
| Río Hortega | 100 | 6 | 0.835 (0.009 to 0.874) | 0.955 | 0.974 |

The lower scale limit is 0.667. The 0.1.1 registration compressed the atlas
onto part of the head on every replayed raw CT and did not fail any check.
The overlap was higher with the new registration in every pair (108 of 108,
51 of 51, 100 of 100). The scan refused by the intensity check was not part
of the BHSD replay.

Earlier statements in this project that regional processing "completed" for
104 of 106 BHSD scans in release 0.1.1, with 4 full strict sets and 14
complete estimated totals, are accurate as counts and are kept as the
historical record. They do not describe usable regions, and the regional
outputs of release 0.1.1 for BHSD should not be used.

The same development evidence found the new registration to give identical
results when repeated and when run on one thread instead of four: identical
status, transform parameters and label checksums in 100 of 100 Río Hortega,
109 of 109 BHSD and 51 of 51 Seg-CQ500 scans.

### Still not established

Everything under "Not established" above still holds for release 0.2.0. The
atlas has not been reviewed by an anatomist, no proposed grade has been
compared with an expert reference, the estimated mode is uncalibrated, and
no reader study has been done. See [LIMITATIONS.md](LIMITATIONS.md).

## Patch technical closeout

This is an engineering/reproducibility closure record, not a new clinical
evaluation or proof of v0.2.1 publication. See
[TECHNICAL_HANDOFF_0.2.1.md](TECHNICAL_HANDOFF_0.2.1.md) for the complete
cohort-separated claim-to-artifact map and
[RELEASE_NOTES_0.2.1.md](RELEASE_NOTES_0.2.1.md) for patch changes and
external publication-verification sources.

Historical source identities resolved on GitHub:
[v0.1.1 commit `2963131`](https://github.com/abachu2005/AutoHijdra/tree/2963131ce1f2d0a62344b1c5df8967f2dbf71ea0)
and [v0.2.0 commit `f540757`](https://github.com/abachu2005/AutoHijdra/tree/f540757e4a5c79da49de0485d94e861f1eed3945).
The v0.1.1 evidence and all five frozen v2 files remain unchanged.
The frozen v2 cohort numbers still describe v0.2.0, not patched-source
inference. Development-used cohorts, unknown training overlap and lack of
expert regional Hijdra labels remain the same limitations.

### Recovered registration timing evidence

`research/reproducibility/closure-v021/registration_timing_summary.json`
records six retrieved, verified historical development samples: new/old
registration modes on BHSD, Seg-CQ500 and Río Hortega, each 8/8 completed.
Median observed registration/localization seconds, new versus old:
BHSD 16.471/11.707; Seg-CQ500 23.585/60.725; Río Hortega 15.388/7.290.
These are first-eight development-manifest samples on a four-CPU worker,
not a random cohort benchmark or CT-only throughput. Registration threads
1, environment ITK threads 4, NumPy 2.4.6 and SimpleITK 2.5.6 are recorded
along with sample/status hashes. Sequential execution was requested;
independent utilization was not recorded. No reader-time savings follow.

### Source changes and public reconstruction

The patch estimator explicitly detects tied dominant direction cosines
within `1e-12` and withholds estimates at exact 45 degrees. The historical
v0.2.0 cross-platform tie issue is preserved in the record; development
patch-source tests passed at `8132f271` on Python 3.11/3.12 for macOS,
Linux and Windows in
[the six-environment matrix](https://github.com/abachu2005/AutoHijdra/actions/runs/47739829092).
macOS/Linux passed 981 tests each, Windows 979 each; there were no
failures/errors, required-suite deficits or desktop acceptance skips.
Optional skips were two on macOS/Linux and four on Windows. Later
source changes require final release verification again.

The separate pixel-free `closure-v021/` bridge supplies normalized
historical inputs, source/configuration maps, original/normalized digest
distinctions and recovered registration summarizer for rebuilding summaries
and decisions. Its stored `source_verification.json` reports historical
processing-source comparisons to public v0.2.0, with parsed JSON equality
for the registry. Public-checkout reconstruction at `8132f271` rebuilt
260 accounted cases and zero unaccepted regressions, including registration
tables. The release-source verification passed extracted-source checks.
Final published-asset validation remains a separate release gate.
Unpublished Río upstream input/prediction artifacts are not supplied;
summary reconstruction is not independent Swin inference replication.

### Final patch verification sources

The release's `publication-attestation.json` identifies source/version/commit,
installed-wheel verification, cross-platform CI and quickstart run links,
the separate real-data run and exact asset digests.
`verification-attestation.json` and the technical-evidence archive carry
actual test counts, source manifests, public archive checks and
historical-source/frozen-v2 comparisons. The real-data release record and
linked terminal reports carry model/configuration hashes, separate cohort
denominators, correction/review/export checks and failure accounting.
Its release gate checks processing-source equivalence, not necessarily
same-commit identity. A Río reference-mask workflow is not Swin inference.
Published `version.json`, `SHA256SUMS.txt` and independent deployed-site
checks establish actual downloadable assets and link availability.
Absent or partial records cannot support successful closeout.
See [release verification](RELEASE_NOTES_0.2.1.md#verification-and-publication).

The coordinator reported `$52.5523772118 ActualCost` for the research
resource group over `2026-09-30` through `2026-12-07`, worker deallocated,
no compute restarted. This is a windowed observation, not a final invoice
or a new query here.

Historical test counts and workflow configuration do not replace observed
terminal results from the integrated source.

Zenodo publication is user-deferred. Historical Valkyrie v0.1.1 replication
job `11625` completed; independent artifact intake and result verification
remain outstanding and access is authorized. This is not a v2/v0.2.1 run.
PyPI, signing and clinical work are outside scope.
Valkyrie artifact intake must reconcile hashes, CPU/GPU settings, separate
BHSD 109/Seg-CQ500 51 denominators and failures without promising exact
hardware-independent matches.
