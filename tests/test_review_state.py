import json
from dataclasses import FrozenInstanceError

import pytest

from autohijdra.application import CaseStore
from autohijdra.domain import GradeStatus, HijdraScore, Region, RegionGrade
from autohijdra.review import ReviewSession, ReviewStatus


def proposals(default: int | None = 0, **updates: int | None) -> dict[str, int | None]:
    result = {region.value: default for region in Region}
    result.update(updates)
    return result


def test_proposal_is_distinct_from_reviewed_grade() -> None:
    region_id = Region.INTERHEMISPHERIC_FISSURE.value
    session = ReviewSession.from_proposals(proposals(**{region_id: 2}), {"model": "one"})
    assert session.regions[region_id].proposed_grade == 2
    assert session.regions[region_id].reviewed_grade is None
    session.accept(region_id)
    assert session.regions[region_id].reviewed_grade == 2


def test_override_markers_and_undo_redo() -> None:
    first = Region.INTERHEMISPHERIC_FISSURE.value
    second = Region.THIRD_VENTRICLE.value
    session = ReviewSession.from_proposals(proposals(**{first: 1, second: None}), "fingerprint")
    session.override(first, 3)
    session.mark_ungradable(second)
    for region_id in set(session.regions) - {first, second}:
        session.accept(region_id)
    assert session.is_complete
    assert session.undo()
    assert not session.is_complete
    assert session.redo()
    assert session.is_complete
    with pytest.raises(ValueError):
        session.override(first, 4)


def test_finalize_snapshot_is_immutable_and_stales() -> None:
    session = ReviewSession.from_proposals(proposals(1), {"model": "one"})
    for region_id in session.regions:
        session.accept(region_id)
    revision = session.finalize()
    first = Region.INTERHEMISPHERIC_FISSURE.value
    session.override(first, 3)
    assert revision.regions[0].reviewed_grade == 1
    with pytest.raises(FrozenInstanceError):
        revision.regions[0].reviewed_grade = 3
    assert not session.approval_valid
    session.finalize()
    assert session.approval_valid
    assert session.update_dependencies({"model": "two"})
    assert not session.approval_valid
    assert not session.is_complete
    with pytest.raises(ValueError, match="stale"):
        session.finalize()
    assert len(session.revisions) == 2


def test_dependency_change_requires_every_region_to_be_reviewed_again() -> None:
    session = ReviewSession.from_proposals(proposals(1), {"model": "one"})
    for region_id in session.regions:
        session.accept(region_id)
    first_revision = session.finalize()
    assert session.update_dependencies({"model": "two"})
    region_ids = list(session.regions)
    for region_id in region_ids[:-1]:
        session.accept(region_id)
    assert not session.is_complete
    with pytest.raises(ValueError, match=region_ids[-1]):
        session.finalize()
    session.accept(region_ids[-1])
    second_revision = session.finalize()
    assert first_revision.revision_hash == second_revision.previous_revision_hash


def test_round_trip_rejects_tampered_revision_and_region_identity() -> None:
    session = ReviewSession.from_proposals(proposals(1), {"model": "one"})
    for region_id in session.regions:
        session.accept(region_id)
    session.finalize()
    payload = session.to_dict()
    reopened = ReviewSession.from_dict(payload)
    assert reopened.revisions[0].revision_hash == session.revisions[0].revision_hash

    tampered = json.loads(json.dumps(payload))
    tampered["revisions"][0]["regions"][0]["reviewed_grade"] = 3
    with pytest.raises(ValueError, match="hash"):
        ReviewSession.from_dict(tampered)

    mismatched = json.loads(json.dumps(payload))
    key = Region.INTERHEMISPHERIC_FISSURE.value
    mismatched["regions"][key]["region_id"] = Region.THIRD_VENTRICLE.value
    with pytest.raises(ValueError, match="embedded"):
        ReviewSession.from_dict(mismatched)


def test_audit_is_append_only_through_undo() -> None:
    session = ReviewSession.from_proposals(proposals(0), "x")
    session.accept(Region.INTERHEMISPHERIC_FISSURE.value)
    length = len(session.audit)
    session.undo()
    assert len(session.audit) == length + 1
    assert session.audit[-1].action == "undo"


def test_atomic_save_and_reopen(tmp_path) -> None:
    first = Region.INTERHEMISPHERIC_FISSURE.value
    session = ReviewSession.from_proposals(proposals(**{first: 2}), "x", case_id="case-1")
    session.accept(first)
    store = CaseStore(tmp_path)
    path = store.save("case-1", session.to_dict())
    reopened = ReviewSession.from_dict(store.load("case-1"))
    assert reopened.regions[first].reviewed_grade == 2
    assert json.loads(path.read_text())["case_id"] == "case-1"
    assert not list(tmp_path.glob("*.tmp"))


def test_adapts_domain_hijdra_score() -> None:
    score = HijdraScore(
        grades=tuple(
            RegionGrade(region=region, status=GradeStatus.AUTOMATED, automated_grade=1)
            for region in HijdraScore.REQUIRED_REGIONS
        )
    )
    session = ReviewSession.from_proposals(score, {"model": "test"})
    assert len(session.regions) == 14
    assert all(region.proposed_grade == 1 for region in session.regions.values())
