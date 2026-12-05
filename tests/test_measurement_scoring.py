import numpy as np

from autohijdra.domain import Region
from autohijdra.measurements import measure_regions
from autohijdra.scoring import ProvisionalHijdraScorer, ScoreStatus


def test_territory_features_and_conservation() -> None:
    labels = np.zeros((4, 4, 4), dtype=int)
    labels[:2] = 1
    labels[2:] = 2
    blood = np.zeros_like(labels, dtype=bool)
    blood[0] = True
    blood[2:, 2:, :2] = True
    measured = measure_regions(blood, labels, np.diag([1.0, 1.0, 2.0, 1.0]))
    assert measured.conserved
    assert measured.territory_fraction[1] == 0.5
    assert measured.territory_fraction[2] == 0.25
    assert measured.slice_count[1] == 4
    assert measured.superior_inferior_extent_mm[1] == 8.0


def test_provisional_hijdra_scorer_prefills_and_abstains() -> None:
    scorer = ProvisionalHijdraScorer()
    proposal = scorer.propose(
        Region.LEFT_AMBIENT_CISTERN,
        territory_fraction=0.2,
        localization_valid=True,
    )
    assert proposal.grade is None
    assert proposal.status is ScoreStatus.ABSTAINED
    categorized = scorer.propose(
        Region.LEFT_AMBIENT_CISTERN,
        territory_fraction=0.2,
        localization_valid=True,
        qualitative_category=1,
    )
    assert categorized.grade == 1
    assert categorized.status is ScoreStatus.UNVALIDATED
    abstention = scorer.propose(
        Region.THIRD_VENTRICLE,
        territory_fraction=0.2,
        localization_valid=False,
    )
    assert abstention.grade is None
    assert abstention.status is ScoreStatus.ABSTAINED


def test_zero_is_reserved_for_absence_and_ventricular_sedimentation_is_supported() -> None:
    scorer = ProvisionalHijdraScorer()
    absent = scorer.propose(
        Region.LEFT_AMBIENT_CISTERN,
        territory_fraction=0.0,
        localization_valid=True,
    )
    sediment = scorer.propose(
        Region.THIRD_VENTRICLE,
        territory_fraction=0.2,
        posterior_fraction=0.8,
        localization_valid=True,
    )
    unsupported = scorer.propose(
        Region.THIRD_VENTRICLE,
        territory_fraction=0.4,
        posterior_fraction=0.5,
        localization_valid=True,
    )
    assert absent.grade == 0
    assert sediment.grade == 1
    assert unsupported.status is ScoreStatus.ABSTAINED


def test_blood_volume_is_the_same_on_a_sheared_grid_and_its_corrected_grid() -> None:
    """A known blob measures the same whether the grid is stored sheared (as
    acquired with gantry tilt) or was corrected to an orthogonal grid first."""
    import pytest

    from autohijdra.geometry import to_working, working_grid

    angle = np.radians(20)
    affine = np.eye(4)
    affine[:3, 0] = (-0.45, 0.0, 0.0)
    affine[:3, 1] = (0.0, 0.45 * np.cos(angle), 0.45 * np.sin(angle))
    affine[:3, 2] = (0.0, 0.0, 3.0)
    shape = (40, 44, 12)
    index = np.indices(shape)
    blob = sum(((index[axis] - shape[axis] / 2) / (shape[axis] / 4)) ** 2 for axis in range(3)) < 1
    labels = np.where(index[0] < 20, 1, 2)
    native = measure_regions(blob, labels, affine)

    # The blob's volume from its physical definition: voxel count times the
    # true voxel volume, which the in-plane/through-plane spacing product
    # (0.45 * 0.45 * 3.0) would overstate by 1 / cos(20 degrees).
    expected_ml = int(blob.sum()) * 0.45 * 0.45 * np.cos(angle) * 3.0 / 1000
    assert native.total_volume_ml == pytest.approx(expected_ml, rel=1e-12)

    grid = working_grid(shape, affine)
    assert grid.mode == "resampled"
    corrected = measure_regions(
        to_working(blob, grid, order=0),
        to_working(labels.astype(np.uint8), grid, order=0),
        grid.working_affine,
    )
    assert corrected.foreground_voxels == native.foreground_voxels == int(blob.sum())
    assert corrected.total_volume_ml == pytest.approx(native.total_volume_ml, rel=1e-12)
    assert corrected.voxel_volume_ml == pytest.approx(native.voxel_volume_ml, rel=1e-12)
    for region_id in (1, 2):
        assert corrected.regional_volume_ml[region_id] == pytest.approx(
            native.regional_volume_ml[region_id], rel=1e-12)
        assert corrected.territory_volume_ml[region_id] == pytest.approx(
            native.territory_volume_ml[region_id], rel=1e-12)
        assert corrected.territory_fraction[region_id] == native.territory_fraction[region_id]
        assert corrected.slice_count[region_id] == native.slice_count[region_id]
    assert native.conserved and corrected.conserved


def test_region_unavailable_reason_is_stated_without_changing_the_rules() -> None:
    from autohijdra.scoring.rules import REGION_UNAVAILABLE_PREFIX

    scorer = ProvisionalHijdraScorer()
    assert scorer.version == "source-linked-hijdra-v2"
    specific = scorer.propose(
        Region.FOURTH_VENTRICLE, territory_fraction=None, localization_valid=False,
        unavailable_reason="Region is absent from the localized anatomy "
                           "(outside the scan field of view).",
    )
    assert specific.grade is None and specific.status is ScoreStatus.ABSTAINED
    assert specific.reason == (
        "Region unavailable: Region is absent from the localized anatomy "
        "(outside the scan field of view)."
    )
    assert specific.reason.startswith(REGION_UNAVAILABLE_PREFIX)
    generic = scorer.propose(
        Region.FOURTH_VENTRICLE, territory_fraction=None, localization_valid=False)
    assert generic.reason == "Localization or measurement QC did not pass."
    # A reason never makes a valid region unavailable, nor an invalid one valid.
    valid = scorer.propose(
        Region.FOURTH_VENTRICLE, territory_fraction=0.0, localization_valid=True,
        unavailable_reason="ignored",
    )
    assert valid.grade == 0 and "unavailable" not in valid.reason


def test_localization_qc_separates_case_and_region_scope() -> None:
    from dataclasses import asdict

    from autohijdra.qc import QCCheck, QCReport, case_checks_passed, localization_qc

    labels = np.zeros((28, 4, 4), dtype=int)
    for region_id in range(1, 15):
        labels[(region_id - 1) * 2:region_id * 2] = region_id
    complete = localization_qc(labels)
    assert complete.passed and complete.case_passed and not complete.failures
    assert complete.region_valid == {region_id: True for region_id in range(1, 15)}
    assert complete.region_reasons == {}
    assert [(check.name, check.scope) for check in complete.checks] == [
        ("three_dimensional", "case"), ("nonnegative_labels", "case"),
        ("no_unexpected_labels", "case"), ("expected_regions_present", "region"),
        ("region_volume_bounds", "region"),
    ]

    missing = labels.copy()
    missing[missing == 14] = 0
    report = localization_qc(missing)
    assert not report.passed and report.case_passed
    assert report.region_valid == {region_id: region_id != 14 for region_id in range(1, 15)}
    assert report.region_reasons == {14: "Region is absent from the localized anatomy"}
    assert {check.name for check in report.failures} == {
        "expected_regions_present", "region_volume_bounds"}
    assert all(check.details["invalid_regions"] == [14] for check in report.failures)

    oversized = labels.copy()
    oversized[:8] = 1  # 8 of 28 slabs: above the 20 percent bound
    report = localization_qc(oversized)
    assert report.case_passed
    assert not report.region_valid[1] and not report.region_valid[2]
    assert report.region_reasons[1].startswith("Region territory exceeds the volume bound (0.286")
    assert report.region_reasons[2] == "Region is absent from the localized anatomy"
    assert report.region_valid[5]

    unexpected = labels.copy()
    unexpected[0, 0, 0] = 15
    report = localization_qc(unexpected)
    assert not report.case_passed and not report.passed
    negative = labels.copy()
    negative[0, 0, 0] = -1
    assert not localization_qc(negative).case_passed
    flat = localization_qc(labels[0])
    assert not flat.case_passed and not any(flat.region_valid.values())

    # Serialised checks: a missing scope means case scope (older evidence).
    serialised = [asdict(check) for check in localization_qc(missing).checks]
    assert case_checks_passed(serialised)
    legacy = [{key: value for key, value in check.items() if key != "scope"}
              for check in serialised]
    assert not case_checks_passed(legacy)
    assert case_checks_passed([{"passed": True}]) and not case_checks_passed([{"passed": False}])
    assert QCCheck("anything", True, "message").scope == "case"
    assert not QCReport(()).passed and not QCReport(()).case_passed
