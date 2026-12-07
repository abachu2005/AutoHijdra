# Release notes — 0.2.1 candidate

Status: **work in progress; not released**. No final release date, tagged
commit, asset checksums or integrated CI results are asserted here.
The published release remains
[v0.2.0](https://github.com/abachu2005/AutoHijdra/releases/tag/v0.2.0).

This patch closes technical and reproducibility gaps; it does not supply
new clinical validation or replace the frozen public-cohort evaluation.
For the engineering handoff, cohort-separated claim-to-artifact map,
immutable historical citations and remaining integration facts see
[TECHNICAL_HANDOFF_0.2.1.md](TECHNICAL_HANDOFF_0.2.1.md).

## Candidate changes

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
  `--disable_tta -npp 1 -nps 1` arguments. Real upstream acquisition and
  bounded real-data CI, packaging and site work are being integrated;
  their completion is not claimed here.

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

## Verification and publication status

The parent must replace these explicit pending facts with observed results
before declaring the patch released:

- Final integrated source/version/commit and installed-wheel,
  cross-platform tests, with run links and actual result counts.
- Real upstream model setup and bounded real-data CI terminal results,
  source/model/configuration hashes, case accounting and failure evidence.
- Public-source/evidence rebuild and historical source comparison,
  immutable v2 digest checks and final archive manifests.
- Platform packaging verification and published site/download/link checks;
  final release/tag/asset identity if publication is performed.

The current cloud-cost observation supplied by the closure coordinator is
`$52.5523772118 ActualCost` for the research resource group over
`2026-09-30` through `2026-12-07`; the worker was reported deallocated,
with no compute restarted. Component costs and the evidence-link handoff
are in [TECHNICAL_HANDOFF_0.2.1.md](TECHNICAL_HANDOFF_0.2.1.md).

Zenodo publication is user-deferred. Valkyrie is excluded: historical
v0.1.1 job `11625` has unverified current state/results, and no connection
is made. These are the only permitted completion exceptions.
PyPI publication, signing and clinical work are outside scope.
