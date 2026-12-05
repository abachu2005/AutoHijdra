"""Grid classification, physical grid matching and orthogonal working grids."""

import json

import numpy as np
import pytest

from autohijdra import geometry
from autohijdra.geometry import (
    GRID_MATCH_VOXEL_FRACTION,
    ORTHOGONALITY_ATOL,
    SNAP_VOXEL_FRACTION,
    classify_grid,
    corner_displacement_mm,
    ct_to_working,
    grids_match,
    to_native,
    to_working,
    working_grid,
)
from autohijdra.volume import Volume


def tilted_affine(degrees, *, spacing=(0.45, 0.45, 0.625), stack_axis=2, flip_stack=False,
                  origin=(110.0, -120.0, -40.0)):
    """Gantry tilt as CT stores it: the in-plane anterior-posterior axis leans
    towards the table axis, while slices are stacked straight along the table.
    The two in-plane axes stay orthogonal; only the stacking axis is sheared."""
    angle = np.radians(degrees)
    columns = {
        "x": np.array([-spacing[0], 0.0, 0.0]),
        "y": spacing[1] * np.array([0.0, np.cos(angle), np.sin(angle)]),
        "z": np.array([0.0, 0.0, -spacing[2] if flip_stack else spacing[2]]),
    }
    names = {2: ("x", "y", "z"), 0: ("z", "x", "y"), 1: ("x", "z", "y")}[stack_axis]
    affine = np.eye(4)
    for axis, name in enumerate(names):
        affine[:3, axis] = columns[name]
    affine[:3, 3] = origin
    return affine


def labelled_blob(shape, seed=0):
    """Multi-label ellipsoid plus corner voxels, to exercise every boundary."""
    rng = np.random.default_rng(seed)
    index = np.indices(shape)
    radius = np.sqrt(sum(
        ((index[axis] - shape[axis] / 2) / (shape[axis] / 3)) ** 2 for axis in range(3)
    ))
    labels = np.zeros(shape, dtype=np.uint8)
    labels[radius < 1] = rng.integers(1, 6, size=int((radius < 1).sum()))
    labels[0, 0, 0], labels[-1, -1, -1], labels[0, -1, 0], labels[-1, 0, -1] = 7, 8, 9, 10
    return labels


def dice(first, second):
    first, second = first > 0, second > 0
    return 2 * np.count_nonzero(first & second) / (first.sum() + second.sum())


def test_classification_of_axis_aligned_oblique_and_sheared_grids():
    aligned = classify_grid(np.diag([0.5, -0.5, 2.0, 1.0]))
    assert aligned.kind == "axis_aligned"
    assert aligned.spacing == (0.5, 0.5, 2.0)
    assert aligned.orthogonality_error == aligned.shear_angle_degrees == 0
    assert aligned.axis_alignment_error == 0
    permuted = np.zeros((4, 4))
    permuted[[1, 2, 0, 3], [0, 1, 2, 3]] = (-0.5, 3.0, 0.7, 1.0)
    assert classify_grid(permuted).kind == "axis_aligned"

    angle = np.radians(30)
    rotated = np.eye(4)
    rotated[:2, :2] = [[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]]
    oblique = classify_grid(rotated @ np.diag([0.5, 0.5, 2.0, 1.0]))
    assert oblique.kind == "oblique" and oblique.orthogonal
    assert oblique.orthogonality_error <= ORTHOGONALITY_ATOL
    assert oblique.axis_alignment_error == pytest.approx(0.5)
    assert oblique.spacing == pytest.approx((0.5, 0.5, 2.0))

    sheared = classify_grid(tilted_affine(8))
    assert sheared.kind == "sheared" and not sheared.orthogonal
    assert sheared.shear_angle_degrees == pytest.approx(8.0)
    assert sheared.orthogonality_error == pytest.approx(np.sin(np.radians(8)))
    assert sheared.spacing == pytest.approx((0.45, 0.45, 0.625))
    json.dumps(sheared.as_dict(), allow_nan=False)


def test_reported_seg_cq500_affine_is_sheared_by_eight_degrees():
    affine = np.eye(4)
    affine[:3, :3] = np.array([[-0.4648, 0, 0], [0, 0.4603, 0.0647], [0, 0, 0.6312]]).T
    grid = classify_grid(affine)
    assert grid.kind == "sheared"
    assert grid.shear_angle_degrees == pytest.approx(
        np.degrees(np.arctan2(0.0647, 0.4603)), abs=1e-9)
    assert 7.9 < grid.shear_angle_degrees < 8.1


@pytest.mark.parametrize("affine", [
    np.zeros((4, 4)), np.full((4, 4), np.nan), np.eye(3), np.diag([1.0, 0.0, 1.0, 1.0]),
])
def test_classification_rejects_invalid_affines(affine):
    with pytest.raises(ValueError):
        classify_grid(affine)


def test_corner_displacement_is_the_largest_corner_distance_in_mm():
    shape = (11, 21, 31)
    base = np.diag([0.5, 0.5, 2.0, 1.0])
    assert corner_displacement_mm(shape, base, base) == 0
    shifted = base.copy()
    shifted[:3, 3] = (3.0, 4.0, 0.0)
    assert corner_displacement_mm(shape, base, shifted) == pytest.approx(5.0)
    # A change of slice spacing moves only the far corners: 30 steps * 0.1 mm.
    stretched = base.copy()
    stretched[2, 2] = 2.1
    assert corner_displacement_mm(shape, base, stretched) == pytest.approx(3.0)
    assert corner_displacement_mm((1, 1, 1), base, stretched) == 0


def test_grids_match_uses_a_physical_tolerance_relative_to_voxel_size():
    shape = (512, 512, 40)
    base = tilted_affine(8, spacing=(0.4648, 0.4648, 5.0))
    rounded = base.astype(np.float32).astype(np.float64)
    assert not np.array_equal(rounded, base)
    match = grids_match(shape, base, shape, rounded)
    assert match.matched
    assert match.tolerance_mm == pytest.approx(GRID_MATCH_VOXEL_FRACTION * 0.4648)
    assert 0 < match.displacement_mm < match.tolerance_mm
    shifted = base.copy()
    shifted[0, 3] += 0.5
    miss = grids_match(shape, base, shape, shifted)
    assert not miss.matched
    assert miss.displacement_mm == pytest.approx(0.5)
    assert "exceeds tolerance" in miss.reason
    # The fraction is the only knob: a deliberately loose one accepts the shift.
    assert grids_match(shape, base, shape, shifted, fraction=1.1).matched
    different = grids_match(shape, base, (512, 512, 41), base)
    assert not different.matched and different.displacement_mm is None
    assert "shapes differ" in different.reason
    json.dumps(match.as_dict(), allow_nan=False)


def test_orthogonal_grids_are_identity_working_grids():
    for affine in (np.diag([0.5, 0.5, 2.0, 1.0]), np.diag([-1.0, 1.0, -3.0, 1.0])):
        grid = working_grid((6, 7, 8), affine)
        assert grid.mode == "identity" and not grid.resampled
        assert grid.working_shape == grid.native_shape == (6, 7, 8)
        np.testing.assert_array_equal(grid.working_affine, affine)
        assert grid.working_affine is grid.native_affine
        assert grid.corner_displacement_mm == 0
        labels = labelled_blob((6, 7, 8))
        assert to_working(labels, grid, order=0) is labels
        assert to_native(labels, grid) is labels
        volume = Volume(np.zeros((6, 7, 8), dtype=np.int16), affine)
        assert ct_to_working(volume, grid) is volume
    angle = np.radians(25)
    rotated = np.eye(4)
    rotated[1:3, 1:3] = [[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]]
    oblique = working_grid((6, 7, 8), rotated @ np.diag([0.5, 0.5, 2.0, 1.0]))
    assert oblique.mode == "identity" and oblique.kind == "oblique"


def test_working_grid_keeps_slices_and_replaces_only_the_stacking_axis():
    affine = tilted_affine(8)
    shape = (48, 56, 30)
    grid = working_grid(shape, affine)
    assert grid.mode == "resampled" and grid.kind == "sheared"
    assert grid.shear_angle_degrees == pytest.approx(8.0)
    assert grid.slice_preserving
    assert grid.axis_order[2] == 2  # coarsest axis is the one replaced
    working = grid.working_affine[:3, :3]
    # In-plane axes are untouched; the stacking axis becomes the slice normal.
    np.testing.assert_array_equal(working[:, grid.axis_order[0]],
                                  affine[:3, grid.axis_order[0]])
    np.testing.assert_allclose(working[:, :2], affine[:3, :2], atol=1e-12)
    direction = working / np.linalg.norm(working, axis=0)
    np.testing.assert_allclose(direction.T @ direction, np.eye(3), atol=1e-12)
    assert classify_grid(grid.working_affine).kind in {"oblique", "axis_aligned"}
    assert np.dot(working[:, 2], affine[:3, 2]) > 0
    # Spacing is the native slice step projected on the slice normal.
    assert grid.working_spacing[2] == pytest.approx(0.625 * np.cos(np.radians(8)))
    assert grid.working_spacing[:2] == pytest.approx((0.45, 0.45))
    # Voxel volume, and therefore every measured volume, is unchanged.
    assert abs(np.linalg.det(working)) == pytest.approx(abs(np.linalg.det(affine[:3, :3])))
    # Same number of slices; only the sheared in-plane axis grows to hold them.
    assert grid.working_shape[0] == shape[0] and grid.working_shape[2] == shape[2]
    assert grid.working_shape[1] > shape[1]
    assert grid.corner_displacement_mm > SNAP_VOXEL_FRACTION * 0.45


def test_working_grid_bounding_box_loses_no_native_voxel():
    shape = (12, 14, 9)
    for affine in (tilted_affine(20), tilted_affine(20, flip_stack=True),
                   tilted_affine(8, stack_axis=0), tilted_affine(8, stack_axis=1)):
        grid = working_grid(shape, affine)
        index = np.indices(shape).reshape(3, -1).T
        world = index @ affine[:3, :3].T + affine[:3, 3]
        inverse = np.linalg.inv(grid.working_affine)
        working_index = world @ inverse[:3, :3].T + inverse[:3, 3]
        assert working_index.min() >= -1e-6
        assert np.all(working_index.max(axis=0) <= np.asarray(grid.working_shape) - 1 + 1e-6)
        # Every native voxel occupies its own working voxel.
        full = to_working(np.ones(shape, dtype=np.uint8), grid, order=0)
        assert int(full.sum()) == int(np.prod(shape))


@pytest.mark.parametrize("name,affine,shape", [
    ("tilt 8 degrees", tilted_affine(8), (48, 56, 30)),
    ("tilt 20 degrees", tilted_affine(20), (48, 56, 30)),
    ("tilt 20 degrees, 5 mm slices", tilted_affine(20, spacing=(0.45, 0.45, 5.0)), (48, 56, 12)),
    ("tilt 20 degrees, anisotropic in-plane", tilted_affine(20, spacing=(0.4, 0.7, 3.0)),
     (48, 40, 16)),
    ("stacking axis first", tilted_affine(20, stack_axis=0), (30, 48, 56)),
    ("stacking axis second", tilted_affine(8, stack_axis=1), (48, 30, 56)),
    ("flipped stacking axis", tilted_affine(20, flip_stack=True), (48, 56, 30)),
])
def test_gantry_tilt_label_round_trip_is_exact(name, affine, shape):
    """Guarantee: for a slice-preserving (gantry-tilt) grid every native voxel
    is reproduced exactly by native -> working -> native nearest neighbour."""
    grid = working_grid(shape, affine)
    assert grid.mode == "resampled" and grid.slice_preserving, name
    # Orientation (handedness) is preserved, including negative determinants.
    assert np.sign(np.linalg.det(grid.working_affine[:3, :3])) == np.sign(
        np.linalg.det(affine[:3, :3]))
    labels = labelled_blob(shape)
    working = to_working(labels, grid, order=0)
    assert working.dtype == labels.dtype and working.shape == grid.working_shape
    restored = to_native(working, grid)
    assert restored.dtype == labels.dtype
    np.testing.assert_array_equal(restored, labels)
    assert dice(restored, labels) == 1.0
    # Each label keeps its exact voxel count on the working grid as well.
    np.testing.assert_array_equal(
        np.bincount(working.ravel(), minlength=11)[1:],
        np.bincount(labels.ravel(), minlength=11)[1:],
    )
    # The worst case, where every voxel is a label boundary, is exact too.
    noise = np.random.default_rng(3).integers(0, 6, size=shape).astype(np.int16)
    np.testing.assert_array_equal(to_native(to_working(noise, grid, order=0), grid), noise)
    mask = labels > 0
    restored_mask = to_native(to_working(mask, grid, order=0), grid)
    assert restored_mask.dtype == np.bool_
    np.testing.assert_array_equal(restored_mask, mask)


@pytest.mark.parametrize("voxels_per_slice", [2.0, 0.5, -1.5])
def test_integer_and_half_voxel_slice_shifts_round_trip_exactly(voxels_per_slice):
    affine = np.eye(4)
    affine[:3, 0] = (0.5, 0, 0)
    affine[:3, 1] = (0, 0.5, 0)
    affine[:3, 2] = (0, 0.5 * voxels_per_slice, 2.0)
    shape = (20, 24, 10)
    grid = working_grid(shape, affine)
    assert grid.mode == "resampled"
    assert grid.working_spacing == pytest.approx((0.5, 0.5, 2.0))
    labels = np.random.default_rng(5).integers(0, 4, size=shape).astype(np.uint8)
    working = to_working(labels, grid, order=0)
    np.testing.assert_array_equal(to_native(working, grid), labels)
    if voxels_per_slice == 2.0:
        # An integer shift is a pure index translation of each slice.
        assert grid.working_shape == (20, 24 + 2 * 9, 10)
        for index in range(shape[2]):
            np.testing.assert_array_equal(
                working[:, 2 * index:2 * index + 24, index], labels[:, :, index])


def test_half_voxel_ties_need_the_consistent_rounding(monkeypatch):
    """Documents why the tie nudge exists: without it a half-voxel shift moves
    whole slices by one voxel on the way back."""
    affine = np.eye(4)
    affine[:3, :3] = np.array([[0.5, 0, 0], [0, 0.5, 0], [0, 0.25, 2.0]]).T
    labels = np.random.default_rng(5).integers(0, 4, size=(20, 24, 10)).astype(np.uint8)
    grid = working_grid(labels.shape, affine)
    monkeypatch.setattr(geometry, "NEAREST_TIE_NUDGE_VOXELS", 0.0)
    broken = to_native(to_working(labels, grid, order=0), grid)
    assert np.count_nonzero(broken != labels) > 0


def test_general_shear_round_trip_differs_only_at_boundaries():
    """Guarantee for a grid whose in-plane axes are sheared as well: no longer
    exact, but bounded (measured: Dice 0.9948, 62 of 38400 voxels, equal count)."""
    affine = np.eye(4)
    affine[:3, :3] = np.array([[0.5, 0, 0], [0.185, 0.5, 0], [0.07, 0.33, 2.0]]).T
    shape = (40, 48, 20)
    grid = working_grid(shape, affine)
    assert grid.mode == "resampled" and not grid.slice_preserving
    index = np.indices(shape)
    radius = np.sqrt(sum(
        ((index[axis] - shape[axis] / 2) / (shape[axis] / 3)) ** 2 for axis in range(3)
    ))
    blob = (radius < 1).astype(np.uint8)
    working = to_working(blob, grid, order=0)
    restored = to_native(working, grid)
    assert dice(restored, blob) >= 0.99
    assert abs(int(restored.sum()) - int(blob.sum())) <= 0.01 * int(blob.sum())
    assert abs(int(working.sum()) - int(blob.sum())) <= 0.01 * int(blob.sum())
    assert np.count_nonzero(restored != blob) <= 0.002 * blob.size
    assert dice(restored, blob) == pytest.approx(0.99478, abs=1e-4)


@pytest.mark.parametrize("affine,shape", [
    (tilted_affine(8), (48, 56, 30)),
    (tilted_affine(20, flip_stack=True), (48, 56, 30)),
    (tilted_affine(20, stack_axis=0), (30, 48, 56)),
])
def test_world_position_of_a_voxel_is_preserved(affine, shape):
    grid = working_grid(shape, affine)
    rng = np.random.default_rng(11)
    for _ in range(25):
        marked = tuple(int(rng.integers(0, size)) for size in shape)
        labels = np.zeros(shape, dtype=np.uint8)
        labels[marked] = 1
        working = to_working(labels, grid, order=0)
        found = np.argwhere(working)
        assert len(found) == 1
        before = affine[:3, :3] @ np.asarray(marked) + affine[:3, 3]
        after = grid.working_affine[:3, :3] @ found[0] + grid.working_affine[:3, 3]
        # Same physical point, to within half a working voxel along each axis.
        offset = np.linalg.solve(grid.working_affine[:3, :3], after - before)
        assert np.all(np.abs(offset) <= 0.51)
        back = to_native(working, grid)
        assert tuple(np.argwhere(back)[0]) == marked


def test_tiny_shear_is_snapped_without_resampling():
    affine = np.eye(4)
    affine[:3, 2] = (0.0, 2e-5, 1.0)
    shape = (10, 10, 10)
    grid = working_grid(shape, affine)
    assert grid.kind == "sheared" and grid.mode == "snapped" and not grid.resampled
    assert grid.working_shape == shape
    assert 0 < grid.corner_displacement_mm <= SNAP_VOXEL_FRACTION
    direction = grid.working_affine[:3, :3] / grid.working_spacing
    np.testing.assert_allclose(direction.T @ direction, np.eye(3), atol=1e-15)
    labels = labelled_blob(shape)
    assert to_working(labels, grid, order=0) is labels
    assert to_native(labels, grid) is labels
    volume = Volume(np.zeros(shape, dtype=np.int16), affine)
    staged = ct_to_working(volume, grid)
    assert staged.data is volume.data
    np.testing.assert_array_equal(staged.affine, grid.working_affine)
    # Just beyond the snap fraction the same construction resamples instead.
    affine[:3, 2] = (0.0, 2 * SNAP_VOXEL_FRACTION / 9, 1.0)
    assert working_grid(shape, affine).mode == "resampled"


def test_ct_is_interpolated_linearly_and_padded_with_its_minimum():
    affine = tilted_affine(20, spacing=(1.0, 1.0, 2.0))
    shape = (16, 18, 8)
    data = np.full(shape, 40, dtype=np.int16)
    data[4:12, 5:13, 2:6] = 80
    data[0, 0, 0] = -1024
    grid = working_grid(shape, affine)
    staged = ct_to_working(Volume(data, affine), grid)
    assert staged.shape == grid.working_shape
    np.testing.assert_array_equal(staged.affine, grid.working_affine)
    assert staged.data.dtype == np.float32
    padding = to_working(np.ones(shape, dtype=np.uint8), grid, order=0) == 0
    assert padding.any()
    # Padding and interpolation never invent values outside the CT's range.
    assert float(staged.data.min()) == -1024 and float(staged.data.max()) == 80
    assert np.all(staged.data[padding] <= 40)
    # Linear interpolation of a slice shifted by a fraction blends neighbours.
    assert np.any((staged.data > 40) & (staged.data < 80))
    floating = ct_to_working(Volume(data.astype(np.float64), affine), grid)
    assert floating.data.dtype == np.float64
    np.testing.assert_allclose(floating.data, staged.data, rtol=0, atol=1e-3)


def test_provenance_is_json_serialisable_and_records_the_conversion():
    grid = working_grid((48, 56, 30), tilted_affine(8))
    record = json.loads(json.dumps(grid.provenance(), allow_nan=False))
    assert record["mode"] == "resampled" and record["grid_kind"] == "sheared"
    assert record["shear_angle_degrees"] == pytest.approx(8.0)
    assert record["native_shape"] == [48, 56, 30]
    assert record["working_shape"] == list(grid.working_shape)
    assert record["interpolation"] == {
        "ct_to_working_order": 1, "labels_to_working_order": 0,
        "labels_to_native_order": 0, "ct_padding": "volume minimum", "label_padding": 0,
    }
    assert record["slice_preserving"] and record["resampled"]
    assert np.allclose(record["working_affine"], grid.working_affine, atol=1e-6)
    identity = working_grid((4, 4, 4), np.eye(4)).provenance()
    assert identity["mode"] == "identity" and identity["corner_displacement_mm"] == 0


def test_working_helpers_reject_arrays_on_the_wrong_grid():
    grid = working_grid((8, 9, 6), tilted_affine(20, spacing=(1.0, 1.0, 2.0)))
    with pytest.raises(ValueError, match="native grid"):
        to_working(np.zeros((8, 9, 7), dtype=np.uint8), grid, order=0)
    with pytest.raises(ValueError, match="working grid"):
        to_native(np.zeros((8, 9, 6), dtype=np.uint8), grid)
    with pytest.raises(ValueError, match="nearest-neighbour"):
        to_working(np.zeros((8, 9, 6), dtype=np.uint8), grid, order=3)


def _gantry_tilt(tilt_degrees, pixel=0.5, step=5.0):
    """Tilted slices stacked along the table axis: a sheared, left-handed grid."""
    tilt = np.radians(tilt_degrees)
    affine = np.eye(4)
    affine[:3, 0] = (-pixel, 0.0, 0.0)
    affine[:3, 1] = (0.0, pixel * np.cos(tilt), pixel * np.sin(tilt))
    affine[:3, 2] = (0.0, 0.0, step)
    affine[:3, 3] = (120.0, -130.0, -60.0)
    return affine


@pytest.mark.parametrize("tilt", [3.0, 14.5, 24.0])
def test_quaternion_approximation_is_what_nifti_quaternion_storage_keeps(tilt):
    """Axis lengths and origin are kept; the rotation is the half-angle polar
    factor, which is what the NIfTI reference implementation writes."""
    affine = _gantry_tilt(tilt)
    stored = geometry.quaternion_approximation(affine)
    assert classify_grid(stored).kind == "oblique"
    np.testing.assert_allclose(
        np.linalg.norm(stored[:3, :3], axis=0), np.linalg.norm(affine[:3, :3], axis=0))
    np.testing.assert_array_equal(stored[:3, 3], affine[:3, 3])
    half = np.radians(tilt / 2)
    np.testing.assert_allclose(stored[:3, 1], 0.5 * np.array([0, np.cos(half), np.sin(half)]),
                               atol=1e-12)
    np.testing.assert_allclose(stored[:3, 2], 5.0 * np.array([0, -np.sin(half), np.cos(half)]),
                               atol=1e-12)
    assert np.sign(np.linalg.det(stored[:3, :3])) == np.sign(np.linalg.det(affine[:3, :3]))


def test_mask_saved_through_a_quaternion_matches_its_tilted_image():
    """Seg-CQ500 pattern: same voxel array, the mask header lost the shear."""
    shape = (64, 64, 32)
    image = _gantry_tilt(14.5)
    mask = geometry.quaternion_approximation(image)
    assert geometry.corner_displacement_mm(shape, image, mask) > 10.0
    for first, second in ((image, mask), (mask, image)):
        match = grids_match(shape, first, shape, second)
        assert match.matched and match.basis == geometry.MATCH_QUATERNION
        assert match.displacement_mm > 10.0 and "quaternion" in match.reason
    assert Volume(np.zeros(shape), image).validate_mask(
        Volume(np.zeros(shape, dtype=np.uint8), mask)).basis == geometry.MATCH_QUATERNION


def test_quaternion_rule_does_not_accept_other_orthogonal_or_sheared_grids():
    shape = (64, 64, 32)
    image = _gantry_tilt(14.5)
    stored = geometry.quaternion_approximation(image)
    moved = stored.copy()
    moved[:3, 3] += (0.0, 0.2, 0.0)
    rescaled = stored.copy()
    rescaled[:3, 1] *= 1.02
    untilted = _gantry_tilt(0.0)
    for other in (moved, rescaled, untilted, _gantry_tilt(13.0)):
        match = grids_match(shape, image, shape, other)
        assert not match.matched and match.basis is None
    # Two orthogonal grids are never compared through the quaternion rule.
    assert not grids_match(shape, stored, shape, untilted).matched
    assert grids_match(shape, image, shape, image).basis == geometry.MATCH_CORNER
