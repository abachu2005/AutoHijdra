"""Transition table between two runs of one fixed cohort (synthetic records)."""

import hashlib
import json
import sys

import pytest

from research.tools import compare_public_evaluations as tool


def record(case_id, *, status="completed", dice=0.5, downstream="completed", complete=True,
           reason=None):
    scored = status == "completed"
    estimates = None
    if downstream == "completed":
        regions = {"left_sylvian_fissure": {"grade": 1 if complete else None,
                                           "reason": None if complete else reason}}
        estimates = {"complete": complete, "available_region_count": int(complete),
                     "result": {"regions": regions}}
    block = {"status": downstream if scored else "invalidated"}
    if estimates:
        block["estimates"] = estimates
    if downstream == "failed":
        block["failure_detail"] = reason
    value = {
        "case_id": case_id, "status": status,
        "segmentation_metrics": {"status": "available", "union": {"dice": dice}} if scored else None,
        "downstream": block,
    }
    if not scored:
        value["failure_detail"] = reason
    return value


def write_run(root, records, name="bhsd-evaluation", flags=None):
    directory = root / name
    directory.mkdir(parents=True)
    data = json.dumps(records).encode()
    (directory / "records.json").write_bytes(data)
    (directory / "summary.json").write_text(json.dumps({
        "denominator": len(records), "records_sha256": hashlib.sha256(data).hexdigest(),
        "run_spec_sha256": "0" * 64}))
    (directory / "run_spec.json").write_text(json.dumps({
        "case_ids": [r["case_id"] for r in records],
        "manifest": {"cases": [
            {"case_id": r["case_id"], "image_sha256": "a" * 63 + str(index),
             **({"flags": flags[r["case_id"]]} if flags and r["case_id"] in flags else {})}
            for index, r in enumerate(records)]}}))
    return root


def run(monkeypatch, tmp_path, before, after, *extra):
    output = tmp_path / "transitions.json"
    monkeypatch.setattr(sys, "argv", [
        "compare", "--before-results", str(before), "--after-results", str(after),
        "--skip", "seg-cq500", "--before-label", "old", "--after-label", "new",
        "--output", str(output), *map(str, extra)])
    code = 0
    try:
        tool.main()
    except SystemExit as stop:
        code = stop.code
    return code, json.loads(output.read_text()) if output.exists() else None


def test_fixed_and_unchanged_cases_are_counted_without_regression(tmp_path, monkeypatch):
    before = write_run(tmp_path / "old", [
        record("a"), record("b", status="failed", reason="nnU-Net exited with status 1"),
        record("c", complete=False, reason="Localization QC did not pass."),
        record("d", downstream="failed", reason="registration lost required anatomy: [14]"),
    ])
    after = write_run(tmp_path / "new", [
        record("a"), record("b", dice=0.3), record("c"),
        record("d", complete=False,
               reason="Region localization QC did not pass (outside the field of view)."),
    ], flags={"b": ["demo-scan"]})
    code, result = run(monkeypatch, tmp_path, before, after)
    cohort = result["cohorts"]["bhsd"]
    assert code == 0 and result["unaccepted_regressions"] == 0
    assert cohort["denominator"] == 4 and cohort["same_ct_files_by_sha256"] is True
    assert cohort["before"] == {"completed": 3, "failed": 1, "segmentation_scored": 3,
                                "downstream_completed": 2, "estimate_complete": 1,
                                "estimate_partial": 1}
    assert cohort["after"] == {"completed": 4, "failed": 0, "segmentation_scored": 4,
                               "downstream_completed": 4, "estimate_complete": 3,
                               "estimate_partial": 1}
    assert cohort["transitions"] == {
        "complete estimate -> complete estimate": 1, "failed -> complete estimate": 1,
        "partial estimate -> complete estimate": 1,
        "segmentation only (downstream failed) -> partial estimate": 1}
    assert cohort["improved_cases"] == ["b", "c", "d"]
    assert cohort["reasons_before"] == {
        "nnU-Net exited with status N": 1, "Localization QC did not pass.": 1,
        "registration lost required anatomy: [...]": 1}
    assert cohort["reasons_after"] == {"Region localization QC did not pass (...).": 1}
    assert cohort["cases"][1]["after"]["flags"] == ["demo-scan"]
    assert set(result["cohorts"]) == {"bhsd"}


@pytest.mark.parametrize("after_record, kinds", [
    (record("a", status="failed", reason="refused"),
     ["completed_to_failed", "segmentation_lost", "downstream_lost", "estimate_lost"]),
    (record("a", dice=0.4), ["overlap_changed"]),
    (record("a", downstream="failed", reason="rejected"), ["downstream_lost", "estimate_lost"]),
    (record("a", complete=False, reason="region unavailable"), ["estimate_lost"]),
])
def test_every_kind_of_regression_fails_the_comparison(tmp_path, monkeypatch, after_record, kinds):
    before = write_run(tmp_path / "old", [record("a")])
    after = write_run(tmp_path / "new", [after_record])
    code, result = run(monkeypatch, tmp_path, before, after)
    cohort = result["cohorts"]["bhsd"]
    assert code == 1 and result["unaccepted_regressions"] == 1
    assert cohort["regressed_cases"][0]["regressions"] == kinds
    assert cohort["regressed_cases"][0]["accepted_reason"] is None
    assert {kind for kind, count in cohort["regression_counts"].items() if count} == set(kinds)


def test_accepted_regression_stays_listed_with_its_written_reason(tmp_path, monkeypatch):
    before = write_run(tmp_path / "old", [record("a"), record("b")])
    after = write_run(tmp_path / "new", [
        record("a", status="failed", reason="Intensities are not in Hounsfield units"), record("b")])
    accepted = tmp_path / "accepted.json"
    accepted.write_text(json.dumps({"bhsd:a": "input is refused on purpose"}))
    code, result = run(monkeypatch, tmp_path, before, after, "--accepted-regressions", accepted)
    assert code == 0 and result["unaccepted_regressions"] == 0
    listed = result["cohorts"]["bhsd"]["regressed_cases"]
    assert [row["case_id"] for row in listed] == ["a"]
    assert listed[0]["accepted_reason"] == "input is refused on purpose"
    assert listed[0]["after_reason"] == "Intensities are not in Hounsfield units"

    assert result["accepted_in_advance_not_regressed"] == []

    # Acceptances are written before the run: one whose case did not regress
    # is reported and accepts nothing else.
    accepted.write_text(json.dumps({"bhsd:b": "expected to be refused"}))
    code, result = run(monkeypatch, tmp_path, before, after, "--accepted-regressions", accepted)
    assert code == 1 and result["unaccepted_regressions"] == 1
    assert result["accepted_in_advance_not_regressed"] == ["bhsd:b"]

    # One that names a case outside the compared cohorts is a mistake.
    accepted.write_text(json.dumps({"bhsd:zzz": "typo"}))
    monkeypatch.setattr(sys, "argv", [
        "compare", "--before-results", str(before), "--after-results", str(after),
        "--skip", "seg-cq500", "--before-label", "old", "--after-label", "new",
        "--accepted-regressions", str(accepted), "--output", str(tmp_path / "x.json")])
    with pytest.raises(ValueError, match="were not compared"):
        tool.main()


def test_runs_over_different_files_or_cases_are_refused(tmp_path, monkeypatch):
    before = write_run(tmp_path / "old", [record("a"), record("b")])
    after = write_run(tmp_path / "new", [record("b"), record("a")])
    monkeypatch.setattr(sys, "argv", [
        "compare", "--before-results", str(before), "--after-results", str(after),
        "--skip", "seg-cq500", "--before-label", "old", "--after-label", "new",
        "--output", str(tmp_path / "x.json")])
    with pytest.raises(ValueError, match="same CT files"):
        tool.main()
    (after / "bhsd-evaluation/records.json").write_text("[]")
    with pytest.raises(ValueError, match="checksum"):
        tool.main()


def test_rio_replay_records_are_compared_by_estimated_total(tmp_path, monkeypatch):
    def rio(case_id, total, status="completed"):
        if status != "completed":
            return {"case_id": case_id, "status": status,
                    "failure_detail": "Upstream anatomy/processing failure: lost [1, 2]"}
        grade = 1 if total is not None else None
        return {"case_id": case_id, "status": status, "estimates": {
            "totals": {"total": total},
            "regions": {"third_ventricle": {"grade": grade, "reason": "outside the field of view"}}}}

    old, new = tmp_path / "old.json", tmp_path / "new.json"
    old.write_text(json.dumps([rio("r1", 8), rio("r2", None, "failed"), rio("r3", 5)]))
    new.write_text(json.dumps([rio("r1", 8), rio("r2", 4), rio("r3", None)]))
    before = write_run(tmp_path / "o", [record("a")])
    after = write_run(tmp_path / "n", [record("a")])
    code, result = run(monkeypatch, tmp_path, before, after,
                       "--rio-before", old, "--rio-after", new)
    cohort = result["cohorts"]["rio-hortega"]
    assert code == 1
    assert cohort["before"]["estimate_complete"] == 2 and cohort["after"]["estimate_complete"] == 2
    assert cohort["improved_cases"] == ["r2"]
    assert cohort["regressed_cases"] == [{
        "case_id": "r3", "regressions": ["estimate_lost"], "accepted_reason": None,
        "before_reason": None, "after_reason": "outside the field of view"}]
