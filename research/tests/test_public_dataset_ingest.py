import hashlib
import io
import json
from pathlib import Path
import stat
import tarfile
import urllib.error
import zipfile

import nibabel as nib
import numpy as np
import pytest

from research.tools import public_dataset_ingest as ingest
from research.tools.benchmark_contracts import validate_case_contract


REGISTRY = Path(__file__).resolve().parents[2] / "resources/datasets.json"


def dataset():
    return {
        "id": "fixture", "access": {"automatic_download": True},
        "input_domain": "clinical_ncct_hu_unverified",
        "input_domain_source": "https://example.test/source",
        "label_semantics": {
            "target": "SAH_IVH", "allowed_labels": [0, 1, 2, 3, 4, 5],
            "foreground_labels": [3, 4], "source": "https://example.test/labels",
        },
    }


def case_map(tmp_path):
    for name in ("b", "a"):
        nib.save(nib.Nifti1Image(np.full((3, 4, 5), 40, dtype=np.int16), np.eye(4)),
                 tmp_path / f"{name}.nii.gz")
        mask = np.zeros((3, 4, 5), dtype=np.uint8)
        mask[0, 0, 0] = 4
        nib.save(nib.Nifti1Image(mask, np.eye(4)), tmp_path / f"{name}_mask.nii.gz")
    return {
        "cases": [{
            "case_id": name, "patient_id": f"patient-{name}",
            "patient_id_source": "source-id-table", "split": "test",
            "split_source": "source-split", "image": f"{name}.nii.gz",
            "reference": f"{name}_mask.nii.gz",
        } for name in ("b", "a")],
        "selection": {"splits": ["test"]},
    }


def test_registry_primary_sources_and_eligibility():
    registry = json.loads(REGISTRY.read_text())
    by_id = {d["id"]: d for d in registry["datasets"]}
    assert registry["excluded_datasets"][0]["id"] == "hemorica"
    assert "hemorica" not in by_id
    assert by_id["rio_hortega_sah_segmentation"]["input_domain"] != "clinical_ncct_hu"
    assert by_id["bhsd_pixel_192"]["license"] != "MIT"
    assert by_id["bhsd_pixel_192"]["label_semantics"]["foreground_labels"] == [3, 4]
    assert by_id["seg_cq500"]["label_semantics"]["target"] == "all_ICH"
    assert not by_id["instance2022"]["access"]["automatic_download"]
    for entry in by_id.values():
        for spec in entry["files"]:
            assert spec["checksum"]["provenance"] == "upstream"
            assert spec["checksum"]["source"].startswith("https://")
            assert spec["size_bytes"] > 0


def test_binary_ich_cannot_enter_sah_benchmark():
    spec = ingest.dataset_from(REGISTRY, "seg_cq500")
    item = {"input_domain": "clinical_ncct_hu", "input_domain_source": "source",
            "reference": "mask", "reference_semantics": spec["label_semantics"]}
    with pytest.raises(ValueError, match="SAH_IVH"):
        validate_case_contract(item, {"input_domain": "clinical_ncct_hu"})


def test_inventory_deterministic_and_exclusive_output(tmp_path):
    (tmp_path / "z").write_bytes(b"z")
    (tmp_path / "a").write_bytes(b"a")
    first = ingest.inventory(tmp_path)
    assert first == ingest.inventory(tmp_path)
    assert [x["path"] for x in first] == ["a", "z"]
    assert first[0]["sha256"] == hashlib.sha256(b"a").hexdigest()
    output = tmp_path / "inventory.json"
    ingest.write_json(output, first)
    with pytest.raises(FileExistsError):
        ingest.write_json(output, [])


def test_inventory_rejects_symlinks(tmp_path):
    (tmp_path / "target").write_bytes(b"a")
    (tmp_path / "link").symlink_to(tmp_path / "target")
    with pytest.raises(ValueError, match="links"):
        ingest.inventory(tmp_path)


@pytest.mark.parametrize("name", ["../escape", "/absolute", "a/../../b", r"a\b", "C:drive", "a\x00b"])
def test_zip_traversal_rejected_before_writes(tmp_path, name):
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as stream:
        stream.writestr("safe", b"safe")
        info = zipfile.ZipInfo(name)
        # Preserve malicious names: Windows ZipInfo normalizes backslashes.
        info.filename = name
        stream.writestr(info, b"bad")
    with pytest.raises(ValueError, match="unsafe"):
        ingest.safe_extract(archive, tmp_path / "out")
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("names", [("A", "a"), ("a", "a/b")])
def test_archive_collisions_fail_before_writes(tmp_path, names):
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as stream:
        for name in names:
            stream.writestr(name, b"data")
    with pytest.raises(ValueError, match="colli"):
        ingest.safe_extract(archive, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_zip_symlink_and_budget_rejected(tmp_path):
    archive = tmp_path / "link.zip"
    info = zipfile.ZipInfo("link")
    info.create_system = 3
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    with zipfile.ZipFile(archive, "w") as stream:
        stream.writestr(info, "../outside")
    with pytest.raises(ValueError, match="links"):
        ingest.safe_extract(archive, tmp_path / "out")
    archive = tmp_path / "budget.zip"
    with zipfile.ZipFile(archive, "w") as stream:
        stream.writestr("big", b"abc")
    with pytest.raises(ValueError, match="budget"):
        ingest.safe_extract(archive, tmp_path / "out", max_bytes=2)
    with pytest.raises(ValueError, match="budget"):
        ingest.safe_extract(archive, tmp_path / "out", max_members=0)


@pytest.mark.parametrize("kind", [tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE])
def test_tar_special_files_rejected(tmp_path, kind):
    archive = tmp_path / "bad.tar"
    with tarfile.open(archive, "w") as stream:
        info = tarfile.TarInfo("special")
        info.type = kind
        info.linkname = "../escape"
        stream.addfile(info)
    with pytest.raises(ValueError, match="links"):
        ingest.safe_extract(archive, tmp_path / "out")


@pytest.mark.parametrize("kind", ["zip", "tar"])
def test_safe_extract_regular_archive(tmp_path, kind):
    archive = tmp_path / f"good.{kind}"
    if kind == "zip":
        with zipfile.ZipFile(archive, "w") as stream:
            stream.writestr("directory/file", b"hello")
    else:
        with tarfile.open(archive, "w") as stream:
            info = tarfile.TarInfo("directory/file")
            info.size = 5
            stream.addfile(info, io.BytesIO(b"hello"))
    ingest.safe_extract(archive, tmp_path / "out")
    assert (tmp_path / "out/directory/file").read_bytes() == b"hello"
    with pytest.raises(FileExistsError):
        ingest.safe_extract(archive, tmp_path / "out")


def test_rar_fails_closed(tmp_path):
    archive = tmp_path / "source.rar"
    archive.write_bytes(b"not downloaded")
    with pytest.raises(ValueError, match="RAR"):
        ingest.safe_extract(archive, tmp_path / "out")


def mock_download(monkeypatch, payload=b"bytes", *, headers=None, error=None):
    class Response(io.BytesIO):
        url = "https://example.test/bytes"
        def __init__(self):
            super().__init__(payload)
            self.headers = headers or {}

    class Opener:
        def open(self, url, timeout):
            if error:
                raise error
            return Response()

    monkeypatch.setattr(ingest.urllib.request, "build_opener", lambda *args: Opener())
    spec = {
        "name": "fixture.zip", "download_url": "https://example.test/bytes",
        "size_bytes": len(payload),
        "checksum": {"algorithm": "sha256", "value": hashlib.sha256(payload).hexdigest(),
                     "provenance": "upstream", "source": "https://example.test/metadata"},
    }
    source = dataset()
    source["files"] = [spec]
    return source, spec


def test_download_freezes_observation_distinct_from_upstream(tmp_path, monkeypatch):
    source, spec = mock_download(monkeypatch)
    output = tmp_path / "data.zip"
    receipt = ingest.download_file(source, spec, output)
    assert output.read_bytes() == b"bytes"
    assert receipt["upstream_checksum"] == spec["checksum"]
    assert receipt["observed_sha256_provenance"] == "local_observation_not_upstream_authenticity"
    assert json.loads((tmp_path / "data.zip.receipt.json").read_text()) == receipt
    with pytest.raises(FileExistsError):
        ingest.download_file(source, spec, output)


@pytest.mark.parametrize("failure", ["checksum", "size", "budget", "html", "auth"])
def test_failed_download_never_publishes(tmp_path, monkeypatch, failure):
    error = urllib.error.HTTPError("https://example.test", 403, "Forbidden", {}, None)
    source, spec = mock_download(
        monkeypatch, headers={"Content-Type": "text/html"} if failure == "html" else {},
        error=error if failure == "auth" else None,
    )
    if failure == "checksum":
        spec["checksum"]["value"] = "0" * 64
    if failure == "size":
        spec["size_bytes"] += 1
    with pytest.raises((ValueError, urllib.error.HTTPError)):
        ingest.download_file(source, spec, tmp_path / "data.zip",
                             max_bytes=1 if failure == "budget" else 100)
    assert list(tmp_path.iterdir()) == []


def test_missing_checksum_requires_explicit_local_freeze(tmp_path, monkeypatch):
    source, spec = mock_download(monkeypatch)
    del spec["checksum"]
    with pytest.raises(ValueError, match="explicitly"):
        ingest.download_file(source, spec, tmp_path / "data")
    receipt = ingest.download_file(source, spec, tmp_path / "data", freeze_observed=True)
    assert receipt["upstream_checksum"] is None


def test_access_and_noncommercial_gate_before_network(tmp_path, monkeypatch):
    source, spec = mock_download(monkeypatch)
    source["access"]["requires_noncommercial_acknowledgement"] = True
    with pytest.raises(ValueError, match="noncommercial"):
        ingest.download_file(source, spec, tmp_path / "data")
    source["access"]["automatic_download"] = False
    with pytest.raises(ValueError, match="block"):
        ingest.download_file(source, spec, tmp_path / "data", noncommercial=True)


def test_non_https_and_unregistered_files_rejected(tmp_path, monkeypatch):
    source, spec = mock_download(monkeypatch)
    with pytest.raises(ValueError, match="not registered"):
        ingest.download_file(source, {**spec, "name": "other"}, tmp_path / "data")
    spec["download_url"] = "http://example.test"
    with pytest.raises(ValueError, match="HTTPS"):
        ingest.download_file(source, spec, tmp_path / "data")


def test_audit_deterministic_image_only_inputs(tmp_path):
    mapping = case_map(tmp_path)
    result = ingest.audit_cohort(dataset(), tmp_path, mapping)
    assert result == ingest.audit_cohort(dataset(), tmp_path, mapping)
    assert [x["case_id"] for x in result["inference_manifest"]["cases"]] == ["a", "b"]
    assert all("reference" not in x and "reference_semantics" not in x
               for x in result["inference_manifest"]["cases"])
    assert result["case_audits"][0]["observed_reference_labels"] == [0, 4]
    assert result["training_overlap"] == "unknown"
    assert not result["clinical_hijdra_validation"]
    assert result["case_audits"][0]["spatial_units"] == "unknown"
    assert result["case_audits"][0]["spacing_mm"] is None


def test_copied_mask_cannot_be_inference_input(tmp_path):
    mapping = case_map(tmp_path)
    (tmp_path / "copied.nii.gz").write_bytes((tmp_path / "a_mask.nii.gz").read_bytes())
    mapping["cases"][0]["image"] = "copied.nii.gz"
    with pytest.raises(ValueError, match="mask bytes"):
        ingest.audit_cohort(dataset(), tmp_path, mapping)


@pytest.mark.parametrize("field", ["patient_id", "patient_id_source", "split", "split_source"])
def test_missing_identity_provenance_rejected(tmp_path, field):
    mapping = case_map(tmp_path)
    del mapping["cases"][0][field]
    with pytest.raises(ValueError, match=field):
        ingest.audit_cohort(dataset(), tmp_path, mapping)


def test_patient_split_leakage_checked_before_selection(tmp_path):
    mapping = case_map(tmp_path)
    mapping["cases"][0]["patient_id"] = mapping["cases"][1]["patient_id"]
    mapping["cases"][0]["split"] = "train"
    mapping["selection"] = {"splits": ["test"]}
    with pytest.raises(ValueError, match="patient crosses"):
        ingest.audit_cohort(dataset(), tmp_path, mapping)


@pytest.mark.parametrize("failure", ["id", "image", "reference_input", "traversal", "labels_selection"])
def test_case_map_leakage_and_invalid_selection(tmp_path, failure):
    mapping = case_map(tmp_path)
    if failure == "id":
        mapping["cases"][0]["case_id"] = "a"
    elif failure == "image":
        mapping["cases"][0]["image"] = "a.nii.gz"
    elif failure == "reference_input":
        mapping["cases"][0]["image"] = "a_mask.nii.gz"
    elif failure == "traversal":
        mapping["cases"][0]["image"] = "../outside.nii.gz"
    else:
        mapping["selection"] = {"foreground_labels": [4]}
    with pytest.raises(ValueError):
        ingest.audit_cohort(dataset(), tmp_path, mapping)


@pytest.mark.parametrize("value", [6, 0.5, np.nan, np.inf])
def test_invalid_reference_values_rejected(tmp_path, value):
    mapping = case_map(tmp_path)
    labels = np.zeros((3, 4, 5), dtype=np.float32)
    labels[0, 0, 0] = value
    nib.save(nib.Nifti1Image(labels, np.eye(4)), tmp_path / "a_mask.nii.gz")
    with pytest.raises(ValueError, match="label"):
        ingest.audit_cohort(dataset(), tmp_path, mapping)


def test_mask_geometry_and_unknown_semantics_rejected(tmp_path):
    mapping = case_map(tmp_path)
    affine = np.eye(4)
    affine[0, 3] = 10
    nib.save(nib.Nifti1Image(np.zeros((3, 4, 5), dtype=np.uint8), affine),
             tmp_path / "a_mask.nii.gz")
    with pytest.raises(ValueError, match="geometry"):
        ingest.audit_cohort(dataset(), tmp_path, mapping)
    mapping = case_map(tmp_path)
    source = dataset()
    source["label_semantics"]["allowed_labels"] = None
    with pytest.raises(ValueError, match="unverified"):
        ingest.audit_cohort(source, tmp_path, mapping)


def test_qform_sform_conflict_rejected(tmp_path):
    mapping = case_map(tmp_path)
    scan = nib.load(tmp_path / "a.nii.gz")
    affine = np.eye(4)
    affine[0, 3] = 20
    scan.set_qform(affine, code=1)
    nib.save(scan, tmp_path / "a.nii.gz")
    with pytest.raises(ValueError, match="qform"):
        ingest.audit_cohort(dataset(), tmp_path, mapping)


def test_selection_limit_is_id_sorted_and_no_reference_based(tmp_path):
    mapping = case_map(tmp_path)
    mapping["selection"] = {"limit": 1}
    output = ingest.audit_cohort(dataset(), tmp_path, mapping)
    assert output["inference_manifest"]["cases"][0]["case_id"] == "a"
    mapping["selection"] = {"case_ids": ["missing"]}
    with pytest.raises(ValueError, match="unknown"):
        ingest.audit_cohort(dataset(), tmp_path, mapping)


def test_dataset_below_a_symlinked_parent_is_audited(tmp_path):
    """/tmp and /var are symlinks on macOS; cluster home directories often are."""
    real = tmp_path / "real"
    (real / "data").mkdir(parents=True)
    mapping = case_map(real / "data")
    (tmp_path / "link").symlink_to(real, target_is_directory=True)
    through_parent = ingest.audit_cohort(dataset(), tmp_path / "link" / "data", mapping)
    direct = ingest.audit_cohort(dataset(), real / "data", mapping)
    assert through_parent == direct
    image = Path(through_parent["inference_manifest"]["cases"][0]["image"])
    assert image == (real / "data" / "a.nii.gz").resolve()
    # A symlink that names the dataset root itself is resolved the same way.
    (tmp_path / "root-link").symlink_to(real / "data", target_is_directory=True)
    assert ingest.audit_cohort(dataset(), tmp_path / "root-link", mapping) == direct


def test_symlink_inside_the_case_tree_is_still_refused(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    mapping = case_map(data)
    outside = tmp_path / "outside.nii.gz"
    (data / "a.nii.gz").rename(outside)
    (data / "a.nii.gz").symlink_to(outside)
    with pytest.raises(ValueError, match="links"):
        ingest.audit_cohort(dataset(), data, mapping)
    with pytest.raises(ValueError, match="symlinks"):
        ingest._local_file(data, "a.nii.gz")
    # A linked directory inside the tree is refused as well.
    (data / "a.nii.gz").unlink()
    (tmp_path / "elsewhere").mkdir()
    outside.rename(tmp_path / "elsewhere" / "a.nii.gz")
    (data / "nested").symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    with pytest.raises(ValueError, match="symlinks"):
        ingest._local_file(data, "nested/a.nii.gz")
