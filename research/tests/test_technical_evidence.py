"""Release evidence safety tests; no network, patients or model weights needed."""
import copy
import hashlib
import json
from pathlib import Path
import stat
import subprocess
import sys
from urllib.parse import urlsplit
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
        "release": evidence.RELEASE, "historical": False, "status": "passed",
        "tests_passed": 10, "command": "/Users/private/secret --token abc",
        "source_path": "/mnt/internal/patient", "endpoint": "http://private.local",
    })
    public = write_json(tmp_path / "public.json", {
        "release": evidence.RELEASE, "historical": False, "status": "completed",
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
    canonical = json.loads((evidence.ROOT / name).read_text(encoding="utf-8"))
    public = json.loads(evidence._public_json_member(evidence.ROOT, name))
    assert public == canonical
    assert public["keys"]["patient"] == ["study_id"]


def test_study_schema_exception_does_not_preserve_patient_payloads(tmp_path):
    name = "research/schema/study_schema.json"
    canonical = json.loads((evidence.ROOT / name).read_text(encoding="utf-8"))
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
    payload = json.loads((evidence.ROOT / name).read_text(encoding="utf-8"))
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
    data = json.loads(path.read_text(encoding="utf-8"))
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
    write_json(root / rio_name, json.loads((evidence.ROOT / rio_name).read_text(encoding="utf-8")))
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
            (evidence.ROOT / "research/schema/study_schema.json").read_text(encoding="utf-8"))
        rio_name = "research/reproducibility/rio_demo.json"
        assert json.loads(archive.read(rio_name))["case"] == json.loads(
            (evidence.ROOT / rio_name).read_text(encoding="utf-8"))["case"]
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
        "release": evidence.RELEASE, "historical": False, "status": "partial",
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
    spec = json.loads((evidence.ROOT / "research/reproducibility/rio_demo.json").read_text(encoding="utf-8"))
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
    canonical = json.loads(spec_path.read_text(encoding="utf-8"))
    if transformed:
        spec_path = tmp_path / "rio.public.json"
        spec_path.write_bytes(evidence._public_json_member(evidence.ROOT, name))
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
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
    payload = json.loads((evidence.ROOT / name).read_text(encoding="utf-8"))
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
    payload = json.loads((evidence.ROOT / name).read_text(encoding="utf-8"))
    write_json(tmp_path / name, {**payload, **change})
    with pytest.raises(ValueError, match="public RIO demo"):
        evidence._public_json_member(tmp_path, name)


def test_rio_member_exception_does_not_preserve_private_payloads_or_other_configs(tmp_path):
    name = "research/reproducibility/rio_demo.json"
    payload = json.loads((evidence.ROOT / name).read_text(encoding="utf-8"))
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


# --- Publication of documents: public links survive, private details do not ---

PUBLIC_LINKS = (
    "https://doi.org/10.1161/01.STR.21.8.1156",
    "https://github.com/abachu2005/AutoHijdra/releases/tag/v0.1.1",
    "https://github.com/White65534/BHSD/blob/2c134161a06edcf0edd98aae8addc5cb8af88aae/README.md#license",
    "https://zenodo.org/records/12579491/files/3d_checkpoint_best.pth?download=1",
    "https://zenodo.org/api/records/8063221/files/Seg-CQ500.zip/content",
    "https://huggingface.co/datasets/Wendy-Fly/BHSD/resolve/e4751a31843ad7667b4459eaf3fd9698e6793beb/label_192.zip",
    "https://pubmed.ncbi.nlm.nih.gov/2389295/",
    "https://www.contributor-covenant.org/version/2/1/code_of_conduct/",
    "https://www.apache.org/licenses/LICENSE-2.0",
)


def test_documentation_links_survive_publication_and_private_details_do_not():
    document = "\n".join([
        "# Guide",
        *(f"- See [reference {n}]({link}). And bare: {link}, then <{link}>."
          for n, link in enumerate(PUBLIC_LINKS)),
        "Clone with `git clone https://github.com/abachu2005/AutoHijdra.git`.",
        "Keep relative paths such as docs/USER_GUIDE.md, src/autohijdra/cli.py and ~/.autohijdra/atlas.",
        "Keep SAH/IVH, 14/30, DOI 10.5281/zenodo.8228847, 2026-12-03 and version 0.1.1.",
        "Windows: C:\\Users\\jane.doe\\cases\\ct.nii.gz and D:/scans/head.nii, share \\\\nas01\\radiology\\x.",
        "POSIX: /Users/jane.doe/Downloads/ct.nii.gz, /home/jdoe/data/case-1 and /mnt/autohijdra/artifacts.",
        "Temporary: /tmp/autohijdra-gpu.log and /private/var/folders/ab/T/x.",
        "Storage: https://examplestore0a1b2c3d.blob.core.windows.net/artifacts/run/records.json"
        "?sv=2023-11-03&se=2026-12-31&sig=AbCdEf%2F123",
        "Bare host examplestore0a1b2c3d.blob.core.windows.net/artifacts and bucket my-bucket.s3.amazonaws.com.",
        "Other schemes: s3://private-bucket/key abfss://data@acct.dfs.core.windows.net/x "
        "ssh://jdoe@login.cluster.example.edu/x file:///Users/jane.doe/x http://intranet.example.org/x",
        "Metadata service 169.254.169.254 and worker 10.0.0.4:8080.",
        "Credentials: https://jdoe:hunter2@github.com/x and https://github.com/x?access_token=ghp_SECRETSECRET.",
        "AccountName=examplestore0a1b2c3d;AccountKey=bm90LWEtcmVhbC1rZXk=;EndpointSuffix=core.windows.net",
        "Unlisted host https://tracker.example.com/issue/7 is not published.",
    ])
    published = evidence.public_document(document.encode()).decode()
    for link in PUBLIC_LINKS:
        assert published.count(link) == document.count(link) == 3, link
    assert "git clone https://github.com/abachu2005/AutoHijdra.git`." in published
    assert "[reference 0](https://doi.org/10.1161/01.STR.21.8.1156). And bare" in published
    for kept in ("docs/USER_GUIDE.md", "src/autohijdra/cli.py", "~/.autohijdra/atlas", "SAH/IVH",
                 "14/30", "10.5281/zenodo.8228847", "2026-12-03", "version 0.1.1"):
        assert kept in published
    for private in ("jane.doe", "jdoe", "C:", "D:/", "nas01", "/Users/", "/home/", "/mnt/", "/tmp/",
                    "/private/", "examplestore0a1b2c3d", "windows.net", "amazonaws", "my-bucket",
                    "sig=", "AbCdEf", "private-bucket", "abfss", "cluster.example.edu",
                    "intranet.example.org", "169.254", "10.0.0.4", "hunter2", "ghp_SECRET",
                    "AccountKey", "bm90LWEtcmVhbC1rZXk", "tracker.example.com"):
        assert private not in published, private
    assert published.count("[local-path]") == 8
    # Sentence punctuation after a path stays in the prose.
    assert "[local-path], [local-path] and [local-path]." in published
    # Publication is idempotent.
    assert evidence.public_document(published.encode()).decode() == published


@pytest.mark.parametrize("link, public", [
    ("https://zenodo.org/records/12579491/files/3d_checkpoint_best.pth?download=1", True),
    ("https://github.com/abachu2005/AutoHijdra/issues?q=is%3Aopen", True),
    ("https://doi.org/10.3389/fnimg.2023.1157565#B12", True),
    ("http://zenodo.org/records/12579491", False),                       # not https
    ("https://zenodo.org:8443/records/12579491", False),                 # explicit port
    ("https://token@github.com/abachu2005/AutoHijdra", False),           # user information
    ("https://github.com/x?sig=abc", False),                             # SAS signature
    ("https://github.com/x?X-Amz-Signature=abc", False),                 # presigned URL
    ("https://github.com/x?id=" + "a" * 41, False),                      # long opaque value
    ("https://zenodo.org.evil.example/records/1", False),                # look-alike host
    ("https://account.blob.core.windows.net/container/blob", False),
    ("https://localhost/x", False), ("https://10.1.2.3/x", False),
    ("https://node7.cluster.internal/x", False),
    ("https://unlisted.example.org/x", False),
    # An Internet Archive snapshot is as public as the page it preserves.
    ("https://web.archive.org/web/20241112092754/http://headctstudy.qure.ai/dataset", True),
    ("https://web.archive.org/web/20231206173616id_/http://headctstudy.qure.ai/static/EULA.txt", True),
    ("https://web.archive.org/web/2024/https://account.blob.core.windows.net/c/blob", False),
    ("https://web.archive.org/web/2024/https://unlisted.example.org/x", False),
    ("https://web.archive.org/web/2024/https://github.com/x?sig=abc", False),
    ("https://web.archive.org/save/https://zenodo.org/records/1", False),
    ("https://web.archive.org/", False),
])
def test_link_classification(link, public):
    assert evidence.url_is_public(link) is public
    assert (evidence.redact_document_text(f"see {link} here")
            == (f"see {link} here" if public else "see [endpoint-redacted] here"))


def _published_text_files():
    names = {name for name in evidence.SOURCE_EXACT if (evidence.ROOT / name).is_file()}
    for prefix, suffix in evidence.SOURCE_TREES:
        names.update(path.relative_to(evidence.ROOT).as_posix()
                     for path in (evidence.ROOT / prefix).rglob("*")
                     if path.is_file() and path.name.endswith(suffix))
    return sorted(name for name in names if evidence.source_name_allowed(name)
                  and name.endswith((".md", ".json", ".yml", ".yaml", ".cff", ".txt", ".html"))
                  or name == "NOTICE")


def test_every_link_in_published_files_is_classified():
    """A link to a host nobody has classified would be dropped without notice.

    Add a new public reference host to PUBLIC_DOCUMENT_HOSTS; a private one
    must match the private-host rules (and will be redacted).
    """
    unclassified = {}
    for name in _published_text_files():
        for link in evidence.document_urls((evidence.ROOT / name).read_text(encoding="utf-8")):
            parsed = urlsplit(link)
            if parsed.scheme not in ("http", "https"):
                continue
            host = (parsed.hostname or "").lower()
            if host == evidence.ARCHIVE_HOST:
                # Classified through the page the snapshot preserves.
                if not evidence.url_is_public(link):
                    unclassified.setdefault(link, name)
                continue
            if host not in evidence.PUBLIC_DOCUMENT_HOSTS and not evidence.host_is_private(host):
                unclassified.setdefault(host, name)
    assert not unclassified, f"classify these hosts in build_technical_evidence.py: {unclassified}"


USER_DOCUMENTS = (
    "README.md", "CHANGELOG.md", "CONTRIBUTING.md", "CODE_OF_CONDUCT.md", "SECURITY.md",
    "THIRD_PARTY_NOTICES.md", "docs/QUICKSTART.md", "docs/USER_GUIDE.md",
    "docs/TROUBLESHOOTING.md", "docs/METHODS.md", "docs/MODEL_AND_ATLAS_SETUP.md",
    "docs/PUBLIC_DATA_REPRODUCTION.md", "docs/THIRD_PARTY_ASSETS.md", "docs/RELATED_WORK.md",
    "docs/TECHNICAL_REPRODUCIBILITY.md", "docs/VALIDATION_REPORT.md", "packaging/README.md",
)


@pytest.mark.parametrize("name", USER_DOCUMENTS)
def test_user_documentation_is_published_unchanged(name):
    """Nothing in the user documentation needs redaction, so nothing is lost."""
    path = evidence.ROOT / name
    if not path.is_file():
        pytest.skip(f"{name} is not part of this checkout")
    original = path.read_bytes()
    published = evidence.public_document(original).decode()
    assert "[endpoint-redacted]" not in published and "[local-path]" not in published
    assert published == original.decode()


def test_configuration_keeps_public_download_links_and_drops_private_ones(tmp_path):
    root = tmp_path / "repo"
    write_json(root / "resources/example.json", {
        "download_url": "https://zenodo.org/records/12579491/files/3d_checkpoint_best.pth?download=1",
        "notes": "Mirror of https://github.com/claim-berlin/aSAH-multiclass-segmentation; "
                 "staged at /mnt/autohijdra/models on the worker.",
        "mirror": "https://acct.blob.core.windows.net/models/3d.pth?sv=2023&sig=abc",
        "cache": "C:\\Users\\jane\\cache", "api_key": "drop-me", "size_bytes": 5,
    })
    public = json.loads(evidence._public_json_member(root, "resources/example.json"))
    assert public == {
        "download_url": "https://zenodo.org/records/12579491/files/3d_checkpoint_best.pth?download=1",
        "notes": "Mirror of https://github.com/claim-berlin/aSAH-multiclass-segmentation; "
                 "staged at [local-path] on the worker.",
        "mirror": "[endpoint-redacted]", "cache": "[local-path]", "size_bytes": 5,
    }


def test_published_source_includes_community_files_templates_and_examples(tmp_path):
    result = evidence.build_public_source_archive(evidence.ROOT, tmp_path / "source.zip")
    names = set(result["manifest"]["files"])
    expected = {
        "LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md", "CHANGELOG.md", "CONTRIBUTING.md",
        "CODE_OF_CONDUCT.md", "SECURITY.md", "CITATION.cff", ".github/PULL_REQUEST_TEMPLATE.md",
        "docs/QUICKSTART.md", "docs/TROUBLESHOOTING.md", "docs/MODEL_AND_ATLAS_SETUP.md",
        "docs/PUBLIC_DATA_REPRODUCTION.md", "docs/RELATED_WORK.md",
        "research/examples/public_evaluation_model.example.json",
        "research/examples/flag_cases.example.json",
        "research/tools/public_evaluation_config.py",
        "packaging/licenses/LGPL-3.0.txt", "packaging/licenses/GPL-3.0.txt",
        "src/autohijdra/resources/THIRD_PARTY_NOTICES.md", "src/autohijdra/resources/models.json",
        ".github/workflows/quickstart.yml",
    }
    assert not expected - names, sorted(expected - names)
    templates = {path.relative_to(evidence.ROOT).as_posix()
                 for path in (evidence.ROOT / ".github/ISSUE_TEMPLATE").glob("*") if path.is_file()}
    assert templates and templates <= names
    for private in ("Loyola_compute_access.md", "SCIMS_request.md"):
        assert private not in names
    with zipfile.ZipFile(tmp_path / "source.zip") as archive:
        readme = archive.read("README.md").decode()
        assert readme == (evidence.ROOT / "README.md").read_text(encoding="utf-8")
        example = json.loads(archive.read("research/examples/public_evaluation_model.example.json"))
        assert example == json.loads(
            (evidence.ROOT / "research/examples/public_evaluation_model.example.json").read_text(encoding="utf-8"))
        models = json.loads(archive.read("src/autohijdra/resources/models.json"))
        original = json.loads((evidence.ROOT / "src/autohijdra/resources/models.json").read_text(encoding="utf-8"))
        assert [m["download_url"] for m in models["models"]] == [
            m["download_url"] for m in original["models"]]


def test_v2_declarations_are_published_byte_for_byte_and_checked(tmp_path):
    evidence.build_public_source_archive(evidence.ROOT, tmp_path / "source.zip")
    declarations = ("accepted_regressions.json", "case_header_policies.json", "flag_cases.json")
    with zipfile.ZipFile(tmp_path / "source.zip") as archive:
        for name in declarations:
            member = f"research/protocols/public_ct_v2/{name}"
            assert archive.read(member) == (evidence.ROOT / member).read_bytes()
        accepted = json.loads(archive.read(
            "research/protocols/public_ct_v2/accepted_regressions.json"))
    # Case identifiers of the public dataset and the written reasons survive.
    assert "bhsd:ID_a429fd9a_ID_2eabc43f3d" in accepted
    assert "Hounsfield" in accepted["bhsd:ID_a429fd9a_ID_2eabc43f3d"]


@pytest.mark.parametrize("text", [
    "/Users/someone/scan.nii.gz", "/mnt/autohijdra/datasets/a.nii.gz",
    "https://account.blob.core.windows.net/container/blob?sig=abc",
])
def test_verbatim_json_with_machine_specific_text_is_refused(tmp_path, text):
    member = "research/reproducibility/v2/public_ct_v2_summary.json"
    write_json(tmp_path / member, {"cohorts": {"bhsd": {"note": text}}})
    with pytest.raises(ValueError, match="machine-specific"):
        evidence._public_json_member(tmp_path, member)
    write_json(tmp_path / member, {"cohorts": {"bhsd": {"case_id": "ID_1", "reason": "refused"}}})
    assert evidence._public_json_member(tmp_path, member) == (tmp_path / member).read_bytes()


def test_case_record_archive_is_published_only_after_its_members_are_checked(tmp_path):
    name = "research/reproducibility/v2/public_ct_v2_records.zip"
    assert name in evidence.PUBLIC_RECORD_ARCHIVES and evidence.source_name_allowed(name)
    assert not evidence.source_name_allowed("research/reproducibility/v2/other.zip")
    evidence.build_public_source_archive(evidence.ROOT, tmp_path / "source.zip")
    with zipfile.ZipFile(tmp_path / "source.zip") as archive:
        assert archive.read(name) == (evidence.ROOT / name).read_bytes()
        for member in ("public_ct_v2_summary.json", "public_ct_v2_transitions.json",
                       "public_ct_v2_release_record.json"):
            path = f"research/reproducibility/v2/{member}"
            assert archive.read(path) == (evidence.ROOT / path).read_bytes()
    evidence.validate_archive(tmp_path / "source.zip")

    def record_zip(members):
        path = tmp_path / "root" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w") as archive:
            for member, text in members.items():
                archive.writestr(member, text)

    record_zip({"bhsd-records.json": json.dumps([{"case_id": "ID_1", "status": "completed"}])})
    assert evidence.public_record_archive(tmp_path / "root", name)
    for members in (
        {"bhsd-records.json": json.dumps([{"image": "/Users/someone/ct.nii.gz"}])},
        {"scan.nii.gz": "pixels"}, {"nested/bhsd-records.json": "[]"},
        {"bhsd-records.json": "not json"}, {},
    ):
        record_zip(members)
        with pytest.raises(ValueError):
            evidence.public_record_archive(tmp_path / "root", name)
    with pytest.raises(ValueError, match="allowlist"):
        evidence.public_record_archive(tmp_path / "root", "research/reproducibility/v2/other.zip")


def test_release_record_of_the_rerun_is_valid_historical_evidence(tmp_path, monkeypatch):
    record = evidence.ROOT / "research/reproducibility/v2/public_ct_v2_release_record.json"
    payload = json.loads(record.read_text(encoding="utf-8"))
    assert payload["release"] == "v0.2.0"
    if evidence.RELEASE != payload["release"]:
        with pytest.raises(ValueError, match="explicitly attest release"):
            evidence._validate_current(payload, "public_evaluation")
    monkeypatch.setattr(evidence, "RELEASE", payload["release"])
    evidence._validate_current(payload, "public_evaluation")
    # Accounting only: every case is completed or failed, cohort by cohort.
    assert payload["attempted"] == sum(c["denominator"] for c in payload["cohorts"].values())
    assert all(c["completed"] + c["failed"] == c["denominator"]
               for c in payload["cohorts"].values())
    assert payload["independent_validation"] is False and payload["clinical_validation"] is False
    for name, digest in payload["evidence_sha256"].items():
        assert evidence.sha256(record.parent / name) == digest
    inputs = current_inputs(tmp_path)
    inputs["public_evaluation"] = record
    evidence.build_technical_evidence(evidence.ROOT, tmp_path / "evidence.zip",
                                      historical_files=(), **inputs)
    with zipfile.ZipFile(tmp_path / "evidence.zip") as archive:
        names = set(archive.namelist())
        current = json.loads(archive.read("current/public_evaluation.json"))
        summary = "research/reproducibility/v2/public_ct_v2_summary.json"
        assert archive.read(summary) == (evidence.ROOT / summary).read_bytes()
    assert {"research/reproducibility/v2/public_ct_v2_records.zip",
            "research/reproducibility/v2/public_ct_v2_transitions.json",
            "research/protocols/public_ct_v2/accepted_regressions.json",
            "research/protocols/public_ct_v2_corrected_rerun.md"} <= names
    assert "[redacted]" not in json.dumps(current)
    assert current["cohorts"] == payload["cohorts"]
    evidence.validate_archive(tmp_path / "evidence.zip")


def _minimal_source(root):
    for name in evidence.REQUIRED_SOURCE_MEMBERS:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}" if name.endswith(".json") else "# public source\n")
    rio_name = "research/reproducibility/rio_demo.json"
    write_json(root / rio_name, json.loads((evidence.ROOT / rio_name).read_text(encoding="utf-8")))
    write_json(root / "research/golden/source_manifest.json", {"src/autohijdra/domain.py": "a" * 64})
    write_json(root / "resources/datasets.json", {"datasets": []})


def test_listed_private_names_are_replaced_in_prose_and_refused_elsewhere(tmp_path):
    root = tmp_path / "repo"
    _minimal_source(root)
    listed = root / evidence.PRIVATE_IDENTIFIER_FILE
    listed.parent.mkdir(parents=True)
    listed.write_text("# not published\nprivatestore99\n")
    (root / "docs/NOTE.md").write_text("Results were kept in the `PrivateStore99` account.\n")
    evidence.build_public_source_archive(root, tmp_path / "source.zip")
    with zipfile.ZipFile(tmp_path / "source.zip") as archive:
        names = archive.namelist()
        note = archive.read("docs/NOTE.md").decode()
        assert all(b"privatestore99" not in archive.read(name).lower() for name in names)
    assert evidence.PRIVATE_IDENTIFIER_MARK in note
    assert evidence.PRIVATE_IDENTIFIER_FILE not in names
    (root / "src/autohijdra/upload.py").write_text('ACCOUNT = "privatestore99"\n')
    with pytest.raises(ValueError, match="src/autohijdra/upload.py"):
        evidence.build_public_source_archive(root, tmp_path / "refused.zip")
    assert not (tmp_path / "refused.zip").exists()
    listed.write_text("abc\n")
    with pytest.raises(ValueError, match="six characters"):
        evidence.private_identifiers(root)
    assert evidence.private_identifiers(tmp_path / "absent") == ()


def test_no_listed_private_name_is_in_the_real_source_archive(tmp_path):
    identifiers = evidence.private_identifiers(evidence.ROOT)
    evidence.build_public_source_archive(evidence.ROOT, tmp_path / "source.zip")
    with zipfile.ZipFile(tmp_path / "source.zip") as archive:
        assert "research/tools/run_swin_replication.py" not in archive.namelist()
        for name in archive.namelist():
            data = archive.read(name).lower()
            assert not any(identifier.lower().encode() in data for identifier in identifiers), name


def test_published_ignore_file_is_the_fixed_public_one_not_the_maintainers(tmp_path):
    root = tmp_path / "repo"
    _minimal_source(root)
    (root / ".gitignore").write_text("research/private_project/\n")
    evidence.build_public_source_archive(root, tmp_path / "source.zip")
    with zipfile.ZipFile(tmp_path / "source.zip") as archive:
        published = archive.read(".gitignore")
    assert published == evidence.PUBLIC_GITIGNORE and b"private_project" not in published
    for line in (b"__pycache__/", b"*.py[cod]", b".research-cache/", b"*.nii.gz", b"*.dcm", b"*.pth"):
        assert line in published.splitlines()
