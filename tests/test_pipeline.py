from pathlib import Path

import numpy as np

from autohijdra.io import save_nifti
import pytest

from autohijdra.pipeline import (
    ArtifactIntegrityError,
    run_imported_mask_case,
    verify_evidence_artifacts,
)
from autohijdra.volume import Volume


def synthetic_atlas(tmp_path: Path, image: Volume) -> Path:
    directory = tmp_path / "atlas"
    labels = np.zeros(image.shape, dtype=np.uint8)
    for region_id, indices in enumerate(np.array_split(np.arange(image.shape[0]), 14), start=1):
        labels[indices, :, :] = region_id
    save_nifti(image, directory / "template_2mm.nii.gz")
    save_nifti(Volume(labels, image.affine), directory / "hijdra_regions_2mm.nii.gz")
    return directory


def test_imported_mask_pipeline_prefills_fourteen_regions(tmp_path: Path) -> None:
    affine = np.diag([1.0, 1.0, 2.0, 1.0])
    image = Volume(np.zeros((64, 64, 48), dtype=np.float32), affine)
    mask_data = np.zeros(image.shape, dtype=np.uint8)
    mask_data[20:44, 20:44, 12:36] = 1
    mask = Volume(mask_data, affine)
    image_path = tmp_path / "image.nii.gz"
    mask_path = tmp_path / "mask.nii.gz"
    save_nifti(image, image_path)
    save_nifti(mask, mask_path)

    session, evidence = run_imported_mask_case(
        image_path, mask_path, case_id="case",
        atlas_directory=synthetic_atlas(tmp_path, image),
    )

    assert len(session.regions) == 14
    assert all(region.reviewed_grade is None for region in session.regions.values())
    assert evidence["localization"]["provisional"]
    assert evidence["measurements"]["conserved"]
    verify_evidence_artifacts(evidence)
    assert evidence["artifacts"]["image"]["sha256"]
    mask_path.unlink()
    with pytest.raises(ArtifactIntegrityError, match="missing"):
        verify_evidence_artifacts(evidence)


def test_imported_multiclass_pipeline_does_not_count_ventricle_as_blood(tmp_path: Path) -> None:
    affine = np.eye(4)
    image = Volume(np.zeros((32, 32, 32), dtype=np.float32), affine)
    labels = np.zeros(image.shape, dtype=np.uint8)
    labels[10:12, 10:12, 10:12] = 1
    labels[20:22, 20:22, 20:22] = 3
    image_path = tmp_path / "image.nii.gz"
    mask_path = tmp_path / "labels.nii.gz"
    save_nifti(image, image_path)
    save_nifti(Volume(labels, affine), mask_path)

    _, evidence = run_imported_mask_case(
        image_path,
        mask_path,
        case_id="case",
        blood_labels=(1, 2),
        atlas_directory=synthetic_atlas(tmp_path, image),
    )

    assert evidence["segmentation"]["blood_labels"] == [1, 2]
    assert evidence["measurements"]["foreground_voxels"] == 8


@pytest.fixture
def known_registration(monkeypatch):
    """Use the identity physical transform instead of intensity registration:
    these tests construct scans that are already aligned with their atlas."""
    import SimpleITK as sitk
    from autohijdra.anatomy import HybridPatientAtlas

    def register(cls, fixed_data, fixed_affine, moving_data, moving_affine):
        return sitk.Transform(3, sitk.sitkIdentity), {"stages": ("test-identity",)}

    monkeypatch.setattr(HybridPatientAtlas, "_register", classmethod(register))


def slab_atlas(directory: Path, shape: tuple[int, int, int], affine: np.ndarray) -> Path:
    """Fourteen regions as equal slabs along the atlas x axis."""
    labels = np.zeros(shape, dtype=np.uint8)
    for region_id, indices in enumerate(np.array_split(np.arange(shape[0]), 14), start=1):
        labels[indices] = region_id
    save_nifti(Volume(np.zeros(shape, dtype=np.float32), affine), directory / "template_2mm.nii.gz")
    save_nifti(Volume(labels, affine), directory / "hijdra_regions_2mm.nii.gz")
    return directory


def test_region_outside_the_field_of_view_abstains_alone(
        tmp_path: Path, known_registration) -> None:
    from autohijdra.application.estimates import apply_estimates
    from autohijdra.domain import CISTERN_REGIONS, Region
    from autohijdra.scoring.rules import REGION_UNAVAILABLE_PREFIX

    # The atlas spans 70 mm along x; the scan stops at 65 mm, so the last slab
    # (region 14, fourth ventricle) lies wholly outside the scan.
    atlas = slab_atlas(tmp_path / "atlas", (70, 24, 24), np.eye(4))
    image = Volume(np.zeros((65, 24, 24), dtype=np.float32), np.eye(4))
    image_path, mask_path = tmp_path / "image.nii.gz", tmp_path / "mask.nii.gz"
    save_nifti(image, image_path)
    save_nifti(Volume(np.zeros(image.shape, dtype=np.uint8), image.affine), mask_path)

    session, evidence = run_imported_mask_case(
        image_path, mask_path, case_id="cropped", atlas_directory=atlas,
        artifact_directory=tmp_path / "artifacts", blood_labels=(1,),
    )
    fourth = Region.FOURTH_VENTRICLE.value
    proposals = evidence["proposals"]
    assert len(proposals) == 14
    available = {name: row for name, row in proposals.items() if row["grade"] is not None}
    assert len(available) == 13 and fourth not in available
    assert all(row["grade"] == 0 and row["status"] == "unvalidated" for row in available.values())
    assert proposals[fourth]["status"] == "abstained"
    assert proposals[fourth]["reason"] == (
        REGION_UNAVAILABLE_PREFIX
        + "Region is absent from the localized anatomy (outside the scan field of view)."
    )
    localization = evidence["localization"]
    assert localization["case_qc_passed"] is True
    assert localization["region_qc"][fourth] == {
        "valid": False,
        "reason": "Region is absent from the localized anatomy (outside the scan field of view).",
    }
    assert all(row == {"valid": True, "reason": None}
               for name, row in localization["region_qc"].items() if name != fourth)
    assert localization["region_availability"][fourth] == {
        "present": False, "voxels": 0, "source": "atlas", "fov_coverage": 0.0,
        "reason": "outside the scan field of view",
    }
    scopes = {check["name"]: check["scope"] for check in localization["qc"]}
    assert scopes == {
        "three_dimensional": "case", "nonnegative_labels": "case",
        "no_unexpected_labels": "case", "expected_regions_present": "region",
        "region_volume_bounds": "region",
    }

    # Reviewing the 13 available regions gives a cistern subtotal, while the
    # ventricular and combined totals stay null: missing is never zero.
    assert session.regions[fourth].proposed_grade is None
    for region in Region:
        if region.value != fourth:
            session.accept(region.value)
    assert session.reviewed_totals == {"cistern": 0, "ventricle": None, "total": None}
    assert not session.is_complete

    estimated = apply_estimates({**session.to_dict(), "evidence": evidence})
    estimates = estimated["evidence"]["estimates"]
    assert estimates["totals"] == {"cistern": 0, "ventricle": None, "total": None}
    assert estimates["regions"][fourth]["grade"] is None
    assert estimates["regions"][fourth]["reason"] == (
        "Region is absent from the localized anatomy (outside the scan field of view)."
    )
    assert all(estimates["regions"][region.value]["grade"] == 0 for region in CISTERN_REGIONS)


def test_case_scope_qc_failure_still_withdraws_every_region(
        tmp_path: Path, known_registration) -> None:
    # A label the protocol does not define is a structural, case-level fault.
    directory = tmp_path / "atlas"
    labels = np.zeros((70, 24, 24), dtype=np.uint8)
    for region_id, indices in enumerate(np.array_split(np.arange(70), 14), start=1):
        labels[indices] = region_id
    labels[0, 0, 0] = 15
    save_nifti(Volume(np.zeros(labels.shape, dtype=np.float32), np.eye(4)),
               directory / "template_2mm.nii.gz")
    save_nifti(Volume(labels, np.eye(4)), directory / "hijdra_regions_2mm.nii.gz")
    image = Volume(np.zeros((70, 24, 24), dtype=np.float32), np.eye(4))
    image.data[1, 1, 1] = 1  # not the atlas grid's data, so registration is "run"
    image_path, mask_path = tmp_path / "image.nii.gz", tmp_path / "mask.nii.gz"
    save_nifti(image, image_path)
    save_nifti(Volume(np.zeros(image.shape, dtype=np.uint8), image.affine), mask_path)
    _, evidence = run_imported_mask_case(
        image_path, mask_path, case_id="unexpected", atlas_directory=directory,
        blood_labels=(1,))
    assert evidence["localization"]["case_qc_passed"] is False
    assert all(row["grade"] is None and row["reason"] == "Localization or measurement QC did not pass."
               for row in evidence["proposals"].values())
    assert all(row == {"valid": False, "reason": None}
               for row in evidence["localization"]["region_qc"].values())


def test_gantry_tilted_case_runs_end_to_end_on_its_native_grid(
        tmp_path: Path, known_registration) -> None:
    """A tilted CT as public datasets store it: sheared sform, shear-stripped
    qform, mask rewritten with float32 rounding. Previously each of these
    stopped the case; now it is measured on its own voxels."""
    import nibabel as nib

    from autohijdra.application.estimates import apply_estimates
    from autohijdra.domain import Region
    from autohijdra.io import load_nifti

    angle = np.radians(20)
    affine = np.eye(4)
    affine[:3, 0] = (1.0, 0.0, 0.0)
    affine[:3, 1] = (0.0, np.cos(angle), np.sin(angle))
    affine[:3, 2] = (0.0, 0.0, 2.0)
    affine[:3, 3] = (0.37, -11.3, 7.9)
    shape = (56, 40, 24)
    # The orthogonal atlas covers the tilted scan's whole physical extent.
    atlas_affine = np.eye(4)
    atlas_affine[:3, 3] = (0.37, -13.3, 5.9)
    atlas = slab_atlas(tmp_path / "atlas", (56, 44, 66), atlas_affine)

    blood = np.zeros(shape, dtype=np.uint8)
    blood[2:4, 10:14, 8:12] = 1       # region 1 (cistern)
    blood[49:51, 10:30, 4:20] = 1     # region 13 (third ventricle)
    image_path, mask_path = tmp_path / "ct.nii.gz", tmp_path / "blood.nii.gz"
    for path, data, stored in (
        (image_path, np.zeros(shape, dtype=np.int16), affine),
        (mask_path, blood, affine.astype(np.float32).astype(np.float64)),
    ):
        nifti = nib.Nifti1Image(data, stored)
        nifti.set_sform(stored, code=1)
        nifti.set_qform(stored, code=1, strip_shears=True)
        nib.save(nifti, path)

    session, evidence = run_imported_mask_case(
        image_path, mask_path, case_id="tilted", atlas_directory=atlas,
        artifact_directory=tmp_path / "artifacts",
    )
    geometry = evidence["geometry"]
    assert geometry["header_policy"] == "auto"
    assert geometry["image_header"]["conflict"] is True
    assert geometry["image_header"]["conflict_explained_by_shear"] is True
    assert geometry["image_header"]["resolution"] == "sform"
    assert geometry["mask_header"]["resolution"] == "sform"
    assert geometry["grid"]["grid_kind"] == "sheared"
    assert geometry["grid"]["shear_angle_degrees"] == pytest.approx(20.0, abs=1e-3)
    assert evidence["dependencies"]["segmentation_labels"]["grid_displacement_mm"] < 1e-4

    # Anatomy is stored on the scan's own (sheared) grid and is the atlas
    # label at each voxel's world position: slabs along x, whatever the tilt.
    localization = load_nifti(Path(evidence["artifacts"]["localization"]["path"]))
    np.testing.assert_allclose(localization.affine, affine, atol=1e-5)
    expected = np.broadcast_to((np.arange(56) // 4 + 1)[:, None, None], shape)
    np.testing.assert_array_equal(localization.data, expected)
    assert evidence["localization"]["case_qc_passed"]
    assert all(row["valid"] for row in evidence["localization"]["region_qc"].values())

    # Volumes use the true voxel volume (shear leaves the determinant alone).
    measurements = evidence["measurements"]
    voxel_ml = 1.0 * np.cos(angle) * 2.0 / 1000
    assert measurements["voxel_volume_ml"] == pytest.approx(voxel_ml, rel=1e-6)
    assert measurements["total_volume_ml"] == pytest.approx(int(blood.sum()) * voxel_ml, rel=1e-6)
    assert measurements["foreground_voxels"] == int(blood.sum())
    assert measurements["unassigned_voxels"] == 0
    proposals = evidence["proposals"]
    assert len(proposals) == 14
    untouched = [name for name in proposals
                 if name not in {Region.INTERHEMISPHERIC_FISSURE.value, Region.THIRD_VENTRICLE.value}]
    assert all(proposals[name]["grade"] == 0 for name in untouched)
    assert proposals[Region.INTERHEMISPHERIC_FISSURE.value]["status"] == "abstained"

    # The research estimator no longer rejects the grid.
    estimated = apply_estimates({**session.to_dict(), "evidence": evidence})
    estimates = estimated["evidence"]["estimates"]
    assert estimates["geometry"]["grid_kind"] == "sheared"
    assert estimates["geometry"]["mode"] == "resampled"
    assert estimates["geometry"]["slice_axis"] == 2
    assert all(row["grade"] is not None for row in estimates["regions"].values())
    assert estimates["regions"][Region.INTERHEMISPHERIC_FISSURE.value]["grade"] >= 1
    assert estimates["regions"][Region.THIRD_VENTRICLE.value]["grade"] >= 1
    assert estimates["totals"]["total"] is not None
    verify_evidence_artifacts(estimated["evidence"])


def test_corrections_keep_per_region_availability(tmp_path: Path, known_registration) -> None:
    from autohijdra.application.corrections import apply_corrections
    from autohijdra.domain import Region
    from autohijdra.io import load_nifti

    atlas = slab_atlas(tmp_path / "atlas", (70, 24, 24), np.eye(4))
    image = Volume(np.zeros((65, 24, 24), dtype=np.float32), np.eye(4))
    image_path, mask_path = tmp_path / "image.nii.gz", tmp_path / "mask.nii.gz"
    save_nifti(image, image_path)
    save_nifti(Volume(np.zeros(image.shape, dtype=np.uint8), image.affine), mask_path)
    session, evidence = run_imported_mask_case(
        image_path, mask_path, case_id="cropped", atlas_directory=atlas,
        artifact_directory=tmp_path / "artifacts", blood_labels=(1,),
    )
    document = {**session.to_dict(), "evidence": evidence}
    fourth, third = Region.FOURTH_VENTRICLE.value, Region.THIRD_VENTRICLE.value
    reason = (
        "Region unavailable: Region is absent from the localized anatomy "
        "(outside the scan field of view)."
    )

    # Blood-only correction: anatomy is unchanged, so the recorded reason stays.
    blood = np.zeros(image.shape, dtype=np.uint8)
    blood[62, 5:9, 5:9] = 1  # third ventricle slab (voxels 60..64)
    corrected = apply_corrections(document, Volume(blood, image.affine), None, tmp_path / "c1")
    proposals = corrected["evidence"]["proposals"]
    assert proposals[fourth]["grade"] is None and proposals[fourth]["reason"] == reason
    assert proposals[third]["grade"] == 1  # sedimentation rule, unaffected
    assert "Region unavailable" not in proposals[third]["reason"]
    assert sum(row["grade"] == 0 for row in proposals.values()) == 12
    localization = corrected["evidence"]["localization"]
    assert localization["case_qc_passed"] is True
    assert localization["region_qc"][fourth]["valid"] is False
    assert localization["region_availability"][fourth]["reason"] == "outside the scan field of view"

    # The reviewer draws the fourth ventricle: it becomes available, and the
    # registration-time availability no longer applies.
    regions = load_nifti(Path(evidence["artifacts"]["localization"]["path"]))
    edited = regions.data.astype(np.uint8)
    edited[64, :, :] = 14
    redrawn = apply_corrections(
        document, Volume(np.zeros(image.shape, dtype=np.uint8), image.affine),
        Volume(edited, image.affine), tmp_path / "c2",
    )
    assert all(row["grade"] == 0 for row in redrawn["evidence"]["proposals"].values())
    assert "region_availability" not in redrawn["evidence"]["localization"]
    assert all(row["valid"] for row in redrawn["evidence"]["localization"]["region_qc"].values())
