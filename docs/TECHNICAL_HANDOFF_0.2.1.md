# Technical handoff — v0.2.1 closure candidate

Status: work in progress, not a released version. This is an engineering
handoff and claim-to-artifact map, not manuscript prose. Historical v0.1.1
and v0.2.0 results remain version-specific; a patch source change does not
retroactively change either evaluation.

## Scope and release identity

The approved closure includes technical/reproducibility work and intake of
the completed historical Valkyrie replication. On 2026-12-08 the user
explicitly authorized Valkyrie access and additional compute. Zenodo
publication remains deferred by the user; no deposition or DOI is claimed.
PyPI publication, installer signing and clinical work are outside scope,
not additional unfinished closure items.

Historical GitHub tags were resolved through the API on 2026-12-06:

- v0.1.1: commit
  [`2963131ce1f2d0a62344b1c5df8967f2dbf71ea0`](https://github.com/abachu2005/AutoHijdra/tree/2963131ce1f2d0a62344b1c5df8967f2dbf71ea0),
  [published release](https://github.com/abachu2005/AutoHijdra/releases/tag/v0.1.1),
  publication timestamp `2026-12-03T22:55:38Z`.
- v0.2.0: commit
  [`f540757e4a5c79da49de0485d94e861f1eed3945`](https://github.com/abachu2005/AutoHijdra/tree/f540757e4a5c79da49de0485d94e861f1eed3945),
  [published release](https://github.com/abachu2005/AutoHijdra/releases/tag/v0.2.0),
  publication timestamp `2026-12-05T04:48:18Z`.
- v0.2.1: final source commit, verification record, tag and release assets
  **PENDING parent integration and verification**. Do not cite the working
  tree as a published v0.2.1 release.

Commit-pinned historical citations:
[v0.1.1 terminal summary](https://github.com/abachu2005/AutoHijdra/blob/2963131ce1f2d0a62344b1c5df8967f2dbf71ea0/research/reproducibility/public_freeze_terminal_summary_20261203.json),
[v0.2.0 corrected-rerun summary](https://github.com/abachu2005/AutoHijdra/blob/f540757e4a5c79da49de0485d94e861f1eed3945/research/reproducibility/v2/public_ct_v2_summary.json),
[v0.2.0 transitions](https://github.com/abachu2005/AutoHijdra/blob/f540757e4a5c79da49de0485d94e861f1eed3945/research/reproducibility/v2/public_ct_v2_transitions.json).
Use those identities, not a moving branch, for historical claims.

## Cohort-separated claim-to-artifact map

All paths below are relative to the source root. Cohort metrics must never
be pooled. Failed/refused cases stay in attempted denominators; segmentation
completion, localization acceptance and complete estimated totals are
different endpoints.

### BHSD — 109 scans with annotated SAH

- Claim: v0.1.1 segmented/scored 106/109, with 3 failures and mean union
  Dice 0.245. Artifact: the pinned v0.1.1 terminal summary,
  `research/reproducibility/public_ct_evaluation_summary.json`.
- Claim: frozen v2 segmented/scored 108/109, with one non-HU refusal; mean
  union Dice 0.2429317637500031 (rounded 0.243), median 0.211.
  Artifacts: `research/reproducibility/v2/public_ct_v2_summary.json`,
  `cohorts.bhsd`; `bhsd-records.json` in `public_ct_v2_records.zip`.
- Claim: 101 registrations accepted, 7 rejected; complete estimated total
  99/109, partial 2/109, no regions 7/109, refused 1/109. These are
  availability counts, not expert grading accuracy. Artifacts: the same
  cohort block and records, plus `public_ct_v2_transitions.json`.
- Claim: union Dice unchanged on the 105 scans scored in both runs; seven
  accepted regressions were declared before v2. Artifacts: transitions and
  `research/protocols/public_ct_v2/accepted_regressions.json`.
- Boundaries: low overlap, class confusion, unknown training overlap,
  three model demonstration scans (105 scored after excluding them; mean
  Dice 0.236), and substantial interhemispheric territory reassignment.
  Artifact: cohort summary and [LIMITATIONS.md](LIMITATIONS.md).

### Seg-CQ500 — 51 scans

- Claim: v0.1.1 scored 19/51, with 32 failures; mean union Dice 0.348.
  Artifact: the pinned v0.1.1 terminal summary.
- Claim: frozen v2 scored 51/51, with no failures; mean union Dice 0.449,
  median 0.488. Artifacts: `public_ct_v2_summary.json`,
  `cohorts.seg-cq500`; `seg-cq500-records.json` in the records archive.
- Claim: identical overlap on the 19 common scored scans; the changed
  cohort mean reflects inclusion of 32 gantry-tilted scans, not a changed
  model. Artifact: summary comparison and transitions.
- Boundaries: the reference covers all intracranial haemorrhage, but the
  model has no epidural class. This is incomplete-task transfer overlap,
  not all-haemorrhage accuracy or SAH-specific accuracy. No regional stage
  was run in frozen v2; registration results for this cohort are separate
  development evidence.

### Río Hortega — 100 scans

- Claim: historical segmentation-only stored-output audit covered 100/100,
  mean Dice 0.73315814; no fresh segmentation inference is represented.
  Artifact: pinned v0.1.1 terminal summary and historical sections of
  [VALIDATION_REPORT.md](VALIDATION_REPORT.md).
- Claim: frozen v2 replayed stored predictions from a different Swin model;
  localization and complete estimated totals reached 100/100, versus
  96/100 downstream in v0.1.1. Artifacts: `public_ct_v2_summary.json`,
  `cohorts.rio-hortega`, records and transitions.
- Boundaries: skull-stripped/normalized input, unknown training overlap,
  binary predictions with no ventricle label, no v2 segmentation run.
  Hash-linked historical upstream inputs are not publicly supplied;
  a summary rebuild is not independent reconstruction of Swin inference.

## Frozen evidence and public reconstruction bridge

Do not regenerate or alter `research/reproducibility/v2/`. Its recorded
identities include:

- Summary SHA-256:
  `ed7eb3e93710e9a213255d244bb5f01082dfc58798ffea9e608851256522debe`.
- Transitions SHA-256:
  `e256fd7a595115cef0bb41afadd2507a4388ef437780e6cf7d7e96421339f678`.
- Records SHA-256:
  `4f3bd254d571147dfd98ebc700cd99cb023be2be55af4c0558a58647e1a13582`.
- Frozen protocol SHA-256:
  `b4d086a11861ed76070bb8f8a5878177c6a7abaffa629d7e5b2c5182a0bc05a5`.
- Staged source archive SHA-256:
  `18ea2e37179eaf7fa9d231759f1546067733a1cfe29918439c6f1e568154bbc5`.
- Worker result archive SHA-256:
  `cb99caf29b7a54809c0998c91a0f69875f54a1ee72d9e8c020d7a67ded336da2`.

The in-progress pixel-free bridge lives separately in
`research/reproducibility/closure-v021/`. `inputs.json` and
`registration_inputs.json` are rebuild inputs; `provenance.json` separates
original archive/member digests from normalized derivative digests.
`frozen_source_maps.json`, `frozen_model_registry.json` and
`source_verification.json` link historical processing source/configuration
to the public v0.2.0 source. Processing files are compared bytewise;
the registry comparison is parsed JSON equality, not byte equality.
`registration_summarizer.py` retains the recovered summarizer bytes.
Only fourteen atlas centroid coordinates are supplied, not atlas pixels.

Candidate public checks, from the source root:

```sh
python -m research.tools.rebuild_public_evidence rebuild --output rebuilt-closure
python -m research.tools.rebuild_public_evidence verify-source --release-source V020_SOURCE
```

`V020_SOURCE` must be an independently extracted public v0.2.0 source,
not the patched tree. The output directory must not already exist.
NumPy is needed for the registration calculations. Registration floats
are checked across platforms with `1e-12` absolute/relative tolerance;
case identities, counts, hashes, structures and decisions are exact.
Final bridge/package
verification is **PENDING parent integration**; these commands are not
claims that the final published archive has been verified.

## Recovered registration timing

Artifact:
`research/reproducibility/closure-v021/registration_timing_summary.json`,
status `verified`, historical registration-development timing only.
Six terminal samples cover new/old modes in three cohorts, each with
8/8 completed cases selected as the first eight development-manifest cases.
Median observed registration/localization seconds, new versus old:

- BHSD: 16.471 versus 11.707.
- Seg-CQ500 (`cq500` in the timing JSON): 23.585 versus 60.725.
- Río Hortega (`rio`): 15.388 versus 7.290.

Four CPUs, registration threads 1, environment ITK threads 4, NumPy 2.4.6,
SimpleITK 2.5.6 are recorded per sample. Each has sample/status source
SHA-256 values. Both modes record the development localization-file hash;
the mode distinguishes the historical algorithm path. Sequential execution
was requested by the launcher, but no independent utilization trace was
retained. These are not CT-only throughput, a controlled hardware
benchmark, independent validation, or reader-time savings. The historical
v2 whole-pipeline timings remain separate.

## Patch source versus historical behavior

The candidate estimator now detects tied dominant direction cosines within
`1e-12` and deterministically withholds estimates at exact 45-degree ties.
The historical v0.2.0 platform-dependent tie remains recorded in
[LIMITATIONS.md](LIMITATIONS.md#53-a-grid-rotated-in-plane-by-exactly-45-degrees-may-get-no-estimate).
`tests/test_estimated_scoring.py` covers rounding representations, plane
choices, axis permutations/flips and non-tie neighbors. Final integrated
cross-platform test results passed in
[the six-environment matrix](https://github.com/abachu2005/AutoHijdra/actions/runs/47739829092):
Python 3.11/3.12 on macOS/Linux each passed 981 tests with two optional skips;
Windows each passed 979 with four optional skips. No failures/errors,
desktop acceptance skips or required-suite deficits occurred. Source commit
was `8132f271da4f0d3cf916a924d8cc7aa1d28bcd11`; subsequent source changes
still require final release CI.

The renewed [six-environment matrix](https://github.com/abachu2005/AutoHijdra/actions/runs/47928876435)
passed on processing-source commit `a2cfaa1eae54c432ce54984d196abf3e0227725a`.
Both Windows failures in the earlier matrix were a test-only macOS path
simulation defect; the corrected test preserves production attribution rules.
The initial macOS jobs could not acquire hosted ARM runners; their rerun passed.
Final release-commit coverage is still required after packaging and assembly.

The setup recipe uses explicit nnU-Net arguments
`--disable_tta -npp 1 -nps 1`. Do not silently claim this is the exact
historical v2 configuration: its recorded CPU/fold/thread configuration
belongs to its own run specifications. Model acquisition, real-data CI,
packaging and site pages are concurrent workstreams, not completed
deliverables asserted by this handoff.

### Observed clean-wheel and reference-mask checks

[Patch clean-wheel quickstarts](https://github.com/abachu2005/AutoHijdra/actions/runs/47738291850)
passed on macOS, Windows and Linux. This verifies the synthetic assisted
review/export commands, not human usability.

The renewed [three-platform clean-wheel quickstarts](https://github.com/abachu2005/AutoHijdra/actions/runs/47928876227)
also passed at `a2cfaa1` after retrying a macOS runner-capacity cancellation.

[Public real-data workflow](https://github.com/abachu2005/AutoHijdra/actions/runs/47736990892)
completed the Río reference route: 100/100 real CT/mask pairs loaded and
measured, volume conservation verified, and the fixed first case exercised
fourteen regional evidence entries, five corrected voxels, undo/redo,
review invalidation, preserved historical revision, final export and saved
case reopening. This is a geometry-only reference-mask demonstration,
not atlas-registration validation, model inference or historical Swin replay.
BHSD and Seg-CQ500 inference are still running; they are not counted complete.

That earlier run and its successor were later cancelled; neither establishes
completed inference verification. The renewed
[real-data workflow](https://github.com/abachu2005/AutoHijdra/actions/runs/47928875834)
passed the Río reference route again. Its BHSD and Seg-CQ500 branches remain
in progress. It now checks exact estimated regional grades/totals and strict
summary proposals, as well as failure accounting and bounded Dice differences,
and exercises the fixed first prepared real-input review case in both cohorts.

The [native installer preflight](https://github.com/abachu2005/AutoHijdra/actions/runs/47739860736)
passed Linux AppImage, macOS DMG and Windows installer checks, plus their
combined digest gate, at `8132f271`. The checks include offscreen launch,
frozen executable synthetic demonstration and arithmetic verification, read-only DMG mount and signature
integrity, Windows silent installation/uninstallation, and AppImage extraction.
That preflight did not exercise a saved review and final export through the
frozen executable; that additional verification remains unfinished.
These checks are not human usability evidence. Attribution review gaps are being
closed separately before final publication. The evidence-archive job correctly
refused to proceed without the unfinished real-data accounting record; this
preflight is not a successful release or evidence-archive publication.

## Cloud state and cost

Closure coordinator's observed research-resource-group cost:
`$52.5523772118`, metric `ActualCost`, query window
`2026-09-30` through `2026-12-07`. Components: storage `$32.3161547728`,
VM `$19.49942746`, container apps `$0.7367936533`, bandwidth
`$0.0000013257`. This is an observed windowed cost, not a forecast or a
final invoice. Worker state was reported deallocated and no compute was
restarted by this documentation work. The parent must retain/link the
authoritative cost and state response; this page does not imply a new
cloud query or a guarantee of zero ongoing storage cost.

## Bounded historical Valkyrie intake

Historical Slurm job `11625` was a v0.1.1 replication submission. Its last
terminal scheduler observation is `COMPLETED`, exit code `0:0`, elapsed
`01:02:15`. The retained monitor reports BHSD 106/109 segmentation
completions and Seg-CQ500 19/51; failed cases remain in their denominators.
Scheduler success is not successful processing of every case. Independent
hash/configuration and record verification is in progress. Do not call
this a v2/v0.2.1 run. Intake requirements are:

- Verify job identity, submission/terminal timestamps, scheduler state,
  exit code and interrupted/partial output; do not infer completion from
  submission or the presence of one summary.
- Match source archive/commit, per-file source hashes, run-spec/configuration,
  CT/reference and model/companion/atlas digests to the intended historical
  protocol. Preserve mismatches rather than replacing the source identity.
- Record GPU model, CPU allocation, CUDA/cuDNN, Python, PyTorch, nnU-Net,
  dependencies, threads, precision, fold, TTA and preprocessing settings.
  Report CPU/GPU differences explicitly; promise no bitwise or exact
  overlap match across hardware/configurations.
- Reconcile BHSD 109 and Seg-CQ500 51 separately: attempted, completed,
  failed/refused, scored, missing and duplicate cases, failure reasons,
  metrics over scored cases and case-by-case deltas where comparable.
  Partial output stays partial; failures remain in denominators.
- Keep the resulting historical replication record separate from frozen
  v2, current patch CI and the Río stored-prediction replay.

## Concrete parent integration facts still pending

1. Final patch commit/version identity; installed-wheel and cross-platform
   test results, including the deterministic tie regression. Record run
   links and actual counts/failures/skips; historical counts are not substitutes.
2. Real upstream model download/verification and bounded real-data CI:
   actual run URL, source/model/config hashes, exact case list, terminal
   status, overlap/output checks and failures. A configured workflow is
   not a passing run.
3. Clean public-source/evidence archive rebuild and historical-source
   comparison; attach final provenance/checksums and explicit limitations
   for unpublished Río inputs. Check the five frozen v2 files unchanged.
4. Final source/evidence/wheel and platform installer checks; site-page
   publication and link/download/hash checks. Do not mark drafts as published.
5. Parent reconciliation of the cloud cost/state evidence and final
   closure decision. Zenodo remains user-deferred; historical Valkyrie
   intake must be verified separately from patch processing. No other
   scope item may be excused by the Zenodo deferral.

Until those facts are integrated, the patch remains work in progress.
