# AutoHijdra

AutoHijdra is open-source research software for recording Hijdra scores of
subarachnoid haemorrhage on noncontrast head CT, with optional machine
assistance. It runs locally. A reviewer grades the fourteen Hijdra regions;
the software can show regional blood measurements, prefill some grades as
proposals, keep an audit trail and export the result.

> **Research use only.** AutoHijdra is not a medical device and must not be
> used for diagnosis, treatment decisions or any other part of patient care.
> Its regional proposals and its anatomical regions are unvalidated. There is
> no evidence that it is accurate, that it agrees with expert readers, that it
> saves time, or that its output predicts outcome.

Published baseline: [v0.2.0](https://github.com/abachu2005/AutoHijdra/releases/tag/v0.2.0).
The 0.2.1 patch adds technical and reproducibility corrections; source
documentation alone does not establish that a release has been published.
For publication and verification, check the versioned GitHub release and its
`publication-attestation.json`, `verification-attestation.json` and
`SHA256SUMS.txt`; see [release verification](docs/RELEASE_NOTES_0.2.1.md#verification-and-publication).
[Technical handoff](docs/TECHNICAL_HANDOFF_0.2.1.md) maps version-specific
claims to artifacts; [patch release notes](docs/RELEASE_NOTES_0.2.1.md)
describe the changes without substituting for publication evidence.
[docs/RELEASE_NOTES_0.2.0.md](docs/RELEASE_NOTES_0.2.0.md) summarises the
published baseline, [CHANGELOG.md](CHANGELOG.md) lists versioned changes, and
[docs/LIMITATIONS.md](docs/LIMITATIONS.md) lists what the software is known
not to do well and what has not been measured. AutoHijdra has not been
validated. The source code is under the Apache License 2.0. The
optional segmentation model, the anatomy atlas and the public datasets are
third-party, are not part of this repository, and are limited to
noncommercial use; see [Licences](#licences).

## What it does

- Records a reviewer's grade (0 to 3), or "unknown" or "ungradable", for each
  of the ten cisterns and fissures and four ventricles of the Hijdra score,
  and computes the cisternal (0–30), ventricular (0–12) and combined (0–42)
  sums from reviewed grades only. A missing grade is never counted as zero.
- Works with no model at all: manual review of a CT in the desktop
  application.
- Takes a blood mask you already have, on the same grid as the CT, registers
  an atlas of fourteen search regions to the scan, measures blood per region
  and proposes grades where its strict rules allow.
- Optionally produces the blood mask itself by running a third-party nnU-Net
  model. `autohijdra models fetch` downloads the model files from their
  upstream record after you accept their licence, and every file is checked
  against a pinned SHA-256 before it is used.
- Keeps proposals and reviewed grades separate, with undo, an append-only
  audit log, immutable finalized revisions, and invalidation of approvals when
  an input changes.
- Lets the reviewer enter, correct and finalize grades in the desktop
  application or from the command line (`autohijdra grade`,
  `autohijdra finalize`), and correct blood and region masks in the desktop
  application.
- Exports JSON, CSV, HTML and a manifest with checksums. Local file paths and
  free-text notes are left out of exports.
- Reads NIfTI and conventional single-frame CT DICOM series, including
  gantry-tilted and oblique acquisitions.

## What it does not do

- It does not produce a Hijdra score by itself. The strict rules propose
  grade 0 where no blood is measured and grade 1 in one narrow ventricular
  case, and abstain otherwise, because the original rubric has no numerical
  cut-offs. An optional "estimated" mode fills in more regions with
  uncalibrated thresholds; its totals are labelled unreviewed.
- It does not contain the model weights or the atlas, and never downloads
  them unasked. Two explicit commands fetch the model files and build the
  atlas on your machine, and each requires you to accept the noncommercial
  licence first: [docs/MODEL_AND_ATLAS_SETUP.md](docs/MODEL_AND_ATLAS_SETUP.md).
- It does not resample masks. A mask that is not on the CT's voxel grid is
  refused.
- It does not guess when a NIfTI header is ambiguous. A file whose qform and
  sform disagree is accepted only when the difference is the shear of a
  gantry tilt; otherwise you choose the transform with `--header-policy`.
- It does not grade a region it could not locate. A region outside the field
  of view has no proposal, and the totals stay empty until a reviewer has
  dealt with every region.
- It has not been tested against expert Hijdra grades. See
  [Evidence](#evidence).

## Install

Python 3.11 or newer. AutoHijdra is not on the Python package index; install
from source:

```bash
git clone https://github.com/abachu2005/AutoHijdra.git
cd AutoHijdra
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[desktop,test]'
autohijdra doctor
```

`doctor` reports what is installed and what is still missing for each route.
Leave out `desktop` for a command-line-only installation. The extra `nnunet`
adds nnU-Net v2 and PyTorch for CT-only segmentation.

The repository is `abachu2005/AutoHijdra` on GitHub. Its release page has a
source archive with checksums and unsigned desktop installers for macOS,
Windows and Linux. Started with arguments, a 0.2.0 installer's application
runs the same command line (for example `AutoHijdra demo synthetic --output
demo`); the release workflow runs that command on every installer build. The
0.1.1 installers contain the desktop application only.

## Try it without patient data

With the environment active, in any directory:

```bash
autohijdra demo synthetic --output demo
autohijdra imported-mask demo/SYNTHETIC_ct.nii.gz demo/SYNTHETIC_blood.nii.gz \
  --atlas-directory demo/stand-in-atlas --case-id demo-001 --output cases
autohijdra inspect cases/demo-001.json

autohijdra grade cases/demo-001.json --accept-all --reviewer reviewer-01
autohijdra grade cases/demo-001.json --grades-file demo/example_grades.json
autohijdra finalize cases/demo-001.json
autohijdra export cases/demo-001.json --output export
```

This writes a tiny synthetic case, processes it as an imported-mask case,
records a grade for every region, finalizes the review and exports it.
`autohijdra desktop cases/demo-001.json` opens the same case in the review
application. The synthetic "atlas" is a stand-in for trying the commands; it
is not anatomy. [docs/QUICKSTART.md](docs/QUICKSTART.md) explains each step
and continues with your own CT and mask. The `quickstart` workflow in
`.github/workflows` is set up to run the same sequence from an installed
wheel on Linux, macOS and Windows.

## Your own data

| You have | You also need | Start at |
| --- | --- | --- |
| A CT only, and you want to grade by hand | nothing | `autohijdra desktop`, **Open CT**, **Manual CT-only review** |
| A CT and a blood mask on the same grid | the anatomy atlas: `autohijdra atlas build --accept-noncommercial-license` (a download under 1 MB) | [docs/QUICKSTART.md](docs/QUICKSTART.md), section 3 |
| A CT only, and you want a model-predicted mask | the atlas, nnU-Net, and the model files: `autohijdra models fetch --accept-noncommercial-license` (about 350 MB) | [docs/MODEL_AND_ATLAS_SETUP.md](docs/MODEL_AND_ATLAS_SETUP.md) |

Use pseudonymous case and reviewer identifiers. Everything is processed and
stored locally; nothing is uploaded.

## Evidence

The published v0.1.1 and v0.2.0 evidence covers three public cohorts. It
measures whether the pipeline runs and how well a third-party segmentation
model's blood masks overlap public reference masks. No expert Hijdra grades
exist for these cohorts, so the evaluation says nothing about scoring
accuracy: regional grades are reported only as available or unavailable.

Release 0.1.1 was evaluated first. Many cases failed, each failure class was
traced to a cause, and the software was corrected. Release 0.2.0 was then
run on the same cohorts with the same case lists (the "v2 corrected rerun").
That rerun is post-correction evidence on cohorts that were used to find the
defects. It is not an untouched test and not clinical validation.

The 0.2.1 patch does not replace that frozen evidence.
Its pixel-free historical reconstruction bridge and six recovered
registration-only timing samples are separate reproducibility/development
artifacts, not new inference, expert grading accuracy or reader-time savings.
The patch's deterministic exact-45-degree abstention fixes a source
decision; it does not retroactively change the v0.2.0 results.

Release 0.2.0 (v2 corrected rerun):

| Cohort | Cases | Completed | Failed | What was measured | Result |
| --- | --- | --- | --- | --- | --- |
| BHSD scans with annotated SAH | 109 | 108 | 1 | Predicted SAH and IVH against BHSD labels; then atlas placement and proposals | Mean union Dice 0.243, median 0.211, over 108 scored scans. Atlas placement accepted for 101 scans and rejected for 7. Complete estimated total for 99 of 109. |
| Seg-CQ500 | 51 | 51 | 0 | Predicted blood against an all-haemorrhage mask; the model lacks one haemorrhage class; no regional stage | Mean union Dice 0.449, median 0.488, over 51 scored scans: overlap on an incomplete task |
| Río Hortega | 100 | 100 | 0 | Replay of stored predictions from an earlier, different model through atlas placement and proposals; no segmentation run | Atlas placement accepted and complete estimated total for 100 of 100 |

Release 0.1.1, kept for the record:

| Cohort | Cases | Completed | Failed | What was measured | Mean Dice |
| --- | --- | --- | --- | --- | --- |
| BHSD scans with annotated SAH | 109 | 106 | 3 | Predicted SAH and IVH against BHSD labels | 0.245 |
| Seg-CQ500 | 51 | 19 | 32 | Predicted blood against an all-haemorrhage mask; the model lacks one haemorrhage class | 0.348 |
| Río Hortega | 100 | 100 | 0 | Audit of stored results from an earlier, different model; no new inference | 0.733 (historical) |

How to read the tables:

- The rows measure different things and are never pooled. Failed and refused
  cases stay in the denominators.
- Segmentation overlap on BHSD is low and did not change between the
  releases: the model is the same, and the 105 scans scored in both runs
  have identical values. The model over-segments on this cohort and confuses
  haemorrhage classes.
- The Seg-CQ500 figure is overlap on an incomplete task, not accuracy. Its
  mean rose because 32 gantry-tilted scans that failed in 0.1.1 are now
  scored, not because the model improved.
- The Río Hortega images are skull-stripped and normalized, the predictions
  come from a different model, and whether the scans overlap that model's
  training data is unknown.
- A complete estimated total means that fourteen numbers were produced with
  uncalibrated thresholds. It is not evidence that any grade is right.
- No regression was left unaccepted in the comparison of the two runs. Seven
  BHSD scans are accepted regressions that were declared before the rerun:
  one scan is refused because it is not in Hounsfield units, and six are
  rejected by the registration because their headers imply an implausible
  head size.
- The regional outputs that release 0.1.1 produced for BHSD should not be
  used: its registration placed the atlas implausibly on those scans without
  failing. The 0.1.1 overlap figures are unaffected.

- All limitations, with the measurement behind each:
  [docs/LIMITATIONS.md](docs/LIMITATIONS.md)
- Per-cohort tables for both releases:
  [docs/VALIDATION_REPORT.md](docs/VALIDATION_REPORT.md)
- What the numbers mean, how to check them without data and how to repeat
  the run: [docs/PUBLIC_DATA_REPRODUCTION.md](docs/PUBLIC_DATA_REPRODUCTION.md)
- Scope of the evidence, file checksums and the release assets:
  [docs/TECHNICAL_REPRODUCIBILITY.md](docs/TECHNICAL_REPRODUCIBILITY.md)
- Machine-readable records: `research/reproducibility/` (0.1.1) and
  `research/reproducibility/v2/` (0.2.0)
- Pixel-free reconstruction bridge and historical timing:
  `research/reproducibility/closure-v021/`; release attestations identify
  verified public archives and separately labeled real-data workflow checks.

## Documentation

| Page | Contents |
| --- | --- |
| [docs/QUICKSTART.md](docs/QUICKSTART.md) | Install, synthetic run, first case of your own |
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | Commands, desktop review, review rules, input geometry, export contents, known limitations |
| [docs/MODEL_AND_ATLAS_SETUP.md](docs/MODEL_AND_ATLAS_SETUP.md) | Building the atlas; fetching the model; installing nnU-Net |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Error messages and what to do |
| [docs/LIMITATIONS.md](docs/LIMITATIONS.md) | Known limitations, each with its measurement |
| [docs/TECHNICAL_HANDOFF_0.2.1.md](docs/TECHNICAL_HANDOFF_0.2.1.md) | Closure status, cohort-separated claim/artifact map, historical identities and verification |
| [docs/RELEASE_NOTES_0.2.1.md](docs/RELEASE_NOTES_0.2.1.md) | Patch changes and publication verification; not new clinical evidence |
| [docs/RELEASE_NOTES_0.2.0.md](docs/RELEASE_NOTES_0.2.0.md) | What release 0.2.0 fixed, its results beside those of 0.1.1, and behaviour changes |
| [docs/PUBLIC_DATA_REPRODUCTION.md](docs/PUBLIC_DATA_REPRODUCTION.md) | The public-data evaluations, how to check them and how to repeat them |
| [docs/VALIDATION_REPORT.md](docs/VALIDATION_REPORT.md) | Chronological record of what was tested, including failed experiments |
| [docs/THIRD_PARTY_ASSETS.md](docs/THIRD_PARTY_ASSETS.md) | Licences of dependencies, model, atlas and datasets |
| [docs/SCORING_PROTOCOL.md](docs/SCORING_PROTOCOL.md) | The Hijdra rubric as implemented |
| [docs/ANATOMY_PROTOCOL.md](docs/ANATOMY_PROTOCOL.md) | How the fourteen search regions are defined |
| [docs/METHODS.md](docs/METHODS.md) | Pipeline methods |
| [docs/EVALUATION_PROTOCOL.md](docs/EVALUATION_PROTOCOL.md) | What a future reader study would need |
| [docs/PRODUCT_SCOPE.md](docs/PRODUCT_SCOPE.md) | Intended use and non-goals |
| [docs/RELATED_WORK.md](docs/RELATED_WORK.md) | Related tools, models, datasets and literature |
| [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) | Licence notices for the software an installation contains |
| [CHANGELOG.md](CHANGELOG.md) | Changes by release |

## How to cite

There is no project DOI; Zenodo publication is user-deferred. Cite the
published version actually used, verified against its release attestation.
For the historical v0.2.0 evaluation:

> Abhinav Bachu. AutoHijdra, version 0.2.0 (2026).
> https://github.com/abachu2005/AutoHijdra/releases/tag/v0.2.0

For immutable historical source/evidence references, use
[v0.2.0 commit `f540757`](https://github.com/abachu2005/AutoHijdra/tree/f540757e4a5c79da49de0485d94e861f1eed3945)
or [v0.1.1 commit `2963131`](https://github.com/abachu2005/AutoHijdra/tree/2963131ce1f2d0a62344b1c5df8967f2dbf71ea0);
the handoff links their cohort artifacts directly. Historical v0.1.1 use
should cite [its release](https://github.com/abachu2005/AutoHijdra/releases/tag/v0.1.1),
not v0.2.0.

[CITATION.cff](CITATION.cff) carries machine-readable software citation
metadata; select the version corresponding to the software actually used.
If you use the third-party model, atlas or datasets, cite them as well;
their references are in
[docs/THIRD_PARTY_ASSETS.md](docs/THIRD_PARTY_ASSETS.md). The scoring method
is from Hijdra A, Brouwers PJ, Vermeulen M, van Gijn J. Grading the amount of
blood on computed tomograms after subarachnoid hemorrhage. Stroke.
1990;21(8):1156–1161. doi:10.1161/01.STR.21.8.1156.

## Licences

- AutoHijdra source code: Apache License 2.0 ([LICENSE](LICENSE)).
- Python dependencies keep their own licences
  ([THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)). The desktop application
  uses Qt through PySide6, which is LGPL-3.0 or GPL.
- Segmentation model weights (Charité, Zenodo record 12579491): CC BY-NC 4.0.
  Not included; `autohijdra models fetch` downloads them from the record
  after you accept that licence.
- Anatomy atlas, derived from a CT template by Muschelli: CC BY-NC-SA 4.0.
  Not included; `autohijdra atlas build` builds it locally after you accept
  that licence.
- Public datasets: each under its own terms, mostly noncommercial research
  only. Not included.

Because the atlas and the model are noncommercial, any use of AutoHijdra
beyond manual review is noncommercial research use. Details, checksums and
the reading this project applies where a dataset's licence statements
conflict are in [docs/THIRD_PARTY_ASSETS.md](docs/THIRD_PARTY_ASSETS.md).

## Contributing and support

Valkyrie historical v0.1.1 replication job `11625` completed. Independent
artifact intake and verification remain separate from patch release
verification: completion of that job is not a verified replication result
and it is not a v2/v0.2.1 evaluation. Valkyrie access is authorized for that
intake. Zenodo publication remains user-deferred; PyPI, signing and clinical
work are outside the patch closeout scope.

Bug reports and questions go to the
[issue tracker](https://github.com/abachu2005/AutoHijdra/issues). Never attach
patient images or identifiers. See [CONTRIBUTING.md](CONTRIBUTING.md),
[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) and [SECURITY.md](SECURITY.md).
