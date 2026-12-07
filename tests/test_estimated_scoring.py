from dataclasses import asdict, replace
import hashlib
import json

import numpy as np
import pytest

from autohijdra.domain import Region
from autohijdra.scoring.estimates import (
    ESTIMATE_VERSION,
    REGION_QC_REASON,
    EstimateConfig,
    estimate_case,
)
from autohijdra.scoring.rules import ProvisionalHijdraScorer
from autohijdra.volume import Volume


def _case():
    # Fourteen well-supported disjoint anatomical proxies on an isotropic grid.
    labels = np.zeros((14 * 12, 12, 24), dtype=np.int16)
    blood = np.zeros_like(labels, dtype=bool)
    for index in range(14):
        labels[index * 12 : (index + 1) * 12] = index + 1
        blood[index * 12 + 4 : index * 12 + 6, 4:6, 4:6] = True
    return Volume(np.zeros(labels.shape, dtype=np.float32), np.eye(4)), blood, labels


def _proposals(blood, labels):
    scorer = ProvisionalHijdraScorer()
    return {
        region.value: asdict(scorer.propose(
            region,
            territory_fraction=float(np.count_nonzero(blood & (labels == index)) / np.count_nonzero(labels == index)),
            localization_valid=True,
        ))
        for index, region in enumerate(Region, 1)
    }


def _estimate(image, blood, labels, proposals=None, **kwargs):
    return estimate_case(
        image, blood, labels, _proposals(blood, labels) if proposals is None else proposals,
        localization_valid=True, **kwargs,
    )


def test_complete_deterministic_serializable_and_does_not_mutate_inputs():
    image, blood, labels = _case()
    proposals = _proposals(blood, labels)
    original = (image.data.copy(), image.affine.copy(), blood.copy(), labels.copy(), json.dumps(proposals))
    result = _estimate(image, blood, labels, proposals)
    assert result == _estimate(image, blood, labels, proposals)
    assert json.loads(json.dumps(result, allow_nan=False)) == result
    assert result["version"] == ESTIMATE_VERSION
    assert result["status"] == "research_unvalidated"
    assert len(result["regions"]) == result["estimated_region_count"] == 14
    assert all(value["method"] == "morphology_estimate" for value in result["regions"].values())
    assert result["totals"] == {"cistern": 10, "ventricle": 8, "total": 18}
    assert "UNCALIBRATED" in " ".join(result["limitations"])
    for before, after in zip(original[:4], (image.data, image.affine, blood, labels)):
        np.testing.assert_array_equal(before, after)
    assert original[4] == json.dumps(proposals)


def test_strict_category_and_sedimentation_preserved_with_disagreement_flag():
    image, blood, labels = _case()
    proposals = _proposals(blood, labels)
    scorer = ProvisionalHijdraScorer()
    region = Region.LEFT_AMBIENT_CISTERN
    proposals[region.value] = asdict(scorer.propose(
        region, territory_fraction=0.1, localization_valid=True, qualitative_category=3,
    ))
    ventricle = Region.THIRD_VENTRICLE
    proposals[ventricle.value] = asdict(scorer.propose(
        ventricle, territory_fraction=0.1, localization_valid=True, posterior_fraction=0.8,
    ))
    result = _estimate(image, blood, labels, proposals)
    assert result["regions"][region.value]["grade"] == 3
    assert result["regions"][region.value]["method"] == "strict_preserved"
    assert result["regions"][region.value]["features"]["strict_morphology_disagreement"]
    assert result["regions"][ventricle.value]["grade"] == 1
    assert result["estimated_region_count"] == 12


def test_strict_zeros_require_observed_absence_and_valid_anatomy():
    image, blood, labels = _case()
    blood[:] = False
    proposals = _proposals(blood, labels)
    result = _estimate(image, blood, labels, proposals)
    assert result["totals"] == {"cistern": 0, "ventricle": 0, "total": 0}
    assert result["estimated_region_count"] == 0
    assert all(value["method"] == "strict_preserved" for value in result["regions"].values())
    blood[0, 0, 0] = True
    result = _estimate(image, blood, labels, proposals)
    assert result["regions"][Region.INTERHEMISPHERIC_FISSURE.value]["grade"] is None
    assert result["totals"]["total"] is None


def test_no_zero_fallback_for_qualitative_abstention_with_empty_mask():
    image, blood, labels = _case()
    proposals = _proposals(blood, labels)
    blood[:] = False
    result = _estimate(image, blood, labels, proposals)
    assert all(value["grade"] is None for value in result["regions"].values())
    assert result["estimated_region_count"] == 0


@pytest.mark.parametrize("strict_grade", [0, 3])
def test_global_qc_overrides_even_valid_strict_grade(strict_grade):
    image, blood, labels = _case()
    if strict_grade == 0:
        blood[:] = False
    proposals = _proposals(blood, labels)
    region = Region.INTERHEMISPHERIC_FISSURE
    proposals[region.value] = asdict(ProvisionalHijdraScorer().propose(
        region, territory_fraction=0 if strict_grade == 0 else 0.1,
        qualitative_category=strict_grade, localization_valid=True,
    ))
    result = estimate_case(image, blood, labels, proposals, localization_valid=False)
    assert all(value["grade"] is None for value in result["regions"].values())
    assert result["totals"] == {"cistern": None, "ventricle": None, "total": None}


@pytest.mark.parametrize("change", [
    {"status": "abstained", "reason": "Localization or measurement QC did not pass."},
    {"status": "abstained", "reason": "Territory burden is missing or non-finite."},
    {"status": "abstained", "reason": "Territory burden is outside the valid range."},
    {"status": "abstained", "reason": "unknown qualitative category"},
    {"ruleset_version": "future-v3"},
    {"region": "third_ventricle"},
    {"grade": True, "status": "unvalidated"},
    {"grade": float("nan"), "status": "unvalidated"},
    {"grade": 4, "status": "unvalidated"},
    {"grade": 1, "status": "unvalidated", "reason": "Localization or measurement QC did not pass."},
    {"grade": 1, "status": "unvalidated", "reason": "Posterior ventricular sedimentation with less than 25% filling."},
])
def test_only_known_qualitative_abstentions_are_eligible(change):
    image, blood, labels = _case()
    proposals = _proposals(blood, labels)
    region = Region.INTERHEMISPHERIC_FISSURE.value
    proposals[region].update(change)
    result = _estimate(image, blood, labels, proposals)
    assert result["regions"][region]["grade"] is None
    assert result["totals"]["cistern"] is None
    assert result["totals"]["ventricle"] == 8
    assert result["totals"]["total"] is None
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize("value", [None, {}, {"grade": 2}, "invalid", []])
def test_missing_or_malformed_strict_proposals(value):
    image, blood, labels = _case()
    proposals = _proposals(blood, labels)
    region = Region.INTERHEMISPHERIC_FISSURE.value
    proposals[region] = value
    assert _estimate(image, blood, labels, proposals)["regions"][region]["grade"] is None
    proposals.pop(region)
    assert _estimate(image, blood, labels, proposals)["regions"][region]["grade"] is None


@pytest.mark.parametrize("remaining_voxels", [0, 1, 8])
def test_missing_small_anatomy_blocks_strict_and_leaves_totals_incomplete(remaining_voxels):
    image, blood, labels = _case()
    blood[:] = False
    proposals = _proposals(blood, labels)
    labels[labels == 14] = 0
    labels[-1, 0, :remaining_voxels] = 14
    result = _estimate(image, blood, labels, proposals)
    assert result["regions"][Region.FOURTH_VENTRICLE.value]["grade"] is None
    assert result["totals"] == {"cistern": 0, "ventricle": None, "total": None}


@pytest.mark.parametrize("invalid", [
    "blood_shape", "territory_shape", "blood_float", "labels_float",
    "labels_nan", "labels_negative", "labels_unknown", "image_nan",
    "image_inf", "affine_nan", "affine_singular", "affine_projective",
])
def test_invalid_input_geometry_is_globally_unavailable(invalid):
    image, blood, labels = _case()
    proposals = _proposals(blood, labels)
    if invalid == "blood_shape":
        blood = blood[:-1]
    elif invalid == "territory_shape":
        labels = labels[:-1]
    elif invalid == "blood_float":
        blood = blood.astype(float)
    elif invalid in {"labels_float", "labels_nan"}:
        labels = labels.astype(float)
        if invalid == "labels_nan":
            labels[0, 0, 0] = np.nan
    elif invalid == "labels_negative":
        labels[0, 0, 0] = -1
    elif invalid == "labels_unknown":
        labels[0, 0, 0] = 15
    elif invalid in {"image_nan", "image_inf"}:
        image.data[0, 0, 0] = np.nan if invalid == "image_nan" else np.inf
    elif invalid == "affine_nan":
        image.affine[0, 0] = np.nan
    elif invalid == "affine_singular":
        image.affine[0, 0] = 0
    elif invalid == "affine_projective":
        image.affine[3, 0] = 0.1
    result = _estimate(image, blood, labels, proposals)
    assert all(value["grade"] is None for value in result["regions"].values())
    assert result["estimated_region_count"] == 0
    assert result["totals"]["total"] is None
    json.dumps(result, allow_nan=False)


def test_version_reflects_the_geometry_contract():
    assert ESTIMATE_VERSION == "hybrid-estimated-hijdra-research-v2"


def test_axis_aligned_geometry_block_and_limitation_text():
    image, blood, labels = _case()
    result = _estimate(image, blood, labels)
    assert result["geometry"] == {
        "grid_kind": "axis_aligned", "mode": "identity", "shear_angle_degrees": 0.0,
        "slice_axis": 2, "working_shape": [168, 12, 24],
        "working_spacing_mm": [1.0, 1.0, 1.0], "label_interpolation_order": 0,
    }
    limitations = " ".join(result["limitations"])
    assert "axis-aligned geometry is required" not in limitations
    assert "resampled by nearest neighbour onto an orthogonal working grid" in limitations


@pytest.mark.parametrize("degrees", [30.0, 40.0, 44.999, 45.001, 50.0, -44.999, -45.001])
def test_oblique_orthogonal_grid_is_estimated_like_its_axis_aligned_twin(degrees):
    """Rotating an orthogonal grid changes no voxel-space morphology."""
    image, blood, labels = _case()
    expected = _estimate(image, blood, labels)
    angle = np.radians(degrees)
    affine = np.eye(4)
    affine[:2, :2] = [[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]]
    result = _estimate(Volume(image.data, affine), blood, labels)
    assert result["geometry"]["grid_kind"] == "oblique"
    assert result["geometry"]["mode"] == "identity"
    assert result["geometry"]["slice_axis"] == 2
    assert result["totals"] == expected["totals"] == {"cistern": 10, "ventricle": 8, "total": 18}
    for name, slot in expected["regions"].items():
        assert result["regions"][name]["grade"] == slot["grade"]
        assert result["regions"][name]["method"] == slot["method"]
        for key, value in slot["features"].items():
            if isinstance(value, float):
                assert result["regions"][name]["features"][key] == pytest.approx(value)
            elif key != "blood_bbox_spans_mm":
                assert result["regions"][name]["features"][key] == value
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize("plane", [(0, 1), (0, 2), (1, 2)])
@pytest.mark.parametrize("representation", ["equal", "trigonometric", "ulp_below", "ulp_above", "float32"])
@pytest.mark.parametrize("permuted_flipped", [False, True])
def test_exact_45_degree_orientation_ties_always_abstain(
        plane, representation, permuted_flipped):
    """Both possible rounding directions, equal cosines and stored float32
    affines must yield one decision, including SI ties and reordered axes."""
    image, blood, labels = _case()
    cosine = float(np.sqrt(0.5))
    sine = cosine
    if representation == "trigonometric":
        cosine, sine = float(np.cos(np.pi / 4)), float(np.sin(np.pi / 4))
    elif representation == "ulp_below":
        sine = float(np.nextafter(cosine, 0.0))
    elif representation == "ulp_above":
        sine = float(np.nextafter(cosine, 1.0))
    elif representation == "float32":
        cosine = sine = float(np.float32(cosine))
    affine = np.eye(4)
    affine[np.ix_(plane, plane)] = [[cosine, -sine], [sine, cosine]]
    if permuted_flipped:
        affine[:3, :3] = affine[:3, [2, 0, 1]] * [-0.7, 1.2, -2.0]
    result = _estimate(Volume(image.data, affine), blood, labels)
    assert result["geometry"]["grid_kind"] == "oblique"
    assert result["geometry"]["slice_axis"] is None
    reasons = {slot["reason"] for slot in result["regions"].values()}
    assert reasons == {
        "Grid is too oblique to identify a slice axis: voxel-axis dominant world "
        "directions are tied within 1e-12 (direction cosines; "
        "largest angle from a world axis: 45.0 degrees)."
    }
    assert all(slot["grade"] is None and slot["method"] == "unavailable"
               for slot in result["regions"].values())
    assert result["estimated_region_count"] == 0
    assert result["totals"] == {"cistern": None, "ventricle": None, "total": None}
    assert result == _estimate(Volume(image.data, affine), blood, labels)
    json.dumps(result, allow_nan=False)


def test_sheared_grid_is_estimated_on_an_orthogonal_working_grid():
    """The affine that used to make all 14 regions unavailable."""
    image, blood, labels = _case()
    expected = _estimate(image, blood, labels)
    image.affine[0, 1] = 0.2
    result = _estimate(image, blood, labels)
    assert result["geometry"]["grid_kind"] == "sheared"
    assert result["geometry"]["mode"] == "resampled"
    assert result["geometry"]["shear_angle_degrees"] == pytest.approx(
        np.degrees(np.arctan(0.2)), abs=1e-6)
    assert result["geometry"]["working_spacing_mm"] == pytest.approx([1.0, 1.0, 1.0])
    assert all(slot["grade"] is not None for slot in result["regions"].values())
    assert result["totals"] == expected["totals"]
    assert result["estimated_region_count"] == 14
    assert result == _estimate(image, blood, labels)
    json.dumps(result, allow_nan=False)


def test_gantry_tilt_storage_gives_the_estimate_of_the_untilted_object():
    """The same physical blood and territories, stored either on an orthogonal
    grid or as tilted (sheared) slices, yield identical features and grades."""
    shape, shift = (56, 40, 24), 1  # each slice is displaced one voxel along y
    labels = np.zeros(shape, dtype=np.int16)
    blood = np.zeros(shape, dtype=bool)
    for index in range(14):
        labels[index * 4:(index + 1) * 4, 2:14] = index + 1
        blood[index * 4 + 1:index * 4 + 3, 5:9, 6:14] = True
    orthogonal = np.diag([0.6, 0.5, 2.0, 1.0])

    # Tilted storage: slice k holds the object displaced by shift * k voxels.
    tilted_shape = (shape[0], shape[1] - shift * (shape[2] - 1), shape[2])
    tilted_labels = np.zeros(tilted_shape, dtype=np.int16)
    tilted_blood = np.zeros(tilted_shape, dtype=bool)
    for index in range(shape[2]):
        window = slice(shift * index, shift * index + tilted_shape[1])
        tilted_labels[:, :, index] = labels[:, window, index]
        tilted_blood[:, :, index] = blood[:, window, index]
    sheared = orthogonal.copy()
    sheared[:3, 2] = (0.0, shift * 0.5, 2.0)
    # Only the part of the object inside the tilted field of view is compared.
    visible = np.zeros(shape, dtype=bool)
    for index in range(shape[2]):
        visible[:, shift * index:shift * index + tilted_shape[1], index] = True
    cropped_labels = np.where(visible, labels, 0).astype(np.int16)
    cropped_blood = blood & visible
    proposals = _proposals(cropped_blood, cropped_labels)
    expected = _estimate(
        Volume(np.zeros(shape, dtype=np.float32), orthogonal), cropped_blood, cropped_labels,
        proposals,
    )
    result = _estimate(
        Volume(np.zeros(tilted_shape, dtype=np.float32), sheared), tilted_blood, tilted_labels,
        proposals,
    )
    assert result["geometry"]["mode"] == "resampled"
    assert result["geometry"]["grid_kind"] == "sheared"
    assert result["geometry"]["working_shape"] == list(shape)
    assert result["geometry"]["working_spacing_mm"] == pytest.approx([0.6, 0.5, 2.0])
    assert result["totals"] == expected["totals"]
    assert result["totals"]["total"] is not None
    assert expected["estimated_region_count"] == result["estimated_region_count"] == 14
    assert result["regions"] == expected["regions"]


def test_grid_too_oblique_for_a_slice_axis_is_unavailable_with_the_angle():
    from scipy.spatial.transform import Rotation

    image, blood, labels = _case()
    # 60 degrees about the x+z diagonal: voxel axes 0 and 1 both point mostly
    # along world x, so no voxel axis can be named the slice axis.
    affine = np.eye(4)
    affine[:3, :3] = Rotation.from_rotvec(
        np.radians(60) * np.array([1.0, 0.0, 1.0]) / np.sqrt(2)).as_matrix()
    result = _estimate(Volume(image.data, affine), blood, labels)
    reasons = {slot["reason"] for slot in result["regions"].values()}
    assert len(reasons) == 1
    reason = reasons.pop()
    assert reason.startswith("Grid is too oblique to identify a slice axis")
    assert "52.2 degrees" in reason
    assert all(slot["grade"] is None for slot in result["regions"].values())
    assert result["totals"] == {"cistern": None, "ventricle": None, "total": None}
    assert result["geometry"]["grid_kind"] == "oblique"
    assert result["geometry"]["slice_axis"] is None
    json.dumps(result, allow_nan=False)


def test_region_validity_withdraws_single_regions_with_their_reason():
    image, blood, labels = _case()
    proposals = _proposals(blood, labels)
    complete = _estimate(image, blood, labels, proposals)
    fourth = Region.FOURTH_VENTRICLE.value
    reason = "Region unavailable: outside the scan field of view (coverage 0.00)."
    result = _estimate(
        image, blood, labels, proposals,
        region_valid={region.value: region.value != fourth for region in Region},
        region_reasons={fourth: reason},
    )
    assert result["regions"][fourth] == {
        "grade": None, "method": "unavailable", "reason": reason, "features": {},
    }
    for name, slot in complete["regions"].items():
        if name != fourth:
            assert result["regions"][name] == slot
    assert result["totals"] == {"cistern": 10, "ventricle": None, "total": None}
    assert result["estimated_region_count"] == 13
    # Without a specific reason the generic regional one is used; a missing or
    # true entry leaves the region available.
    generic = _estimate(image, blood, labels, proposals, region_valid={fourth: False})
    assert generic["regions"][fourth]["reason"] == REGION_QC_REASON
    assert REGION_QC_REASON == "Localization QC did not pass for this region."
    assert _estimate(image, blood, labels, proposals, region_valid={fourth: True}) == complete
    assert _estimate(image, blood, labels, proposals, region_valid={}) == complete
    # The case-level gate still overrides every region.
    failed = estimate_case(
        image, blood, labels, proposals, localization_valid=False,
        region_valid={region.value: True for region in Region},
    )
    assert all(slot["grade"] is None for slot in failed["regions"].values())


def test_permuted_flipped_anisotropic_geometry_uses_physical_slice_axis():
    image, blood, labels = _case()
    image.affine[:3, :3] = np.diag([0.7, 1.2, 2.0])
    original = _estimate(image, blood, labels)
    order = (2, 0, 1)
    affine = image.affine.copy()
    affine[:3, :3] = image.affine[:3, list(order)]
    affine[:3, 0] *= -1
    affine[:3, 3] += image.affine[:3, 2] * (image.shape[2] - 1)
    permuted = _estimate(
        Volume(image.data.transpose(order)[::-1], affine),
        blood.transpose(order)[::-1], labels.transpose(order)[::-1],
    )
    assert permuted["totals"] == original["totals"]
    for region in original["regions"]:
        first = original["regions"][region]["features"]
        second = permuted["regions"][region]["features"]
        for key in first.keys() - {"blood_bbox_spans_mm"}:
            if isinstance(first[key], float):
                assert second[key] == pytest.approx(first[key])
            else:
                assert second[key] == first[key]
        assert sorted(first["blood_bbox_spans_mm"]) == sorted(second["blood_bbox_spans_mm"])


def test_nested_synthetic_blood_is_monotonic_and_reaches_three():
    image, blood, labels = _case()
    proposals = _proposals(blood, labels)
    observed = []
    for width, depth in ((1, 1), (4, 8), (10, 24)):
        blood[:] = False
        for index in range(14):
            blood[index * 12 : index * 12 + width, :width, :depth] = True
        result = _estimate(image, blood, labels, proposals)
        observed.append([slot["grade"] for slot in result["regions"].values()])
    assert observed[0][:10] == [1] * 10
    assert observed[1][:10] == [2] * 10
    assert observed[2] == [3] * 14
    assert np.all(np.diff(np.array(observed), axis=0) >= 0)


def test_thickness_uses_padded_blood_roi_and_not_territory_occupancy():
    image, blood, labels = _case()
    result = _estimate(image, blood, labels)
    features = result["regions"][Region.INTERHEMISPHERIC_FISSURE.value]["features"]
    assert features["max_blood_thickness_proxy_mm"] == 2.0
    assert features["blood_bbox_extent_mm"] == 2.0
    assert features["peak_blood_slice_area_mm2"] == 4.0
    assert features["territory_proxy_slice_coverage"] == 2 / 24
    assert not any("occupancy" in key or "filling" in key for key in features)


def test_threshold_sensitivity_is_reported():
    image, blood, labels = _case()
    result = _estimate(image, blood, labels, config=EstimateConfig(thickness_grade2_mm=2.0))
    features = result["regions"][Region.INTERHEMISPHERIC_FISSURE.value]["features"]
    assert features["threshold_sensitive"]
    assert features["sensitivity_grade_range"] == [1, 2]


def test_allocation_bound_and_roi_cropped_edt(monkeypatch):
    import autohijdra.scoring.estimates as module

    image, blood, labels = _case()
    calls = []
    edt = module.distance_transform_edt

    def recorded(array, **kwargs):
        calls.append(array.shape)
        return edt(array, **kwargs)

    monkeypatch.setattr(module, "distance_transform_edt", recorded)
    _estimate(image, blood, labels)
    assert calls == [(4, 4, 4)] * 14
    calls.clear()
    result = _estimate(image, blood, labels, config=EstimateConfig(max_roi_voxels=20))
    assert calls == []
    assert all(value["grade"] is None for value in result["regions"].values())


@pytest.mark.parametrize("kwargs", [
    {"thickness_grade2_mm": float("nan")}, {"extent_grade2_mm": float("inf")},
    {"sensitivity_fraction": 0}, {"sensitivity_fraction": 1},
    {"min_region_voxels": 0}, {"min_region_voxels": 2.0},
    {"min_region_voxels": True}, {"max_roi_voxels": 1},
    {"slice_coverage_grade3": 1.1}, {"slice_coverage_grade2": 0.6},
    {"peak_slice_area_grade2_mm2": 30}, {"extent_grade2_mm": 20},
    {"thickness_grade2_mm": -1}, {"thickness_grade2_mm": True},
    {"min_region_volume_ml": "small"},
])
def test_config_validation(kwargs):
    with pytest.raises(ValueError):
        EstimateConfig(**kwargs)


def test_configuration_hash_is_canonical_versioned_and_sensitive_to_changes():
    config = EstimateConfig()
    same = EstimateConfig(thickness_grade2_mm=3)
    assert same.config_hash == config.config_hash
    expected = hashlib.sha256(json.dumps(
        {"version": ESTIMATE_VERSION, "config": asdict(config)},
        sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode()).hexdigest()
    assert config.config_hash == expected
    assert len(expected) == 64
    assert replace(config, thickness_grade2_mm=3.1).config_hash != expected
    image, blood, labels = _case()
    result = _estimate(image, blood, labels, config=config)
    assert result["config_hash"] == expected
    assert result["config"] == asdict(config)
    with pytest.raises(TypeError):
        _estimate(image, blood, labels, config={})


def test_json_roundtripped_strict_proposals_are_supported():
    image, blood, labels = _case()
    proposals = _proposals(blood, labels)
    assert _estimate(image, blood, labels, proposals) == _estimate(
        image, blood, labels, json.loads(json.dumps(proposals)),
    )


def test_random_nested_blood_keeps_grades_monotonic_on_fixed_anatomy():
    image, blood, labels = _case()
    proposals = _proposals(blood, labels)
    ordering = np.random.default_rng(12345).random(blood.shape)
    previous = np.zeros(14, dtype=int)
    for fraction in (0.001, 0.01, 0.1, 0.5, 1.0):
        blood |= ordering < fraction
        result = _estimate(image, blood, labels, proposals)
        grades = np.array([slot["grade"] for slot in result["regions"].values()])
        assert np.all(grades >= previous)
        previous = grades


def test_nonfinite_derived_anatomy_volume_is_unavailable_without_nan_json():
    image, blood, labels = _case()
    # Finite axis lengths and voxel volume can still overflow regional volume.
    image.affine[:3, :3] = np.diag([1e102, 1e102, 1e104])
    result = _estimate(image, blood, labels)
    assert all(slot["grade"] is None for slot in result["regions"].values())
    json.dumps(result, allow_nan=False)
