import numpy as np
import nibabel as nib
import pytest

from autohijdra.anatomy import HIJDRA_LABELS, HybridPatientAtlas, ProvisionalNormalizedAtlas
from autohijdra.io import load_nifti
from autohijdra.qc import localization_qc
from autohijdra.volume import Volume


@pytest.fixture
def synthetic_atlas(tmp_path):
    """Small geometric images generated here, never cached/downloaded pixels."""
    atlas_dir = tmp_path / "synthetic-atlas"
    atlas_dir.mkdir()
    shape = (48, 48, 48)
    grid = np.indices(shape, dtype=np.float32)
    # Smooth, asymmetric intensity landmarks exercise real MI registration.
    data = (
        60 * np.exp(-sum(((grid[i] - (21, 25, 23)[i]) / 12) ** 2 for i in range(3)))
        + 25 * np.exp(-sum(((grid[i] - (32, 18, 30)[i]) / 6) ** 2 for i in range(3)))
    ).astype(np.float32)
    affine = np.diag([2.0, 2.0, 2.0, 1.0])
    affine[:3, 3] = (-48, -48, -48)
    labels = ProvisionalNormalizedAtlas().localize(Volume(data, affine)).labels
    assert set(np.unique(labels)) == {0, *HIJDRA_LABELS}
    nib.save(nib.Nifti1Image(data, affine), atlas_dir / "template_2mm.nii.gz")
    nib.save(nib.Nifti1Image(labels.astype(np.uint8), affine),
             atlas_dir / "hijdra_regions_2mm.nii.gz")
    return atlas_dir


def test_provisional_atlas_has_all_fourteen_regions() -> None:
    volume = Volume(np.zeros((96, 96, 64), dtype=np.float32), np.eye(4))
    result = ProvisionalNormalizedAtlas().localize(volume)
    assert result.provisional
    assert set(np.unique(result.labels)) == {0, *HIJDRA_LABELS}
    assert localization_qc(result.labels).passed


def test_hijdra_schema_uses_bilateral_suprasellar_regions() -> None:
    names = set(HIJDRA_LABELS.values())
    assert "left_suprasellar_cistern" in names
    assert "right_suprasellar_cistern" in names
    assert "prepontine_cistern" not in names


def test_hybrid_atlas_uses_patient_extent_and_ventricle_evidence(synthetic_atlas) -> None:
    atlas_dir = synthetic_atlas
    template = load_nifti(atlas_dir / "template_2mm.nii.gz")
    data = np.asarray(template.data, dtype=np.float32)
    segmentation = np.zeros_like(data, dtype=np.uint8)
    reference = load_nifti(atlas_dir / "hijdra_regions_2mm.nii.gz")
    segmentation[np.isin(reference.data, (11, 12))] = 3
    segmentation[np.isin(reference.data, (13, 14))] = 2
    # Extend the synthetic patient evidence beyond the atlas ventricles.
    segmentation[20:23, 25:28, 28:31] = 3
    result = HybridPatientAtlas(atlas_directory=atlas_dir).localize(
        Volume(data, template.affine), segmentation
    )
    assert result.method == "registered-derived-atlas-patient-refined-v2"
    assert set(np.unique(result.labels)) == {0, *HIJDRA_LABELS}
    assert np.count_nonzero(result.labels == 13) > 0
    assert result.metadata["anatomical_validation"] == "qualified-review-pending"
    assert np.array_equal(np.isin(result.labels, (11, 12, 13, 14)),
                          np.isin(segmentation, (2, 3)))
    assert result.metadata["registration"]["patient_ventricle_voxels"] == int(
        np.count_nonzero(segmentation))


def test_registered_atlas_handles_nonidentity_physical_grid(synthetic_atlas) -> None:
    atlas_dir = synthetic_atlas
    template = load_nifti(atlas_dir / "template_2mm.nii.gz")
    shifted = template.affine.copy()
    shifted[0, 3] += 2.0
    result = HybridPatientAtlas(atlas_directory=atlas_dir).localize(
        Volume(np.asarray(template.data), shifted)
    )
    assert result.metadata["registration"]["stages"] == ("rigid", "affine")
    assert set(np.unique(result.labels)) == {0, *HIJDRA_LABELS}
    assert np.array_equal(result.affine, shifted)
