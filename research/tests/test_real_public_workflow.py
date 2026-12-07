"""Contract tests; fixtures are synthetic and never real-cohort evidence."""
from copy import deepcopy
import hashlib
import http.client
import io
import json
from pathlib import Path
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


def test_clean_public_source_includes_every_launcher_input():
    # The provenance builder owns the actual positive allowlist; this regression
    # catches missing launcher/tool/test/docs/workflow members after extraction.
    from research.tools.build_technical_evidence import source_name_allowed
    assert all(source_name_allowed(name) for name in real.REQUIRED_PUBLIC_MEMBERS)
    assert all((real.SOURCE / name).is_file() for name in real.REQUIRED_PUBLIC_MEMBERS)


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
