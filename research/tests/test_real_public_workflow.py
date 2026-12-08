"""Contract tests; fixtures are synthetic and never real-cohort evidence."""
from copy import deepcopy
import hashlib
import http.client
import io
import json
from pathlib import Path
import runpy
import urllib.error
import zipfile

import numpy as np
import pytest

from research.tools import verify_real_public_workflow as real


class Response(io.BytesIO):
    def __init__(self, data, status=200, headers=None):
        super().__init__(data)
        self.status = status
        self.headers = headers or {}


@pytest.mark.parametrize("cohort", ["bhsd", "seg-cq500"])
def test_each_inference_cohort_exercises_fixed_real_review(tmp_path, monkeypatch, cohort):
    run = tmp_path / "run"
    run.mkdir()
    real.save(run / f"{cohort}-manifest.json", {"cases": [
        {"image": "first.nii.gz", "reference": "first-mask.nii.gz", "header_policy": "sform"},
        {"image": "second.nii.gz", "reference": "second-mask.nii.gz"},
    ]})
    calls = []
    def review(*args, **kwargs):
        calls.append((args, kwargs))
        return {"status": "passed"}
    monkeypatch.setattr(real, "review_real_mask", review)
    assert real.review_cohort_case(cohort, run, tmp_path) == {"status": "passed"}
    assert calls == [((Path("first.nii.gz"), Path("first-mask.nii.gz"),
                       tmp_path / "reviews" / cohort),
                      {"labels": (1,) if cohort == "seg-cq500" else (3, 4),
                       "header_policy": "sform", "atlas": tmp_path / "atlas"})]


def test_published_cpu_launcher_settings(tmp_path):
    model = real.model_description(tmp_path, 4)["model"]
    assert model["device"] == "cpu"
    assert model["threads"] == 4
    assert model["extra_args"] == ["--disable_tta", "-npp", "1", "-nps", "1"]
    with pytest.raises(ValueError):
        real.model_description(tmp_path, 5)
    assert real.command("research.tools.run_public_ct_evaluation", "config.json")[1:] == [
        "-m", "research.tools.run_public_ct_evaluation", "config.json"]


@pytest.mark.parametrize("cohort", ["bhsd", "seg-cq500"])
def test_preparation_uses_actual_launcher_options(monkeypatch, tmp_path, cohort):
    calls = []

    def execute(argv, root, name, commands):
        calls.append(argv)
        run = root / "artifacts/real-public"
        run.mkdir(parents=True)
        real.save(run / f"{cohort}-manifest.json",
                  {"cases": [{}] * real.DENOMINATORS[cohort]})

    monkeypatch.setattr(real, "execute", execute)
    path = real.prepare(cohort, tmp_path, 2, [])
    argv = calls[0]
    assert path == tmp_path / f"artifacts/real-public/{cohort}-config.json"
    if cohort == "bhsd":
        assert "research.tools.prepare_public_worker_evaluation" in argv
        assert argv[argv.index("--expect-bhsd-cases") + 1] == "192"
        assert "--case-header-policies" in argv and "--flag-cases" in argv
        headers = json.loads((tmp_path / "bhsd-case_header_policies.json").read_text())
        assert len(headers) == 3
    else:
        assert "research.tools.prepare_seg_cq500_evaluation" in argv
        assert argv[argv.index("--expect-pairs") + 1] == "51"
    assert real.EXTRA_ARGS == json.loads((tmp_path / "model.json").read_text())[
        "model"]["extra_args"]


@pytest.mark.parametrize("range_supported", [True, False])
def test_partial_download_resumes_or_restarts(monkeypatch, tmp_path, range_supported):
    content = b"public-object-contents"
    destination = tmp_path / "upstream.zip"
    destination.with_name("upstream.zip.partial").write_bytes(content[:6])
    requests = []

    def open_url(request, timeout):
        requests.append(request)
        assert timeout == 180
        assert request.get_header("Range") == "bytes=6-"
        return (Response(content[6:], 206, {"Content-Range": f"bytes 6-{len(content)-1}/{len(content)}"})
                if range_supported else Response(content))

    monkeypatch.setattr(real.urllib.request, "urlopen", open_url)
    expected = hashlib.sha256(content).hexdigest()
    assert real.download("https://example.org/object", destination, "sha256", expected)[
        "sha256"] == expected
    assert destination.read_bytes() == content
    real.download("https://example.org/object", destination, "sha256", expected)
    assert len(requests) == 1


def test_corrupt_existing_object_replaced_after_verified_download(monkeypatch, tmp_path):
    content = b"correct"
    target = tmp_path / "file"
    target.write_bytes(b"corrupt")
    calls = [b"bad", content]
    monkeypatch.setattr(real.urllib.request, "urlopen",
                        lambda *a, **k: Response(calls.pop(0)))
    real.download("https://example.org/file", target, "sha256",
                  hashlib.sha256(content).hexdigest())
    assert target.read_bytes() == content


def test_checksum_failure_never_promotes(monkeypatch, tmp_path):
    target = tmp_path / "file"
    target.write_bytes(b"previous")
    monkeypatch.setattr(real.urllib.request, "urlopen",
                        lambda *a, **k: Response(b"corrupt"))
    with pytest.raises(RuntimeError):
        real.download("https://example.org/file", target, "sha256", "0" * 64, attempts=2)
    assert target.read_bytes() == b"previous"
    assert not target.with_name("file.partial").exists()


def test_transport_interruption_keeps_partial_for_next_attempt(monkeypatch, tmp_path):
    content = b"complete-public-object"
    target = tmp_path / "file"
    calls = []

    class Interrupted(Response):
        def read(self, size=-1):
            if self.tell():
                raise http.client.IncompleteRead(b"")
            return super().read(5)

    def open_url(request, timeout):
        calls.append(request)
        if len(calls) == 1:
            return Interrupted(content)
        assert request.get_header("Range") == "bytes=5-"
        return Response(content[5:], 206,
                        {"Content-Range": f"bytes 5-{len(content)-1}/{len(content)}"})

    monkeypatch.setattr(real.urllib.request, "urlopen", open_url)
    real.download("https://example.org/file", target, "sha256",
                  hashlib.sha256(content).hexdigest())
    assert target.read_bytes() == content


def test_wrong_range_and_416_recover(monkeypatch, tmp_path):
    content = b"complete"
    target = tmp_path / "file"
    target.with_name("file.partial").write_bytes(b"oversized partial")
    attempts = []

    def open_url(request, timeout):
        attempts.append(request)
        if len(attempts) == 1:
            raise urllib.error.HTTPError(request.full_url, 416, "range", {}, None)
        assert request.get_header("Range") is None
        return Response(content)

    monkeypatch.setattr(real.urllib.request, "urlopen", open_url)
    real.download("https://example.org/file", target, "md5",
                  hashlib.md5(content).hexdigest())
    assert target.read_bytes() == content


def frozen(cohort="seg-cq500"):
    with zipfile.ZipFile(real.SOURCE / "research/reproducibility/v2/public_ct_v2_records.zip") as z:
        return json.loads(z.read(cohort + "-records.json"))


def test_comparison_rebuilds_real_frozen_metrics_without_pixels():
    records = frozen()
    result = real.compare_records("seg-cq500", deepcopy(records), records)
    assert result["status"] == "within_prespecified_tolerances"
    assert len(result["case_transitions"]) == 51
    text = json.dumps(result)
    assert "<worker>" not in text and "<run>" not in text
    assert "path" not in text
    assert result["mean_dice_absolute_difference"] == 0


def test_comparison_reports_hardware_differences_not_fabricated_matches():
    original = frozen()
    changed = deepcopy(original)
    changed[0]["segmentation_metrics"]["union"]["dice"] += .02
    result = real.compare_records("seg-cq500", changed, original)
    assert result["status"] == "differences_require_review"
    assert any(row["outside_dice_tolerance"] for row in result["case_transitions"])


def test_failure_accounting_and_input_identity_are_strict():
    original = frozen()
    changed = deepcopy(original)
    changed[0]["status"] = "failed"
    result = real.compare_records("seg-cq500", changed, original)
    assert result["status"] == "differences_require_review"
    changed = deepcopy(original)
    changed[0]["artifacts"]["image"]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="CT input"):
        real.compare_records("seg-cq500", changed, original)
    with pytest.raises(ValueError, match="denominator"):
        real.compare_records("seg-cq500", original[:-1], original)
    changed = deepcopy(original)
    changed[0]["case_id"] = changed[1]["case_id"]
    with pytest.raises(ValueError, match="identity"):
        real.compare_records("seg-cq500", changed, original)


def test_refused_frozen_case_hash_gap_is_disclosed():
    records = frozen("bhsd")
    result = real.compare_records("bhsd", deepcopy(records), records)
    assert result["status"] == "within_prespecified_tolerances"
    assert sum(not row["frozen_ct_identity_verified"] for row in result["case_transitions"]) == 1


@pytest.fixture
def score_records(monkeypatch):
    """Synthetic scores only; no real record is changed or regenerated."""
    monkeypatch.setitem(real.DENOMINATORS, "seg-cq500", 1)
    return [{
        "case_id": "synthetic-case", "status": "completed",
        "segmentation_metrics": {"status": "available", "union": {
            "dice": .8, "precision": .8, "recall": .8,
            "volume_similarity": .8, "prediction_volume_ml": 1., "reference_volume_ml": 1.,
        }},
        "downstream": {
            "status": "completed",
            "estimates": {
                "complete": True, "available_region_count": 14,
                "result": {
                    "regions": {name: {"grade": 1, "reason": "/private/do-not-export",
                                       "features": {"path": "/private/pixels"}}
                                for name in real.SCORE_REGIONS},
                    "totals": {"cistern": 10, "ventricle": 4, "total": 14},
                },
            },
            "strict": {
                "grades": {name: None for name in real.SCORE_REGIONS},
                "totals": {"cistern": None, "ventricle": None, "total": None},
                "complete": False, "available_region_count": 0, "clinician_confirmed": False,
            },
        },
    }]


def test_exact_scoring_snapshot_preserves_nulls_without_private_text(score_records):
    result = real.compare_records("seg-cq500", deepcopy(score_records), score_records)
    row = result["case_transitions"][0]
    assert result["status"] == "within_prespecified_tolerances"
    assert row["scoring_changed"] is False and row["scoring_differences"] == []
    assert row["before_scoring"]["estimates"]["grades"] == {
        name: 1 for name in real.SCORE_REGIONS}
    assert row["before_scoring"]["strict_proposals"]["grades"] == {
        name: None for name in real.SCORE_REGIONS}
    assert row["before_scoring"]["strict_proposals"]["totals"]["total"] is None
    text = json.dumps(result, allow_nan=False)
    assert "/private/" not in text and "features" not in text and "reason" not in text


def test_grade_changes_with_same_completeness_and_totals_require_review(score_records):
    changed = deepcopy(score_records)
    first, second = real.SCORE_REGIONS[:2]
    grades = changed[0]["downstream"]["estimates"]["result"]["regions"]
    grades[first]["grade"], grades[second]["grade"] = 0, 2  # Same summed total.
    result = real.compare_records("seg-cq500", changed, score_records)
    row = result["case_transitions"][0]
    assert result["status"] == "differences_require_review"
    assert row["accounting_changed"] is False and row["outside_dice_tolerance"] is False
    assert row["scoring_changed"] is True
    assert row["before"]["estimate_complete"] == row["after"]["estimate_complete"] is True
    assert row["before"]["available_regions"] == row["after"]["available_regions"] == 14
    assert {d["field"] for d in row["scoring_differences"]} == {
        f"estimates.grades.{first}", f"estimates.grades.{second}"}
    assert all(d["absolute_difference"] == 1 for d in row["scoring_differences"])


def test_strict_grade_changes_with_unchanged_availability_require_review(score_records):
    original = deepcopy(score_records)
    strict = original[0]["downstream"]["strict"]
    strict["grades"].update(third_ventricle=0, fourth_ventricle=1)
    strict["available_region_count"] = 2
    changed = deepcopy(original)
    changed[0]["downstream"]["strict"]["grades"].update(third_ventricle=1, fourth_ventricle=0)
    result = real.compare_records("seg-cq500", changed, original)
    row = result["case_transitions"][0]
    assert result["status"] == "differences_require_review"
    assert row["accounting_changed"] is False
    assert {delta["field"] for delta in row["scoring_differences"]} == {
        "strict_proposals.grades.third_ventricle", "strict_proposals.grades.fourth_ventricle"}


@pytest.mark.parametrize("kind,field,value,label", [
    ("estimates", "totals", ("total", 15), "estimates.totals.total"),
    ("estimates", "totals", ("cistern", 11), "estimates.totals.cistern"),
    ("estimates", "totals", ("ventricle", 5), "estimates.totals.ventricle"),
    ("strict", "grades", ("third_ventricle", 0), "strict_proposals.grades.third_ventricle"),
    ("strict", "totals", ("total", 0), "strict_proposals.totals.total"),
    ("strict", "totals", ("cistern", 0), "strict_proposals.totals.cistern"),
    ("strict", "totals", ("ventricle", 0), "strict_proposals.totals.ventricle"),
    ("strict", "complete", True, "strict_proposals.complete"),
    ("strict", "available_region_count", 1, "strict_proposals.available_region_count"),
    ("strict", "clinician_confirmed", True, "strict_proposals.clinician_confirmed"),
])
def test_totals_and_strict_proposal_changes_are_explicit(
        score_records, kind, field, value, label):
    changed = deepcopy(score_records)
    block = changed[0]["downstream"][kind]
    block = block["result"] if kind == "estimates" else block
    if isinstance(value, tuple):
        name, grade = value
        block[field][name] = grade
    else:
        block[field] = value
    result = real.compare_records("seg-cq500", changed, score_records)
    row = result["case_transitions"][0]
    assert result["status"] == "differences_require_review"
    assert row["accounting_changed"] is False
    assert row["scoring_changed"] is True
    assert [d["field"] for d in row["scoring_differences"]] == [label]


@pytest.mark.parametrize("kind", ["estimates", "strict"])
@pytest.mark.parametrize("missing", ["block", "result", "grades", "region", "grade", "totals", "total"])
def test_missing_score_outputs_never_match_null_abstention(score_records, kind, missing):
    changed = deepcopy(score_records)
    block = changed[0]["downstream"][kind]
    result = block["result"] if kind == "estimates" else block
    grades = result["regions"] if kind == "estimates" else result["grades"]
    if missing == "block":
        del changed[0]["downstream"][kind]
    elif missing == "result":
        if kind == "estimates":
            del block["result"]
        else:
            changed[0]["downstream"][kind] = {}
    elif missing == "grades":
        del result["regions" if kind == "estimates" else "grades"]
    elif missing == "region":
        del grades["third_ventricle"]
    elif missing == "grade":
        if kind == "estimates":
            del grades["third_ventricle"]["grade"]
        else:
            del grades["third_ventricle"]
    elif missing == "totals":
        del result["totals"]
    else:
        del result["totals"]["total"]
    comparison = real.compare_records("seg-cq500", changed, score_records)
    row = comparison["case_transitions"][0]
    assert comparison["status"] == "differences_require_review"
    assert row["scoring_changed"] is True and row["scoring_differences"]
    if missing != "block" or kind == "strict":
        assert row["accounting_changed"] is False
    if missing in {"region", "grade", "total"}:
        delta = row["scoring_differences"][0]
        assert delta["before_present"] is True and delta["after_present"] is False
        if kind == "strict":
            assert delta["before"] is None and delta["after"] is None


def test_estimate_abstention_is_not_zero(score_records):
    original = deepcopy(score_records)
    block = original[0]["downstream"]["estimates"]
    block["result"]["regions"]["third_ventricle"]["grade"] = None
    block["result"]["totals"].update(ventricle=None, total=None)
    block.update(complete=False, available_region_count=13)
    assert real.compare_records("seg-cq500", deepcopy(original), original)["status"] == (
        "within_prespecified_tolerances")
    changed = deepcopy(original)
    changed[0]["downstream"]["estimates"]["result"]["regions"]["third_ventricle"]["grade"] = 0
    comparison = real.compare_records("seg-cq500", changed, original)
    row = comparison["case_transitions"][0]
    assert comparison["status"] == "differences_require_review"
    assert row["accounting_changed"] is False
    delta = row["scoring_differences"][0]
    assert delta["before"] is None and delta["after"] == 0
    assert delta["absolute_difference"] is None


@pytest.mark.parametrize("grade", [True, 1.0, "1", "/private/score", -1, 4])
def test_invalid_scores_are_not_coerced_or_exported(score_records, grade):
    changed = deepcopy(score_records)
    changed[0]["downstream"]["estimates"]["result"]["regions"]["third_ventricle"]["grade"] = grade
    with pytest.raises(ValueError, match="invalid regional score"):
        real.compare_records("seg-cq500", changed, score_records)


@pytest.mark.parametrize("kind", ["estimates", "strict"])
@pytest.mark.parametrize("total", [True, 14.0, "14", "/private/score", -1, 43])
def test_invalid_totals_are_not_coerced_or_exported(score_records, kind, total):
    changed = deepcopy(score_records)
    block = changed[0]["downstream"][kind]
    result = block["result"] if kind == "estimates" else block
    result["totals"]["total"] = total
    with pytest.raises(ValueError, match="invalid score total"):
        real.compare_records("seg-cq500", changed, score_records)


@pytest.mark.parametrize("name", ["/absolute", "../escape", "a/../b", "C:drive",
                                      "a\\b", "a\x00b"])
def test_archive_path_safety(name):
    with pytest.raises(ValueError):
        real.safe_archive_name(name)
    with pytest.raises(ValueError):
        real.safe_archive_name("fine", symlink=True)


def test_reference_correction_export_and_reopen(tmp_path):
    from autohijdra.io import save_nifti
    from autohijdra.volume import Volume
    image, mask = tmp_path / "ct.nii.gz", tmp_path / "seg.nii.gz"
    data = np.zeros((48, 48, 24), dtype=np.float32)
    # Normalized values deliberately do not pretend to be native CT HU.
    data[10:38, 10:38, 3:21] = .5
    binary = np.zeros_like(data, dtype=np.uint8)
    binary[20:25, 20:25, 10:15] = 1
    affine = np.diag([1, 1, 2, 1])
    save_nifti(Volume(data, affine), image)
    save_nifti(Volume(binary, affine), mask)
    result = real.review_real_mask(image, mask, tmp_path / "review", labels=(1,),
                                   normalized_reference=True)
    assert result["reopen_verified"] and result["export_verified"]
    assert result["changed_voxels"] > 0
    assert result["regional_evidence_inspected"] == 14
    assert result["model_inference"] is False
    assert real.review_real_mask(image, mask, tmp_path / "review", labels=(1,),
                                 normalized_reference=True) == result


def test_terms_and_private_report_separation(tmp_path):
    with pytest.raises(SystemExit):
        real.main(["--cohort", "bhsd", "--root", str(tmp_path / "private"),
                   "--report", str(tmp_path / "report")])
    with pytest.raises(SystemExit):
        real.main(["--cohort", "bhsd", "--root", str(tmp_path),
                   "--report", str(tmp_path / "report"),
                   "--accept-dataset-terms", "--accept-noncommercial-license"])


def test_reference_route_does_not_run_scoring_comparison(monkeypatch, tmp_path):
    private, report = tmp_path / "private", tmp_path / "report"
    monkeypatch.setattr(real, "SOURCE", tmp_path / "checkout")
    monkeypatch.setattr(real, "source_hashes", lambda: {"synthetic.py": "0" * 64})
    monkeypatch.setattr(real.os, "environ", dict(real.os.environ))
    monkeypatch.delattr(real.os, "sched_getaffinity", raising=False)
    for name in ("setup_assets", "acquire", "prepare", "execute", "compare_records"):
        def forbidden(*args, **kwargs):
            pytest.fail("reference-mask route entered model/comparison workflow")
        monkeypatch.setattr(real, name, forbidden)
    monkeypatch.setattr(real, "rio_reference", lambda root, output: {
        "status": "passed", "model_inference": False,
        "route": "public_reference_masks_geometry_only"})
    argv = ["--cohort", "rio-reference", "--root", str(private), "--report", str(report),
            "--accept-dataset-terms", "--accept-noncommercial-license"]
    assert real.main(argv) == 0
    result = json.loads((report / "verification.json").read_text())
    assert result["status"] == "passed" and result["model_inference"] is False
    spec = json.loads((report / "verification-spec.json").read_text())
    assert spec["scoring_tolerance"] == 0
    assert spec["scoring_comparison"] == "exact_estimated_grades_totals_and_strict_proposals"
    assert real.main(argv) == 0  # Identical post-fix specification can resume.
    # An existing pre-fix root is never relabeled as a post-fix verification.
    del spec["scoring_tolerance"]
    del spec["scoring_comparison"]
    real.save(private / "verification-spec.json", spec)
    with pytest.raises(ValueError, match="specification changed"):
        real.main(argv)


def test_clean_public_source_includes_every_launcher_input():
    # The provenance builder owns the actual positive allowlist; this regression
    # catches missing launcher/tool/test/docs/workflow members after extraction.
    from research.tools.build_technical_evidence import source_name_allowed
    assert all(source_name_allowed(name) for name in real.REQUIRED_PUBLIC_MEMBERS)
    assert all((real.SOURCE / name).is_file() for name in real.REQUIRED_PUBLIC_MEMBERS)


def test_source_hashes_record_all_release_processing_inputs():
    gate = runpy.run_path(str(real.SOURCE / "packaging/check_real_data_verification.py"))
    hashes = real.source_hashes()
    assert set(gate["PROCESSING_INPUTS"]) <= hashes.keys()
    assert "research/protocols/public_ct_v2/flag_cases.json" in hashes
    assert all(hashes[name] == real.sha(real.SOURCE / name)
               for name in gate["PROCESSING_INPUTS"])
    assert gate["processing_digests"]({"source_files": hashes})


def test_ci_is_independent_cpu_jobs_and_uploads_only_known_json():
    workflow = (real.SOURCE / ".github/workflows/public-data-verification.yml").read_text()
    assert "runs-on: ubuntu-24.04" in workflow
    assert "cohort: [bhsd, seg-cq500, rio-reference]" in workflow
    assert "timeout-minutes: 360" in workflow
    assert "--threads 2 --accept-dataset-terms --accept-noncommercial-license" in workflow
    assert "build_technical_evidence extract" in workflow
    upload = workflow.split("uses: actions/upload-artifact@v4")[1]
    assert "private-" not in upload
    assert "*" not in upload
    assert "verification.json" in upload
    docs = (real.SOURCE / "docs/PUBLIC_DATA_REPRODUCTION.md").read_text()
    assert "verify_real_public_workflow" in docs
    assert "0.005" in docs and "0.001" in docs
