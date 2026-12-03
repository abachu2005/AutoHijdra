import pytest
from pydantic import ValidationError

from autohijdra.domain import GradeStatus, HijdraScore, Region, RegionGrade


def test_complete_score_totals() -> None:
    score = HijdraScore(
        grades=tuple(
            RegionGrade(region=region, status=GradeStatus.AUTOMATED, automated_grade=3)
            for region in Region
        )
    )
    assert score.complete
    assert (score.cistern_total, score.ventricle_total, score.total) == (30, 12, 42)


def test_missing_is_not_zero() -> None:
    score = HijdraScore.empty()
    assert not score.complete
    assert score.cistern_total is None
    assert score.ventricle_total is None
    assert score.total is None


def test_regions_are_exact_and_status_is_coherent() -> None:
    with pytest.raises(ValidationError):
        HijdraScore(grades=())
    with pytest.raises(ValidationError):
        RegionGrade(region=Region.THIRD_VENTRICLE, status=GradeStatus.REVIEWED)
