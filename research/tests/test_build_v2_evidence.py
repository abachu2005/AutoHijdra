"""Packaging of the v2 rerun: recomputed counts, cross-checks, public view."""

import hashlib
import json
import sys
import zipfile

import pytest

from research.tools import build_v2_evidence as tool

RUN = "/mnt/autohijdra/artifacts/public-ct-v2-20261204/run-test"
REGIONS = ("left_lateral_sylvian_fissure", "third_ventricle")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def evaluation_record(case_id, dataset, *, failed=None, dice=0.5, missing_region=None,
                      downstream=True):
    record = {
        "case_id": case_id, "dataset_id": dataset, "run_spec_sha256": "s" * 64,
        "status": "failed" if failed else "completed", "runtime_seconds": 100.0,
        "geometry": {"grid": {"grid_kind": "oblique"}, "header_policy": "auto",
                     "header_policy_declared_for": "run",
                     "geometry_normalization": None if failed else {"mode": "identity"},
                     "reference_grid": {"basis": "corner_displacement"}},
        "input_qc": [{"name": "ct_intensity_domain", "passed": not failed}],
        "artifacts": {f"{RUN}/cases/{case_id}/record.json": "0" * 64,
                      f"/mnt/autohijdra/datasets/{case_id}.nii.gz": "1" * 64},
    }
    if failed:
        record.update(failure_detail=failed, segmentation_metrics=None,
                      downstream={"status": "invalidated", "reason": failed})
        return record
    record["segmentation_metrics"] = {"status": "available", "union": {
        "dice": dice, "precision": dice, "recall": dice, "volume_error_ml": 1.0,
        "absolute_volume_error_ml": 1.0, "relative_volume_error": 0.1}}
    if not downstream:
        record["downstream"] = {"status": "not_requested"}
        return record
    regions = {name: ({"grade": None, "method": "unavailable",
                       "reason": "Region localization QC did not pass (outside the field of view)."}
                      if name == missing_region else
                      {"grade": 1, "method": "strict_preserved", "reason": "stated"})
               for name in REGIONS}
    available = sum(row["grade"] is not None for row in regions.values())
    record["downstream"] = {
        "status": "completed",
        "strict": {"complete": False, "available_region_count": 1},
        "estimates": {"complete": available == len(REGIONS), "available_region_count": available,
                      "result": {"version": "estimator-test", "regions": regions}}}
    return record


def cohort_files(directory, records, *, downstream=True, flags=None, geometry=True):
    data = json.dumps(records).encode()
    completed = sum(r["status"] == "completed" for r in records)
    summary = {"denominator": len(records), "attempted": len(records), "completed": completed,
               "failed": len(records) - completed, "records_sha256": sha(data),
               "run_spec_sha256": "s" * 64,
               "estimated_complete": sum(
                   bool((r["downstream"].get("estimates") or {}).get("complete"))
                   for r in records if r["status"] == "completed"),
               "class_confusion_by_dataset": {records[0]["dataset_id"]: {"cases": completed}}}
    spec = {"denominator": len(records), "case_ids": [r["case_id"] for r in records],
            "clinical_validation": False, "reference_masks_used_for_tuning": False,
            "manifest_sha256": "m" * 64, "source_sha256": "c" * 64, "model_sha256": "w" * 64,
            "package_versions": {"numpy": "2"},
            "manifest": {"cases": [
                {"case_id": r["case_id"], "image_sha256": sha(r["case_id"].encode()),
                 **({"flags": flags[r["case_id"]]} if flags and r["case_id"] in flags else {})}
                for r in records]},
            "config": {"route": "nnunet_inference", "benchmark_id": "TEST",
                       "prediction": {"semantics": {"target": "SAH_IVH"}},
                       "downstream": {"enabled": downstream}}}
    if geometry:
        spec["geometry"] = {"header_policy": "auto", "case_header_policies": {}}
    return {f"{directory}/records.json": data,
            f"{directory}/summary.json": json.dumps(summary).encode(),
            f"{directory}/run_spec.json": json.dumps(spec).encode()}


def rio_record(case_id, *, failed=False, missing=False):
    if failed:
        return {"case_id": case_id, "status": "failed", "failure_detail": "Upstream failure"}
    regions = {name: {"grade": None if missing and name == "third_ventricle" else 1,
                      "method": "strict_preserved", "reason": "outside the field of view"}
               for name in REGIONS}
    total = None if missing else 2
    return {"case_id": case_id, "status": "completed",
            "estimates": {"totals": {"total": total}, "regions": regions}}


def rio_files(records):
    downstream = [{"case_id": r["case_id"], "status": r["status"]} for r in records]
    files = {}
    for stage, rows, extra in (
            ("rio-downstream", downstream, {"prediction_exact14_available_cases": 0,
                                            "run_spec_sha256": "r" * 64}),
            ("rio-estimates", records, {
                "completed": sum(r["status"] == "completed" for r in records),
                "complete_estimated_sums": sum(
                    r["status"] == "completed" and r["estimates"]["totals"]["total"] is not None
                    for r in records),
                "available_estimated_regional_grades": 0, "estimator_versions": ["estimator-test"]})):
        data = json.dumps(rows).encode()
        files[f"{stage}/records.json"] = data
        files[f"{stage}/summary.json"] = json.dumps(
            {"denominator": len(rows), "records_sha256": sha(data), **extra}).encode()
    return files


def write_zip(path, files):
    with zipfile.ZipFile(path, "w") as bundle:
        for name, data in files.items():
            bundle.writestr(name, data)
    return path


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(tool, "EXPECTED", {"bhsd": 3, "seg-cq500": 2, "rio-hortega": 2})
    repository = tmp_path / "repository"
    (repository / tool.DECLARATIONS).mkdir(parents=True)
    protocol = repository / tool.PROTOCOL
    protocol.write_text("frozen protocol")
    (repository / tool.DECLARATIONS / "accepted_regressions.json").write_text("{}")
    before = {
        **cohort_files("bhsd-evaluation-corrected", [
            evaluation_record("b1", "bhsd"),
            evaluation_record("b2", "bhsd", failed="conflicting NIfTI qform and sform"),
            evaluation_record("b3", "bhsd", missing_region="third_ventricle")], geometry=False),
        **cohort_files("seg-cq500-evaluation-corrected", [
            evaluation_record("s1", "seg-cq500", downstream=False),
            evaluation_record("s2", "seg-cq500", failed="nnU-Net exited with status 1")],
            downstream=False, geometry=False)}
    rio_before = tmp_path / "rio-before.json"
    rio_before.write_text(json.dumps([rio_record("r1"), rio_record("r2", failed=True)]))
    after = {
        "preparation.json": json.dumps({
            "smoke": False, "run_directory": RUN, "source_archive_sha256": "a" * 64,
            "protocol_sha256": sha(protocol.read_bytes())}).encode(),
        **cohort_files("bhsd-evaluation", [
            evaluation_record("b1", "bhsd"), evaluation_record("b2", "bhsd", dice=0.2),
            evaluation_record("b3", "bhsd")], flags={"b1": ["model_demonstration_scan"]}),
        **cohort_files("seg-cq500-evaluation", [
            evaluation_record("s1", "seg-cq500", downstream=False),
            evaluation_record("s2", "seg-cq500", dice=0.7, downstream=False)], downstream=False),
        **rio_files([rio_record("r1"), rio_record("r2")]),
    }
    return {"tmp": tmp_path, "repository": repository, "after": after,
            "before": write_zip(tmp_path / "before.zip", before), "rio_before": rio_before}


def run(workspace, monkeypatch, *extra):
    results = write_zip(workspace["tmp"] / "results.zip", workspace["after"])
    output = workspace["tmp"] / "evidence"
    monkeypatch.setattr(sys, "argv", [
        "build", "--results", str(results), "--before-archive", str(workspace["before"]),
        "--rio-before", str(workspace["rio_before"]), "--repository",
        str(workspace["repository"]), "--output", str(output), *extra])
    tool.main()
    return output


def test_counts_are_recomputed_per_cohort_and_compared_with_the_earlier_run(
        workspace, monkeypatch, capsys):
    output = run(workspace, monkeypatch)
    summary = json.loads((output / "public_ct_v2_summary.json").read_text())
    assert summary["accounted_cases"] == 7 and summary["unaccepted_regressions"] == 0
    assert summary["cohorts_not_pooled"] is True and summary["clinical_validation"] is False
    bhsd = summary["cohorts"]["bhsd"]
    assert (bhsd["denominator"], bhsd["completed"], bhsd["failed"]) == (3, 3, 0)
    assert bhsd["segmentation"]["all_scored_cases"]["cases_scored"] == 3
    assert bhsd["segmentation"]["all_scored_cases"]["metrics"]["dice"]["mean"] == pytest.approx(0.4)
    without = bhsd["segmentation"]["without_model_demonstration_scans"]
    assert without["excluded_cases"] == ["b1"] and without["cases_scored"] == 2
    assert without["metrics"]["dice"]["mean"] == pytest.approx(0.35)
    assert bhsd["downstream"]["estimate_complete"] == 3
    assert bhsd["downstream"]["regions"]["third_ventricle"] == {
        "available": 3, "unavailable": 0, "methods": {"strict_preserved": 3},
        "unavailable_reasons": {}}
    assert bhsd["geometry"]["header_policy"] == {"auto (declared for the run)": 3}
    compared = bhsd["compared_with_v0_1_1"]
    assert compared["before"]["completed"] == 2 and compared["after"]["completed"] == 3
    assert compared["improved_cases"] == 2 and compared["regressed_cases"] == []
    assert summary["cohorts"]["seg-cq500"]["downstream"] == {"status": "not_requested"}
    rio = summary["cohorts"]["rio-hortega"]
    assert rio["downstream"]["estimate_complete"] == 2 and rio["failed"] == 0
    assert rio["compared_with_v0_1_1"]["transitions"] == {
        "complete estimate -> complete estimate": 1, "failed -> complete estimate": 1}
    printed = json.loads(capsys.readouterr().out)
    assert printed["bhsd"] == {"denominator": 3, "completed": 3, "failed": 0,
                               "estimate_complete": 3}
    record = json.loads((output / tool.RELEASE_RECORD).read_text())
    assert (record["attempted"], record["completed"], record["failed"]) == (7, 7, 0)
    assert record["cohorts"]["bhsd"] == {"denominator": 3, "completed": 3, "failed": 0}
    assert record["status"] == "completed" and record["historical"] is False
    assert record["independent_validation"] is False and record["clinical_validation"] is False
    for name, value in record["evidence_sha256"].items():
        assert hashlib.sha256((output / name).read_bytes()).hexdigest() == value


def test_public_view_keeps_case_ids_and_shortens_only_the_worker_prefixes(
        workspace, monkeypatch):
    output = run(workspace, monkeypatch)
    with zipfile.ZipFile(output / "public_ct_v2_records.zip") as bundle:
        assert bundle.namelist() == ["bhsd-records.json", "rio-hortega-records.json",
                                     "seg-cq500-records.json"]
        records = json.loads(bundle.read("bhsd-records.json"))
        text = "".join(bundle.read(name).decode() for name in bundle.namelist())
    assert [record["case_id"] for record in records] == ["b1", "b2", "b3"]
    assert sorted(records[0]["artifacts"]) == [
        "<run>/cases/b1/record.json", "<worker>/datasets/b1.nii.gz"]
    assert "/mnt/autohijdra" not in text
    transitions = json.loads((output / "public_ct_v2_transitions.json").read_text())
    assert transitions["cohorts"]["bhsd"]["cases"][1]["before"]["reason"] == (
        "conflicting NIfTI qform and sform")
    first = (output / "public_ct_v2_records.zip").read_bytes()
    run(workspace, monkeypatch)
    assert (output / "public_ct_v2_records.zip").read_bytes() == first  # reproducible bytes


@pytest.mark.parametrize("text", [
    "/Users/someone/file.nii.gz", "/home/user/x", "C:\\Users\\x", "/tmp/work/a",
    "https://account.blob.core.windows.net/c/b?sig=abc",
])
def test_other_machine_specific_text_is_refused_not_published(text):
    with pytest.raises(ValueError, match="machine-specific"):
        tool.public_view({"note": text}, RUN)
    with pytest.raises(ValueError, match="machine-specific"):
        tool.public_view({text: 1}, RUN)


def test_regression_fails_the_build_but_still_writes_the_table(workspace, monkeypatch):
    workspace["after"].update(cohort_files("bhsd-evaluation", [
        evaluation_record("b1", "bhsd", failed="refused"), evaluation_record("b2", "bhsd"),
        evaluation_record("b3", "bhsd")]))
    with pytest.raises(SystemExit) as stop:
        run(workspace, monkeypatch)
    assert stop.value.code == 1
    summary = json.loads(
        (workspace["tmp"] / "evidence/public_ct_v2_summary.json").read_text())
    regressed = summary["cohorts"]["bhsd"]["compared_with_v0_1_1"]["regressed_cases"]
    assert [row["case_id"] for row in regressed] == ["b1"]
    assert summary["cohorts"]["bhsd"]["reasons"]["failed_cases"] == {"refused": 1}
    assert summary["cohorts"]["bhsd"]["input_check_refusals"] == 1
    # A rerun with an unaccepted regression gets no release record.
    assert not (workspace["tmp"] / "evidence" / tool.RELEASE_RECORD).exists()


@pytest.mark.parametrize("change, message", [
    (lambda files: files.update({"bhsd-evaluation/records.json": b"[]"}), "checksum"),
    (lambda files: files.pop("rio-estimates/summary.json"), "not terminal"),
    (lambda files: files.update({"cases/b1/prediction.nii.gz": b"pixels"}), "not JSON or CSV"),
    (lambda files: files.update({"preparation.json": json.dumps(
        {"smoke": True, "run_directory": RUN, "protocol_sha256": "x"}).encode()}), "smoke"),
    (lambda files: files.update({"preparation.json": json.dumps(
        {"smoke": False, "run_directory": RUN, "protocol_sha256": "other"}).encode()}),
     "protocol file differs"),
])
def test_incomplete_or_inconsistent_results_are_refused(workspace, monkeypatch, change, message):
    change(workspace["after"])
    with pytest.raises(ValueError, match=message):
        run(workspace, monkeypatch)


def test_wrong_denominator_is_refused(workspace, monkeypatch):
    monkeypatch.setattr(tool, "EXPECTED", {"bhsd": 109, "seg-cq500": 2, "rio-hortega": 2})
    with pytest.raises(ValueError, match="frozen 109"):
        run(workspace, monkeypatch)


def registration_block(scales, dice, passed=True, reasons=(), territory=None):
    block = {"transform": {"scale_singular_values": sorted(scales), "rotation_degrees": 5.0},
             "overlap": {"dice": dice}, "threads": 1,
             "plausibility": {"passed": passed, "reasons": list(reasons)}}
    if territory is not None:
        block["ventricle_refinement"] = {"cistern_territory": {
            name: {"registered_voxels": registered, "reassigned_to_ventricle_voxels": moved}
            for name, (registered, moved) in territory.items()}}
    return block


def test_registration_summary_counts_rejections_and_cistern_reassignment():
    blocks = [
        registration_block((0.9, 1.0, 1.1), 0.95,
                           territory={"interhemispheric_fissure": (100, 80),
                                      "quadrigeminal_cistern": (50, 0)}),
        registration_block((0.8, 1.0, 1.2), 0.90,
                           territory={"interhemispheric_fissure": (100, 100)}),
        registration_block((0.9, 1.0, 1.0), 0.93),       # binary mask: nothing to refine
        registration_block((1.0, 1.1, 1.79), 0.91, passed=False,
                           reasons=["scale singular values (1.0, 1.1, 1.79) outside [0.667, 1.5]"]),
        None,                                             # failed before registration
        {"metric": None, "iterations": 0, "stop_condition": "identical physical grids"},
    ]
    summary = tool.registration_summary(blocks)
    assert (summary["accepted"], summary["rejected"]) == (3, 1)
    assert summary["cases_without_a_registration_record"] == 2
    assert summary["accepted_measurements"]["smallest_scale"]["minimum"] == 0.8
    assert summary["rejected_measurements"]["largest_scale"]["maximum"] == 1.79
    assert sum(summary["rejection_reasons"].values()) == 1
    assert summary["threads"] == [1]
    refinement = summary["ventricle_refinement"]
    assert refinement["cases_refined_from_the_segmentation"] == 2
    fissure = refinement["share_of_cistern_territory_reassigned_to_ventricles"][
        "interhemispheric_fissure"]
    assert fissure["count"] == 2 and fissure["median"] == pytest.approx(0.9)
    assert fissure["cases_above_0.5"] == 2 and fissure["cases_entirely_reassigned"] == 1
    other = refinement["share_of_cistern_territory_reassigned_to_ventricles"][
        "quadrigeminal_cistern"]
    assert other["count"] == 1 and other["maximum"] == 0.0
