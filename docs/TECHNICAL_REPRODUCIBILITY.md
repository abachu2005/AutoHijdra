# Technical reproducibility — historical releases and v0.2.1 closure
This release separates technical verification, public reference-mask workflow
demonstrations, current CT component evaluation, and historical research outputs.
None establishes independent clinical Hijdra accuracy, outcome prediction, or
physician usability.

This page is the maintainers' record of what the release evidence contains
and how the release archives are built. To run the software, start with
[QUICKSTART.md](QUICKSTART.md). To check or repeat the public-data numbers,
see [PUBLIC_DATA_REPRODUCTION.md](PUBLIC_DATA_REPRODUCTION.md). The
limitations of the software and of this evidence are in
[LIMITATIONS.md](LIMITATIONS.md).

The section "Terminal evidence accounting — 2026-12-03" is the record of
release 0.1.1 and is unchanged. The section after it lists the evidence of
the v2 corrected rerun that accompanies release 0.2.0. The build and
contract sections further down were written for the 0.1.1 archives; their
commands name `v0.1.1` because that is the release they were run for.

## Patch reconstruction and real-data verification

The separate `research/reproducibility/closure-v021/` bridge preserves the
original hashes and publishes normalized before/after rebuilding inputs,
the recovered registration summarizer, and the historical-source map.
It does not modify frozen v2 evidence or supply historical Río predictions.

```sh
python -m research.tools.rebuild_public_evidence rebuild --output rebuilt-closure
python -m research.tools.rebuild_public_evidence verify-source --release-source V020_SOURCE
```

`V020_SOURCE` is a separately extracted immutable v0.2.0 source archive.
Processing files are byte-compared, while the model registry is compared
semantically. Registration floating-point values use `1e-12` absolute/relative
cross-platform tolerance; case IDs, structures, hashes and decisions are exact.
The commands are tested from public-source extraction.

The [public-data instructions](PUBLIC_DATA_REPRODUCTION.md) include the
separate BHSD and Seg-CQ500 inference routes and obtainable Río reference-mask
route. Their pixel-free specifications freeze source hashes, case denominators,
settings and tolerances before acquisition. The release accounting record is
assembled only from successful, hash-linked terminal reports, and retains
cohort-specific comparisons, runtime/setup hashes and scripted review/export
evidence. A reference-mask route is never counted as model inference.

## Terminal evidence accounting — 2026-12-03
`research/reproducibility/public_freeze_terminal_summary_20261203.json` records
260 accounted cases: 225 completed, 35 failed. The workflow-compatible copy is
`research/reproducibility/public_ct_evaluation_summary.json`.
Río contributes 100 historically evaluated segmentation cases, audited now
without new inference. Corrected BHSD contributes 109 newly attempted
SAH-containing scans (106 completed, 3 failed); corrected Seg-CQ500 contributes
51 newly attempted transfer scans (19 completed, 32 failed). New inference
accounting alone is 160 attempted, 125 completed, 35 failed.

Cohort metrics remain separate. BHSD uses documented SAH/IVH labels; Seg-CQ500
uses incomplete-task overlap against all-ICH truth, with no EDH model class.
Failures remain in their denominators. Historical Río downstream strict and
estimated processing remains 96/100, not 100/100. Completion is not expert
Hijdra agreement, clinical accuracy, or successful anatomy. Training overlap
and preprocessing uncertainty remain declared; INSTANCE is access-blocked and
Hemorica excluded. The terminal JSON retains hash-linked cohort provenance and
the stopped preliminary label-contract run separately.

The separately preserved pixel-free terminal archive has SHA-256
`501e5265699d5a3e3df8ceb84c376f4a098feeb8dbe7440cd445d1b892b34f4c`.
It is evidence, not a patient-image or model-weight distribution, and it is not
part of the public repository; the path-free per-case summary named above is.
Final source and software-evidence archives are built only from the finalized
source and its fresh passed verification. For 0.1.1 they are the release
assets `AutoHijdra-source.zip` and `AutoHijdra-technical-evidence.zip`, listed
with their checksums in `SHA256SUMS.txt` on the v0.1.1 release page of the
`abachu2005/AutoHijdra` repository on GitHub.

## v2 corrected rerun evidence — 2026-12-04
Release 0.2.0 is accompanied by a rerun of the same three cohorts, with the
same case lists, by the corrected source (the v2 corrected rerun; protocol
`research/protocols/public_ct_v2_corrected_rerun.md`). It is post-correction
evidence on cohorts that were used to find the defects, not an untouched
test and not clinical validation. No expert regional Hijdra grades exist for
these cohorts. The cohorts are never pooled, and failures and refusals stay
in every denominator. The results are in
[VALIDATION_REPORT.md](VALIDATION_REPORT.md#v2-corrected-rerun-of-the-public-cohorts-2026-12-04).

The pixel-free evidence is five files in `research/reproducibility/v2/`:

| File | SHA-256 | Contents |
| --- | --- | --- |
| `public_ct_v2_summary.json` | `ed7eb3e93710e9a213255d244bb5f01082dfc58798ffea9e608851256522debe` | Per-cohort results of the v2 corrected rerun: denominators, completions and failure reasons, overlap metrics, class confusion (BHSD), geometry, run time, registration measurements, region availability, ventricle refinement, and the comparison with the v0.1.1 run. Also the checksums of the protocol, the staged source archive and the results archive, and the claim boundaries. |
| `public_ct_v2_transitions.json` | `e256fd7a595115cef0bb41afadd2507a4388ef437780e6cf7d7e96421339f678` | Every one of the 260 cases with its comparable state in the v0.1.1 run and in the v2 corrected rerun, the regressions found by the stated rule, the written reason for each accepted regression, and the checksums of the records and run specifications of both runs. |
| `public_ct_v2_records.zip` | `4f3bd254d571147dfd98ebc700cd99cb023be2be55af4c0558a58647e1a13582` | One record per case of the v2 corrected rerun, in `bhsd-records.json` (109), `seg-cq500-records.json` (51) and `rio-hortega-records.json` (100 localization records and 100 estimate records). Each record holds status, metrics, header facts, the registration record and per-region results. No image, mask or prediction. The worker's directories are written as `<run>/` and `<worker>/`. |
| `public_ct_v2_release_record.json` | `938e8962f41980f1179d4b22fcbba6716cbe3c28f6f259a2c57c41e46b0106a4` | Case accounting of the rerun for the release evidence archive: per cohort and in total, how many cases were attempted, completed and failed, with the checksums of the three files above. The counts say which cases reached a terminal state; they are not accuracy, and the total is a sum of case counts, not a pooled metric. |
| `registration_development_summary.json` | `410df205166c094dbd85c41e9b3c2facd0e8999fe1cb21ee7be225eefb2935f7` | Development evidence on the registration, gathered on the same cohorts before the protocol was written: a replay of the 0.1.1 registration judged by the 0.2.0 plausibility bounds, repeatability with one and four threads, scale against gantry tilt, the accepted cases with the weakest independent support, and ventricle refinement. It is not part of the v2 corrected rerun, it is not produced by `build_v2_evidence`, and it was made with a development revision of the registration source (identified in the file), not with the released file. |

The first four files are written by `research/tools/build_v2_evidence.py`
from the worker's results archive. All five are in the public source archive
and in the technical-evidence archive of release 0.2.0, byte for byte; the
builder parses every record inside `public_ct_v2_records.zip` and refuses
to publish it if any contains machine-specific text. The summary can be rebuilt from the
records, and the transitions recounted, without any data; the commands and
the list of inputs that are not public are in
[PUBLIC_DATA_REPRODUCTION.md](PUBLIC_DATA_REPRODUCTION.md#check-the-published-numbers-without-any-data).

The declarations that were fixed before the rerun are in
`research/protocols/public_ct_v2/`:

| File | SHA-256 | Contents |
| --- | --- | --- |
| `accepted_regressions.json` | `3af08cca9c52880bc9f957080df836f7b73e643aaecc14d7a099665624a385ec` | The seven BHSD cases whose change from the v0.1.1 run is a stated refusal, each with its measurement |
| `case_header_policies.json` | `5e7280204f556a44733db6ae5a95878f8e779bc02879af99a47df940155b4bb4` | The three BHSD scans read under a declared `qform` policy, with the rationale |
| `flag_cases.json` | `d06ca411eca1fb0eef41bdd832370edf320a6863070a36d9c80278674c3d2dc0` | Descriptive flags: three model demonstration scans and the three scans with a declared header policy |

Identity of the rerun, as recorded in the summary:

- Protocol, SHA-256 as frozen with the run:
  `b4d086a11861ed76070bb8f8a5878177c6a7abaffa629d7e5b2c5182a0bc05a5`. The
  protocol contains one local path of the evaluation machine. The
  publication builder replaces that path, so a copy of the protocol that has
  passed through the builder differs from the frozen file in that one line
  and has the SHA-256
  `64ddef1459ab5c4e4b6bd18f7cf4bcfd79d4847b5e47523ff208de34d4ffd702`.
- Source archive staged for the run, SHA-256
  `18ea2e37179eaf7fa9d231759f1546067733a1cfe29918439c6f1e568154bbc5`. The run
  specification pins the SHA-256 of every source file it depends on, of the
  model files and of the atlas files, and the runner refuses to start if
  any differs; the combined source checksum in the summary is
  `040e2984cd0de736e63351efcd7734f21004e2cd5f45cfc7e5c9e548cbfeecc4` and the
  combined model checksum
  `277a1a5096a56bc368a67ab51caba716c0f03d34bcbf17fb4ae14b82c48aecaf`.
- Results archive, SHA-256
  `cb99caf29b7a54809c0998c91a0f69875f54a1ee72d9e8c020d7a67ded336da2`. It is
  pixel-free but holds the evaluation machine's paths, and it is not part of
  the public repository.
- Version strings: estimator `hybrid-estimated-hijdra-research-v2` (in the
  summary and the records), localization method
  `registered-derived-atlas-patient-refined-v3` and strict scorer
  `source-linked-hijdra-v2` (in the source and in the Río Hortega records).
- Packages recorded for the BHSD and Seg-CQ500 runs: SimpleITK 2.5.6,
  nibabel 5.4.2, numpy 2.4.6, pydantic 2.13.5, scipy 1.17.1.
- Compute: a 16-vCPU cloud CPU worker, no GPU.

The files of the v0.1.1 run are not edited by any of this.

## Deterministic, complete 14-label fixture
Run from the repository root in the project's Python 3.11+ environment:

```sh
python -m research.tools.technical_demo synthetic --output demo-synthetic
python -m research.tools.technical_demo verify-synthetic demo-synthetic/synthetic_demo.json
python -m pytest research/tests/test_technical_evidence.py
```

In the current source tree the same code is also reachable from an installed
package, without a checkout: `autohijdra demo synthetic --output demo-synthetic`
and `autohijdra demo verify demo-synthetic/synthetic_demo.json`. That command
writes the same files with the same checksums, plus `example_grades.json` and
a `stand-in-atlas` folder for the walkthrough in [QUICKSTART.md](QUICKSTART.md).

The output directory must not exist yet. The NIfTI files it receives are
ignored by git; `synthetic_demo.json` is not, so delete the directory or write
it outside the checkout, as [QUICKSTART.md](QUICKSTART.md) does.

The demo creates synthetic CT, reference blood mask and all 14 exclusive region
labels on a fixed 14 × 4 × 5 grid. Each region has 20 territory voxels. Blood counts
repeat 0, 4, 8, 12 voxels according to explicitly supplied fixture categories.
The expected 76 blood voxels occupy 0.152 mL with a 1 × 1 × 2 mm affine; all are
assigned, none unassigned. Expected regional grades are
`[0, 1, 2, 3, 0, 1, 2, 3, 0, 1, 2, 3, 0, 1]`, producing cisternal sum 13,
ventricular sum 6 and total 19.

The source-linked scorer receives explicit fixture categories. Grade-1
ventricular fixtures have less than 25% filling and an explicitly supplied
posterior-sedimentation feature. These categories/features are **not inferred
from CT**. This is a reference-mask/scoring contract demonstration, not automatic
CT prediction. It reloads written masks to verify roundtrip geometry/counts and
prints a path-free JSON summary with artifact hashes.

The evidence archive includes only `synthetic_demo.json`, never these pixels.

## Public Río Hortega reference-mask demo
The positive manifest is `research/reproducibility/rio_demo.json`:

```sh
python -m research.tools.technical_demo public-rio \
  --cache public-data-cache --output demo-rio
```

This command downloads the complete Río Hortega archive and needs a RAR
reader. It was not run in the historical 2026-12-03 audit. Current acquisition
and reference-mask workflow verification are separate:
[PUBLIC_DATA_REPRODUCTION.md](PUBLIC_DATA_REPRODUCTION.md#current-executable-real-data-verification-route).
Follow terminal reports linked by the release's publication attestation;
instructions alone do not establish successful execution.

The one-case files are selected **after downloading the full upstream archive**.
No one-case endpoint is assumed. The demo obtains current
[Zenodo 8228847 metadata](https://zenodo.org/records/8228847), checks the record ID,
archive name, accepted CC BY 4.0 license, published size and valid upstream
MD5/SHA-256 checksum, and preserves exact upstream metadata plus original archive.
Missing/uncertain license or checksum stops the operation; no value is fabricated
or guessed from a local inventory. The repository's legacy dataset registry is
not used as an authoritative checksum.

RAR reading requires optional `rarfile` and a supported unrar/unar/bsdtar backend.
All archive names and entry types are checked before extracting only the selected
CT/reference pair. Traversal, absolute/Windows paths, duplicate members,
links/special files, existing destinations and excessive expansion are rejected.
CT and reference-mask shape/affine agreement is checked after extraction.

For parent-managed acquisition, supply `--metadata upstream-metadata.json
--archive upstream-archive.rar`. The same license, checksum and extraction gates
still apply; this path makes no network requests.

`public_reference_demo.json` is a geometry/foreground inspection, **not** a
segmentation benchmark or automatic CT prediction. Expert bleeding masks do not
provide fourteen regional Hijdra grades. Intensity semantics and model training
overlap remain uncertain unless independently documented. No Hijdra score or
clinical accuracy is invented. Attribution and license metadata link to the
upstream source; pixels stay outside release evidence.

## Build after final verification and public evaluation
The examples in this section describe the historical v0.1.1 archive
contract. For the 0.2.1 release, the version-aware release workflow supplies
the current release record and final-source verification; do not relabel
historical v0.1.1 records as patch evidence.

Build the public source archive only after all intended source files are final:

```sh
python -m research.tools.build_technical_evidence source \
  --output autohijdra-v0.1.1-public-source.zip
```

Source selection is a positive allowlist: application and runtime-test Python,
research-tool Python and scoped research tests, packaging Python/spec/ISS/JSON/shell
sources, workflows, technical Markdown, resource/schema JSON, protocols,
reproducibility and golden JSON, LICENSE, README and dependency metadata.
Dataset metadata is a redacted derivative, not a raw copy of internal storage
locations. Unrelated research, epilepsy prognosis, SCIMS, Loyola documents, local
caches, credentials, environment files, patient pixels and manuscript material
are not selected. Symlink source inputs fail closed. Required build, verification,
runtime, workflow, demo and golden members are checked before an archive is written.
No spreadsheet, NIfTI image, checkpoint or other model binary is included.

The published test set excludes `test_author_review_evidence.py` and
`test_swin_abstract.py` (private manuscript builders), `test_research_package.py`
(prebuilt spreadsheet/REDCap inputs), and `test_rio_freeze_audit.py` (private
historical cache). This selection is recorded in the archive manifest. Generate
workbook fixtures separately if testing the spreadsheet workstream. The published
runtime/research test selection can be collected with
`python -m pytest --collect-only tests research/tests`; workflow coverage thresholds
and clean-verification suite selection remain parent-owned.

Once the parent has completed its actual verification and public evaluation:

```sh
python -m research.tools.build_technical_evidence evidence \
  --verification final-verification.json \
  --public-evaluation current-public-evaluation.json \
  --synthetic-demo demo-synthetic/synthetic_demo.json \
  --source-manifest final-source-manifest.json \
  --output autohijdra-v0.1.1-technical-evidence.zip
python -m research.tools.build_technical_evidence validate \
  autohijdra-v0.1.1-technical-evidence.zip
```

The builder does not run evaluation, alter a registry/version/CI file, infer a
commit, publish, or mark pending work complete. Its required JSON input contracts:

- Verification: `release: "v0.1.1"`, `historical: false`, and `status` equal to
  `passed`, `verified`, or `completed`. Include actual test/check results.
- Public evaluation: the same release/historical/status fields, positive integer
  `attempted`, nonnegative integer `completed`, `failed`, optional `abstained`
  (defaults to zero), and exact terminal-count conservation. Set
  `independent_validation: false`. Include actual route, denominators, frozen
  hashes and component metrics. A fully accounted run can include failed cases;
  archive completeness is not a claim that every case succeeded. A supplied
  `denominator` (or `planned_cases`) must equal `attempted` for complete status.
  An unfinished run must use `status: "partial"`, `partial: true`,
  `completion: "partial"`, a nonempty `partial_reason`, a denominator greater than
  attempted, and exact `remaining_cases`. Its archive remains labeled partial;
  validation cannot promote an unfinished 45/109 run to completed.
- Synthetic demo: the verified demo JSON with complete labels, counts, categories
  and expected sums. Historical/synthetic/reference-only data cannot be relabelled
  as current CT inference evidence.

If a runner's raw summary lacks this release envelope, the parent must write a
derived attestation after checking the canonical summary and its hash. Do not
change or overwrite the original summary merely to satisfy the bundle contract.
Current inputs are redacted for publication; their exact canonical input-byte
SHA-256 is retained. Absolute user paths, image/reference locations, internal URLs,
commands, credentials and arbitrary prose are removed. Keep canonical originals
separately for local audit.
Source-hash maps use a separate `current/source_manifest.json`, supplied explicitly
or discovered beside verification. Absolute checkout prefixes become allowlisted
relative source names while SHA-256 values survive; patient/image entries are
excluded and conflicting relative-name hashes fail. Golden
`research/golden/source_manifest.json` uses the same conversion, rather than
general dictionary redaction that would erase path-keyed hashes.

Python APIs:

```python
from research.tools.build_technical_evidence import (
    build_public_source_archive, build_technical_evidence,
    validate_archive, extract_archive,
)
from research.tools.technical_demo import (
    synthetic_demo, verify_synthetic_result, public_rio_demo,
)
```

`build_public_source_archive(root, destination)` and
`build_technical_evidence(root, destination, verification=..., public_evaluation=...,
synthetic_demo=..., source_manifest=...)` return an archive basename, archive SHA-256
and manifest. `source_manifest` is optional when a sibling file is available.
Inputs/destinations are `pathlib.Path` objects. Existing archive files are never
overwritten. `extract_archive(archive, destination)` requires an absent destination.

## Historical origin and hash contract
Historical baseline and strict records/summary/run specification, decoder records,
locally available estimator aggregate/case JSON, paused CT-only failures and the
Río integrity audit are explicitly selected. Technical protocols and golden JSON
also enter the evidence archive through positive document allowlists; public
technical prose is retained with local paths/internal endpoints redacted.
Original canonical
files are not modified, moved or included raw. Each public derivative is tagged
`historical: true`, `new_rerun: false`, and links to the canonical repository/cache
relative name and exact original-byte SHA-256. Availability is observed at build
time, not assumed. Absent cache records remain absent; no synthetic substitute is
created. Historical 96/100 estimator completion remains historical evidence, not
a new release rerun.

Every archive has a `manifest.json` containing relative member names, byte sizes
and SHA-256 values. It does not hash itself, include its archive hash, or claim an
immutable future commit. The returned external archive hash can be attached by the
parent to publication metadata. Fixed timestamps and ordering make equal inputs
produce equal ZIP bytes. Validation checks exact inventory, regular-file types,
portable safe names, hashes, release/schema scope and completion prerequisites.
Staged extraction validates before writing and does not use unchecked extract-all.

Publication, current public evaluation, final verification, download orchestration,
and release hosting are parent-owned steps. No release archive should be described
as complete before those actual current-run records are ready.

## How release 0.2.0 is built and published

Release 0.2.0 is assembled by `.github/workflows/release-build.yml` when the
tag `v0.2.0` is pushed; no asset is uploaded by hand. The workflow

1. installs the wheel into a clean environment and runs the public test
   profile (`verify_assisted_workflow.py --profile public --clean-package`),
2. builds and validates the source archive and the technical-evidence
   archive from the tagged commit, with
   `research/reproducibility/v2/public_ct_v2_release_record.json` as the
   current public evaluation,
3. builds the macOS, Windows and Linux installers and, on each, checks the
   bundled licence notices, starts the desktop offscreen and runs the
   synthetic demo through the application's command line,
4. requires a successful run of the six-environment test matrix
   (`test.yml`) and of the installed-wheel walkthrough (`quickstart.yml`) on
   the same commit,
5. writes `version.json`, `publication-attestation.json` (commit, run
   links, and the SHA-256 and size of every asset) and `SHA256SUMS.txt`,
   uploads everything to a draft release, compares the digest of every
   uploaded asset with the checksum list, and only then publishes.

Started by hand on a branch, the same workflow does steps 1 to 3 and
publishes nothing; that is how it was rehearsed before the tag.

The 0.2.0 evidence archive is built from the public repository. The private
caches of the historical Swin and estimator records are not there, so the
archive lists those records as absent; their redacted derivatives remain in
the 0.1.1 evidence archive, which is unchanged.

A maintainer's checkout can hold `infra/private-identifiers.txt`, a list of
names (storage accounts and the like) that must not be published. The
builder replaces a listed name in Markdown and refuses to write an archive
in which any other file contains one. The list itself is never published,
so a checkout of the public repository checks nothing.

## Release availability and external attestation
For 0.2.1, `publication-attestation.json` is the external publication identity
and run-link source. It links final-source test/quickstart verification and
the separate real-data CI run; the latter is checked for processing-source
equivalence, not assumed to share the tag commit. Follow the linked terminal
results, compare independently downloaded assets with `SHA256SUMS.txt`,
and inspect `verification-attestation.json` and the real-data release record.
Check deployed download links separately: repository metadata is not proof
of a published release or deployed site. Missing or partial evidence cannot
be promoted to successful closeout. See
[release verification](RELEASE_NOTES_0.2.1.md#verification-and-publication).

A source/evidence release can be published independently of native installers.
After the matching archives have been uploaded, use
`packaging/update_download_manifest.py --source-evidence` with the versioned
GitHub release URL and local asset directory. It validates the source/evidence
archives, requires complete evaluation accounting, and records asset byte sizes
and SHA-256 hashes. No installer links are enabled by this mode. The default
installer mode still requires all three native artifacts. The static page uses
only verified hash-bearing entries, not legacy filename templates.

The release asset directory can also contain an external reproducibility
attestation listing source/evidence archive hashes, verification and source-manifest
canonical hashes, and the synthetic-demo summary hash. Exclude the attestation
from its own inventory. The source commit/tag is attached separately after the
source freeze; do not embed a guessed future commit or require a commit to hash
itself. Such an attestation must distinguish a preparatory source snapshot from
final, source-unchanged verification, and a pending evaluation from completed
evidence. Documentation and download updater edits invalidate earlier verification
of those files, so regenerate the final verification after all release edits.

For a preparatory handoff (not a final evidence archive):

```sh
python packaging/build_reproducibility_manifest.py \
  --source release-assets/AutoHijdra-source.zip \
  --synthetic demo-synthetic/synthetic_demo.json \
  --verification verified-run/verification.json \
  --source-manifest verified-run/source_manifest.json \
  --output release-assets/reproducibility-prep.json
```

The tool verifies the source archive and synthetic fixture, checks that the
referenced passed verification matches its canonical source-manifest hash, and
reports current source drift. Evaluation and source-freeze attestations remain
pending; the preparatory manifest is never represented as final verification.
Existing output manifests are not overwritten.
