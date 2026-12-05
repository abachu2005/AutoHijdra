"""Input check: a CT must plausibly be stored in Hounsfield units."""

import numpy as np

from autohijdra.qc import ct_intensity_qc
from autohijdra.qc.checks import CASE_SCOPE, CT_SCALE_MAXIMUM_HU, MAX_FRACTION_ABOVE_CT_SCALE


def head(shape=(40, 40, 20)):
    """Air, a skull shell and brain, in Hounsfield units."""
    data = np.full(shape, -1024.0)
    data[5:35, 5:35, 2:18] = 1200.0
    data[8:32, 8:32, 4:16] = 35.0
    return data


def test_hounsfield_head_ct_passes():
    check = ct_intensity_qc(head())
    assert check.passed and check.scope == CASE_SCOPE and check.name == "ct_intensity_domain"
    assert check.details["fraction_above_ct_scale"] == 0
    assert check.details["minimum"] == -1024 and check.details["maximum"] == 1200


def test_padding_below_air_and_brain_extracted_input_pass():
    padded = head()
    padded[:2] = -3024.0                      # scanner padding value
    assert ct_intensity_qc(padded).passed
    stripped = np.zeros((40, 40, 20))         # brain-extracted: no air, no bone
    stripped[8:32, 8:32, 4:16] = 35.0
    assert ct_intensity_qc(stripped).passed


def test_metal_or_extended_scale_in_few_voxels_passes():
    data = head()
    data[20:22, 20:22, 10] = 31651.0          # as measured in public scans
    check = ct_intensity_qc(data)
    assert check.passed and 0 < check.details["fraction_above_ct_scale"] < 0.001


def test_wrapped_unsigned_export_fails_with_a_specific_reason():
    """Pattern measured in one public scan: values 0-4095 with a quarter of the
    volume at or above 3096."""
    data = head() + 1024.0                    # stored without its intercept
    data[data == 0] = 4095.0                  # air wrapped to the top of the range
    check = ct_intensity_qc(data)
    assert not check.passed and check.scope == CASE_SCOPE
    assert check.details["fraction_above_ct_scale"] > MAX_FRACTION_ABOVE_CT_SCALE
    assert "not in Hounsfield units" in check.message
    assert f"{CT_SCALE_MAXIMUM_HU:.0f} HU" in check.message and "rescale" in check.message


def test_bound_is_inclusive_and_empty_or_nonfinite_input_fails():
    data = np.zeros(100)
    data[:5] = 4000.0
    assert ct_intensity_qc(data).passed       # exactly 5 percent
    data[5] = 4000.0
    assert not ct_intensity_qc(data).passed
    assert not ct_intensity_qc(np.array([])).passed
    assert not ct_intensity_qc(np.array([0.0, np.nan])).passed


def test_export_without_its_intercept_fails_on_the_central_median():
    """Air at 0 and brain near 1060: nothing wraps, but soft tissue is not at 0-100."""
    check = ct_intensity_qc(head() + 1024.0)
    assert not check.passed
    assert check.details["fraction_above_ct_scale"] == 0
    assert check.details["central_third_median"] == 1059
    assert "median of the central third" in check.message and "rescale" in check.message


def test_pipeline_refuses_a_non_hounsfield_ct_before_localization(tmp_path):
    import pytest

    from autohijdra.pipeline import run_segmented_case
    from autohijdra.runtime import FailureCode, PipelineFailure
    from autohijdra.segmentation import SegmentationResult
    from autohijdra.volume import Volume

    image = Volume(head() + 1024.0, np.eye(4))
    labels = np.zeros(image.shape, dtype=np.int16)
    segmentation = SegmentationResult(
        labels, np.eye(4), "test", {"available_labels": [0, 1], "foreground_labels": [1]})
    with pytest.raises(PipelineFailure) as captured:
        # No atlas is configured: the input check must fire before it is needed.
        run_segmented_case(image, segmentation, case_id="offset", dependencies={},
                           atlas_directory=tmp_path / "absent")
    assert captured.value.code is FailureCode.INVALID_INPUT
    assert "not in Hounsfield units" in str(captured.value)
    assert captured.value.details["central_third_median"] == 1059
