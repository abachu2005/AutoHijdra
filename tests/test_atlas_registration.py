"""Atlas registration on synthetic heads (geometry generated here, no patient data).

These tests exercise the real mutual-information registration of
``HybridPatientAtlas``: the registration image derived from a raw head CT,
centroid initialisation with pitch starts, run-to-run and thread-count
determinism, the plausibility check and the path-free atlas metadata. They
establish that the plumbing recovers a known transform on synthetic geometry,
not anatomical accuracy on patients.
"""

from __future__ import annotations

import hashlib
import json

import nibabel as nib
import numpy as np
import pytest
from scipy.ndimage import affine_transform, distance_transform_edt, gaussian_filter

from autohijdra.anatomy import HIJDRA_LABELS, HybridPatientAtlas, ProvisionalNormalizedAtlas
from autohijdra.anatomy import localization
from autohijdra.anatomy.localization import (
    RegistrationRejected,
    plausibility_report,
    prepare_registration_image,
)
from autohijdra.volume import Volume

sitk = pytest.importorskip("SimpleITK")

TEMPLATE_SHAPE = (64, 76, 64)
TEMPLATE_SPACING = 2.0
#: Voxels of air added around the template grid to hold skull, scalp and table.
HEAD_PADDING = 14


def _ellipsoid(grid, centre, radii):
    return sum(((grid[axis] - centre[axis]) / radii[axis]) ** 2 for axis in range(3)) <= 1.0


def _template_brain() -> tuple[np.ndarray, np.ndarray]:
    """A brain-like template: soft tissue with internal landmarks on zero.

    Flat-based cerebrum over a smaller posterior "cerebellum", long ventricles
    and a frontal blob on one side, so that pitch, roll and yaw are all visible.
    """
    grid = np.indices(TEMPLATE_SHAPE, dtype=np.float32)
    centre = (31.5, 37.5, 35.5)
    cerebrum = _ellipsoid(grid, centre, (25, 33, 24)) & (grid[2] >= 21)
    cerebellum = _ellipsoid(grid, (31.5, 20.5, 17.5), (17, 11, 8))
    brain = cerebrum | cerebellum
    data = np.zeros(TEMPLATE_SHAPE, dtype=np.float32)
    data[brain] = 34.0
    data[_ellipsoid(grid, (31.5, 37.5, 39.5), (16, 22, 13))] = 27.0       # white matter
    data[cerebellum] = 42.0
    data[_ellipsoid(grid, (26.5, 39.5, 38.5), (3.5, 14, 4))] = 8.0        # ventricles
    data[_ellipsoid(grid, (36.5, 39.5, 38.5), (3.5, 14, 4))] = 8.0
    data[_ellipsoid(grid, (31.5, 26.5, 29.5), (2.5, 4, 5))] = 8.0
    data[_ellipsoid(grid, (42.5, 57.5, 36.5), (6, 6, 6))] = 46.0          # breaks the symmetry
    data = gaussian_filter(data, 0.7)
    data[~brain] = 0.0
    affine = np.diag([TEMPLATE_SPACING] * 3 + [1.0])
    affine[:3, 3] = (-64.0, -76.0, -64.0)
    return data, affine


@pytest.fixture(scope="module")
def head_atlas(tmp_path_factory):
    atlas_dir = tmp_path_factory.mktemp("head-atlas")
    data, affine = _template_brain()
    labels = ProvisionalNormalizedAtlas().localize(Volume(data, affine)).labels
    labels = np.where(data > 0, labels, 0).astype(np.uint8)
    assert set(np.unique(labels)) == {0, *HIJDRA_LABELS}
    nib.save(nib.Nifti1Image(data, affine), atlas_dir / "template_2mm.nii.gz")
    nib.save(nib.Nifti1Image(labels, affine), atlas_dir / "hijdra_regions_2mm.nii.gz")
    return atlas_dir, data, affine, labels


def _raw_head(template: np.ndarray, affine: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The template brain inside CSF, skull and scalp, in air, on a table."""
    pad = HEAD_PADDING
    brain = np.pad(template > 0, pad)
    distance = distance_transform_edt(~brain, sampling=TEMPLATE_SPACING)
    head = np.full(brain.shape, -1000.0, dtype=np.float32)
    head[distance <= 16] = 40.0       # scalp
    head[distance <= 10] = 1000.0     # skull
    head[distance <= 2] = 8.0         # cerebrospinal fluid
    head[brain] = np.pad(template, pad)[brain]
    index = np.argwhere(brain)
    centre, lowest = index.mean(axis=0), index[:, 2].min()
    grid = np.indices(brain.shape)
    radial = (grid[0] - centre[0]) ** 2 + (grid[1] - centre[1]) ** 2
    # Soft tissue leaves the skull through an opening and joins a neck.
    head[(radial <= 6 ** 2) & (grid[2] < lowest + 3) & ~brain] = 35.0
    head[(radial <= 20 ** 2) & (grid[2] < lowest - 9) & (head < -500)] = 50.0
    # Table behind the head: a dense layer on a soft-tissue-valued one.
    head[:, 3:5, :] = 300.0
    head[:, 0:3, :] = 60.0
    head_affine = affine.copy()
    head_affine[:3, 3] -= pad * TEMPLATE_SPACING
    return head, head_affine


def _rotation(pitch: float, yaw: float = 0.0) -> np.ndarray:
    a, b = np.radians([pitch, yaw])
    about_x = np.array([[1, 0, 0], [0, np.cos(a), -np.sin(a)], [0, np.sin(a), np.cos(a)]])
    about_y = np.array([[np.cos(b), 0, np.sin(b)], [0, 1, 0], [-np.sin(b), 0, np.cos(b)]])
    return about_y @ about_x


def _scan(source, source_affine, *, shape, spacing, pitch=0.0, yaw=0.0, scale=(1, 1, 1),
          centre=(30.0, -15.0, 240.0), shear_degrees=0.0, background=-1000.0,
          raw=True, seed=7):
    """Sample ``source`` on a scanner grid. Returns the stored array, its
    affine and the true scan-to-template world map (RAS, 4x4)."""
    template_centre = np.zeros(3)
    linear = _rotation(pitch, yaw) @ np.diag(scale)
    world = np.eye(4)
    world[:3, :3] = linear
    world[:3, 3] = template_centre - linear @ np.asarray(centre)
    affine = np.eye(4)
    affine[:3, :3] = np.diag(spacing)
    if shear_degrees:
        angle = np.radians(shear_degrees)
        affine[:3, 1] = spacing[1] * np.array([0.0, np.cos(angle), np.sin(angle)])
    affine[:3, 3] = np.asarray(centre) - affine[:3, :3] @ ((np.asarray(shape) - 1) / 2.0)
    index_map = np.linalg.inv(source_affine) @ world @ affine
    data = affine_transform(source, index_map[:3, :3], index_map[:3, 3], output_shape=shape,
                            order=1, mode="constant", cval=background)
    if not raw:
        return data.astype(np.float32), affine, world
    rng = np.random.default_rng(seed)
    data = data + rng.normal(0.0, 4.0, size=shape)
    spots = tuple(rng.integers(0, size, 40) for size in shape)
    data[spots] = 30000.0                  # metal or overflow
    data[:6, :6, :] = -3024.0              # reconstruction padding
    return np.round(data).astype(np.int16), affine, world


def _mapping_error_mm(transform, world, affine, shape) -> float:
    """Mean distance between where the recovered and the true transform send
    scan points (a lattice through the scan) in template space."""
    lattice = np.stack(np.meshgrid(*(np.linspace(0.25 * (n - 1), 0.75 * (n - 1), 5) for n in shape),
                                   indexing="ij"), axis=-1).reshape(-1, 3)
    points = lattice @ affine[:3, :3].T + affine[:3, 3]
    true = points @ world[:3, :3].T + world[:3, 3]
    flip = np.array([-1.0, -1.0, 1.0])
    recovered = np.array([transform.TransformPoint(tuple(float(v) for v in point * flip))
                          for point in points]) * flip
    return float(np.linalg.norm(recovered - true, axis=1).mean())


def _true_labels(labels, atlas_affine, world, affine, shape):
    index_map = np.linalg.inv(atlas_affine) @ world @ affine
    return affine_transform(labels, index_map[:3, :3], index_map[:3, 3], output_shape=shape,
                            order=0, mode="constant", cval=0)


def _foreground_dice(a, b) -> float:
    return 2.0 * np.count_nonzero((a > 0) & (b > 0)) / (np.count_nonzero(a) + np.count_nonzero(b))


def test_registration_image_keeps_the_brain_and_drops_skull_scalp_and_table(head_atlas) -> None:
    _, template, atlas_affine, _ = head_atlas
    head, head_affine = _raw_head(template, atlas_affine)
    data, affine, world = _scan(head, head_affine, shape=(192, 192, 30),
                                spacing=(0.9, 0.9, 5.0), pitch=12.0)
    before = data.copy()
    prepared = prepare_registration_image(data, affine)
    np.testing.assert_array_equal(data, before)  # the stored scan is not modified
    summary = prepared.summary
    brain_ml = np.count_nonzero(template > 0) * TEMPLATE_SPACING ** 3 / 1000.0
    assert summary["method"] == "soft-tissue-window-intracranial-mask-v1"
    assert summary["block_factors"] == [2, 2, 1]
    assert summary["grid_spacing_mm"] == 2.0
    # Brain plus its fluid rim, without scalp, neck or table (which hold more
    # soft-tissue-valued volume than the brain itself).
    assert 0.9 * brain_ml < summary["mask_volume_ml"] < 1.3 * brain_ml
    assert summary["mask_voxels"] == int(prepared.mask.sum())
    assert summary["mask_fraction_of_soft_tissue"] < 0.95
    values = sitk.GetArrayFromImage(prepared.image)
    assert values.min() == 0.0 and 30.0 < values.max() <= 100.0
    brain_centre = atlas_affine @ np.append(np.argwhere(template > 0).mean(axis=0), 1.0)
    np.testing.assert_allclose(
        summary["mask_centroid_ras_mm"], (np.linalg.inv(world) @ brain_centre)[:3], atol=5.0)


def test_scan_without_soft_tissue_is_refused_with_the_reason() -> None:
    air = np.full((40, 40, 20), -1000, dtype=np.int16)
    with pytest.raises(ValueError, match="no intracranial soft tissue found for registration"):
        prepare_registration_image(air, np.diag([1.0, 1.0, 5.0, 1.0]))


def test_raw_head_with_skull_air_and_table_registers(head_atlas) -> None:
    atlas_dir, template, atlas_affine, labels = head_atlas
    head, head_affine = _raw_head(template, atlas_affine)
    shape = (192, 192, 30)
    data, affine, world = _scan(head, head_affine, shape=shape, spacing=(0.9, 0.9, 5.0),
                                pitch=25.0, yaw=4.0, scale=(0.95, 1.0, 1.06))
    assert data.max() == 30000 and data.min() == -3024
    result = HybridPatientAtlas(atlas_directory=atlas_dir).localize(Volume(data, affine))
    registration = result.metadata["registration"]
    assert registration["stages"] == ("rigid", "affine")
    assert registration["plausibility"]["passed"] and not registration["plausibility"]["reasons"]
    assert registration["threads"] == 1
    assert registration["preparation"]["mask_voxels"] > 0
    # A head pitched by +25 degrees in RAS is pitched by -25 degrees in ITK's LPS.
    assert registration["initialisation"]["selected_pitch_degrees"] in (-20.0, -40.0)
    assert len(registration["initialisation"]["pitch_starts"]) == 5
    np.testing.assert_allclose(
        registration["transform"]["scale_singular_values"], (0.95, 1.0, 1.06), atol=0.04)
    assert registration["transform"]["rotation_degrees"] == pytest.approx(25.3, abs=3.0)
    assert registration["overlap"]["dice"] > 0.85
    # Every level returns its best iterate: no level ends worse than it began.
    for stage in ("rigid", "affine"):
        for level in registration["stage_metrics"][stage]:
            assert level["metric"] <= level["start_metric"]
    assert result.labels.shape == shape
    np.testing.assert_array_equal(result.affine, affine)
    assert set(np.unique(result.labels)) == {0, *HIJDRA_LABELS}
    truth = _true_labels(labels, atlas_affine, world, affine, shape)
    assert _foreground_dice(result.labels, truth) > 0.9
    assert np.mean(result.labels == truth) > 0.97
    json.dumps(result.metadata)  # the record is plain JSON


def test_raw_head_registration_recovers_the_known_transform(head_atlas) -> None:
    _, template, atlas_affine, _ = head_atlas
    head, head_affine = _raw_head(template, atlas_affine)
    shape = (192, 192, 30)
    data, affine, world = _scan(head, head_affine, shape=shape, spacing=(0.9, 0.9, 5.0),
                                pitch=-30.0, yaw=-5.0)
    transform, diagnostics = HybridPatientAtlas._register(data, affine, template, atlas_affine)
    assert _mapping_error_mm(transform, world, affine, shape) < 2.5
    assert diagnostics["initialisation"]["selected_pitch_degrees"] in (20.0, 40.0)
    # Without the pitch starts the single start at 0 degrees ends elsewhere.
    by_pitch = {start["pitch_degrees"]: start["metric"]
                for start in diagnostics["initialisation"]["pitch_starts"]}
    assert min(by_pitch[20.0], by_pitch[40.0]) < by_pitch[0.0] - 0.1


def test_sheared_gantry_tilt_grid_registers(head_atlas) -> None:
    from autohijdra.geometry import classify_grid

    _, template, atlas_affine, _ = head_atlas
    head, head_affine = _raw_head(template, atlas_affine)
    shape = (192, 192, 50)
    data, affine, world = _scan(head, head_affine, shape=shape, spacing=(0.9, 0.9, 3.0),
                                pitch=-10.0, shear_degrees=20.0)
    assert classify_grid(affine).kind == "sheared"
    transform, diagnostics = HybridPatientAtlas._register(data, affine, template, atlas_affine)
    assert _mapping_error_mm(transform, world, affine, shape) < 2.5
    assert diagnostics["plausibility"]["passed"]


def test_already_skull_stripped_input_registers(head_atlas) -> None:
    atlas_dir, template, atlas_affine, labels = head_atlas
    shape = (150, 176, 150)
    data, affine, world = _scan(template, atlas_affine, shape=shape, spacing=(1.0, 1.0, 1.0),
                                pitch=4.0, scale=(0.9, 0.88, 0.85), background=0.0, raw=False)
    assert np.mean(data > 0) < 0.4 and data.min() == 0.0
    result = HybridPatientAtlas(atlas_directory=atlas_dir).localize(Volume(data, affine))
    registration = result.metadata["registration"]
    assert registration["plausibility"]["passed"]
    np.testing.assert_allclose(
        registration["transform"]["scale_singular_values"], (0.85, 0.88, 0.9), atol=0.03)
    # An already stripped brain passes through the mask unchanged.
    assert registration["preparation"]["mask_fraction_of_soft_tissue"] > 0.97
    assert registration["overlap"]["dice"] > 0.93
    truth = _true_labels(labels, atlas_affine, world, affine, shape)
    assert set(np.unique(result.labels)) == {0, *HIJDRA_LABELS}
    assert _foreground_dice(result.labels, truth) > 0.93


def test_registration_is_identical_across_runs_and_thread_counts(head_atlas) -> None:
    atlas_dir, template, atlas_affine, _ = head_atlas
    head, head_affine = _raw_head(template, atlas_affine)
    data, affine, _ = _scan(head, head_affine, shape=(192, 192, 30), spacing=(0.9, 0.9, 5.0),
                            pitch=15.0, scale=(1.04, 0.97, 1.0))
    localizer = HybridPatientAtlas(atlas_directory=atlas_dir)
    previous = sitk.ProcessObject.GetGlobalDefaultNumberOfThreads()
    outcomes = []
    try:
        for threads in (previous, previous, 1, 3):
            sitk.ProcessObject.SetGlobalDefaultNumberOfThreads(threads)
            result = localizer.localize(Volume(data, affine))
            # The caller's thread setting is restored after the registration.
            assert sitk.ProcessObject.GetGlobalDefaultNumberOfThreads() == threads
            registration = result.metadata["registration"]
            assert registration["threads"] == 1
            outcomes.append((
                json.dumps(registration["transform"]), json.dumps(registration["stage_metrics"]),
                json.dumps(registration["initialisation"]), registration["overlap"]["dice"],
                hashlib.sha256(np.ascontiguousarray(result.labels).tobytes()).hexdigest(),
            ))
    finally:
        sitk.ProcessObject.SetGlobalDefaultNumberOfThreads(previous)
    assert all(outcome == outcomes[0] for outcome in outcomes[1:])  # bit-identical


def test_plausibility_report_names_each_measured_violation() -> None:
    accepted = plausibility_report((0.9, 1.0, 1.1), 0.99, 20.0, 0.92)
    assert accepted["passed"] and accepted["reasons"] == []
    assert accepted["bounds"] == {
        "scale_singular_value_range": [2.0 / 3.0, 1.5],
        "maximum_rotation_degrees": 60.0,
        "minimum_overlap_dice": 0.8,
    }
    squashed = plausibility_report((1.0, 0.46, 0.9), 0.414, 10.0, 0.9)
    assert not squashed["passed"]
    assert squashed["reasons"] == [
        "scale singular values (0.460, 0.900, 1.000) leave the plausible range [0.667, 1.500]"
    ]
    several = plausibility_report((1.0, 1.0, 1.6), -1.6, 75.0, 0.31)
    assert [reason.split(" (")[0].split(" of ")[0].split(" with ")[0] for reason in several["reasons"]] == [
        "the transform mirrors or collapses the anatomy",
        "scale singular values",
        "rotation",
        "warped template brain overlaps the intracranial mask",
    ]
    assert "75.0 degrees exceeds 60 degrees" in several["reasons"][2]
    assert "Dice 0.310, below 0.8" in several["reasons"][3]
    # Exactly on a bound is still plausible.
    assert plausibility_report((2.0 / 3.0, 1.0, 1.5), 1.0, 60.0, 0.8)["passed"]
    assert not plausibility_report((1.0, 1.0, 1.0), 1.0, 0.0, 0.79)["passed"]


@pytest.mark.parametrize("factor, reason", [
    (0.5, "scale singular values ("),               # the optimiser finds the factor 2
    (0.4, "warped template brain overlaps"),        # it stops short of the factor 2.5
])
def test_head_squashed_by_a_wrong_slice_spacing_is_rejected_with_the_measurement(
        head_atlas, factor, reason) -> None:
    """A header that understates the slice spacing stores a whole head in a
    stack half its height or less. No plausible transform fits it."""
    atlas_dir, template, atlas_affine, _ = head_atlas
    head, head_affine = _raw_head(template, atlas_affine)
    data, affine, _ = _scan(head, head_affine, shape=(192, 192, 30), spacing=(0.9, 0.9, 5.0))
    wrong = affine.copy()
    wrong[:3, 2] *= factor  # e.g. the header claims 2 mm slices for a 5 mm stack
    with pytest.raises(RegistrationRejected) as raised:
        HybridPatientAtlas(atlas_directory=atlas_dir).localize(Volume(data, wrong))
    error = raised.value
    assert isinstance(error, ValueError)
    message = str(error)
    assert message.startswith("registration rejected as anatomically implausible: ")
    assert "intracranial mask of the scan:" in message and " mL spanning " in message
    plausibility = error.diagnostics["plausibility"]
    assert not plausibility["passed"] and plausibility["reasons"]
    assert all(text in message for text in plausibility["reasons"])
    assert any(text.startswith(reason) for text in plausibility["reasons"])
    measured = error.diagnostics["transform"]["scale_singular_values"]
    if reason.startswith("scale"):
        assert max(measured) == pytest.approx(1.0 / factor, rel=0.1)
        assert f"{max(measured):.3f}" in message
    else:
        assert f"Dice {error.diagnostics['overlap']['dice']:.3f}, below 0.8" in message
    # The record of the rejected attempt is complete and plain JSON.
    assert error.transform is not None
    for key in ("preparation", "initialisation", "stage_metrics", "transform", "overlap",
                "threads", "plausibility"):
        assert key in error.diagnostics
    json.dumps(error.diagnostics)


def test_atlas_metadata_identifies_files_without_their_location(head_atlas) -> None:
    atlas_dir, template, atlas_affine, _ = head_atlas
    shifted = atlas_affine.copy()
    shifted[:3, 3] += (4.0, -6.0, 2.0)
    for scan_affine in (atlas_affine, shifted):  # identical-grid shortcut and registration
        result = HybridPatientAtlas(atlas_directory=atlas_dir).localize(
            Volume(template, scan_affine))
        for key, name in (("template", "template_2mm.nii.gz"), ("atlas", "hijdra_regions_2mm.nii.gz")):
            assert result.metadata[key] == {
                "file": name,
                "sha256": hashlib.sha256((atlas_dir / name).read_bytes()).hexdigest(),
            }
        text = json.dumps(result.metadata)
        assert str(atlas_dir) not in text and str(atlas_dir.resolve()) not in text
        assert str(atlas_dir.parent.name) not in text
    assert result.metadata["registration"]["stages"] == ("rigid", "affine")


def test_identical_grid_shortcut_is_kept(head_atlas) -> None:
    atlas_dir, template, atlas_affine, labels = head_atlas
    result = HybridPatientAtlas(atlas_directory=atlas_dir).localize(Volume(template, atlas_affine))
    assert result.metadata["registration"] == {
        "metric": None, "iterations": 0, "stop_condition": "identical physical grids",
    }
    np.testing.assert_array_equal(result.labels, labels)


def test_patient_ventricles_relabel_only_near_the_registered_ventricles(
        head_atlas, monkeypatch) -> None:
    atlas_dir, template, atlas_affine, labels = head_atlas
    ventricles = np.isin(labels, localization.VENTRICLE_LABEL_IDS)
    distance = distance_transform_edt(~ventricles, sampling=TEMPLATE_SPACING)
    cisterns = (labels > 0) & ~ventricles
    limit = localization.VENTRICLE_REFINEMENT_MAX_DISTANCE_MM
    assert limit == 20.0
    near = cisterns & (distance > 0) & (distance <= 6.0)
    far = cisterns & (distance > limit + 2.0)
    far_background = (labels == 0) & (distance > limit + 2.0)
    assert near.sum() > 50 and far.sum() > 50 and far_background.sum() > 50
    segmentation = np.zeros(labels.shape, dtype=np.uint8)
    segmentation[ventricles] = 3
    segmentation[near] = 3              # an enlarged ventricle reaching into a cistern
    segmentation[far] = 2               # "intraventricular blood" far from any ventricle
    segmentation[far_background] = 3
    result = HybridPatientAtlas(atlas_directory=atlas_dir).localize(
        Volume(template, atlas_affine), segmentation)
    refined = result.labels
    # Near the registered ventricles the model outline wins.
    assert np.isin(refined[near], localization.VENTRICLE_LABEL_IDS).all()
    np.testing.assert_array_equal(refined[ventricles], labels[ventricles])
    # Beyond the stated distance nothing is relabelled.
    np.testing.assert_array_equal(refined[far], labels[far])
    assert not refined[far_background].any()
    record = result.metadata["registration"]["ventricle_refinement"]
    assert record == {
        "maximum_distance_mm": 20.0,
        "patient_ventricle_voxels": int(np.count_nonzero(segmentation)),
        "assigned_voxels": int(ventricles.sum() + near.sum()),
        "unassigned_beyond_distance_voxels": int(far.sum() + far_background.sum()),
        "cistern_territory_voxels_reassigned": int(near.sum()),
        "cistern_territory_voxels_kept_beyond_distance": int(far.sum()),
        "cistern_territory": {
            HIJDRA_LABELS[region_id]: {
                "registered_voxels": int(np.count_nonzero(labels == region_id)),
                "reassigned_to_ventricle_voxels": int(
                    np.count_nonzero(near & (labels == region_id))),
            }
            for region_id in HIJDRA_LABELS
            if region_id not in localization.VENTRICLE_LABEL_IDS and (labels == region_id).any()
        },
        "assigned_voxels_per_region": {
            HIJDRA_LABELS[region_id]: int(np.count_nonzero(refined == region_id))
            for region_id in localization.VENTRICLE_LABEL_IDS
        },
    }
    assert result.metadata["registration"]["patient_ventricle_voxels"] == int(
        np.count_nonzero(segmentation))
    availability = result.metadata["region_availability"]
    assert all(availability[HIJDRA_LABELS[region_id]]["source"] == "patient_ventricle"
               for region_id in localization.VENTRICLE_LABEL_IDS)


def test_cistern_wholly_inside_the_segmented_ventricle_says_so(head_atlas) -> None:
    """A cistern whose whole registered territory is segmented as ventricle is
    unavailable for that stated reason, not reported as outside the scan."""
    atlas_dir, template, atlas_affine, labels = head_atlas
    ventricles = np.isin(labels, localization.VENTRICLE_LABEL_IDS)
    distance = distance_transform_edt(~ventricles, sampling=TEMPLATE_SPACING)
    cistern_ids = [region_id for region_id in HIJDRA_LABELS
                   if region_id not in localization.VENTRICLE_LABEL_IDS
                   and (labels == region_id).any()]
    # The cistern closest to the ventricles, taken over completely.
    target = min(cistern_ids, key=lambda region_id: distance[labels == region_id].max())
    assert distance[labels == target].max() <= localization.VENTRICLE_REFINEMENT_MAX_DISTANCE_MM
    segmentation = np.zeros(labels.shape, dtype=np.uint8)
    segmentation[ventricles] = 3
    segmentation[labels == target] = 3
    result = HybridPatientAtlas(atlas_directory=atlas_dir).localize(
        Volume(template, atlas_affine), segmentation)
    name = HIJDRA_LABELS[target]
    entry = result.metadata["region_availability"][name]
    assert not entry["present"] and entry["voxels"] == 0
    assert entry["reason"] == localization.REASON_OCCUPIED_BY_VENTRICLE
    record = result.metadata["registration"]["ventricle_refinement"]["cistern_territory"][name]
    assert record["reassigned_to_ventricle_voxels"] == record["registered_voxels"] > 0
    others = [HIJDRA_LABELS[region_id] for region_id in cistern_ids if region_id != target]
    assert all(result.metadata["region_availability"][other]["present"] for other in others)


def test_ventricle_evidence_far_from_a_misplaced_atlas_leaves_the_registered_territory(
        head_atlas) -> None:
    """All segmented ventricle voxels lie beyond the distance limit: no
    ventricle region is deleted and no cistern is overwritten."""
    atlas_dir, template, atlas_affine, labels = head_atlas
    ventricles = np.isin(labels, localization.VENTRICLE_LABEL_IDS)
    distance = distance_transform_edt(~ventricles, sampling=TEMPLATE_SPACING)
    far = distance > localization.VENTRICLE_REFINEMENT_MAX_DISTANCE_MM + 2.0
    segmentation = np.where(far & (template > 0), 3, 0).astype(np.uint8)
    assert np.count_nonzero(segmentation) > 1000
    result = HybridPatientAtlas(atlas_directory=atlas_dir).localize(
        Volume(template, atlas_affine), segmentation)
    np.testing.assert_array_equal(result.labels, labels)
    record = result.metadata["registration"]["ventricle_refinement"]
    assert record["assigned_voxels"] == 0
    assert record["unassigned_beyond_distance_voxels"] == int(np.count_nonzero(segmentation))
    availability = result.metadata["region_availability"]
    assert all(availability[HIJDRA_LABELS[region_id]]["source"] == "atlas_fallback"
               and availability[HIJDRA_LABELS[region_id]]["present"]
               for region_id in localization.VENTRICLE_LABEL_IDS)
