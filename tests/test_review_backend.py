import csv
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from autohijdra.application import CREATE_ONLY, CaseConflictError, CaseStore
from autohijdra.domain import Region
from autohijdra.export import export_bundle, export_review_bundle, verify_bundle
from autohijdra.review import ArtifactIntegrityError, ReviewSession


def session(grade=1, **kwargs):
    return ReviewSession.from_proposals(
        {region.value: grade for region in Region}, "dependency", **kwargs
    )


def accept_all(review):
    for region in review.regions:
        review.accept(region)


def test_approval_requires_exact_working_snapshot():
    review = session()
    accept_all(review)
    review.finalize()
    payload = review.to_dict()
    key = next(iter(payload["regions"]))
    payload["regions"][key]["note"] = "changed after approval"
    with pytest.raises(ValueError, match="latest finalized"):
        ReviewSession.from_dict(payload)


def test_finalizing_unchanged_review_is_idempotent():
    review = session()
    accept_all(review)
    first = review.finalize()
    audit_length = len(review.audit)
    assert review.finalize() is first
    assert len(review.audit) == audit_length
    review.override(next(iter(review.regions)), 2)
    review.undo()
    assert review.finalize() is first
    assert len(review.revisions) == 1


def test_metadata_round_trip_and_amendment():
    review = session()
    review.set_review_metadata(reviewer_id="reader-7", notes="private")
    accept_all(review)
    first = review.finalize()
    review.set_review_metadata(
        reviewer_id="reader-8", notes="private amended", amendment_reason="correction"
    )
    assert not review.is_approved
    second = review.finalize()
    reopened = ReviewSession.from_dict(review.to_dict())
    assert reopened.is_approved
    assert second.previous_revision_hash == first.revision_hash
    assert first.reviewer_id == "reader-7"
    assert second.amendment_reason == "correction"


def test_review_clock_counts_only_active_time_and_reopens_paused():
    now = [10.0]
    review = session(clock=lambda: now[0])
    review.resume_review_clock()
    now[0] = 15.0
    review.pause_review_clock()
    now[0] = 100.0
    assert review.review_elapsed_seconds == 5.0
    review.resume_review_clock()
    now[0] = 103.0
    restored = ReviewSession.from_dict(review.to_dict(), clock=lambda: now[0])
    assert restored.review_elapsed_seconds == 8.0
    assert not restored.review_clock_running
    now[0] = 999.0
    assert restored.review_elapsed_seconds == 8.0
    accept_all(restored)
    revision = restored.finalize()
    assert revision.active_review_seconds == 8.0


@pytest.mark.parametrize("grade,expected", [(0, (0, 0, 0)), (3, (30, 12, 42))])
def test_reviewed_total_ranges(grade, expected):
    review = session(grade)
    assert list(review.reviewed_totals.values()) == [None, None, None]
    accept_all(review)
    assert tuple(review.reviewed_totals.values()) == expected
    review.update_dependencies("new")
    assert list(review.reviewed_totals.values()) == [None, None, None]
    assert not review.undo()


def test_unknown_review_complete_but_not_numeric():
    review = session()
    accept_all(review)
    review.mark_unknown(Region.THIRD_VENTRICLE.value)
    assert review.is_complete
    assert review.reviewed_totals == {"cistern": 10, "ventricle": None, "total": None}
    review.finalize()


def test_selected_revision_never_uses_draft_or_newer_metadata(tmp_path):
    review = session()
    review.set_artifact_metadata({"input_hashes": {"ct": "old"}, "models": [{"version": "1"}]})
    review.set_review_metadata(reviewer_id="reader", notes="do not disclose")
    accept_all(review)
    first = review.finalize()
    review.set_artifact_metadata({"input_hashes": {"ct": "new"}, "models": [{"version": "2"}]})
    accept_all(review)
    review.override(next(iter(review.regions)), 3)
    review.finalize()
    review.override(next(iter(review.regions)), 2)
    export_review_bundle(review, tmp_path / "historic", revision_id=first.revision_id)
    payload = json.loads((tmp_path / "historic/review.json").read_text())
    manifest = json.loads((tmp_path / "historic/manifest.json").read_text())
    assert payload["review_state"] == "finalized"
    assert payload["reviewed_totals"]["total"] == 14
    assert manifest["input_hashes"] == {"ct": "old"}
    assert manifest["revision"]["revision_id"] == first.revision_id
    assert "do not disclose" not in (tmp_path / "historic/manifest.json").read_text()
    with (tmp_path / "historic/review.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    assert rows[0]["revision_id"] == first.revision_id
    assert rows[0]["review_state"] == "finalized"
    assert "Review state: finalized" in (tmp_path / "historic/review.html").read_text()
    export_review_bundle(review, tmp_path / "draft")
    draft = json.loads((tmp_path / "draft/review.json").read_text())
    assert draft["review_state"] == "draft"
    assert "revisions" not in draft["data"]
    assert json.loads((tmp_path / "draft/manifest.json").read_text())["revision"] is None


def test_stale_grades_export_null_totals(tmp_path):
    review = session()
    accept_all(review)
    review.finalize()
    review.update_dependencies("changed")
    export_review_bundle(review, tmp_path / "stale")
    payload = json.loads((tmp_path / "stale/review.json").read_text())
    assert payload["reviewed_totals"] == {"cistern": None, "ventricle": None, "total": None}
    with (tmp_path / "stale/review.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    assert all(row["reviewed_grade"] == "" for row in rows)


def test_finalized_export_rejects_unmatched_manifest_metadata(tmp_path):
    review = session()
    accept_all(review)
    revision = review.finalize()
    with pytest.raises(ValueError, match="dependency"):
        export_bundle(review, tmp_path / "out", dependency_fingerprint="wrong")
    with pytest.raises(ValueError, match="input hashes"):
        export_bundle(
            review, tmp_path / "out", dependency_fingerprint=revision.dependency_fingerprint,
            input_hashes={"ct": "not captured"},
        )


def test_artifact_snapshot_is_detached_and_verified(tmp_path):
    source = tmp_path / "ct.bin"
    source.write_bytes(b"original")
    metadata = {"artifacts": {"ct": {
        "path": str(source), "sha256": hashlib.sha256(b"original").hexdigest()
    }}}
    review = session(artifact_metadata=metadata)
    accept_all(review)
    revision = review.finalize()
    revision.artifact_metadata["artifacts"].clear()
    metadata["artifacts"].clear()
    assert "ct" in revision.artifact_metadata["artifacts"]
    export_review_bundle(review, tmp_path / "valid")
    assert str(source) not in (tmp_path / "valid/review.json").read_text()
    source.write_bytes(b"modified")
    with pytest.raises(ArtifactIntegrityError, match="checksum"):
        export_review_bundle(review, tmp_path / "invalid")


def test_manifest_requires_all_expected_artifacts(tmp_path):
    review = session()
    export_review_bundle(review, tmp_path / "out")
    manifest_path = tmp_path / "out/manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["artifacts"] = {}
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="required artifacts"):
        verify_bundle(tmp_path / "out")


def test_concurrent_same_token_writers_have_single_winner(tmp_path):
    store = CaseStore(tmp_path)
    initial = store.save_checked("case", {"value": 0}, expected_token=CREATE_ONLY)
    barrier = Barrier(2)

    def write(value):
        barrier.wait(timeout=5)
        try:
            return store.save_checked("case", {"value": value}, expected_token=initial.token)
        except CaseConflictError:
            return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(write, [1, 2]))
    assert sum(result is not None for result in results) == 1
    winner = next(result for result in results if result is not None)
    assert store.load_versioned("case") == winner


def test_versioned_load_token_is_for_exact_loaded_bytes(tmp_path, monkeypatch):
    store = CaseStore(tmp_path)
    store.save("case", {"value": 1})
    original_read = type(tmp_path).read_bytes

    def read_then_replace(path):
        content = original_read(path)
        store.save("case", {"value": 2})
        return content

    monkeypatch.setattr(type(tmp_path), "read_bytes", read_then_replace)
    loaded = store.load_versioned("case")
    assert loaded.data == {"value": 1}
    with pytest.raises(CaseConflictError):
        store.save_checked("case", {"value": 3}, expected_token=loaded.token)
