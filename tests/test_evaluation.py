import numpy as np
import pytest

from autohijdra.annotation import BlindedAnnotation, BlindedAnnotationSet
from autohijdra.domain import Region
from autohijdra.evaluation import (
    evaluate_binary_segmentation,
    evaluate_predictions,
    fit_occupancy_cutpoints,
    patient_group_split,
)


def test_blinded_annotation_contract_and_duplicate_rejection() -> None:
    annotation = BlindedAnnotation(
        case_id="case",
        reader_id="reader",
        region=Region.THIRD_VENTRICLE,
        grade=2,
    )
    with pytest.raises(ValueError):
        BlindedAnnotationSet(annotations=(annotation, annotation))


def test_patient_split_is_stable_and_grouped() -> None:
    first = patient_group_split(["p1", "p2", "p1"])
    second = patient_group_split(["p1", "p2"])
    assert first["p1"] == second["p1"]


def test_development_cutpoints_and_abstention_metrics() -> None:
    values = np.array([0.0, 0.01, 0.1, 0.2, 0.4, 0.5, 0.8, 0.9])
    grades = np.array([0, 0, 1, 1, 2, 2, 3, 3])
    model = fit_occupancy_cutpoints(values, grades)
    assert model.predict(np.array([0.0, 0.15, 0.45, 0.95])).tolist() == [0, 1, 2, 3]
    metrics = evaluate_predictions(np.array([0, 1, 2]), np.array([0, np.nan, 3]))
    assert metrics["coverage"] == pytest.approx(2 / 3)
    assert metrics["mae"] == pytest.approx(0.5)


def test_binary_segmentation_metrics_handle_empty_and_nonempty_masks() -> None:
    empty = np.zeros((2, 2, 2), dtype=bool)
    assert evaluate_binary_segmentation(empty, empty)["dice"] == 1.0
    reference = empty.copy()
    prediction = empty.copy()
    reference[0, 0, 0] = True
    prediction[0, 0, 0] = True
    prediction[1, 1, 1] = True
    metrics = evaluate_binary_segmentation(reference, prediction, voxel_volume_ml=0.5)
    assert metrics["dice"] == pytest.approx(2 / 3)
    assert metrics["precision"] == 0.5
    assert metrics["recall"] == 1.0
    assert metrics["reference_volume_ml"] == 0.5
    assert metrics["prediction_volume_ml"] == 1.0
    assert metrics["absolute_volume_error_ml"] == 0.5
