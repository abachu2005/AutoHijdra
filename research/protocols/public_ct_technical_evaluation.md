# Public CT technical evaluation — frozen protocol

This is a prospective engineering protocol, not a results report. No public-case
measurements, model accuracy numbers, Hijdra accuracy claims, or clinical
validation are asserted by this protocol. Terminal cohort results are packaged
separately under `research/reproducibility/`; incomplete runs must not be
represented as final results.

## Release experiments

- Río Hortega: current integrity/arithmetic audit of the three historical
  100-case runs. Their original dates, record hashes, segmentation results and
  four downstream registration failures remain unchanged. This is not fresh
  CT inference.
- BHSD: screen all 192 pixel-annotated volumes and select every scan with
  annotated SAH label 4 (109 scans). Evaluate the union of reference SAH/IVH
  labels 4/3 against Charité output labels 1/2. All output labels 0–6 are
  permitted; non-target labels are not malformed output. The first incorrectly
  specified allowed-label contract is preserved as a stopped preliminary run,
  separate from the corrected fixed-cohort experiment.
- Seg-CQ500: include all 51 paired volumes. Compare Charité blood labels
  1/2/4/6 against full binary ICH truth using explicit incomplete-task transfer
  overlap. The model has no EDH class; the reference includes EDH. Do not
  call this complete all-ICH accuracy, infer subtype truth, or run downstream
  Hijdra grading from the all-ICH union.
- INSTANCE: access/use terms unresolved; no pixels or case metrics.
  See `instance_access_status.md`. Hemorica remains excluded as withdrawn.

Public image preprocessing and model-training overlap remain uncertain.
Domain transfer is explicitly declared, not silently treated as a native
clinical-CT qualification. Patient pixels and third-party weights stay outside
the software/evidence release.

## Objectives and routes

Run `research.tools.run_public_ct_evaluation` with one frozen configuration per
experiment. Never mix the following routes in a single result:

- `imported_reference_workflow`: load the public reference, measure its full
  declared blood volume, and optionally exercise anatomical localization,
  proposals, and review-session generation. This is a measurement/review demo,
  not a prediction experiment. It produces no overlap accuracy metrics and no
  CT-only inference success.
- `saved_prediction_replay`: evaluate a separately generated, pinned prediction
  against an independently pinned public reference. This measures segmentation
  agreement but is not evidence that this run performed CT-only inference.
- `nnunet_inference`: execute the configured existing local `NnUNetBackend`
  directly on the CT and evaluate its output. No mask is passed to inference,
  no manual fallback is available, and no model downloads occur.

The current runner deliberately uses the existing nnU-Net backend, not a newly
invented Swin adapter. Existing Swin predictions can be evaluated through
`saved_prediction_replay`, with their checkpoint, inference source, class map,
and preprocessing provenance pinned. Live Swin inference is not implemented by
this runner.

`ct_only_successes` counts integrity-verified native-grid nnU-Net segmentation
production, not overlap eligibility, complete downstream scores, accuracy,
clinical success, or reference imports. Report segmentation production,
metric availability, downstream failures, strict completeness, and morphological
estimate completeness separately.

## Freeze cohort and eligibility before any prediction evaluation

Prespecify the dataset identifiers, supported CT domains, selection rationale,
case inclusion/exclusion rules, and the entire intended case list. Selection
must be based on dataset documentation and source metadata, not test overlap,
visual success, downstream grades, or convenient anatomy. Record all dataset
exclusions and their reasons in the manifest metadata before freezing it.

The manifest `cases` list is the attempted denominator. Every listed case has
one terminal attempt, including corrupt files, mask-grid errors, inference
failures, and unavailable semantics. Such cases are not deleted, zero-imputed,
or automatically retried on resume. Structural protocol errors (duplicate IDs,
invalid mappings, missing digest declarations, unsupported route, undeclared
eligibility) abort before case processing and are not an executed benchmark.
A changed cohort/configuration requires a new output directory and separately
reported experiment; do not replace a failed case or selectively retry it to
improve the original result.

Prespecify dataset-specific strata, target-specific strata, and training-overlap
status (`known_disjoint`, `known_overlap`, or `unknown`) in experiment metadata.
Public availability does not establish independence from model training.
The runner does not establish those facts for the investigator.

## Manifest contract

The JSON root is an object with a nonempty `cases` list. Each case requires:

- `case_id`: unique safe identifier; `dataset_id`: eligible dataset identifier.
- `image`, `image_sha256`: CT NIfTI path and expected lowercase SHA-256.
- `reference`, `reference_sha256`: independent reference NIfTI and its digest.
- `reference_semantics`: `target` and a nonempty documentation `source`.
- `label_mapping`: explicit `kind`, `allowed_labels`, `foreground_labels`, and,
  for a subtype union, disjoint documented `subtypes`.
- `input_domain`, `input_domain_source`: documented CT representation/domain,
  not inferred from favorable metrics.
- Replay only: `prediction`, `prediction_sha256`.

Targets are `SAH`, `IVH`, `SAH_IVH` (their union), and `ALL_ICH` (all documented
intracranial hemorrhage classes). `ALL_ICH` does not mean only parenchymal ICH.
The documentation source must define exactly what the dataset calls all blood;
different dataset definitions remain separate strata.

Example binary union mapping:

```json
{
  "reference_semantics": {
    "target": "ALL_ICH",
    "source": "Dataset documentation URL/version describing all included blood"
  },
  "label_mapping": {
    "kind": "binary",
    "allowed_labels": [0, 1],
    "foreground_labels": [1]
  }
}
```

Example documented subtype union:

```json
{
  "reference_semantics": {
    "target": "SAH_IVH",
    "source": "Dataset class-map documentation URL/version"
  },
  "label_mapping": {
    "kind": "subtype_union",
    "allowed_labels": [0, 1, 2, 3, 4, 5, 6],
    "foreground_labels": [1, 2],
    "subtypes": {"SAH": [1], "IVH": [2]}
  }
}
```

Allowed non-target labels are retained in the original reference artifact, not
clipped to anatomy. Selecting the documented target class is not a license to
erase off-atlas blood or redefine a binary all-blood mask as SAH. A binary union
does not establish subtype truth. Source class maps and semantics are declarations
that must be independently audited; the runner cannot infer their correctness.

## Configuration and pinned dependencies

The root configuration requires `route`, `manifest`, `manifest_sha256`, `output`,
`source_files` (path-to-digest map), and `eligibility`:

```json
{
  "description": "Prospectively selected complete documented public CT cohort",
  "dataset_ids": ["dataset-version"],
  "input_domains": ["CT_HU"],
  "model_input_domain": "CT_HU"
}
```

All non-reference routes also require:

- `model.files`: nonempty path-to-SHA256 map for checkpoint and model metadata.
- `prediction.semantics`: documented output target/source.
- `prediction.label_mapping`: the explicit output mapping, independent of the
  reference mapping.
- For live inference, `model.config`: keyword arguments for `NnUNetConfig`,
  including dataset, executable, configuration, fold, checkpoint name,
  environment (explicit `nnUNet_results`), timeout, and allowed labels.

Pin the executable, external inference implementation, preprocessing code,
environment lock/version records, checkpoint, plans, and dataset metadata in
`source_files`/`model.files`. nnU-Net additionally verifies that the selected
checkpoint and companion metadata are the verified files. Do not include a
random unused checkpoint merely to provide a digest. Replay investigators must
pin the actual producing model/source and record the original inference settings
in configuration metadata; matching filenames alone do not prove provenance.

The runner captures the entire local application Python/resource-JSON source
inventory plus its own source and installed numerical/imaging package versions.
It writes `run_spec.json` before processing with canonical configuration,
manifest, ordered case list/denominator, source/model digests, and atlas inventory.
Configuration can include additional prespecified provenance fields; all fields
are frozen and hashed. Supply absolute paths; relative paths resolve against the
invocation's working directory, not the JSON file's directory.

Optional downstream configuration:

```json
{
  "enabled": true,
  "atlas_directory": "/absolute/path/to/existing-atlas",
  "atlas_files": {
    "/absolute/path/to/existing-atlas/manifest.json": "<actual SHA-256>",
    "/absolute/path/to/existing-atlas/other-required-file": "<actual SHA-256>"
  },
  "estimate": false,
  "estimate_config": {}
}
```

Every existing atlas file must be pinned. Placeholders above are schema
illustrations, not runnable digests. The pipeline uses the existing
`run_segmented_case` and atlas; it does not tune or construct anatomy using test
references. An all-ICH-only mask is ineligible for SAH/IVH regional scoring.

Launch locally with the project environment:

```sh
.venv/bin/python -m research.tools.run_public_ct_evaluation /absolute/path/config.json
```

## Domain shift is an experiment, not a geometry override

A documented CT distribution different from the model's declared input domain
can be evaluated when the frozen eligibility explicitly includes that domain
and sets `domain_shift_experiment` to an object with `enabled: true` and a
nonempty `rationale`. For example, HU versus windowed CT can be a prespecified
technical transfer experiment. Report representation/preprocessing changes,
training-domain mismatch, and their limitations; do not silently pretend
windowed values are HU. The runner marks domain-shift cases.

This declaration never bypasses invalid source geometry, nonfinite input,
conflicting NIfTI qform/sform, singular affine, mask-grid mismatch, unsupported
downstream estimator geometry, or undeclared labels. CT source/mask shapes and
affines must match (absolute affine tolerance `1e-5`, relative tolerance zero).
No automatic registration/resampling or reference clipping is performed.
If an independently justified grid conversion is needed, perform and document
it upstream, pin the converted artifacts and transformation provenance, and
freeze that experiment before evaluation.

The corrected Seg-CQ500 run uses the released `CT.nii` images and Boolean
foreground harmonization of the original binary mask encodings (0/1 or 0/2),
without spatial resampling. Matching image/reference geometry alone does not
guarantee compatibility with the inference reader. A separate diagnostic of
CQ500-CT-181 confirmed that nnU-Net's SimpleITK reader rejects its nonorthogonal
direction columns with “ITK only supports orthonormal direction cosines.”
The diagnostic did not modify or replace the original failed record, contribute
metrics, or override geometry. Its pinned image/run hashes are recorded in
`research/reproducibility/seg_cq500_geometry_diagnostic.json`. The fixed 51-case
denominator continues to include such failures.

## Metrics and missingness

For matching documented targets only, compute full-volume per-case Dice,
precision, recall, signed prediction-minus-reference volume error in ml,
absolute volume error in ml, and relative volume error
`(prediction_volume - reference_volume) / reference_volume`. Voxel volume is the
absolute affine determinant divided by 1000. No atlas restriction is applied to
segmentation metrics.

Empty conventions are prespecified:

- Both empty: Dice, precision, and recall are 1; signed/absolute volume error
  are zero; relative volume error is unavailable.
- Reference positive, prediction empty: Dice 0, recall 0, precision unavailable.
- Reference empty, prediction positive: Dice 0, precision 0, recall unavailable.
- Relative volume error is unavailable whenever the reference is empty.

Empty indicators, voxel counts, and actual reference/prediction volumes are
retained. Undefined ratios, failed cases, missing subtypes, and incompatible
targets are null with explicit reasons, never fabricated zero scores.
For example, a SAH-only or SAH/IVH prediction against binary `ALL_ICH` truth
cannot validate all-ICH segmentation, even if overlap happens to be perfect.
Subtype metrics require documented subtype mappings on both sides; binary
union truth cannot yield SAH or IVH sensitivity.

Summary means/medians use only available ratios, and expose each available
count. Results are stratified by dataset and target, not indiscriminately pooled.
Always report the full attempted denominator and unavailable/failed counts
alongside these conditional summaries; conditional averages alone are not
operational success rates.

## Downstream scoring is a separate endpoint

Segmentation results are persisted before optional anatomy processing.
Localization/pipeline failure preserves valid segmentation metrics and is
reported separately. Downstream pipeline completion does not imply complete
strict scores or good anatomy.

Strict proposals use the existing source-linked rules. Compartment totals and
the combined total remain null unless every required region is available; no
reviewer grades are invented. `strict_complete` counts complete strict totals.
Optional `estimate_case` is an opt-in uncalibrated morphological research
estimator on the same prediction and localized anatomy. It remains separate
from strict scores and records available-region and morphology-fallback counts,
complete estimated totals, configuration, and limitations. An estimator cannot
repair failed anatomy or turn missing structures into zeros.

Neither complete strict proposals nor complete morphological estimates establish
Hijdra accuracy. Public blood masks do not supply blinded expert regional
Hijdra truth. No thresholds, preprocessing choices, label semantics, atlas rules,
or estimator cutoffs may be tuned against the public test masks. Calibration
requires a separately specified development set; independent expert regional
validation is required for any Hijdra accuracy claim.

## Integrity, resume, and operational reporting

Verify source/model/atlas dependencies and image/reference/replay hashes before
and after processing. Any integrity change invalidates derived case metrics.
Prediction, segmentation result, review/evidence/localization, inference
provenance and partial diagnostics are included in completed artifact inventories.
Record hashes are indexed in `record_index.json`; resume checks the frozen spec,
terminal record digest, and every completed artifact digest before reusing a
case. Resume executes no new inference for verified terminal attempts. Failed
attempts remain failures; explicit unindexed terminal records require recovery
or a new experiment, not silent overwriting.

This is reproducibility/integrity checking, not cryptographic adversarial signing:
an investigator with write access to all output and index files can alter them.
Archive the frozen configuration, manifest, spec, index, records, summary,
dependency inventories, and case artifacts in an immutable external store if
tamper-resistant auditability is required. Use only one writer per output
directory; concurrent runs sharing an output directory are unsupported.

Report frozen denominator, attempted/completed/failed cases, imported-reference
demo count, actual CT-only inference production count, metric-available cases
per dataset/target, empty-case counts, unavailable subtypes and target mismatches,
downstream failures, strict completeness, morphological completeness, runtime,
domain-shift declarations, provenance/training-overlap uncertainty, and all
limitations. No measured results are supplied in this initial protocol.

## Synthetic verification

`research/tests/test_public_ct_evaluation.py` uses tiny synthetic NIfTI cases and
stub inference. It covers perfect/empty metrics, corrupt image/reference hashes
remaining in the denominator, inference and reference geometry mismatch,
undeclared labels, post-inference integrity changes, semantics mismatch,
reference demo versus replay versus live inference, domain-shift prespecification,
downstream anatomy failure preserving segmentation, missing strict totals, and
resume rejection of changed record/config/input/generated artifact hashes.
These tests establish implementation contracts, not performance on public data.
