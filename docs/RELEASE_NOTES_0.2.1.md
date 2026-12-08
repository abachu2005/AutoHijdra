# Release notes — 0.2.1

Publication is verified from the versioned GitHub release and its external
attestations, not from this source document. No final release date, tagged
commit, asset checksums or integrated CI success is asserted here.
The historical baseline is
[v0.2.0](https://github.com/abachu2005/AutoHijdra/releases/tag/v0.2.0).

This patch closes technical and reproducibility gaps; it does not supply
new clinical validation or replace the frozen public-cohort evaluation.
For the engineering handoff, cohort-separated claim-to-artifact map,
immutable historical citations and remaining integration facts see
[TECHNICAL_HANDOFF_0.2.1.md](TECHNICAL_HANDOFF_0.2.1.md).

## Patch changes

- Deterministic estimator abstention for exactly tied dominant world-axis
  directions: normalized direction cosines within `1e-12` are a tie.
  Exact 45-degree cases no longer depend on platform rounding. Non-tie
  oblique orientations remain eligible. The six OS/Python environments
  passed at `8132f271`; final release-source verification is still required.
- Pixel-free historical reconstruction bridge in
  `research/reproducibility/closure-v021/`: normalized inputs, original
  archive/member hashes, frozen source/configuration maps and recovered
  registration summarizer. It supports rebuilding historical summaries
  and decisions without distributing CTs, masks, weights or atlas pixels.
  It does not independently reproduce unpublished historical Swin inference.
  Public-checkout rebuilding and extracted-source contracts passed at
  `8132f271`; final published archive verification remains required.
- Six retrieved, verified historical registration timing samples, each
  8/8 completed cases, kept cohort/mode-separated. This is registration-only
  development evidence, not inference throughput or reader-time savings.
- Setup documentation uses explicit nnU-Net
  `--disable_tta -npp 1 -nps 1` arguments. The executable real-data route
  builds and extracts the allowlisted public source, acquires permitted
  upstream assets and checks separate BHSD, Seg-CQ500 and Río reference-mask
  workflows. Its results are separate from frozen v2 evidence.
- Installer attribution checks use component-level Python/native inventories
  and source/replacement notices, rather than five licence basenames alone.
  Per-platform build records establish actual coverage and smoke-test results;
  these are not a human usability study.

## Evidence remains version-specific

The five files in `research/reproducibility/v2/` remain frozen and unchanged.
They describe v0.2.0's corrected rerun on development-used cohorts, not a
new v0.2.1 evaluation. No cohort metrics are pooled:

- BHSD: 109 attempted, 108 segmented/scored, one non-HU refusal; mean union
  Dice 0.243 over 108; 101 registrations accepted, 7 rejected; complete
  estimated total 99/109 and partial 2/109.
- Seg-CQ500: 51 attempted/scored, no failures; mean union Dice 0.449 over
  51, incomplete-task overlap because the model lacks an epidural class;
  no regional stage.
- Río Hortega: 100 stored-prediction replays, 100 accepted registrations
  and complete estimated totals; no fresh segmentation inference.
  Predictions come from a different model, training overlap unknown.

Availability is not regional correctness. No expert Hijdra labels, reader
study, independent clinical validation or demonstrated reader-time savings
are supplied. See [LIMITATIONS.md](LIMITATIONS.md).

The platform-dependent exact-45-degree issue of v0.2.0 and the unusable
raw-CT regional placements of v0.1.1 remain in the historical record.
The patch fix must not be presented as if the frozen runs used it.

## Verification and publication

For the version actually used, inspect its GitHub release assets:

- `publication-attestation.json`: exact release/tag/source identity, release,
  six-environment test and three-platform quickstart run links, asset sizes
  and SHA-256 digests. Follow the links and require observed terminal success.
- `verification-attestation.json` and the technical-evidence archive:
  installed-wheel results and actual test counts, source manifests, archive
  checks and historical-source comparison with unchanged frozen v2 digests.
- The separate real-data release record and linked CI reports: upstream
  asset hashes, source/model/configuration identity, cohort denominators,
  failures/refusals and review/export checks. The real-data run can precede
  the tag: the gate verifies processing-source equivalence, not same-commit
  identity. Seg-CQ500 is segmentation-only; Río is a reference-mask workflow,
  not historical Swin inference replication.
- `SHA256SUMS.txt` and `version.json`: independently downloaded asset bytes,
  all three native installers and source/evidence links. Deployed download
  page checks establish site availability; a repository template is not
  proof of deployment.

Absent or partial records do not establish release or closeout success.
Earlier development CI counts are not final-source verification. These
external records avoid encoding temporary build/publication state in an
immutable source tag.

The current cloud-cost observation supplied by the closure coordinator is
`$52.5523772118 ActualCost` for the research resource group over
`2026-09-30` through `2026-12-07`; the worker was reported deallocated,
with no compute restarted. Component costs and the evidence-link handoff
are in [TECHNICAL_HANDOFF_0.2.1.md](TECHNICAL_HANDOFF_0.2.1.md).

Zenodo publication is user-deferred. Historical Valkyrie v0.1.1 job `11625`
completed; independent artifact intake and verification remain outstanding.
Access is authorized for that intake. It is not a v2/v0.2.1 evaluation,
and scheduler completion alone does not verify its scientific results.
PyPI publication, signing and clinical work are outside scope.
