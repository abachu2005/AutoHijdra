# Reproducing the public-data evaluation

## Current executable real-data verification route

This section freezes the commands for new public verification. The remaining
sections document the historical v0.1.1/v2 runs and their original reproduction
instructions; they are not claims that the new CI route has completed.
Frozen v2 evidence is never overwritten. A new run is separately labeled
`real-public-workflow-v1`; new hardware differences remain visible.

The current CI is `.github/workflows/public-data-verification.yml`: three
independent Ubuntu 24.04 jobs for BHSD, Seg-CQ500 and Río reference masks.
It runs after publication or manual dispatch, first builds/extracts the
positively allowlisted public source and executes from that extracted checkout.
No private `infra/` script is needed. No Azure compute is started: confirmed
resource-group spend was US$52.55, above the US$25 ceiling. This CI route
does not contact Valkyrie. Separately, historical v0.1.1 job `11625`
completed and authorized independent artifact intake remains outstanding;
it is not v2/v0.2.1 evidence.

For observed results, use the real-data release record and terminal CI
reports linked by the versioned release's `publication-attestation.json`.
The release gate checks processing-source equivalence rather than requiring
the real-data run and final tag to have the same commit. An in-progress,
partial or failed run is not a passing release check. See
[release verification](RELEASE_NOTES_0.2.1.md#verification-and-publication).

### Install from a clean public source checkout

Run these literal commands from the extracted source root, using Python 3.12:

```bash
python3.12 -m venv "$HOME/autohijdra-real-env"
source "$HOME/autohijdra-real-env/bin/activate"
python -m pip install '.[test]'
python -m pip install 'torch==2.14.0' --index-url https://download.pytorch.org/whl/cpu
python -m pip install 'nnunetv2==2.8.1'
nnUNetv2_predict --help
python -m pytest research/tests/test_real_public_workflow.py
```

AutoHijdra is installed from this source, not from PyPI. CPU PyTorch and
nnU-Net are separate third-party runtime dependencies, not distributed weights.
Pinned versions reproduce the published runtime choice; installation and
launcher failures are failures, not reasons to silently select another version.
The report records actual installed versions.

For the Río RAR route also install `unar` and `rarfile` on Ubuntu:

```bash
sudo apt-get update
sudo apt-get install -y unar
python -m pip install 'rarfile==4.2'
```

Terms have been accepted for this project. Anyone independently running these
commands must read [THIRD_PARTY_ASSETS.md](THIRD_PARTY_ASSETS.md) and accept
the applicable dataset/model/atlas terms. Downloads remain private working
copies; neither patient pixels nor third-party weights are uploaded.

### Literal cohort commands

Use separate private roots and report directories outside the checkout:

```bash
python -m research.tools.verify_real_public_workflow \
  --cohort bhsd \
  --root "$HOME/autohijdra-private-bhsd" \
  --report "$HOME/autohijdra-reports-bhsd" \
  --threads 2 --accept-dataset-terms --accept-noncommercial-license

python -m research.tools.verify_real_public_workflow \
  --cohort seg-cq500 \
  --root "$HOME/autohijdra-private-seg-cq500" \
  --report "$HOME/autohijdra-reports-seg-cq500" \
  --threads 2 --accept-dataset-terms --accept-noncommercial-license

python -m research.tools.verify_real_public_workflow \
  --cohort rio-reference \
  --root "$HOME/autohijdra-private-rio-reference" \
  --report "$HOME/autohijdra-reports-rio-reference" \
  --threads 2 --accept-dataset-terms --accept-noncommercial-license
```

Each command freezes `verification-spec.json` before downloading or processing.
Only `--threads 1` through `--threads 4` are supported; CI uses two threads.
nnU-Net receives `-device cpu --disable_tta -npp 1 -nps 1` and a per-case
timeout of 1800 seconds. OMP, MKL, OpenBLAS, NumExpr and Torch thread variables
are bounded to the requested count; SimpleITK registration is single-threaded.
On Linux the launcher also restricts its CPU affinity (inherited by inference
subprocesses) to at most the requested count.
These are real launcher options, not placeholders, and regression tests enforce
them.

For BHSD and Seg-CQ500 the launcher:

- Downloads the immutable public archives and checks their pinned upstream
  SHA-256/MD5; interrupted HTTP transfers resume with Range when supported,
  otherwise restart. Corrupt complete objects are replaced only after a fresh
  verified transfer. Extraction uses the published archive-staging checks.
- Fetches the registered Charité 3D checkpoint and both pinned companion files,
  calls `autohijdra models fetch` and `models verify`, downloads all five pinned
  atlas source files, then calls `autohijdra atlas build --source` and
  `atlas verify`. A staged atlas is promoted only after the build succeeds.
- Calls `prepare_public_worker_evaluation --expect-bhsd-cases 192` or
  `prepare_seg_cq500_evaluation --expect-pairs 51`, with the unchanged v2 BHSD
  header policies and descriptive flags. It additionally asserts exactly
  109 selected BHSD cases or all 51 Seg-CQ500 pairs, before inference.
- Calls `run_public_ct_evaluation` on the generated configuration, rebuilds
  cohort metric summaries with the public v2 evidence functions, compares
  per-case states against the pinned public v2 records, then calls the runner
  again to verify terminal-record resume without repeating inference.
- On the first fixed BHSD eligible case, imports its real reference blood mask,
  inspects regenerated regional evidence, enters fourteen scripted grades,
  finalizes, edits a real foreground voxel with brush undo/redo, applies the
  correction, verifies review invalidation and preservation of the old finalized
  revision, enters new grades, finalizes, verifies the export, and reopens the
  saved case with artifact integrity checks.

The review is automated software evidence. The entered grades are deliberately
scripted exercise values, not expert Hijdra ratings or accuracy measurements.
The reference CT and mask are never edited; corrections are immutable new
artifacts. The example does not select a case by Dice or regional success.

### Prespecified comparison and failure policy

Before any inference, the launcher fixes absolute per-case union Dice tolerance
at **0.005**, absolute cohort mean Dice tolerance at **0.001**, and accounting
tolerance at **zero**. These tolerances recognize small CPU/runtime numerical
differences; they are engineering agreement thresholds, not clinical margins.
Case IDs must match exactly, and available frozen CT hashes must agree.
Completion, segmentation availability, downstream status, estimated-total
availability and available-region counts are compared exactly; refusal and
abstention remain in the original denominators. Each difference is reported.

The sole refused frozen BHSD record has no input artifact hash. For that record
only, identity is established by its unchanged case ID and the checksum-pinned
public dataset archive, not a nonexistent historical per-case CT hash. The
report explicitly discloses this provenance limitation.

Exit 0 means the requested workflow passed and, for inference cohorts, its
comparison was inside the prespecified tolerances. Exit 2 means terminal
inference results exist but numerical/accounting differences require review.
Exit 1 means acquisition, preparation, processing or review failed. Hardware
differences are not rewritten as identical results or automatically accepted.
Failures do not overwrite frozen v2 results and are not silently retried.

### Public Río reference-mask route, distinct from Swin

The Río command obtains the immutable Zenodo 8228847
`subarachnoid_hemorrhage_rhuh.rar` (648502298 bytes; upstream MD5
`a67bf358ebb326f156071864c318ab42`). All RAR members are validated before
extraction, with a 4 GiB extracted-size ceiling. It audits the fixed
`sah_rhuh_001`–`sah_rhuh_100` CT/mask pairs, their hashes, binary reference
semantics, same-grid geometry and region-volume conservation.

These are skull-stripped, normalized images, not native HU CT. This route
uses `ProvisionalNormalizedAtlas`, a deterministic geometry-only scaffold
for evidence navigation and correction; it does **not** run HU-dependent
registration, nnU-Net or a Swin model. The route explicitly records
`model_inference: false` and `historical_swin_reproduction: false`.
The fixed first pair exercises the same immutable correction, grading,
finalization, export and reopening checks. The full 100-case reference
measurement route is reproducible from these public assets.

This is separate new reference-mask workflow evidence. It cannot reproduce
or replace the historical Swin predictions, historical Dice, v2 Río replay,
registration counts or estimated-score availability. Those stored predictions
remain undistributed; the historical limitations below still apply.

### Outputs, resume and resource limits

Do not upload the private roots. They hold CTs, reference masks, models, atlas,
predictions, case documents, exports and unrestricted subprocess logs.
Only the separate report directory is publishable: the CI upload step names
four possible JSON files explicitly, never a wildcard over working outputs.
Reports are positively constructed from counts, hashes, declared settings,
metrics and comparable state fields; arbitrary exception text is omitted.
No screenshot or pixel array is produced as a public artifact.

Repeat an identical command with the same root to reuse verified downloads
and hash-verified terminal cases. If source/settings change, use a new root.
Failed cases stay terminal rather than being automatically retried; a new run
root is required for a genuinely new inference attempt. A completed review
receipt is reused only after export and saved-case hashes are verified;
an interrupted review transaction is retained separately before a fresh demo.
Interrupted atlas staging is rebuilt; it cannot be mistaken for a complete atlas.
Different roots can run independently; do not concurrently write one root.

Allow roughly 20 GiB free disk for one inference job, including environment,
archive, extracted data, model and retained per-case outputs; check actual
space for your platform. Published historical CPU timings are described below,
not guarantees for GitHub hardware. Each CI job has a 360-minute wall-clock
limit; splitting BHSD and CQ500 avoids their serial sum, but slower hardware
can still exceed that limit. A timed-out job is incomplete evidence, not a
successful run. Persistent roots on a sufficiently provisioned Ubuntu machine
can resume; GitHub-hosted fresh jobs do not retain private pixels/weights.

Implementation tests include synthetic acquisition interruption/corruption and
correction fixtures plus pixel-free comparisons of the real frozen records.
They are not real-image inference evidence. Successful CI artifacts from the
published checkout are required before claiming this new real-data route has
been executed end to end. No new cohort outcome is claimed by this document.

Two public-data evaluations exist. The first was run with release 0.1.1
(the "v0.1.1 run"). The second, the "v2 corrected rerun", ran the source of
release 0.2.0 on the same three cohorts with the same case lists, after the
defects that the first run exposed had been corrected. This page says what
each measured, how to check the published numbers without downloading
anything, and how to run the evaluation again. It is written from the tools
in `research/tools` and the protocols
`research/protocols/public_ct_technical_evaluation.md` (v0.1.1 run) and
`research/protocols/public_ct_v2_corrected_rerun.md` (v2 corrected rerun).

**The v2 corrected rerun is post-correction evidence on cohorts that were
used to find the defects.** It is not an untouched test and not clinical
validation. Neither evaluation contains expert Hijdra grades, so neither
measures grading accuracy. The limitations are listed in
[LIMITATIONS.md](LIMITATIONS.md).

What was run for this page on 2026-12-04: every check under "Check the
published numbers without any data", as written, with the output shown; the
regeneration of the committed 0.1.1 summary and of the three v2 evidence
files from the maintainers' archives; and the declaration-file step under
"Running the evaluation", as written. The preparation, run and summary
commands of that section were exercised earlier the same day, without the
declaration-file options, on small synthetic stand-in datasets with a stub
in place of `nnUNetv2_predict` and a stand-in checkpoint; the
declaration-file options and the directory comparison are exercised on
synthetic stand-ins by the project's tests
(`research/tests/test_public_evaluation_generators.py`,
`research/tests/test_compare_public_evaluations.py`). That exercises the
commands, file names and bookkeeping. It produces no result. For this page
the dataset archives, the model weights and nnU-Net were not obtained, and
no number on this page was regenerated from images; the published numbers
come from the maintainers' runs on a cloud worker.

## What release 0.1.1 measured

The evaluation is a technical transfer test of a third-party segmentation
model inside the AutoHijdra pipeline. It measures voxel overlap between
predicted blood and public reference masks, and counts how often each
processing stage completed. It contains no expert Hijdra grades.

Release 0.1.1:

| Cohort | Cases | Completed | Failed | Overlap measure | Mean Dice |
| --- | --- | --- | --- | --- | --- |
| BHSD, every scan with annotated SAH (109 of 192) | 109 | 106 | 3 | SAH and IVH union against BHSD labels 4 and 3 | 0.245 over 106 cases |
| Seg-CQ500, all scans | 51 | 19 | 32 | Model blood classes against a binary all-haemorrhage mask; the model has no epidural class | 0.348 over 19 cases |
| Río Hortega | 100 | 100 | 0 | Integrity and arithmetic audit of earlier runs of a different model; no new inference | 0.733 (historical) |

How to read this:

- The three rows measure different things and are never pooled. The "260
  cases, 225 completed, 35 failed" figure is an accounting total, not a sample
  for any one metric.
- The Seg-CQ500 figure is overlap on an incomplete task, not segmentation
  accuracy: the reference includes haemorrhage types the model cannot output.
- The Río Hortega row is a re-check of stored results from an earlier
  experiment with a research Swin model. Its images are skull-stripped and
  normalized, and whether those cases overlap that model's training data is
  unknown.
- Failures stay in the denominators. BHSD: three scans rejected for
  conflicting NIfTI qform and sform. Seg-CQ500: 24 scans where nnU-Net exited
  with an error and 8 where the mask affine did not match the CT.
- Downstream of segmentation, regional processing completed for 104 of the
  106 BHSD cases and failed for two ("registration lost required anatomy").
  The strict rules produced a complete set of fourteen proposals in 4 cases
  and the estimated-score mode in 14. A complete set of proposals says nothing
  about whether the grades are right. These regional counts are kept as
  published, but they should not be used: development evidence gathered for
  release 0.2.0 shows that the 0.1.1 registration placed the atlas
  implausibly on every replayed BHSD scan (see
  [LIMITATIONS.md](LIMITATIONS.md), section 4.7).
- None of this is evidence of clinical accuracy, agreement with readers, time
  saved or outcome prediction. Whether the public cohorts overlap the
  segmentation model's training data is unknown.

The full statement is in
[TECHNICAL_REPRODUCIBILITY.md](TECHNICAL_REPRODUCIBILITY.md) and the per-case
records are in `research/reproducibility/`.

## What release 0.2.0 measured

The v2 corrected rerun processed the same three cohorts, with the same case
lists and the same CT files (checked by SHA-256 for BHSD and Seg-CQ500),
under a protocol written before any of its results existed. The
segmentation model, its inference settings, the label semantics, the
estimator thresholds, the strict rules and the atlas files were left
unchanged. What changed is the software around them: input handling,
registration, per-region availability and the input check
([CHANGELOG.md](../CHANGELOG.md)).

Release 0.2.0, with release 0.1.1 beside it:

| Cohort | Cases | Completed (0.1.1 → 0.2.0) | Failed (0.1.1 → 0.2.0) | Scans scored for overlap (0.1.1 → 0.2.0) | Mean union Dice over scored scans (0.1.1 → 0.2.0) | Complete estimated total (0.1.1 → 0.2.0) |
| --- | --- | --- | --- | --- | --- | --- |
| BHSD, every scan with annotated SAH | 109 | 106 → 108 | 3 → 1 | 106 → 108 | 0.245 → 0.243 | 14 → 99 |
| Seg-CQ500, all scans | 51 | 19 → 51 | 32 → 0 | 19 → 51 | 0.348 → 0.449 | no regional stage |
| Río Hortega, replay of stored predictions | 100 | 96 → 100 | 4 → 0 | no segmentation run | not applicable | 96 → 100 |

How to read this:

- The three rows measure different things and are never pooled. 260 scans
  are accounted for; that is an accounting total, not a sample.
- **BHSD.** 108 of 109 scans were segmented and scored; one was refused
  because it is not in Hounsfield units and counts as failed. Median union
  Dice is 0.211 over 108 scans. Segmentation overlap is low and did not
  improve: on the 105 scans scored in both runs the union Dice is identical,
  and the mean moved only because the set of scored scans changed. Without
  the three scans that are the model's demonstration scans the mean is 0.236
  and the median 0.203 over 105 scans. Localization was accepted for 101
  scans and rejected for 7. The estimated mode gave a complete total for 99
  scans and a partial result for 2; the strict rules gave a full set of
  fourteen proposals for 3 (4 in release 0.1.1).
- **Seg-CQ500.** All 51 scans were segmented and scored. The figure is
  overlap on an incomplete task (the model has no epidural class), not
  accuracy. Median union Dice is 0.488. The mean rose because 32
  gantry-tilted scans are scored for the first time (mean 0.509 over those
  32); the 19 scans scored in both runs have identical values. Union Dice is
  exactly zero in 7 of the 51 scans. No regional stage was run.
- **Río Hortega.** No segmentation was run. The row replays the stored
  predictions of a different model (a research Swin model, training overlap
  unknown) through the regional stages of release 0.2.0. The "Completed"
  and "Failed" columns count that replay; the 0.1.1 figures in this row are
  the 96 of 100 regional completions of the historical replay, not the
  100-case segmentation audit in the table of the previous section.
  Localization and a complete estimated total were obtained for 100 of 100
  scans; the strict rules gave a full set for 2 (3 in release 0.1.1).
- **Regressions.** A case-by-case comparison found no unaccepted regression.
  Seven BHSD scans regressed by the protocol's definition and were declared
  as accepted before the rerun: the scan refused by the intensity check, and
  six scans whose header slice spacing makes the atlas fit only with a
  stretch beyond the stated bound, so that registration rejects them.
- A complete estimated total means that fourteen numbers were produced. No
  expert regional grades exist for these cohorts, so availability is all
  that is reported; whether any grade is right was not measured.
- None of this is evidence of clinical accuracy, agreement with readers,
  time saved or outcome prediction.

The per-cohort tables, the failure classes and what became of each, and the
correction to the 0.1.1 regional outputs are in
[VALIDATION_REPORT.md](VALIDATION_REPORT.md#v2-corrected-rerun-of-the-public-cohorts-2026-12-04)
and [RELEASE_NOTES_0.2.0.md](RELEASE_NOTES_0.2.0.md).

## Check the published numbers without any data

All commands are run from the repository root with the project's Python
environment. None of them needs an image, a mask, the model or the atlas.

### Release 0.1.1

```bash
python - <<'PY'
import json
s = json.load(open("research/reproducibility/public_freeze_terminal_summary_20261203.json"))
print("all cohorts:", s["attempted"], "accounted,", s["completed"], "completed,", s["failed"], "failed")
for name, cohort in s["cohorts"].items():
    c = cohort["summary"]
    groups = {**c["metrics_by_dataset_target"], **c.get("transfer_overlap_by_dataset_target", {})}
    for target, group in groups.items():
        print(name, c["attempted"], "attempted,", c["completed"], "completed,", c["failed"], "failed;",
              target, "mean Dice", round(group["metrics"]["dice"]["mean"], 3),
              "over", group["cases_with_metrics"], "cases")
rio = s["rio_hortega"]["summaries"]["segmentation"]
print("rio_hortega (historical audit, no new inference):", rio["completed"], "cases, mean Dice",
      round(rio["dice_mean_completed"], 3))
PY
```

Output:

```text
all cohorts: 260 accounted, 225 completed, 35 failed
bhsd 109 attempted, 106 completed, 3 failed; bhsd:SAH_IVH mean Dice 0.245 over 106 cases
seg_cq500 51 attempted, 19 completed, 32 failed; seg-cq500:ICH_PARTIAL_COVERAGE mean Dice 0.348 over 19 cases
rio_hortega (historical audit, no new inference): 100 cases, mean Dice 0.733
```

The same file holds one record per case with its status, metrics and run
time, with paths, case identifiers and free text removed. The release asset
`AutoHijdra-technical-evidence.zip` carries it as
`current/public_evaluation.json`.

The maintainers' unredacted results archive (SHA-256
`501e5265699d5a3e3df8ceb84c376f4a098feeb8dbe7440cd445d1b892b34f4c`) is not in
the public repository. With it, this command regenerates the committed
summary file byte for byte (checked on 2026-12-04, and enforced by a test
wherever the archive is present):

```bash
python -m research.tools.summarize_public_freeze \
  --archive public-evaluation-terminal-20261203.zip \
  --rio-audit research/reproducibility/rio_integrity_audit.json \
  --expect v0.1.1 --output summary.json
```

`--expect v0.1.1` asserts the 0.1.1 denominators (260 accounted cases: 109
BHSD, 51 Seg-CQ500, 100 Río Hortega) and labels the summary with that
release. The files under `research/reproducibility/` dated 2026-12-03 and
earlier are the frozen 0.1.1 record and are not regenerated by anything
below.

### Release 0.2.0: the files

The v2 evidence is in `research/reproducibility/v2/`:

| File | Contents |
| --- | --- |
| `public_ct_v2_summary.json` | Per-cohort results of the v2 corrected rerun and its comparison with the v0.1.1 run |
| `public_ct_v2_transitions.json` | Every case, with its state in the v0.1.1 run and in the v2 corrected rerun, the regressions found and the reason each was accepted |
| `public_ct_v2_records.zip` | One pixel-free record per case of the v2 corrected rerun: `bhsd-records.json`, `seg-cq500-records.json`, `rio-hortega-records.json` |
| `public_ct_v2_release_record.json` | Case accounting of the rerun (attempted, completed and failed per cohort) with the checksums of the three files above; the release evidence archive carries it as its current public evaluation |
| `registration_development_summary.json` | Development evidence on the registration. It is not part of the v2 corrected rerun and is not produced by the tools below |

Their SHA-256 values are in
[TECHNICAL_REPRODUCIBILITY.md](TECHNICAL_REPRODUCIBILITY.md). The
declarations that were fixed before the rerun are in
`research/protocols/public_ct_v2/`.

### Release 0.2.0: read the summary

```bash
python - <<'PY'
import json
s = json.load(open("research/reproducibility/v2/public_ct_v2_summary.json"))
print("accounted:", s["accounted_cases"], "| unaccepted regressions:", s["unaccepted_regressions"],
      "| clinical validation:", s["clinical_validation"],
      "| independent validation:", s["independent_validation"])
for name, c in s["cohorts"].items():
    print(f"{name}: {c['completed']} of {c['denominator']} completed, {c['failed']} failed")
    if "segmentation" in c:
        scored = c["segmentation"]["all_scored_cases"]
        dice = scored["metrics"]["dice"]
        print(f"  {c['segmentation']['prediction_target']}: union Dice mean {dice['mean']:.3f},"
              f" median {dice['median']:.3f} over {scored['cases_scored']} scored scans")
    down = c["downstream"]
    if "localization_completed" in down:
        print(f"  localization completed {down['localization_completed']},"
              f" not completed {down['localization_not_completed']};"
              f" estimated total complete {down['estimate_complete']},"
              f" partial {down['estimate_partial']}; strict complete {down['strict_complete']}")
    else:
        print("  regional stage:", down["status"])
    before = c["compared_with_v0_1_1"]["before"]
    print(f"  v0.1.1: {before['completed']} completed, {before['failed']} failed,"
          f" {before['segmentation_scored']} scored, {before['estimate_complete']} complete estimated totals")
    print("  regressions:", c["compared_with_v0_1_1"]["regression_counts"],
          "| unaccepted:", c["compared_with_v0_1_1"]["unaccepted_regressions"])
PY
```

Output:

```text
accounted: 260 | unaccepted regressions: 0 | clinical validation: False | independent validation: False
bhsd: 108 of 109 completed, 1 failed
  SAH_IVH: union Dice mean 0.243, median 0.211 over 108 scored scans
  localization completed 101, not completed 7; estimated total complete 99, partial 2; strict complete 3
  v0.1.1: 106 completed, 3 failed, 106 scored, 14 complete estimated totals
  regressions: {'completed_to_failed': 1, 'segmentation_lost': 1, 'overlap_changed': 0, 'downstream_lost': 7, 'estimate_lost': 0} | unaccepted: 0
seg-cq500: 51 of 51 completed, 0 failed
  ICH_PARTIAL_COVERAGE: union Dice mean 0.449, median 0.488 over 51 scored scans
  regional stage: not_requested
  v0.1.1: 19 completed, 32 failed, 19 scored, 0 complete estimated totals
  regressions: {'completed_to_failed': 0, 'segmentation_lost': 0, 'overlap_changed': 0, 'downstream_lost': 0, 'estimate_lost': 0} | unaccepted: 0
rio-hortega: 100 of 100 completed, 0 failed
  localization completed 100, not completed 0; estimated total complete 100, partial 0; strict complete 2
  v0.1.1: 96 completed, 4 failed, 0 scored, 96 complete estimated totals
  regressions: {'completed_to_failed': 0, 'segmentation_lost': 0, 'overlap_changed': 0, 'downstream_lost': 0, 'estimate_lost': 0} | unaccepted: 0
```

For Río Hortega, "completed" counts the replay of stored predictions through
the regional stages; no scan was segmented.

### Release 0.2.0: rebuild the summary from the per-case records

The summary is derived from the per-case records by
`research/tools/build_v2_evidence.py`. The records are public, so the
derivation can be repeated. This applies the builder's own functions to the
published records and compares the result with the published summary, and
it checks that each record gives the state listed for that case in the
transitions file:

```bash
python - <<'PY'
import json, zipfile
from research.tools import build_v2_evidence as evidence
from research.tools import compare_public_evaluations as compare

root = "research/reproducibility/v2/"
summary = json.load(open(root + "public_ct_v2_summary.json"))["cohorts"]
transitions = json.load(open(root + "public_ct_v2_transitions.json"))["cohorts"]
archive = zipfile.ZipFile(root + "public_ct_v2_records.zip")
flags = json.load(open("research/protocols/public_ct_v2/flag_cases.json"))

def without_flags(state):
    return {key: value for key, value in state.items() if key != "flags"}

for name in ("bhsd", "seg-cq500"):
    records = json.loads(archive.read(name + "-records.json"))
    cohort = summary[name]
    completed = [r for r in records if r["status"] == "completed"]
    checks = {
        "denominator": len(records) == cohort["denominator"],
        "completed": len(completed) == cohort["completed"],
        "overlap metrics": evidence.metric_summary(records)
            == cohort["segmentation"]["all_scored_cases"],
        "geometry": evidence.geometry_summary(records) == cohort["geometry"],
        "run time": evidence.distribution([r["runtime_seconds"] for r in completed])
            == cohort["runtime_seconds_completed"],
        "per-case states": all(
            without_flags(compare.evaluation_state(r)) == without_flags(row["after"])
            for r, row in zip(records, transitions[name]["cases"], strict=True)),
    }
    if name == "bhsd":
        demonstration = {case for case, case_flags in flags[name].items()
                         if "model_demonstration_scan" in case_flags}
        rest = [r for r in records if r["case_id"] not in demonstration]
        downstream = [r["downstream"] for r in completed]
        checks["overlap metrics without demonstration scans"] = (
            evidence.metric_summary(rest)["metrics"]
            == cohort["segmentation"]["without_model_demonstration_scans"]["metrics"])
        checks["registration"] = (
            evidence.registration_summary([d.get("registration") for d in downstream])
            == cohort["downstream"]["registration"])
        checks["localization completed"] = (
            sum(d["status"] == "completed" for d in downstream)
            == cohort["downstream"]["localization_completed"])
    print(name, checks)

rio = json.loads(archive.read("rio-hortega-records.json"))
cohort = summary["rio-hortega"]
registrations = [((r.get("localization") or {}).get("metadata") or {}).get("registration")
                 for r in rio["downstream"]]
print("rio-hortega", {
    "denominator": len(rio["estimates"]) == cohort["denominator"],
    "registration": evidence.registration_summary(registrations)
        == cohort["downstream"]["registration"],
    "per-case states": all(
        without_flags(compare.rio_state(r)) == without_flags(row["after"])
        for r, row in zip(rio["estimates"], transitions["rio-hortega"]["cases"], strict=True)),
})
PY
```

Output:

```text
bhsd {'denominator': True, 'completed': True, 'overlap metrics': True, 'geometry': True, 'run time': True, 'per-case states': True, 'overlap metrics without demonstration scans': True, 'registration': True, 'localization completed': True}
seg-cq500 {'denominator': True, 'completed': True, 'overlap metrics': True, 'geometry': True, 'run time': True, 'per-case states': True}
rio-hortega {'denominator': True, 'registration': True, 'per-case states': True}
```

The registration block that is compared includes the accepted and rejected
counts, the scale, rotation and overlap measurements, and the per-cistern
shares reassigned by ventricle refinement. The `flags` field is left out of
the per-case comparison because flags come from the run specification, not
from the records; they can be read in
`research/protocols/public_ct_v2/flag_cases.json`.

### Release 0.2.0: inspect the transitions file

The transitions file lists, for every case, its comparable state before and
after. The regression rule can be applied again to those states, and the
accepted regressions can be matched against the declaration file:

```bash
python - <<'PY'
import json
from collections import Counter
from research.tools import compare_public_evaluations as compare

t = json.load(open("research/reproducibility/v2/public_ct_v2_transitions.json"))
accepted = json.load(open("research/protocols/public_ct_v2/accepted_regressions.json"))
for name, cohort in t["cohorts"].items():
    rows = cohort["cases"]
    recount = Counter(kind for row in rows
                      for kind in compare.regressions(row["before"], row["after"], 1e-9))
    regressed = [row["case_id"] for row in rows
                 if compare.regressions(row["before"], row["after"], 1e-9)]
    both = [abs(row["before"]["union_dice"] - row["after"]["union_dice"]) for row in rows
            if row["before"]["segmentation_scored"] and row["after"]["segmentation_scored"]]
    print(f"{name}: {len(rows)} cases; regressions recounted {dict(recount)};"
          f" equal to the file: {all(recount[k] == v for k, v in cohort['regression_counts'].items())};"
          f" regressed {len(regressed)}, of which declared as accepted"
          f" {sum(f'{name}:{case}' in accepted for case in regressed)};"
          f" scored in both runs {len(both)}, largest Dice difference {max(both, default=None)}")
PY
```

Output:

```text
bhsd: 109 cases; regressions recounted {'downstream_lost': 7, 'completed_to_failed': 1, 'segmentation_lost': 1}; equal to the file: True; regressed 7, of which declared as accepted 7; scored in both runs 105, largest Dice difference 0.0
seg-cq500: 51 cases; regressions recounted {}; equal to the file: True; regressed 0, of which declared as accepted 0; scored in both runs 19, largest Dice difference 0.0
rio-hortega: 100 cases; regressions recounted {}; equal to the file: True; regressed 0, of which declared as accepted 0; scored in both runs 0, largest Dice difference None
```

Each case row also carries the reason text of both runs, and each regressed
row the written reason for which it was accepted. The key
`accepted_in_advance_not_regressed` is empty: every case declared in advance
did regress as expected.

### Release 0.2.0: how the files were produced, and what is not public

The transitions file is written by `compare_public_evaluations` and all
three files by `build_v2_evidence`, which calls the comparison itself. The
exact invocations are:

```bash
python -m research.tools.compare_public_evaluations \
  --before-archive public-evaluation-terminal-20261203.zip \
  --after-archive v2-results.zip \
  --rio-before v0.1.1-rio-estimates/records.json \
  --rio-after v2-rio-estimates/records.json \
  --before-label v0.1.1 --after-label v2 \
  --accepted-regressions research/protocols/public_ct_v2/accepted_regressions.json \
  --output public_ct_v2_transitions.json

python -m research.tools.build_v2_evidence \
  --results v2-results.zip \
  --before-archive public-evaluation-terminal-20261203.zip \
  --rio-before v0.1.1-rio-estimates/records.json \
  --output v2
```

The archive and record file names above are placeholders for the
maintainers' copies. `compare_public_evaluations` exits with status 1 if any
regression is not covered by the acceptance file, and refuses to compare two
runs whose case lists or CT file checksums differ. `build_v2_evidence`
refuses a results archive that contains anything other than JSON, CSV or
log excerpts, refuses a smoke run, and refuses to continue if the protocol file differs
from the one frozen with the run. On 2026-12-04 both commands, run on the
maintainers' copies, reproduced the three committed files byte for byte.

Their inputs, and whether a reader has them:

| Input | SHA-256 | In the repository? |
| --- | --- | --- |
| Results archive of the v2 corrected rerun (`--results`, `--after-archive`): the pixel-free JSON written by the evaluation worker, with that machine's paths | `cb99caf29b7a54809c0998c91a0f69875f54a1ee72d9e8c020d7a67ded336da2` (in the summary as `results_archive_sha256`) | No |
| Results archive of the v0.1.1 run (`--before-archive`) | `501e5265699d5a3e3df8ceb84c376f4a098feeb8dbe7440cd445d1b892b34f4c` | No |
| Records of the v0.1.1 Río Hortega estimated replay (`--rio-before`) | `a51d4b36d531e8925f20e2ebd26dd62e851f069424972afc0a5a83f44bab84b0` (in the transitions file under `provenance`) | No |
| Records of the v2 Río Hortega estimated replay (`--rio-after`; a member of the v2 results archive) | `8c34ca27616dcea476e266cd5a9d5c29a6e97d60c3f3bd90a6a72cfa3134c784` (in the summary as `estimates_records_sha256`) | Only in the path-rewritten form inside `public_ct_v2_records.zip` |
| `research/protocols/public_ct_v2/accepted_regressions.json` | listed in [TECHNICAL_REPRODUCIBILITY.md](TECHNICAL_REPRODUCIBILITY.md) | Yes |
| `research/protocols/public_ct_v2_corrected_rerun.md` | `b4d086a11861ed76070bb8f8a5878177c6a7abaffa629d7e5b2c5182a0bc05a5` as frozen with the run | Yes |

The following distinguishes the original 0.2.0 artifacts from the
additional normalized rebuilding inputs published in 0.2.1:

- **Can recompute** every figure of the v2 corrected rerun that the summary
  derives from the per-case records (counts, overlap metrics, geometry, run
  time, registration measurements, region availability, class confusion),
  as shown above.
- **Can recount** the transitions and the regressions from the before and
  after states in the transitions file, and match the accepted regressions
  against the declaration file.
- **Can compare** the cohort-level v0.1.1 counts in the transitions file
  (completed, failed, scored, mean Dice) with the public 0.1.1 summary, and
  can see that the checksums of the v0.1.1 records and run specifications
  listed under `provenance` in the transitions file are the ones recorded
  in that summary.
- **Can rebuild** per-case before/after states and transition decisions
  using `research.tools.rebuild_public_evidence` and the normalized
  `closure-v021/inputs.json`, with original archive/member hashes retained.
  The original unredacted inputs to `compare_public_evaluations` and
  `build_v2_evidence` remain private; the public replacement rebuilds the
  numerical result, not their original worker-file bytes.
- **Cannot reproduce** the `records_sha256` values in the summary from
  `public_ct_v2_records.zip`. They are checksums of the worker's record
  files. In the published records the run directory is written as `<run>/`
  and the worker's data mount as `<worker>/`; nothing else is rewritten, but
  the bytes differ.
- **Can regenerate** the registration-development numerical summary from
  recovered normalized inputs and the original-byte summarizer in
  `closure-v021/`; its provenance and development-only role remain explicit.
- **Cannot recompute anything from images** without obtaining the datasets,
  the model and the atlas, as described next. The Río Hortega replay cannot
  be repeated at all from public material, because the stored predictions
  it replays are not distributed.

## Running the evaluation

### What you need

- **Licences.** BHSD and the CQ500 images are for noncommercial research and
  may not be redistributed; the model weights are CC BY-NC 4.0; the atlas is
  CC BY-NC-SA 4.0. Read [THIRD_PARTY_ASSETS.md](THIRD_PARTY_ASSETS.md),
  including the conservative reading it applies where a dataset's licence
  statements conflict.
- **Which source.** The steps below are for the source of release 0.2.0 and
  repeat the BHSD and Seg-CQ500 parts of the v2 corrected rerun. To repeat
  the v0.1.1 run, check out the `v0.1.1` tag and follow the copy of this
  page in that tag; its tooling differs.
- **Hardware and time.** The v2 corrected rerun used a 16-vCPU cloud CPU
  worker without a GPU, with nnU-Net limited to four threads and test-time
  augmentation off, and the three cohorts ran on it at the same time.
  Per-case run time of completed cases: BHSD (segmentation, localization and
  proposals) median 101.8 s, maximum 209.2 s, 3.2 hours summed over 108
  scans; Seg-CQ500 (segmentation only) median 131.7 s, maximum 247.6 s, 2.0
  hours summed over 51 scans. These are descriptive figures from one
  machine. The v0.1.1 run used one Linux x86-64 virtual machine with 4
  virtual CPUs and 16 GiB of memory and no GPU, with the same model
  settings; its summed per-case run time was 4.9 hours for BHSD (median
  172 s per scan, maximum 294 s) and 1.2 hours for Seg-CQ500 (maximum 356 s;
  many scans failed within seconds). The two sets of times are not
  comparable.
- **Disk.** The archives are 1.45 GB (BHSD) and 2.46 GB (Seg-CQ500), and the
  checkpoint is 0.35 GB. Extracted data, a PyTorch environment and per-case
  outputs come on top; their sizes were not recorded.
- **Software.** AutoHijdra installed from the checkout; the atlas, the
  model files and nnU-Net set up as in
  [MODEL_AND_ATLAS_SETUP.md](MODEL_AND_ATLAS_SETUP.md).

Expect small numerical differences between runs. nnU-Net and PyTorch versions
and hardware affect predictions, and the project's own records note that two
runs of the same scan were not bitwise identical. The registration, by
contrast, uses one thread and no random sampling and gave identical labels
in repeated development runs.

All commands are run from the root of the source checkout.

### 1. Working directory

```bash
export ROOT="$HOME/autohijdra-public-eval"
export RUN="$ROOT/artifacts/public-ct-evaluation"
mkdir -p "$ROOT"
```

`ROOT` holds the datasets and the results. `RUN` is where the tools write by
default; `--run-name NAME` on each tool selects `$ROOT/artifacts/NAME`
instead, and `--output DIR` any directory.

### 2. Download and extract the two archives

The original documentation audit did not execute this download.
Current upstream acquisition is checked by the separate
[real-data workflow](#current-executable-real-data-verification-route);
its terminal reports, not these historical instructions, establish success.

```bash
python -m research.tools.stage_public_archives --root "$ROOT/datasets" \
  --dataset bhsd --dataset seg_cq500 --accept-dataset-terms
```

`--accept-dataset-terms` is your acknowledgement of the noncommercial,
no-redistribution terms of both datasets; without it nothing is downloaded.
BHSD is fetched from a pinned commit of its Hugging Face repository and
Seg-CQ500 from a Zenodo record version. Each archive is checked against the
upstream checksum before it is extracted, into
`$ROOT/datasets/bhsd/extracted/label_192` and
`$ROOT/datasets/seg_cq500/extracted/Seg-CQ500`. An archive that is already
there as `upstream.zip` is verified and used without downloading.

`python -m research.tools.public_dataset_ingest` offers the same download and
extraction step by step, plus `audit`, which checks every image and mask of
an extracted cohort.

### 3. Describe the model and the atlas

Copy `research/examples/public_evaluation_model.example.json` and adjust it:

```json
{
  "atlas_directory": "~/.autohijdra/atlas",
  "model": {
    "id": "charite-asah-multiclass-3d",
    "nnunet_results": "~/.autohijdra/models",
    "executable": "nnUNetv2_predict",
    "device": "cpu",
    "threads": 4,
    "timeout_seconds": 1800
  }
}
```

For a registered model the tools take the checkpoint location and every
SHA-256 from AutoHijdra's model registry and verify the files before writing
anything. Optional keys are `extra_args` (for example
`["--disable_tta", "-npp", "1", "-nps", "1"]`, the settings of both
published runs) and `environment`. A checkpoint that is not registered needs
`checkpoint`, `checkpoint_sha256` and `companion_sha256` for `plans.json`
and `dataset.json`.

### 4. Write the declaration files

The v2 corrected rerun read three BHSD scans under a declared header policy
and flagged six BHSD scans. The declarations are in
`research/protocols/public_ct_v2/case_header_policies.json` and
`flag_cases.json`, keyed by cohort. The preparation tools take one cohort's
entries, keyed by case identifier, so write them out per cohort:

```bash
python - "$ROOT" <<'PY'
import json, pathlib, sys
root = pathlib.Path(sys.argv[1])
for kind in ("case_header_policies", "flag_cases"):
    declared = json.load(open(f"research/protocols/public_ct_v2/{kind}.json"))
    for cohort, cases in declared.items():
        if cases:
            (root / f"{cohort}-{kind}.json").write_text(json.dumps(cases, indent=2) + "\n")
            print("wrote", f"{cohort}-{kind}.json", "with", len(cases), "cases")
PY
```

Output:

```text
wrote bhsd-case_header_policies.json with 3 cases
wrote bhsd-flag_cases.json with 6 cases
```

Seg-CQ500 has no declared case, so no file is written for it. For a cohort
of your own, write files of the same form
(`research/examples/case_header_policies.example.json`,
`research/examples/flag_cases.example.json`). A header policy must be
declared from header facts and dataset documentation, before any prediction
exists, with a written rationale; a case identifier that is not in the
manifest is an error. Flags are descriptive and never change which cases
are run or how.

### 5. Freeze and run BHSD

```bash
python -m research.tools.prepare_public_worker_evaluation \
  --root "$ROOT" --model-config model.json --expect-bhsd-cases 192 \
  --header-policy auto \
  --case-header-policies "$ROOT/bhsd-case_header_policies.json" \
  --flag-cases "$ROOT/bhsd-flag_cases.json"
python -m research.tools.run_public_ct_evaluation "$RUN/bhsd-config.json" > "$RUN/bhsd-run.log"
```

The first command screens every BHSD volume, selects every scan with
annotated SAH (label 4) using the reference labels only, and writes
`bhsd-eligibility.json`, `bhsd-manifest.json` and `bhsd-config.json` into
`$RUN`. It prints the counts; for the full release they are 192 screened and
109 selected. `--expect-bhsd-cases` makes it stop if a different number of
scans is found. Without `--case-header-policies` the three scans with
conflicting headers fail, as they did in the v0.1.1 run. The published run
also passed `--benchmark-id PUBLIC-BHSD-SAH-20261204-v2`; the identifier is a
label and does not change processing.

The configuration freezes the SHA-256 of every input, of the model and atlas
files and of the AutoHijdra source. The runner refuses to start when any of
them has changed, writes `run_spec.json` before the first case, then one
record per case, then `records.json` and `summary.json` in
`$RUN/bhsd-evaluation`. According to the protocol it can be interrupted and
started again with the same configuration: finished cases are verified and
kept, failed cases are not retried, and a changed configuration requires a
new run directory. Resuming was not tried for this page.

### 6. Freeze and run Seg-CQ500

```bash
python -m research.tools.prepare_seg_cq500_evaluation \
  --root "$ROOT" --model-config model.json --expect-pairs 51 \
  --header-policy auto
python -m research.tools.run_public_ct_evaluation "$RUN/seg-cq500-config.json" > "$RUN/seg-cq500-run.log"
```

The preparation tool pairs every `CT.nii` with its `ICH_mask.nii.gz`, writes
a binary copy of every reference mask (nonzero becomes 1, no resampling)
into `seg-cq500-harmonized-references`, and writes `seg-cq500-manifest.json`
and `seg-cq500-config.json`. It does not depend on the BHSD step and can be
run again: harmonized masks that exist are verified and kept. The reference
is an all-haemorrhage mask and the model has no epidural class, so the
result is overlap on an incomplete task, never all-haemorrhage accuracy. The
published run also passed
`--benchmark-id PUBLIC-SEGCQ500-PARTIAL-TRANSFER-20261204-v2`.

### 7. Summarize and compare

```bash
python -m research.tools.summarize_public_freeze --results "$RUN" \
  --rio-audit research/reproducibility/rio_integrity_audit.json \
  --release v0.2.0 --output "$ROOT/summary.json"
```

The summary takes every count from the results and cross-checks the records,
each cohort's own summary and its frozen denominator. `--release` names the
release the results belong to. The Río Hortega part of this summary is
always the committed audit of historical results; it is carried along
unchanged and never pooled with the other cohorts.
`--expect attempted=N,bhsd=N,seg_cq500=N,rio_hortega=N` adds assertions
about the denominators.

To compare two runs of your own case by case, give
`compare_public_evaluations` the two result directories:

```bash
python -m research.tools.compare_public_evaluations \
  --before-results "$ROOT/artifacts/first-run" --after-results "$RUN" \
  --before-label first --after-label second \
  --output "$ROOT/transitions.json"
```

It requires identical case lists and CT checksums in both runs, lists every
regression, and exits with status 1 unless each one is covered by a file
given as `--accepted-regressions` (a JSON object mapping `cohort:case_id` to
a written reason). `--skip bhsd` or `--skip seg-cq500` allows a cohort to be
absent from the results. You cannot compare your run with the published v0.1.1 or
v2 runs in this way, because their result archives are not public; compare
your per-cohort figures with the published summary instead.

### The Río Hortega replay

*Cannot be run from public material.* The v2 corrected rerun replayed the
stored predictions of the earlier Swin experiment with
`research.tools.run_swin_downstream` (`--cohort`, `--replication-dir`,
`--atlas-dir`, `--output-dir`) followed by
`research.tools.run_estimated_hijdra` (`--baseline`, the output directory of
the first tool, and `--output`). The cohort file and the stored predictions
are not distributed. Its per-case records are in
`public_ct_v2_records.zip`.

### Options that change what is frozen

These apply to both preparation tools and are written into the configuration,
so they are part of what the runner freezes.

- `--header-policy auto|strict|sform|qform` sets the NIfTI header policy for
  the run (`geometry.header_policy`; default `auto`). See the
  [user guide](USER_GUIDE.md#input-geometry).
- `--case-header-policies FILE` declares the policy for individual scans
  whose header needs an explicit choice, each with a written rationale
  (`research/examples/case_header_policies.example.json`). The choice and its
  reason are frozen in the manifest before inference and reported in the run
  specification.
- `--flag-cases FILE` adds descriptive flags to manifest cases, for example
  `model_demonstration_scan` (`research/examples/flag_cases.example.json`).
  Flags never change selection or processing.
- `--no-downstream` (BHSD) limits the run to segmentation metrics.
- `--bhsd-directory`, `--seg-cq500-directory`, `--evaluation-name`,
  `--benchmark-id` and `--source` override locations and names.

### What the runner reports

- Each record stores the header facts of its files, the grid classification
  and, for a scan segmented on a working grid, the `geometry_normalization`
  that was applied.
- The reference and prediction label mappings carry class names (BHSD: 1 EDH,
  2 IPH, 3 IVH, 4 SAH, 5 SDH; model: 1 SAH, 2 IVH, 3 ventricle, 4 ICH,
  5 aneurysm, 6 SDH). With both present, each record gains a
  `class_confusion` block and the summary a `class_confusion_by_dataset`
  block: descriptive voxel counts of predicted against reference classes.
  They are secondary to the prespecified overlap metric.
- A downstream result records each region's availability, so a region
  outside the field of view is distinguished from a case that failed, and
  the registration record with its measured scale factors, rotation, overlap
  and verdict.
- A scan refused by the intensity check is recorded as failed with the
  measured reason under `input_qc`.

## Known gaps

- Both evaluations use cohorts that were also used during development. The
  v2 corrected rerun is a rerun on the scans that exposed the defects; no
  held-out cohort has been run, and none of the cohorts has expert regional
  Hijdra grades.
- The original unredacted worker archives remain private. In 0.2.1,
  normalized pixel-free before/after records, reconstruction inputs and
  original/derivative hashes are supplied in `closure-v021/`. The executable
  `rebuild_public_evidence` command regenerates summaries and per-case
  transition decisions without those private archives. Sanitized bytes are
  not claimed identical to worker bytes.
- `registration_development_summary.json` remains development evidence from
  a development revision, not the release. The recovered summarizer and
  normalized pixel-free inputs now rebuild its numerical tables; original
  source hashes are retained. This does not reproduce registration pixels.
- The historical Río Hortega inference cannot be re-run from public material: the 0.1.1 row
  audits stored results, and the 0.2.0 row replays stored predictions, that
  are not distributed. Only the audit record
  (`research/reproducibility/rio_integrity_audit.json`) and the pixel-free
  per-case records of the replay are public. A separate obtainable
  reference-mask route is executable and explicitly does not reproduce Swin
  predictions or claim model-inference validation.
- Seg-CQ500 has no regional result in the v2 corrected rerun; the protocol
  ran segmentation only on that cohort.
- Run time was measured on one cloud CPU worker. No GPU run exists: a
  planned GPU re-run on a second system was not completed
  (`research/protocols/public-ct-loyola-gpu-20261203.md`).
- The historical page check used synthetic stand-ins. The patch adds
  `verify_real_public_workflow` to execute the documented acquisition,
  model/atlas setup, evaluation, resume and real-mask review/export paths
  from an extracted public source. Its observed terminal results, not its
  configuration, establish verification. Historical runs were driven by scripts
  under `infra/` that are not in the public repository;
  [AZURE_RESEARCH.md](AZURE_RESEARCH.md) describes that environment for the
  record, and you do not need it.
- `research/tools/correct_seg_manifest.py` is a record of how the published
  Seg-CQ500 configuration was corrected during the 0.1.1 run. A manifest
  written by the current preparation tool does not need it.
