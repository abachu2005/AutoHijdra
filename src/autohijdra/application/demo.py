"""Deterministic 14-label reference-mask demo, NOT automatic CT prediction.

The demo writes a tiny synthetic CT, blood mask and fourteen-label region mask
on a fixed grid and checks the measurement and scoring code against known
totals. It contains no patient data and needs no model, atlas or network.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

import nibabel as nib
import numpy as np

from autohijdra.domain import GradeStatus, HijdraScore, Region, RegionGrade
from autohijdra.measurements.features import measure_regions
from autohijdra.scoring.rules import ProvisionalHijdraScorer

DEMO_FILES = ("SYNTHETIC_ct.nii.gz", "SYNTHETIC_blood.nii.gz", "SYNTHETIC_regions.nii.gz")


def default_release() -> str:
    from autohijdra import __version__

    return f"v{__version__}"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


EXPECTED_GRADES = [index % 4 for index in range(14)]
EXPECTED_TOTALS = {"cistern": 13, "ventricle": 6, "total": 19}
EXPECTED_BLOOD_VOXELS = 76
EXPECTED_LABEL_VOXELS = 20


def synthetic_demo(output: Path, *, release: str | None = None) -> dict[str, Any]:
    """Generate CT plus masks on a fixed grid and verify real scoring APIs.

    Categories are explicitly supplied fixture inputs, NOT inferred from CT.
    Full 14-label territories include negative-blood regions.
    """
    release = release or default_release()
    if output.exists():
        raise FileExistsError(
            f"demo destination already exists: {output}. Choose a new directory or remove it."
        )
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
        "release": release, "status": "passed", "historical": False,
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
    verify_synthetic_result(result, release=release)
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


def verify_synthetic_result(result: Mapping[str, Any], *, release: str | None = None) -> None:
    """Check a demo record against the fixed fixture contract."""
    release = release or default_release()
    if any(result.get(key) != value for key, value in {
        "release": release, "status": "passed", "historical": False,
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
