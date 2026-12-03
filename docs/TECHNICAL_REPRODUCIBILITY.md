# Technical reproducibility — v0.1.1
This release separates technical verification, public reference-mask workflow
demonstrations, current CT component evaluation, and historical research outputs.
None establishes independent clinical Hijdra accuracy, outcome prediction, or
physician usability.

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
It is evidence, not a patient-image or model-weight distribution. Final source
and software-evidence archives are built only from the finalized source and its
fresh passed verification; publication URLs stay unavailable until actual upload.

## Deterministic, complete 14-label fixture
Run from the repository root in the project's Python 3.11+ environment:

```sh
python -m research.tools.technical_demo synthetic --output demo-synthetic
python -m research.tools.technical_demo verify-synthetic demo-synthetic/synthetic_demo.json
python -m pytest research/tests/test_technical_evidence.py
```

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

The one-case files are selected **after downloading the full upstream archive**.
No one-case endpoint is assumed. The demo obtains current
[Zenodo 8228847 metadata](http[local-path] checks the record ID,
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

## Release availability and external attestation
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
