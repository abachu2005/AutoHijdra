from dataclasses import dataclass

import numpy as np
import pytest

from autohijdra.anatomy import SyntheticAtlas, apply_nearest_transform, assign_regions
from autohijdra.measurements import measure_regions, voxel_volume_ml
from autohijdra.qc import perturbation_stability
from autohijdra.runtime import PipelineFailure, cache_key
from autohijdra.scoring import Rule, RuleScorer, ScoreStatus
from autohijdra.segmentation import ImportedMaskBackend


@dataclass
class Volume:
    data: np.ndarray
    affine: np.ndarray


def test_imported_mask_requires_exact_grid() -> None:
    image = Volume(np.zeros((2, 2, 2)), np.eye(4))
    mask = Volume(np.ones((2, 2, 2)), np.eye(4))
    result = ImportedMaskBackend().segment(image, mask)
    assert result.mask.dtype == np.bool_
    assert result.metadata["grid_displacement_mm"] == 0
    assert result.metadata["grid_tolerance_mm"] == pytest.approx(0.01)
    # A float-rounding difference (far below 1 percent of a voxel) is the same
    # grid; a physical offset is not, and nothing is ever resampled.
    rounded = np.eye(4)
    rounded[0, 3] = 1e-12
    same = ImportedMaskBackend().segment(image, Volume(mask.data, rounded))
    assert same.metadata["grid_displacement_mm"] == pytest.approx(1e-12)
    np.testing.assert_array_equal(same.affine, image.affine)
    np.testing.assert_array_equal(same.labels, result.labels)
    moved = np.eye(4)
    moved[0, 3] = 0.5
    with pytest.raises(PipelineFailure) as error:
        ImportedMaskBackend().segment(image, Volume(mask.data, moved))
    assert "corner displacement 0.5 mm exceeds tolerance 0.01 mm" in str(error.value)
    assert error.value.details["grid_displacement_mm"] == pytest.approx(0.5)
    just_outside = np.eye(4)
    just_outside[0, 3] = 0.011
    with pytest.raises(PipelineFailure):
        ImportedMaskBackend().segment(image, Volume(mask.data, just_outside))
    with pytest.raises(PipelineFailure, match="shape"):
        ImportedMaskBackend().segment(image, Volume(np.ones((2, 2, 3)), np.eye(4)))


def test_multiclass_mask_preserves_labels_and_declares_blood() -> None:
    image = Volume(np.zeros((2, 2, 2)), np.eye(4))
    labels = np.zeros((2, 2, 2), dtype=np.uint8)
    labels[0, 0, 0] = 1  # SAH
    labels[0, 0, 1] = 2  # IVH
    labels[1, 1, 1] = 3  # normal ventricle, not blood
    result = ImportedMaskBackend().segment(
        image,
        Volume(labels, np.eye(4)),
        foreground_labels=(1, 2),
    )
    assert set(np.unique(result.labels)) == {0, 1, 2, 3}
    assert np.count_nonzero(result.mask) == 2
    assert not result.mask[1, 1, 1]


def test_native_volume_assignment_and_conservation() -> None:
    foreground = np.ones((2, 2, 2), dtype=bool)
    left = np.zeros_like(foreground)
    left[0] = True
    right = np.zeros_like(foreground)
    right[1] = True
    assignment = assign_regions(foreground, {1: left, 2: right})
    affine = np.diag([2.0, 3.0, 4.0, 1.0])
    measurements = measure_regions(foreground, assignment.labels, affine)
    assert assignment.passes_qc
    assert voxel_volume_ml(affine) == pytest.approx(0.024)
    assert measurements.total_volume_ml == pytest.approx(0.192)
    assert sum(measurements.regional_volume_ml.values()) == pytest.approx(measurements.total_volume_ml)
    assert measurements.conserved


def test_overlap_is_reported_but_ownership_is_exclusive() -> None:
    foreground = np.ones((2, 1, 1), dtype=bool)
    both = np.ones_like(foreground)
    second = np.zeros_like(foreground)
    second[1] = True
    assignment = assign_regions(foreground, {1: both, 2: second}, precedence=(2, 1))
    assert assignment.overlap_voxels == 1
    assert assignment.labels[:, 0, 0].tolist() == [1, 2]
    assert not assignment.passes_qc


def test_synthetic_atlas_and_nearest_identity() -> None:
    volume = Volume(np.zeros((4, 2, 2)), np.eye(4))
    localized = SyntheticAtlas(axis=0, region_count=2).localize(volume)
    assert localized.provisional
    assert np.array_equal(
        apply_nearest_transform(localized.labels, np.eye(4), localized.labels.shape, np.eye(4)),
        localized.labels,
    )


def test_rule_scorer_is_unvalidated_and_abstains() -> None:
    scorer = RuleScorer(
        [
            Rule("burden", 0, 1, 0, "synthetic low band"),
            Rule("burden", 1, None, 1, "synthetic high band"),
        ]
    )
    assert scorer.score({"burden": 2}).status == ScoreStatus.UNVALIDATED
    abstention = scorer.score({})
    assert abstention.status == ScoreStatus.ABSTAINED
    assert abstention.total is None


def test_cache_key_is_order_independent() -> None:
    first = cache_key(input_digest="a", backend="b", model_digest="c", config={"x": 1, "y": 2})
    second = cache_key(input_digest="a", backend="b", model_digest="c", config={"y": 2, "x": 1})
    assert first == second


def test_label_swap_fails_perturbation_stability() -> None:
    reference = np.array([[[1]], [[2]]])
    swapped = np.array([[[2]], [[1]]])
    result = perturbation_stability(reference, swapped)
    assert not result.passed
    assert result.details["minimum_dice"] == 0
