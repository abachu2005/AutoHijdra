# Provisional anatomy protocol

The current anatomy module is infrastructure for research prototyping, not a
validated anatomical localization or clinical scoring protocol.

## Coordinate contract

- Source CT, segmentation, and final regional measurements remain on the native
  source grid.
- Affines map voxel indices to physical millimetre coordinates.
- Discrete labels are transformed with nearest-neighbor interpolation only.
- Imported masks must have exactly equal shapes and affine matrices. They are
  rejected rather than silently resampled.

## Region ownership and quality control

Candidate region masks may overlap. Before measurement, `assign_regions`
records the original overlap count and resolves ownership by an explicit,
deterministic precedence order. Foreground voxels outside every region are
recorded as unassigned. A region assignment passes QC only when both counts are
zero. Measurements independently report conservation.

## Provisional localization

`SyntheticAtlas` creates geometric bands for unit tests.
`ProvisionalNormalizedAtlas` creates fourteen normalized ellipsoidal search
territories for integration, navigation, QC, and physician correction. These
territories approximate broad locations only. They do not represent traced
cistern lumina and must not be described as an anatomical atlas or filling
fraction.

`HybridPatientAtlas` is the active provisional localizer. It registers the
Muschelli CT template to the patient in physical space with rigid then affine
mutual-information registration. It transfers a project-derived 14-region
atlas with nearest-neighbor interpolation and refines ventricular compartments
with the union of normal-ventricle and IVH model labels.

The Muschelli high-resolution CT template is licensed CC BY-NC-SA 4.0 and
provides CT intensity, CSF, ventricular, and named structural labels. It does
not provide Hijdra cisternal/fissural labels. AutoHijdra derives those search
compartments reproducibly (`autohijdra atlas build`, implemented in
`src/autohijdra/application/atlas_builder.py`; `research/tools/build_hijdra_atlas.py`
is a wrapper that gives the same files); they remain
qualified-anatomical-review pending and must not be described as published or
independently validated Hijdra anatomy.

## Engineering gate

Automatic regional proposals must abstain when a region is absent, empty,
implausibly large, outside the image, or unstable under small affine
perturbations. A physician may directly assign a grade without editing a mask.
The original generated territory and automated proposal remain in provenance.

## Scoring boundary

The rule engine labels every completed output `unvalidated` and abstains on
missing, non-finite, ambiguous, or uncovered inputs. Thresholds must be supplied
by a versioned research ruleset and must not be presented as clinical facts.
