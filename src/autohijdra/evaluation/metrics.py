from __future__ import annotations

from typing import Any

import numpy as np
from numpy.typing import NDArray


def evaluate_binary_segmentation(
    reference: NDArray[np.bool_],
    prediction: NDArray[np.bool_],
    *,
    voxel_volume_ml: float = 1.0,
) -> dict[str, Any]:
    """Evaluate compatible binary masks, including explicit empty-mask cases."""
    truth = np.asarray(reference, dtype=bool)
    predicted = np.asarray(prediction, dtype=bool)
    if truth.shape != predicted.shape or truth.ndim != 3:
        raise ValueError("reference and prediction must be matching 3-D masks")
    if not np.isfinite(voxel_volume_ml) or voxel_volume_ml <= 0:
        raise ValueError("voxel_volume_ml must be finite and positive")
    true_positive = int(np.count_nonzero(truth & predicted))
    false_positive = int(np.count_nonzero(~truth & predicted))
    false_negative = int(np.count_nonzero(truth & ~predicted))
    reference_count = true_positive + false_negative
    prediction_count = true_positive + false_positive
    denominator = reference_count + prediction_count
    dice = (
        1.0
        if denominator == 0
        else float(2 * true_positive / denominator)
    )
    precision = (
        1.0 if prediction_count == 0 and reference_count == 0
        else None if prediction_count == 0
        else float(true_positive / prediction_count)
    )
    recall = (
        1.0 if reference_count == 0 and prediction_count == 0
        else None if reference_count == 0
        else float(true_positive / reference_count)
    )
    reference_ml = float(reference_count * voxel_volume_ml)
    prediction_ml = float(prediction_count * voxel_volume_ml)
    signed_error_ml = prediction_ml - reference_ml
    return {
        "voxels": int(truth.size),
        "reference_positive_voxels": reference_count,
        "prediction_positive_voxels": prediction_count,
        "true_positive_voxels": true_positive,
        "false_positive_voxels": false_positive,
        "false_negative_voxels": false_negative,
        "reference_empty": reference_count == 0,
        "prediction_empty": prediction_count == 0,
        "dice": dice,
        "precision": precision,
        "recall": recall,
        "reference_volume_ml": reference_ml,
        "prediction_volume_ml": prediction_ml,
        "signed_volume_error_ml": signed_error_ml,
        "absolute_volume_error_ml": abs(signed_error_ml),
    }


def evaluate_predictions(
    reference: NDArray[np.int_],
    prediction: NDArray[np.float64],
) -> dict[str, Any]:
    """Core ordinal metrics with abstentions represented by NaN."""
    truth = np.asarray(reference, dtype=int)
    predicted = np.asarray(prediction, dtype=float)
    if truth.shape != predicted.shape or truth.ndim != 1:
        raise ValueError("reference and prediction must be matching vectors")
    observed = np.isfinite(predicted)
    if not np.any(observed):
        return {
            "cases": int(truth.size),
            "coverage": 0.0,
            "mae": None,
            "exact_agreement": None,
            "severe_error_rate": None,
        }
    rounded = predicted[observed].astype(int)
    errors = np.abs(rounded - truth[observed])
    return {
        "cases": int(truth.size),
        "coverage": float(observed.mean()),
        "mae": float(errors.mean()),
        "exact_agreement": float((errors == 0).mean()),
        "severe_error_rate": float((errors >= 2).mean()),
    }
