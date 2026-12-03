"""Deterministic 14-label reference-mask demo, NOT automatic CT prediction."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
from typing import Any, Mapping
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener
import zipfile

import nibabel as nib
import numpy as np

from autohijdra.domain import HijdraScore, Region, RegionGrade, GradeStatus
from autohijdra.measurements.features import measure_regions
from autohijdra.scoring.rules import ProvisionalHijdraScorer
from research.tools.build_technical_evidence import (
    RELEASE, ROOT, json_bytes, safe_relative_name, sha256,
)

EXPECTED_GRADES = [index % 4 for index in range(14)]
EXPECTED_TOTALS = {"cistern": 13, "ventricle": 6, "total": 19}
EXPECTED_BLOOD_VOXELS = 76
EXPECTED_LABEL_VOXELS = 20


def synthetic_demo(output: Path) -> dict[str, Any]:
    """Generate CT plus masks on a fixed grid and verify real scoring APIs.

    Categories are explicitly supplied fixture inputs, NOT inferred from CT.
    Full 14-label territories include negative-blood regions.
    """
    if output.exists():
        raise FileExistsError("demo destination must be absent")
    labels = np.broadcast_to(np.arange(1, 15, dtype=np.uint8)[:, None, None], (14, 4, 5)).copy()
    blood = np.zeros(labels.shape, dtype=np.uint8)
    for index, grade in enumerate(EXPECTED_GRADES):
        blood[index, :grade, :4] = 1
    ct = np.where(blood, 70, 35).astype(np.int16)
    affine = np.diag([1.0, 1.0, 2.0, 1.0])
    measurements = measure_regions(blood.astype(bool), labels, affine)
    scorer = ProvisionalHijdraScorer()
    grades = []
    regional = []
    for index, region in enumerate(Region):
        label = index + 1
        proposal = scorer.propose(
            region, territory_fraction=measurements.territory_fraction[label],
            localization_valid=True, qualitative_category=EXPECTED_GRADES[index],
            posterior_fraction=0.75 if EXPECTED_GRADES[index] == 1 else 0.0,
        )
        if proposal.grade != EXPECTED_GRADES[index]:
            raise ValueError("fixture scorer disagrees with expected supplied category")
        grades.append(RegionGrade(region=region, status=GradeStatus.AUTOMATED,
                                  automated_grade=proposal.grade))
        regional.append({
            "region": region.value, "label": label, "grade": proposal.grade,
            "territory_voxels": int(np.count_nonzero(labels == label)),
            "blood_voxels": int(np.count_nonzero(blood[labels == label])),
        })
    score = HijdraScore(grades=tuple(grades))
    result = {
        "release": RELEASE, "status": "passed", "historical": False,
        "data": "synthetic_not_a_patient", "input_route": "reference_mask_with_explicit_categories",
        "automatic_ct_prediction": False, "clinical_validation": False,
        "categories_supplied_explicitly": True, "scorer_version": scorer.version,
        "shape": list(labels.shape), "voxel_volume_ml": measurements.voxel_volume_ml,
        "blood_voxels": measurements.foreground_voxels,
        "assigned_voxels": measurements.assigned_voxels,
        "unassigned_voxels": measurements.unassigned_voxels,
        "blood_volume_ml": measurements.total_volume_ml, "regions": regional,
        "totals": {"cistern": score.cistern_total, "ventricle": score.ventricle_total, "total": score.total},
        "expected_totals": EXPECTED_TOTALS,
        "expected_blood_voxels": EXPECTED_BLOOD_VOXELS,
        "verification": "measure_regions plus source-linked scorer with supplied fixture categories",
    }
    verify_synthetic_result(result)
    output.mkdir(parents=True)
    for name, data in (("SYNTHETIC_ct.nii.gz", ct), ("SYNTHETIC_blood.nii.gz", blood),
                       ("SYNTHETIC_regions.nii.gz", labels)):
        nib.save(nib.Nifti1Image(data, affine), output / name)
    # Reload the actual written masks; verify geometry/counts rather than only
    # validating a self-reported in-memory result.
    disk_labels = nib.load(output / "SYNTHETIC_regions.nii.gz")
    disk_blood = nib.load(output / "SYNTHETIC_blood.nii.gz")
    if not np.array_equal(disk_labels.dataobj, labels) or not np.array_equal(disk_blood.dataobj, blood):
        raise ValueError("saved fixture masks did not roundtrip")
    disk_measurements = measure_regions(np.asarray(disk_blood.dataobj) > 0,
                                        np.asarray(disk_labels.dataobj), disk_labels.affine)
    if disk_measurements.foreground_voxels != EXPECTED_BLOOD_VOXELS:
        raise ValueError("saved mask count did not verify")
    result["artifact_hashes"] = {name: sha256(output / name) for name in
                                 ("SYNTHETIC_ct.nii.gz", "SYNTHETIC_blood.nii.gz", "SYNTHETIC_regions.nii.gz")}
    (output / "synthetic_demo.json").write_bytes(json_bytes(result))
    return result


def verify_synthetic_result(result: Mapping[str, Any]) -> None:
    if any(result.get(key) != value for key, value in {
        "release": RELEASE, "status": "passed", "historical": False,
        "data": "synthetic_not_a_patient", "automatic_ct_prediction": False,
        "clinical_validation": False, "categories_supplied_explicitly": True,
        "input_route": "reference_mask_with_explicit_categories",
        "blood_voxels": EXPECTED_BLOOD_VOXELS, "assigned_voxels": EXPECTED_BLOOD_VOXELS,
        "unassigned_voxels": 0, "shape": [14, 4, 5],
        "totals": EXPECTED_TOTALS, "expected_totals": EXPECTED_TOTALS,
    }.items()):
        raise ValueError("synthetic demo contract mismatch")
    rows = result.get("regions", [])
    if len(rows) != 14:
        raise ValueError("synthetic demo requires all fourteen labels")
    for index, (row, region) in enumerate(zip(rows, Region)):
        if (row.get("label"), row.get("region"), row.get("grade"),
            row.get("territory_voxels"), row.get("blood_voxels")) != (
                index + 1, region.value, EXPECTED_GRADES[index], EXPECTED_LABEL_VOXELS, EXPECTED_GRADES[index] * 4):
            raise ValueError("synthetic regional count/grade mismatch")
    if not np.isclose(result.get("blood_volume_ml", -1), 0.152, rtol=0, atol=1e-12):
        raise ValueError("synthetic physical volume mismatch")


def _public_url(url: str) -> str:
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.hostname not in {"zenodo.org", "doi.org"}
            or parsed.username or parsed.password or parsed.query or parsed.fragment):
        raise ValueError("download URL must be a public upstream HTTPS URL")
    return url


def _download(url: str, destination: Path, *, max_bytes: int) -> None:
    """Stream to an exclusive temporary file; verify final redirect scope."""
    _public_url(url)
    class PublicRedirect(HTTPRedirectHandler):
        def redirect_request(self, request, fp, code, msg, headers, newurl):
            _public_url(newurl)
            return super().redirect_request(request, fp, code, msg, headers, newurl)

    with build_opener(PublicRedirect()).open(url, timeout=60) as response, destination.open("xb") as stream:
        _public_url(response.geturl())
        count = 0
        while chunk := response.read(1024 * 1024):
            count += len(chunk)
            if count > max_bytes:
                raise ValueError("download exceeds expected size limit")
            stream.write(chunk)


def verify_upstream_metadata(spec: Mapping[str, Any], metadata: Mapping[str, Any]) -> dict[str, Any]:
    """Use fresh upstream checksum/license; never repair an uncertain registry."""
    if str(metadata.get("id")) != str(spec["record_id"]):
        raise ValueError("upstream record ID mismatch")
    license_data = metadata.get("metadata", {}).get("license", {})
    license_id = license_data.get("id") if isinstance(license_data, dict) else license_data
    if license_id not in spec["accepted_upstream_license_ids"]:
        raise ValueError("upstream license is absent or not accepted; manual review required")
    entries = [entry for entry in metadata.get("files", []) if entry.get("key") == spec["archive_name"]]
    if len(entries) != 1:
        raise ValueError("expected full upstream archive is unavailable")
    entry = entries[0]
    checksum = entry.get("checksum", "")
    if not re.fullmatch(r"(md5:[0-9a-f]{32}|sha256:[0-9a-f]{64})", checksum):
        raise ValueError("upstream checksum missing or malformed")
    size = entry.get("size")
    if type(size) is not int or not 0 < size <= spec["max_archive_bytes"]:
        raise ValueError("unexpected upstream archive size")
    url = _public_url(entry.get("links", {}).get("self", ""))
    return {"url": url, "bytes": size, "checksum": checksum, "license": license_id}


def _verify_download(path: Path, info: Mapping[str, Any]) -> None:
    algorithm, expected = info["checksum"].split(":")
    digest = hashlib.new(algorithm)
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if path.stat().st_size != info["bytes"] or digest.hexdigest() != expected:
        raise ValueError("upstream archive size/checksum mismatch")


def extract_public_case(archive_path: Path, destination: Path, members: list[str], *,
                        max_uncompressed_bytes: int = 2_000_000_000) -> None:
    """Preflight every archive entry; extract only manifest-selected CT/mask.

    RAR reading uses optional rarfile plus a supported unrar/unar/bsdtar backend;
    never invoke an unchecked external extract-all command.
    """
    wanted = {safe_relative_name(name) for name in members}
    if len(wanted) != len(members) or destination.exists():
        raise ValueError("duplicate members or existing extraction destination")
    if zipfile.is_zipfile(archive_path):
        context = zipfile.ZipFile(archive_path)
        is_rar = False
    else:
        try:
            import rarfile
        except ImportError as error:
            raise RuntimeError("RAR extraction requires rarfile and an unrar/unar/bsdtar backend") from error
        context = rarfile.RarFile(archive_path)
        is_rar = True
    with context as archive:
        entries = archive.infolist()
        seen = set()
        total = 0
        for entry in entries:
            directory = entry.isdir() if is_rar else entry.is_dir()
            name = entry.filename.rstrip("/") if directory else entry.filename
            safe_relative_name(name)
            if name.casefold() in seen:
                raise ValueError("duplicate upstream archive members")
            seen.add(name.casefold())
            total += entry.file_size
            if is_rar:
                unsafe_type = (
                    entry.is_symlink() or bool(getattr(entry, "file_redir", None))
                    or (hasattr(entry, "is_file") and not directory and not entry.is_file())
                )
                encrypted = entry.needs_password()
            else:
                import stat
                mode = entry.external_attr >> 16
                unsafe_type = stat.S_ISLNK(mode) or stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR)
                encrypted = bool(entry.flag_bits & 1)
            if unsafe_type:
                raise ValueError("upstream links/special members are forbidden")
            if encrypted:
                raise ValueError("encrypted upstream members are forbidden")
            if total > max_uncompressed_bytes:
                raise ValueError("upstream archive expansion exceeds limit")
        regular_names = {entry.filename for entry in entries
                         if not (entry.isdir() if is_rar else entry.is_dir())}
        if not wanted.issubset(regular_names):
            raise ValueError("selected CT/reference pair is absent from upstream archive")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
            staging = Path(temporary) / "case"
            staging.mkdir()
            for name in sorted(wanted):
                target = staging / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(name) as stream, target.open("xb") as output:
                    shutil.copyfileobj(stream, output)
            staging.rename(destination)


def public_rio_demo(output: Path, cache: Path, *, spec_path: Path | None = None,
                    metadata_path: Path | None = None, archive_path: Path | None = None) -> dict[str, Any]:
    """Download full licensed upstream archive, then inspect one reference pair.

    No unsupported one-case URL is invented. Pixels remain in private local
    cache/output and do not enter the technical evidence archive.
    """
    spec_path = spec_path or ROOT / "research/reproducibility/rio_demo.json"
    spec = json.loads(spec_path.read_text())
    if output.exists():
        raise FileExistsError("public demo output must be absent")
    cache.mkdir(parents=True, exist_ok=True)
    if metadata_path is None:
        with tempfile.TemporaryDirectory(dir=cache) as temporary:
            downloaded = Path(temporary) / "metadata.json"
            _download(spec["metadata_url"], downloaded, max_bytes=2_000_000)
            metadata = json.loads(downloaded.read_text())
            info = verify_upstream_metadata(spec, metadata)
            # Preserve exact upstream metadata bytes, addressed by hash.
            metadata_path = cache / f"zenodo-metadata-{sha256(downloaded)}.json"
            if not metadata_path.exists():
                shutil.copyfile(downloaded, metadata_path)
    else:
        info = verify_upstream_metadata(spec, json.loads(metadata_path.read_text()))
    if archive_path is None:
        archive_path = cache / spec["archive_name"]
        safe_relative_name(spec["archive_name"])
        if not archive_path.exists():
            with tempfile.TemporaryDirectory(dir=cache) as temporary:
                downloaded = Path(temporary) / "archive"
                _download(info["url"], downloaded, max_bytes=info["bytes"])
                _verify_download(downloaded, info)
                if archive_path.exists():
                    raise FileExistsError("upstream archive appeared during download")
                shutil.copyfile(downloaded, archive_path)
    _verify_download(archive_path, info)
    members = [spec["case"]["ct_member"], spec["case"]["reference_member"]]
    extract_public_case(archive_path, output, members,
                        max_uncompressed_bytes=spec["max_uncompressed_bytes"])
    ct = nib.load(output / members[0])
    reference = nib.load(output / members[1])
    if len(ct.shape) != 3 or ct.shape != reference.shape or not np.allclose(ct.affine, reference.affine):
        raise ValueError("upstream CT/reference geometry mismatch")
    data = np.asarray(reference.dataobj)
    if not np.isfinite(data).all():
        raise ValueError("reference mask contains nonfinite voxels")
    foreground = data > 0
    result = {
        "release": RELEASE, "status": "passed", "historical": False,
        "input_route": "public_reference_mask_demo", "automatic_ct_prediction": False,
        "independent_validation": False, "clinical_validation": False,
        "hijdra_regional_grades_available": False, "hijdra_total": None,
        "reference_foreground_voxels": int(np.count_nonzero(foreground)),
        "shape": list(ct.shape), "record_url": spec["record_url"],
        "license": info["license"], "download_strategy": "full_upstream_archive_then_select_case",
        "source": {
            "archive_name": spec["archive_name"], "archive_sha256": sha256(archive_path),
            "metadata_sha256": sha256(metadata_path), "spec_sha256": sha256(spec_path),
            "ct_member": members[0], "reference_member": members[1],
            "ct_sha256": sha256(output / members[0]), "reference_sha256": sha256(output / members[1]),
        },
    }
    (output / "public_reference_demo.json").write_bytes(json_bytes(result))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    synthetic = commands.add_parser("synthetic")
    synthetic.add_argument("--output", type=Path, required=True)
    verify = commands.add_parser("verify-synthetic")
    verify.add_argument("record", type=Path)
    rio = commands.add_parser("public-rio")
    rio.add_argument("--output", type=Path, required=True)
    rio.add_argument("--cache", type=Path, required=True)
    rio.add_argument("--spec", type=Path)
    rio.add_argument("--metadata", type=Path)
    rio.add_argument("--archive", type=Path)
    args = parser.parse_args()
    if args.command == "synthetic":
        result = synthetic_demo(args.output)
    elif args.command == "verify-synthetic":
        result = json.loads(args.record.read_text())
        verify_synthetic_result(result)
    else:
        result = public_rio_demo(args.output, args.cache, spec_path=args.spec,
                                 metadata_path=args.metadata, archive_path=args.archive)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
