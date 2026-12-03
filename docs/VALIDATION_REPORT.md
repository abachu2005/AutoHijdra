# AutoHijdra validation report

Release stage: engineering alpha / assisted-scoring research software.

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
during the run. See `research/assisted_workflow_verification.md` for reproduction
and the local evidence bundle.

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

The [dataset source](http[local-path] explicitly documents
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
the changed desktop workflow. Pretraining overlap is unknown. See
`research/aans/evidence/`, its claim manifest, and the Swin protocols for
denominators and provenance. No clinical qualification follows from these
results, and severe low-overlap failures remain.

## Deferred external evaluation

No accessible CT cohort paired with retained fourteen-region original Hijdra
ratings was obtained during implementation. The code includes blinded reference
records, patient-grouped splitting, development-only cutpoint fitting, and
abstention-aware task metrics so a permitted cohort can be evaluated without
redesign. Contacting investigators or recruiting readers requires separate
authorization.
