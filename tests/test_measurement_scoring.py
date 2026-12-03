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
