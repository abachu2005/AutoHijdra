"""Release evidence safety tests; no network, patients or model weights needed."""
import copy
import hashlib
import json
from pathlib import Path
import stat
import subprocess
import sys
import zipfile

import numpy as np
import pytest

from research.tools import build_technical_evidence as evidence
from research.tools import technical_demo as demo


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload))
    return path


def current_inputs(tmp_path):
    verification = write_json(tmp_path / "verification.json", {
        "release": "v0.1.1", "historical": False, "status": "passed",
        "tests_passed": 10, "command": "/Users/private/secret --token abc",
        "source_path": "/mnt/internal/patient", "endpoint": "http://private.local",
    })
    public = write_json(tmp_path / "public.json", {
        "release": "v0.1.1", "historical": False, "status": "completed",
        "attempted": 2, "completed": 1, "failed": 1,
        "independent_validation": False,
    })
    demo.synthetic_demo(tmp_path / "synthetic")
    return dict(verification=verification, public_evaluation=public,
                synthetic_demo=tmp_path / "synthetic/synthetic_demo.json")


def test_synthetic_full_labels_roundtrip_and_sums(tmp_path):
    result = demo.synthetic_demo(tmp_path / "demo")
    demo.verify_synthetic_result(result)
    assert result["totals"] == {"cistern": 13, "ventricle": 6, "total": 19}
    assert result["blood_voxels"] == 76
    assert result["blood_volume_ml"] == pytest.approx(0.152)
    assert len(result["regions"]) == 14
    assert result["automatic_ct_prediction"] is False
    for key in ("totals", "blood_voxels", "regions"):
        bad = copy.deepcopy(result)
        bad[key] = [] if key == "regions" else 99
        with pytest.raises(ValueError):
            demo.verify_synthetic_result(bad)


def test_synthetic_cli_prints_verifiable_pixel_free_summary(tmp_path):
    output = tmp_path / "cli"
    process = subprocess.run(
        [sys.executable, "-m", "research.tools.technical_demo", "synthetic", "--output", str(output)],
        cwd=evidence.ROOT, check=True, capture_output=True, text=True,
    )
    result = json.loads(process.stdout)
    demo.verify_synthetic_result(result)
    assert str(tmp_path) not in process.stdout
    verified = subprocess.run(
        [sys.executable, "-m", "research.tools.technical_demo", "verify-synthetic",
         str(output / "synthetic_demo.json")],
        cwd=evidence.ROOT, check=True, capture_output=True, text=True,
    )
    assert json.loads(verified.stdout)["totals"]["total"] == 19


@pytest.mark.parametrize("name", [
    "../secret", "/absolute", "C:/secret", r"folder\secret", "a//b", "a/./b",
    "research/epilepsy_prognosis/report.json", "SCIMS_data/x", "Loyola/x",
    ".env", ".git/config", "a/\x00b", "a/NUL.txt", "a/ending.", "a/ending ",
])
def test_unsafe_names_rejected(name):
    with pytest.raises(ValueError):
        evidence.safe_relative_name(name)


def test_redaction_drops_paths_identifiers_internal_urls_and_free_text():
    private = {
        "patient_id": "private", "command": "python /Users/name/source.py",
        "image": "/mnt/data/a.nii.gz", "azure_blob": "raw/rio",
        "endpoint": "https://internal.example", "details": "failed on /Users/name/secret",
        "nested": {"url": "https://private.local/path", "token": "abc", "dice": 0.7},
        "record_url": "https://zenodo.org/records/8228847",
        "public_with_secret": "https://zenodo.org/x?token=SECRET",
    }
    result = evidence.redact_public(private)
    text = json.dumps(result)
    for needle in ("/Users", "/mnt", "internal.example", "private.local", "SECRET", "patient_id", "azure_blob"):
        assert needle not in text
    assert result["nested"]["dice"] == 0.7
    assert result["record_url"].startswith("https://zenodo.org")


def test_public_study_schema_is_structurally_identical():
    name = "research/schema/study_schema.json"
    canonical = json.loads((evidence.ROOT / name).read_text())
    public = json.loads(evidence._public_json_member(evidence.ROOT, name))
    assert public == canonical
    assert public["keys"]["patient"] == ["study_id"]


def test_study_schema_exception_does_not_preserve_patient_payloads(tmp_path):
    name = "research/schema/study_schema.json"
    canonical = json.loads((evidence.ROOT / name).read_text())
    payload = copy.deepcopy(canonical)
    payload.update({
        "patient": {"study_id": "PRIVATE_PATIENT"},
        "patient_records": [{"patient_id": "PRIVATE_IDENTIFIER"}],
        "endpoint": "https://private.local/data",
        "metadata": {"patient": {"study_id": "PRIVATE_NESTED"}},
    })
    write_json(tmp_path / name, payload)
    public = json.loads(evidence._public_json_member(tmp_path, name))
    assert public["keys"] == canonical["keys"]
    assert {key: public[key] for key in canonical} == canonical
    assert public["metadata"] == {}
    text = json.dumps(public)
    assert "PRIVATE_" not in text and "private.local" not in text
    # No exemption for ordinary configuration or evidence records.
    for other in ("research/schema/records.json", "resources/records.json",
                  "research/golden/records.json"):
        write_json(tmp_path / other, {"keys": {"patient": ["PRIVATE_PATIENT"]},
                                     "patient": {"study_id": "PRIVATE_PATIENT"}})
        assert "PRIVATE_PATIENT" not in evidence._public_json_member(tmp_path, other).decode()


@pytest.mark.parametrize("patient", [
    {"study_id": "PRIVATE_PATIENT"}, ["PRIVATE_PATIENT"], ["patient_id"],
    ["study_id", {"patient_id": "PRIVATE_PATIENT"}], [], ["study_id", "study_id"],
])
def test_study_schema_rejects_payloads_in_structural_keys(tmp_path, patient):
    name = "research/schema/study_schema.json"
    payload = json.loads((evidence.ROOT / name).read_text())
    payload["keys"]["patient"] = patient
    write_json(tmp_path / name, payload)
    with pytest.raises(ValueError, match="structural identifier"):
        evidence._public_json_member(tmp_path, name)


def test_evidence_complete_historical_origins_and_determinism(tmp_path):
    inputs = current_inputs(tmp_path)
    root = tmp_path / "repo"
    historical = evidence.HISTORICAL_FILES[0]
    canonical = write_json(root / historical, {"completed": 100, "path": "/Users/private/a",
                                               "benchmark_id": "OLD-20261001"})
    before = canonical.read_bytes()
    first = evidence.build_technical_evidence(root, tmp_path / "a.zip", **inputs)
    second = evidence.build_technical_evidence(root, tmp_path / "b.zip", **inputs)
    assert first["sha256"] == second["sha256"]
    assert canonical.read_bytes() == before
    manifest = evidence.validate_archive(tmp_path / "a.zip")
    assert manifest["schema_version"] == "1.0"
    assert manifest["completion"] == "complete"
    assert "manifest.json" not in manifest["files"]
    assert manifest["historical_origins"][0]["sha256"] == hashlib.sha256(before).hexdigest()
    with zipfile.ZipFile(tmp_path / "a.zip") as archive:
        record = json.loads(archive.read("historical/00-summary.json"))
        assert record["historical"] is True and record["new_rerun"] is False
        text = b"".join(archive.read(name) for name in archive.namelist()).decode()
        assert "/Users/" not in text and "private.local" not in text
        assert all(name.endswith(".json") for name in archive.namelist())
    evidence.extract_archive(tmp_path / "a.zip", tmp_path / "extracted")
    with pytest.raises(FileExistsError):
        evidence.extract_archive(tmp_path / "a.zip", tmp_path / "extracted")


@pytest.mark.parametrize("change", [
    {"release": "v0.1.0"}, {"historical": True}, {"status": "pending"},
    {"attempted": 3}, {"attempted": 0, "completed": 0, "failed": 0},
    {"independent_validation": True},
])
def test_completion_gate_rejects_inconsistent_or_historical_current_runs(tmp_path, change):
    inputs = current_inputs(tmp_path)
    path = inputs["public_evaluation"]
    data = json.loads(path.read_text())
    write_json(path, {**data, **change})
    with pytest.raises(ValueError):
        evidence.build_technical_evidence(tmp_path, tmp_path / "bad.zip", **inputs)
    assert not (tmp_path / "bad.zip").exists()


def test_source_positive_allowlist_and_symlink_rejection(tmp_path):
    root = tmp_path / "repo"
    for name in evidence.REQUIRED_SOURCE_MEMBERS:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}" if name.endswith(".json") else "# public source\n")
    rio_name = "research/reproducibility/rio_demo.json"
    write_json(root / rio_name, json.loads((evidence.ROOT / rio_name).read_text()))
    path = root / "research/tools/new_replay.py"
    path.write_text("# release replay\n")
    write_json(root / "research/golden/source_manifest.json", {"src/autohijdra/domain.py": "a" * 64})
    write_json(root / "resources/datasets.json", {"datasets": [{"azure_blob": "internal", "license": "CC-BY-4.0"}]})
    for name in ("research/epilepsy_prognosis/secret.py", "SCIMS_data/patient.csv",
                 "Loyola/restricted.docx", ".env", "research/aans/manuscript.py",
                 "research/tests/test_swin_abstract.py", "src/autohijdra/scan.nii.gz"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("PRIVATE")
    evidence.build_public_source_archive(root, tmp_path / "source.zip")
    with zipfile.ZipFile(tmp_path / "source.zip") as archive:
        names = archive.namelist()
        assert "src/autohijdra/domain.py" in names
        assert "research/tools/new_replay.py" in names
        assert "research/tests/test_swin_abstract.py" not in names
        assert all("PRIVATE" not in archive.read(name).decode() for name in names)
        assert b"azure_blob" not in archive.read("research/reproducibility/datasets.public.json")
    (root / "src/autohijdra/leak.py").symlink_to(root / ".env")
    with pytest.raises(ValueError, match="symlink"):
        evidence.build_public_source_archive(root, tmp_path / "symlink.zip")


def test_actual_workspace_source_archive_is_complete_and_pixel_free(tmp_path):
    result = evidence.build_public_source_archive(evidence.ROOT, tmp_path / "source.zip")
    manifest = evidence.validate_archive(tmp_path / "source.zip")
    assert manifest["schema_version"] == "1.0"
    assert result["sha256"] == evidence.sha256(tmp_path / "source.zip")
    assert "source_inventory.json" in manifest["files"]
    with zipfile.ZipFile(tmp_path / "source.zip") as archive:
        inventory = json.loads(archive.read("source_inventory.json"))
        assert set(inventory) == set(archive.namelist()) - {"source_inventory.json", "manifest.json"}
        assert all(not name.endswith((".nii", ".nii.gz", ".dcm", ".pth", ".xlsx", ".docx"))
                   for name in archive.namelist())
        assert not any(name.startswith((".research-cache/", "research/epilepsy_prognosis/",
                                        "SCIMS_data/")) for name in archive.namelist())
        assert evidence.REQUIRED_SOURCE_MEMBERS <= set(archive.namelist())
        assert "packaging/windows/installer.iss" in archive.namelist()
        assert "packaging/macos/build_dmg.sh" in archive.namelist()
        assert ".github/workflows/release-build.yml" in archive.namelist()
        golden = json.loads(archive.read("research/golden/source_manifest.json"))
        assert golden["src/autohijdra/domain.py"]
        assert all(not name.startswith("/") for name in golden)
        assert json.loads(archive.read("research/schema/study_schema.json")) == json.loads(
            (evidence.ROOT / "research/schema/study_schema.json").read_text())
        rio_name = "research/reproducibility/rio_demo.json"
        assert json.loads(archive.read(rio_name))["case"] == json.loads(
            (evidence.ROOT / rio_name).read_text())["case"]
    evidence.extract_archive(tmp_path / "source.zip", tmp_path / "checkout")
    collected = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "tests", "research/tests"],
        cwd=tmp_path / "checkout", capture_output=True, text=True,
    )
    assert collected.returncode == 0, collected.stdout + collected.stderr
    replay = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "tests/test_domain.py",
         "research/tests/test_public_ct_evaluation.py",
         "research/tests/test_benchmark_contracts.py",
         "research/tests/test_technical_evidence.py::test_offline_public_rio_demo_preserves_source_and_no_paths"],
        cwd=tmp_path / "checkout", capture_output=True, text=True,
    )
    assert replay.returncode == 0, replay.stdout + replay.stderr


def test_source_manifest_preserves_absolute_checkout_hashes_without_patient_paths(tmp_path):
    hashes = {
        "/Users/private/clone/src/autohijdra/domain.py": "a" * 64,
        "/Users/private/clone/research/tools/run_public_ct_evaluation.py": "b" * 64,
        "/mnt/patients/scan.nii.gz": "c" * 64,
        "tests/test_domain.py": "d" * 64,
        "/Users/private/clone/pyproject.toml": "e" * 64,
    }
    public = evidence.public_source_manifest(hashes, tmp_path)
    assert public == {
        "research/tools/run_public_ct_evaluation.py": "b" * 64,
        "src/autohijdra/domain.py": "a" * 64,
        "tests/test_domain.py": "d" * 64,
        "pyproject.toml": "e" * 64,
    }
    assert "/Users" not in json.dumps(public)
    with pytest.raises(ValueError, match="collision"):
        evidence.public_source_manifest({
            "/Users/a/src/autohijdra/domain.py": "a" * 64,
            "/Users/b/src/autohijdra/domain.py": "b" * 64,
        }, tmp_path)


def test_evidence_preserves_protocols_golden_and_separate_source_manifest(tmp_path):
    inputs = current_inputs(tmp_path)
    root = tmp_path / "repo"
    write_json(root / "research/golden/source_manifest.json",
               {"src/autohijdra/domain.py": "a" * 64})
    protocol = root / "research/protocols/public_ct_technical_evaluation.md"
    protocol.parent.mkdir(parents=True)
    protocol.write_text("Technical procedure /Users/private/input https://private.local/internal\n")
    hashes = write_json(tmp_path / "source_manifest.json",
                        {"/Users/private/src/autohijdra/domain.py": "b" * 64})
    evidence.build_technical_evidence(root, tmp_path / "bundle.zip", **inputs,
                                     historical_files=(), source_manifest=hashes)
    with zipfile.ZipFile(tmp_path / "bundle.zip") as archive:
        assert json.loads(archive.read("current/source_manifest.json"))["files"] == {
            "src/autohijdra/domain.py": "b" * 64}
        assert json.loads(archive.read("research/golden/source_manifest.json")) == {
            "src/autohijdra/domain.py": "a" * 64}
        text = archive.read("research/protocols/public_ct_technical_evaluation.md").decode()
        assert "Technical procedure" in text
        assert "/Users" not in text and "private.local" not in text


def test_partial_evaluation_requires_explicit_status_and_retains_partial_bundle_label(tmp_path):
    inputs = current_inputs(tmp_path)
    evaluation = {
        "release": "v0.1.1", "historical": False, "status": "partial",
        "attempted": 45, "completed": 44, "failed": 1, "denominator": 109,
        "partial": True, "completion": "partial", "remaining_cases": 64,
        "partial_reason": "run still in progress", "independent_validation": False,
    }
    evidence._validate_current(evaluation, "public_evaluation")
    for changes in ({"status": "completed"}, {"partial": False}, {"completion": "complete"},
                    {"remaining_cases": 0}, {"partial_reason": ""}, {"denominator": 45}):
        with pytest.raises(ValueError):
            evidence._validate_current({**evaluation, **changes}, "public_evaluation")
    write_json(inputs["public_evaluation"], evaluation)
    result = evidence.build_technical_evidence(tmp_path, tmp_path / "partial.zip", **inputs,
                                              historical_files=())
    assert result["manifest"]["completion"] == "partial"
    assert evidence.validate_archive(tmp_path / "partial.zip")["completion"] == "partial"


def test_required_source_member_missing_fails_before_writing_archive(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    with pytest.raises(ValueError, match="required source"):
        evidence.build_public_source_archive(root, tmp_path / "missing.zip")
    assert not (tmp_path / "missing.zip").exists()


@pytest.mark.parametrize("version", ["missing", None, "", "0.9", "1.0.0", "2.0", 1.0, True, [], {}])
def test_archive_validation_rejects_missing_or_unsupported_schema_version(tmp_path, version):
    good = tmp_path / "good.zip"
    evidence.build_technical_evidence(tmp_path, good, **current_inputs(tmp_path),
                                      historical_files=())
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(good) as source, zipfile.ZipFile(bad, "w") as target:
        for name in source.namelist():
            data = source.read(name)
            if name == "manifest.json":
                manifest = json.loads(data)
                if version == "missing":
                    del manifest["schema_version"]
                else:
                    manifest["schema_version"] = version
                data = evidence.json_bytes(manifest)
            target.writestr(name, data)
    with pytest.raises(ValueError, match="schema_version"):
        evidence.validate_archive(bad)
    with pytest.raises(ValueError, match="schema_version"):
        evidence.extract_archive(bad, tmp_path / "extracted")
    assert not (tmp_path / "extracted").exists()


@pytest.mark.parametrize("attack", ["traversal", "symlink", "duplicate", "extra", "hash", "missing", "incomplete"])
def test_archive_validation_rejects_unsafe_or_incomplete_archives(tmp_path, attack):
    inputs = current_inputs(tmp_path)
    good = tmp_path / "good.zip"
    evidence.build_technical_evidence(tmp_path, good, **inputs, historical_files=())
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(good) as source, zipfile.ZipFile(bad, "w") as target:
        for name in source.namelist():
            if attack == "missing" and name == "current/verification.json":
                continue
            data = source.read(name)
            if attack == "hash" and name == "current/verification.json":
                data += b"\n"
            if attack == "incomplete" and name == "manifest.json":
                data = evidence.json_bytes({**json.loads(data), "completion": "pending"})
            target.writestr(name, data)
        if attack == "traversal":
            target.writestr("../escaped", b"bad")
        elif attack == "symlink":
            info = zipfile.ZipInfo("link")
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            target.writestr(info, "../escaped")
        elif attack == "duplicate":
            with pytest.warns(UserWarning):
                target.writestr("current/verification.json", b"{}")
        elif attack == "extra":
            target.writestr("patient.nii.gz", b"pixels")
    with pytest.raises(ValueError):
        evidence.extract_archive(bad, tmp_path / "extracted")
    assert not (tmp_path / "extracted").exists()
    assert not (tmp_path / "escaped").exists()


def upstream_metadata(spec, checksum="md5:" + "a" * 32, license_id="cc-by-4.0"):
    return {"id": int(spec["record_id"]), "metadata": {"license": {"id": license_id}},
            "files": [{"key": spec["archive_name"], "checksum": checksum, "size": 100,
                       "links": {"self": "https://zenodo.org/api/files/public/archive.rar"}}]}


def test_upstream_license_and_checksum_require_verified_metadata():
    spec = json.loads((evidence.ROOT / "research/reproducibility/rio_demo.json").read_text())
    info = demo.verify_upstream_metadata(spec, upstream_metadata(spec))
    assert info["license"] == "cc-by-4.0"
    for data in (upstream_metadata(spec, checksum="md5:" + "a" * 31),
                 upstream_metadata(spec, license_id=None), upstream_metadata(spec, license_id="restricted")):
        with pytest.raises(ValueError):
            demo.verify_upstream_metadata(spec, data)
    data = upstream_metadata(spec)
    data["files"][0]["links"]["self"] = "http://internal/data"
    with pytest.raises(ValueError):
        demo.verify_upstream_metadata(spec, data)


@pytest.mark.parametrize("attack", ["traversal", "symlink", "duplicate", "case_collision", "missing", "bomb"])
def test_public_case_archive_preflight(tmp_path, attack):
    path = tmp_path / "upstream.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("dataset/ct.nii.gz", b"ct")
        if attack != "missing":
            archive.writestr("dataset/seg.nii.gz", b"seg")
        if attack == "traversal":
            archive.writestr("../patient", b"bad")
        elif attack == "symlink":
            info = zipfile.ZipInfo("link")
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, "dataset/ct.nii.gz")
        elif attack == "duplicate":
            with pytest.warns(UserWarning):
                archive.writestr("dataset/ct.nii.gz", b"again")
        elif attack == "case_collision":
            archive.writestr("dataset/CT.nii.gz", b"again")
    with pytest.raises(ValueError):
        demo.extract_public_case(path, tmp_path / "out", ["dataset/ct.nii.gz", "dataset/seg.nii.gz"],
                                 max_uncompressed_bytes=1 if attack == "bomb" else 1000)
    assert not (tmp_path / "out").exists()


def test_public_case_extracts_only_selected_pair(tmp_path):
    path = tmp_path / "upstream.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("dataset/ct.nii.gz", b"ct")
        archive.writestr("dataset/seg.nii.gz", b"seg")
        archive.writestr("dataset/other.nii.gz", b"unselected")
    demo.extract_public_case(path, tmp_path / "out", ["dataset/ct.nii.gz", "dataset/seg.nii.gz"])
    assert sorted(p.name for p in (tmp_path / "out/dataset").iterdir()) == ["ct.nii.gz", "seg.nii.gz"]


@pytest.mark.parametrize("transformed", [False, True])
def test_offline_public_rio_demo_preserves_source_and_no_paths(tmp_path, transformed):
    name = "research/reproducibility/rio_demo.json"
    spec_path = evidence.ROOT / name
    canonical = json.loads(spec_path.read_text())
    if transformed:
        spec_path = tmp_path / "rio.public.json"
        spec_path.write_bytes(evidence._public_json_member(evidence.ROOT, name))
    spec = json.loads(spec_path.read_text())
    assert spec["case"] == canonical["case"]
    archive_path = tmp_path / "upstream.zip"
    members = [spec["case"]["ct_member"], spec["case"]["reference_member"]]
    import nibabel as nib
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    with zipfile.ZipFile(archive_path, "w") as archive:
        for index, name in enumerate(members):
            image = fixtures / f"{index}.nii.gz"
            nib.save(nib.Nifti1Image(np.full((2, 3, 4), index, dtype=np.int16), np.eye(4)), image)
            archive.write(image, name)
    original = archive_path.read_bytes()
    metadata = upstream_metadata(spec, checksum="sha256:" + evidence.sha256(archive_path))
    metadata["files"][0]["size"] = len(original)
    metadata_path = write_json(tmp_path / "metadata.json", metadata)
    result = demo.public_rio_demo(tmp_path / "out", tmp_path / "cache",
                                  spec_path=spec_path, metadata_path=metadata_path,
                                  archive_path=archive_path)
    assert result["reference_foreground_voxels"] == 24
    assert result["hijdra_total"] is None
    assert result["automatic_ct_prediction"] is False
    assert str(tmp_path) not in json.dumps(result)
    assert archive_path.read_bytes() == original


@pytest.mark.parametrize("member", [
    "../private/ct.nii.gz", "/Users/private/ct.nii.gz", r"C:\private\ct.nii.gz",
    "a//ct.nii.gz", "a/NUL.nii.gz", "SCIMS_data/ct.nii.gz",
    "patients/private_identifier/ct.nii.gz",
    "subarachnoid_hemorrhage_rhuh/sah_rhuh_002/sah_rhuh_002_ct.nii.gz",
    "subarachnoid_hemorrhage_rhuh/sah_rhuh_001/sah_rhuh_001_seg.nii.gz",
    None,
])
def test_rio_configuration_rejects_unsafe_or_unpinned_members(tmp_path, member):
    name = "research/reproducibility/rio_demo.json"
    payload = json.loads((evidence.ROOT / name).read_text())
    payload["case"]["ct_member"] = member
    write_json(tmp_path / name, payload)
    with pytest.raises(ValueError):
        evidence._public_json_member(tmp_path, name)


@pytest.mark.parametrize("change", [
    {"record_id": "999"}, {"archive_name": "private.rar"},
    {"metadata_url": "https://private.local/data"},
    {"record_url": "https://zenodo.org/records/999"},
    {"schema_version": "2.0"}, {"release": "v0.1.0"},
    {"case": {"ct_member": "private.nii.gz"}},
])
def test_rio_configuration_requires_pinned_upstream_contract(tmp_path, change):
    name = "research/reproducibility/rio_demo.json"
    payload = json.loads((evidence.ROOT / name).read_text())
    write_json(tmp_path / name, {**payload, **change})
    with pytest.raises(ValueError, match="public RIO demo"):
        evidence._public_json_member(tmp_path, name)


def test_rio_member_exception_does_not_preserve_private_payloads_or_other_configs(tmp_path):
    name = "research/reproducibility/rio_demo.json"
    payload = json.loads((evidence.ROOT / name).read_text())
    payload.update({
        "patient_id": "PRIVATE_IDENTIFIER",
        "source_path": "/Users/private/ct.nii.gz",
        "nested": {"ct_member": "/mnt/patients/private_ct.nii.gz",
                   "reference_member": "patients/private_reference.nii.gz",
                   "patient": "PRIVATE_PATIENT"},
    })
    write_json(tmp_path / name, payload)
    public = json.loads(evidence._public_json_member(tmp_path, name))
    assert public["case"] == payload["case"]
    assert public["nested"] == {"ct_member": "[redacted]", "reference_member": "[redacted]"}
    assert "PRIVATE_" not in json.dumps(public) and "/Users" not in json.dumps(public)
    for other in ("research/reproducibility/other_demo.json", "research/golden/rio_demo.json"):
        write_json(tmp_path / other, payload)
        result = json.loads(evidence._public_json_member(tmp_path, other))
        assert result["case"] == {"ct_member": "[redacted]", "reference_member": "[redacted]"}
