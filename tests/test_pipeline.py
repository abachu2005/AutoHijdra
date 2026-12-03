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
