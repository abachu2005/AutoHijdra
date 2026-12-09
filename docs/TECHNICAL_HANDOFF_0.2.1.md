# Technical handoff — v0.2.1

This immutable-source handoff records observed engineering verification and
the claim-to-artifact map. It is ready for source tagging, but does not
assert that publication has already succeeded. Final release identity,
builds, assets and deployed downloads are established by the versioned
[v0.2.1 release](https://github.com/abachu2005/AutoHijdra/releases/tag/v0.2.1)
and its `publication-attestation.json`, not a forecast in this document.
Historical v0.1.1 and v0.2.0 results remain version-specific; a patch source
change does not retroactively change either evaluation.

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
- v0.2.1: resolve the immutable tag and exact source commit from the
  versioned release and publication attestation. The pre-publication
  observations below identify their own source commits; they are not
  substitutes for final tagged-source/build verification.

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

The verified pixel-free reconstruction bridge lives separately in
`research/reproducibility/closure-v021/`. `inputs.json` and
`registration_inputs.json` are rebuild inputs; `provenance.json` separates
original archive/member digests from normalized derivative digests.
`frozen_source_maps.json`, `frozen_model_registry.json` and
`source_verification.json` link historical processing source/configuration
to the public v0.2.0 source. Processing files are compared bytewise;
the registry comparison is parsed JSON equality, not byte equality.
`registration_summarizer.py` retains the recovered summarizer bytes.
Only fourteen atlas centroid coordinates are supplied, not atlas pixels.

Public reconstruction checks, from the source root:

```sh
python -m research.tools.rebuild_public_evidence rebuild --output rebuilt-closure
python -m research.tools.rebuild_public_evidence verify-source --release-source V020_SOURCE
```

`V020_SOURCE` must be an independently extracted public v0.2.0 source,
not the patched tree. The output directory must not already exist.
NumPy is needed for the registration calculations. Registration floats
are checked across platforms with `1e-12` absolute/relative tolerance;
case identities, counts, hashes, structures and decisions are exact.
Independent public-checkout reconstruction accounted for 260 cases, with
zero unaccepted regressions and registration tables rebuilt. Historical
processing-source comparison against an independently downloaded/extracted
public v0.2.0 archive passed: processing bytes match, and the registry is
semantically equal. These are summary/source reconstruction checks, not
260 successful predictions or fresh inference. Final distribution-byte
verification belongs to the tagged release's external attestations.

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

The patch estimator detects tied dominant direction cosines within
`1e-12` and deterministically withholds estimates at exact 45-degree ties.
The historical v0.2.0 platform-dependent tie remains recorded in
[LIMITATIONS.md](LIMITATIONS.md#53-a-grid-rotated-in-plane-by-exactly-45-degrees-may-get-no-estimate).
`tests/test_estimated_scoring.py` covers rounding representations, plane
choices, axis permutations/flips and non-tie neighbors.

The observed [six-environment installed-wheel matrix](https://github.com/abachu2005/AutoHijdra/actions/runs/48157161380)
passed at `4bbae2f2d37c81b78e833124f04ae81227bca177`:
Python 3.11/3.12 on macOS/Linux each recorded 1,254 passed and two optional
skips; Windows each recorded 1,252 passed and four optional skips.
No failures/errors, desktop acceptance skips or required-suite deficits
occurred; source-unchanged checks passed. The
[three-platform clean-wheel quickstarts](https://github.com/abachu2005/AutoHijdra/actions/runs/48157161204)
also passed on that commit, including synthetic import, correction, review,
finalization and export. These supersede earlier development counts and
remain observations of that source, not an unobserved future tag.

The setup recipe uses explicit nnU-Net arguments
`--disable_tta -npp 1 -nps 1`. Do not silently claim this is the exact
historical v2 configuration: its recorded CPU/fold/thread configuration
belongs to its own run specifications.

### Observed complete public real-data verification

All three jobs in the
[public real-data run](https://github.com/abachu2005/AutoHijdra/actions/runs/48120084769)
passed at `92e902c55d9ef127d42653f18f63a318c7ece7be`.
The assembled, pixel-free authoritative record is
[`public_evaluation_release_record.json`](../research/reproducibility/closure-v021/public_evaluation_release_record.json).
It retains original verification-report digests, upstream archive/model/atlas
hashes, case transitions, exact scoring comparisons, review results and runtime.
Its top-level 260 attempted/completed, zero failed means **verification
accounting passed for 260 cases**, not 260 successful predictions.

- BHSD: 109 attempted, 108 segmented/scored and one failure/refusal retained.
  Mean union Dice is 0.2429317637500031, identical to the frozen comparison.
- Seg-CQ500: 51/51 segmented/scored, no failures; mean union Dice
  0.4487326392202576 versus frozen 0.44873186114680164
  (absolute mean difference `7.780734559426072e-07`). This remains
  incomplete-task transfer overlap, not all-haemorrhage or SAH accuracy.
  Cohort inference is segmentation-only; the separate first-case
  reference-mask review does not establish cohort-wide registration.
- Río reference: 100/100 real CT/reference-mask pairs loaded and measured
  with volume conservation checked. This geometry-only route is not model
  inference, atlas-registration validation or historical Swin replay.

BHSD and Seg-CQ500 comparison status is `within_prespecified_tolerances`:
case/failure accounting and estimated regional grades/totals plus strict
proposals are exact (zero scoring tolerance); per-case Dice tolerance is
0.005 and mean Dice tolerance 0.001. No case transitions report changed
accounting, changed scoring or out-of-tolerance Dice. Resume checks passed. Refused historical
records without CT hashes are linked by case ID and the checksum-pinned
archive, not an invented historical per-case digest.

Each cohort's fixed first prepared real-input case passed automated review,
correction invalidation, historical revision preservation, final export and
saved-case reopening. Fourteen regional evidence entries were inspected in
each; changed voxels were BHSD 13, Seg-CQ500 13 and Río 5. Scripted reviewed
totals were cistern 15, ventricle 6, total 21 in each; these are software
workflow assertions, not expert grades. The review routes use reference
masks, not model predictions, even where the separate cohort inference passed.

All three jobs record Linux x86_64, four CPUs, Python 3.12.16, AutoHijdra
0.2.1, NumPy 2.5.5, SimpleITK 2.5.8 and nibabel 5.5.0.
BHSD/Seg-CQ500 additionally record nnU-Net 2.8.1 and PyTorch 2.14.0+cpu;
neither is installed for Río. Observed evaluation-command durations were
17,670.423 seconds for BHSD and 17,384.232 seconds for Seg-CQ500.
They are CI execution observations, not controlled performance benchmarks.

### Observed native packaging versus final publication

The [native rehearsal](https://github.com/abachu2005/AutoHijdra/actions/runs/48142380347)
at `6c7349b2a0dfead9fa4b6aec1f6e9d81c367ab02` passed source verification,
the Linux AppImage job and the Windows installer job, including actual
frozen-executable saved-review/correction/final-export checks and attribution
gates. The macOS job was cancelled for runner capacity. The evidence-archive
job failed because the public real-data release record was not yet present
in that source snapshot; combined native confirmation and publication were skipped.
The overall run therefore failed, and is not a completed three-platform
release. Earlier all-platform synthetic-only preflights do not substitute
for final tagged-source native workflow checks. None of these checks is
human usability evidence.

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
The private, pixel-free `infra/publish/valkyrie-intake-11625.json` records
`verified_historical_partial_replication_with_interim_cpu_cache_limitation`
with `verification_failures: []`. It is not public allowlisted evidence
and must not be bundled or cited as a public downloadable artifact.
Scheduler success and successful intake verification do not mean every
case processed successfully, or that v0.2.1 ran on the cluster.

- BHSD: 106/109 completed/scored, three NIfTI header conflicts, two
  downstream failures. GPU complete estimated/strict totals were 15/3,
  versus historical CPU 14/4. Mean union Dice GPU 0.24513214304906458
  versus CPU 0.2451569986061656.
- Seg-CQ500: 19/51 completed/scored, 32 failures: 24 nnU-Net process
  exits and eight mask/image affine mismatches. Subprocess diagnostics
  were not retained for the 24 exits; deeper root causes are unknown.
  Mean union Dice GPU 0.34756903514163323 versus CPU 0.3476576478351266.
  No downstream regional stage was requested for successful cases.
- Both cohorts' source inventories matched 47/47 files; manifest input
  byte checks matched 218/218 for BHSD and 153/153 for Seg-CQ500.
  Model checks matched 4/4 in each; BHSD atlas checks matched 3/3.
  Runtime checks matched 26,419/26,419 files, none missing/mismatched.
  Canonical configuration, run-spec, record arithmetic, unique IDs and
  terminal denominator/status checks passed.

The retained GPU summary/record SHA-256 pairs are:
BHSD `76c450d2724d21a113b4550b350e9b758f61316ae23d134937c279da5ef3ce7b` /
`0748ee7295bd7d3feded364a1807a160c993bb549a05c4a3ca96c5a772f876cb`;
Seg-CQ500 `4cea46e1955b832f2e8ca283aa3f90868790cff13192df07e4e24a6ecf26703b` /
`192ffdd93538ffa361202af5ee459eb3617d5934c4ac2fe90f9543b558a5efe8`.
The transfer archive hash is
`2e3ecc05c4e22278c0d0882ff818101642ad0281598f6f3f2b216e0332d855a5`;
runtime-lock hash is
`39c5e709a33a18f227525c20bbad1a2cfc79fb50dd985ab0f7a235f7d534d495`.
Hardware/runtime records identify NVIDIA H200 NVL, CUDA 12.8,
PyTorch 2.7.1+cu128, cuDNN package 9.7.1.26 and nnU-Net 2.8.1;
cohort dependency versions include NumPy 2.4.6 and SimpleITK 2.5.6.

Copied remote CPU caches were interim (BHSD 67 records, Seg-CQ500 13)
and failed terminal-evidence comparisons. That discrepancy is retained.
Terminal CPU comparisons instead use separately hash-verified complete
normalized historical public evidence. Historical source snapshots are
not patch processing source; current byte hashes cannot retroactively
prove every execution byte. GPU/CPU differences are explicit, with no
bitwise/exact-output or clinical-validation claim. Intake was read-only:
no new inference, remote mutation or job submission occurred.

## Publication identity and final closeout

This document is written before publication so it can remain truthful in
the immutable source tag. Resolve final success from the
[v0.2.1 release assets](https://github.com/abachu2005/AutoHijdra/releases/tag/v0.2.1):

- `publication-attestation.json`: exact tag/source identity and terminal
  release-build, same-commit six-environment test and three-platform
  quickstart run links; require observed success, not merely configuration.
- `verification-attestation.json` and the technical-evidence archive:
  installed-wheel counts/source manifests, clean extracted-source/evidence
  checks and unchanged frozen-v2 identities.
- The public real-data release record above and its linked original reports:
  complete case accounting, acquisition/model/configuration hashes,
  exact scoring and real-input review checks. The release gate requires
  processing-source equivalence to the real-data run, not same-commit identity.
- `version.json`, `SHA256SUMS.txt` and independently downloaded asset bytes:
  all three native installers and source/evidence archives. Verify deployed
  [download-page](https://abachu2005.github.io/AutoHijdra/) links and hashes
  separately; repository templates do not prove Pages deployment.

Missing, failed, cancelled or partial final records do not establish release
success. Final source commit/tag, build publication and Pages verification
are completed by the release coordinator after source freeze; no future
commit, asset digest, publication date or successful run is guessed here.
Zenodo remains user-deferred; PyPI, signing and clinical work are outside
scope. Cohort results remain separate and no new clinical claims are made.
