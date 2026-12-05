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
    assert result.method == "registered-derived-atlas-patient-refined-v3"
    assert set(np.unique(result.labels)) == {0, *HIJDRA_LABELS}
    availability = result.metadata["region_availability"]
    assert list(availability) == list(HIJDRA_LABELS.values())
    assert all(entry["present"] and entry["fov_coverage"] == 1.0 and "reason" not in entry
               for entry in availability.values())
    assert {name: entry["source"] for name, entry in availability.items()} == {
        name: "patient_ventricle" if region_id >= 11 else "atlas"
        for region_id, name in HIJDRA_LABELS.items()
    }
    assert all(entry["voxels"] == np.count_nonzero(result.labels == region_id)
               for region_id, entry in zip(HIJDRA_LABELS, availability.values()))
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


@pytest.fixture
def identity_registration(monkeypatch):
    """Replace mutual-information registration by a known physical transform,
    so the tests below check geometry and availability, not optimisation."""
    import SimpleITK as sitk

    calls = []

    def install(translation_mm=(0.0, 0.0, 0.0)):
        def register(cls, fixed_data, fixed_affine, moving_data, moving_affine):
            calls.append(np.array(fixed_affine, copy=True))
            transform = sitk.TranslationTransform(3, [float(v) for v in translation_mm])
            return transform, {"stages": ("test-known-transform",)}

        monkeypatch.setattr(HybridPatientAtlas, "_register", classmethod(register))
        return calls

    return install


def _atlas(atlas_dir):
    return (load_nifti(atlas_dir / "template_2mm.nii.gz"),
            load_nifti(atlas_dir / "hijdra_regions_2mm.nii.gz"))


def test_region_below_the_field_of_view_abstains_and_the_rest_stay_usable(
        synthetic_atlas, identity_registration) -> None:
    from autohijdra.anatomy.localization import REASON_OUTSIDE_FOV

    identity_registration()
    template, atlas = _atlas(synthetic_atlas)
    # The scan starts above the fourth ventricle (atlas slices 12..18).
    first_slice = 20
    affine = template.affine.copy()
    affine[:3, 3] += template.affine[:3, 2] * first_slice
    result = HybridPatientAtlas(atlas_directory=synthetic_atlas).localize(
        Volume(np.asarray(template.data)[:, :, first_slice:], affine))
    np.testing.assert_array_equal(result.labels, atlas.data[:, :, first_slice:])
    assert set(np.unique(result.labels)) == {0, *range(1, 14)}
    availability = result.metadata["region_availability"]
    fourth = availability["fourth_ventricle"]
    assert fourth == {
        "present": False, "voxels": 0, "source": "atlas", "fov_coverage": 0.0,
        "reason": REASON_OUTSIDE_FOV,
    }
    # Coverage is the fraction of each registered region inside the scan; at
    # 2 mm scan spacing the coverage grid is the scan grid, so it is exact.
    for region_id, name in HIJDRA_LABELS.items():
        whole = np.count_nonzero(atlas.data == region_id)
        inside = np.count_nonzero(atlas.data[:, :, first_slice:] == region_id)
        assert availability[name]["fov_coverage"] == pytest.approx(inside / whole, abs=1e-6)
        assert availability[name]["voxels"] == inside
        assert availability[name]["present"] == (inside > 0)
    assert availability["left_lateral_ventricle"]["fov_coverage"] == 1.0
    assert 0 < availability["left_basal_sylvian_fissure"]["fov_coverage"] < 1
    assert result.metadata["fov_search_padding_mm"] == 150.0

    report = localization_qc(result.labels)
    assert report.case_passed and not report.passed
    assert report.region_valid == {region_id: region_id != 14 for region_id in HIJDRA_LABELS}
    assert list(report.region_reasons) == [14]


def test_region_not_found_within_the_search_padding_has_its_own_reason(
        synthetic_atlas, identity_registration, monkeypatch) -> None:
    from autohijdra.anatomy import localization

    identity_registration()
    monkeypatch.setattr(localization, "FOV_SEARCH_PADDING_MM", 0.0)
    template, _ = _atlas(synthetic_atlas)
    affine = template.affine.copy()
    affine[:3, 3] += template.affine[:3, 2] * 20
    result = HybridPatientAtlas(atlas_directory=synthetic_atlas).localize(
        Volume(np.asarray(template.data)[:, :, 20:], affine))
    fourth = result.metadata["region_availability"]["fourth_ventricle"]
    assert fourth["fov_coverage"] is None and not fourth["present"]
    assert fourth["reason"] == localization.REASON_NOT_FOUND


def test_registration_that_places_no_region_in_the_scan_is_a_case_failure(
        synthetic_atlas, identity_registration) -> None:
    identity_registration(translation_mm=(1000.0, 0.0, 0.0))
    template, _ = _atlas(synthetic_atlas)
    with pytest.raises(ValueError, match="registration produced no usable anatomy") as error:
        HybridPatientAtlas(atlas_directory=synthetic_atlas).localize(
            Volume(np.asarray(template.data), template.affine))
    assert "0 of 14 regions" in str(error.value)
    assert '"fourth_ventricle": null' in str(error.value)


def test_unsegmented_ventricle_falls_back_to_its_registered_territory(
        synthetic_atlas, identity_registration) -> None:
    identity_registration()
    template, atlas = _atlas(synthetic_atlas)
    # The model found the lateral and third ventricles but no fourth ventricle,
    # and predicted blood over part of the fourth ventricle's atlas territory.
    segmentation = np.zeros(atlas.shape, dtype=np.uint8)
    segmentation[np.isin(atlas.data, (11, 12, 13))] = 3
    fourth_territory = atlas.data == 14
    slices = np.argwhere(fourth_territory)[:, 2]
    blood = fourth_territory & (np.indices(atlas.shape)[2] <= slices.min() + 1)
    assert 0 < blood.sum() < fourth_territory.sum()
    segmentation[blood] = 1
    localizer = HybridPatientAtlas(atlas_directory=synthetic_atlas)
    result = localizer.localize(Volume(np.asarray(template.data), template.affine), segmentation)
    assert set(np.unique(result.labels)) == {0, *HIJDRA_LABELS}
    np.testing.assert_array_equal(result.labels == 14, fourth_territory & ~blood)
    availability = result.metadata["region_availability"]
    assert availability["fourth_ventricle"] == {
        "present": True, "voxels": int((fourth_territory & ~blood).sum()),
        "source": "atlas_fallback", "fov_coverage": 1.0,
    }
    assert all(availability[HIJDRA_LABELS[region_id]]["source"] == "patient_ventricle"
               for region_id in (11, 12, 13))
    assert all(availability[HIJDRA_LABELS[region_id]]["source"] == "atlas"
               for region_id in range(1, 11))
    assert localization_qc(result.labels).passed

    # Nothing of the registered territory is left once it is all segmented as
    # something else: the region abstains, the case does not fail.
    segmentation[fourth_territory] = 1
    blocked = localizer.localize(Volume(np.asarray(template.data), template.affine), segmentation)
    assert set(np.unique(blocked.labels)) == {0, *range(1, 14)}
    entry = blocked.metadata["region_availability"]["fourth_ventricle"]
    assert not entry["present"] and entry["fov_coverage"] == 1.0
    assert "occupied by other segmented structures" in entry["reason"]


def _tilted_scan(template, atlas, degrees, slices=40):
    """The atlas anatomy as a gantry-tilted scanner stores it: the in-plane y
    axis leans towards z while slices are stacked straight along z."""
    from scipy.ndimage import affine_transform

    angle = np.radians(degrees)
    affine = template.affine.copy()
    affine[:3, 1] = 2.0 * np.array([0.0, np.cos(angle), np.sin(angle)])
    index_map = np.linalg.inv(template.affine) @ affine
    shape = (48, 48, slices)
    data = affine_transform(
        np.asarray(template.data), index_map[:3, :3], index_map[:3, 3],
        output_shape=shape, order=1, mode="nearest",
    )
    truth = affine_transform(
        np.asarray(atlas.data).astype(np.uint8), index_map[:3, :3], index_map[:3, 3],
        output_shape=shape, order=0, mode="grid-constant", cval=0,
    )
    return Volume(data, affine), truth


@pytest.mark.parametrize("degrees", [8.0, 20.0])
def test_atlas_labels_land_on_the_right_voxels_of_a_tilted_scan(
        synthetic_atlas, identity_registration, degrees) -> None:
    """With the physical transform known, every voxel of a sheared scan grid
    receives the atlas label at that voxel's world position."""
    from autohijdra.geometry import classify_grid

    calls = identity_registration()
    template, atlas = _atlas(synthetic_atlas)
    scan, truth = _tilted_scan(template, atlas, degrees)
    assert classify_grid(scan.affine).kind == "sheared"
    result = HybridPatientAtlas(atlas_directory=synthetic_atlas).localize(scan)
    np.testing.assert_array_equal(result.labels, truth)
    np.testing.assert_array_equal(result.affine, scan.affine)
    np.testing.assert_array_equal(calls[0], scan.affine)
    assert set(np.unique(result.labels)) == {0, *HIJDRA_LABELS}
    assert all(entry["present"] for entry in result.metadata["region_availability"].values())
    assert localization_qc(result.labels).passed


def test_patient_ventricles_take_the_physically_nearest_label_on_a_tilted_scan(
        synthetic_atlas, identity_registration) -> None:
    identity_registration()
    template, atlas = _atlas(synthetic_atlas)
    scan, truth = _tilted_scan(template, atlas, 20.0)
    segmentation = np.zeros(truth.shape, dtype=np.uint8)
    segmentation[np.isin(truth, (11, 12, 13, 14))] = 3
    result = HybridPatientAtlas(atlas_directory=synthetic_atlas).localize(scan, segmentation)
    # Patient ventricle voxels coincide with the registered ventricles, so the
    # nearest registered ventricle of each voxel is its own label.
    np.testing.assert_array_equal(result.labels, truth)
    assert all(result.metadata["region_availability"][HIJDRA_LABELS[region_id]]["source"]
               == "patient_ventricle" for region_id in (11, 12, 13, 14))


def test_real_registration_runs_on_a_tilted_scan(synthetic_atlas) -> None:
    """Smoke test of the unpatched path: mutual-information registration and
    resampling accept a sheared grid in memory. It does not establish accuracy."""
    template, atlas = _atlas(synthetic_atlas)
    scan, _ = _tilted_scan(template, atlas, 8.0)
    result = HybridPatientAtlas(atlas_directory=synthetic_atlas).localize(scan)
    assert result.metadata["registration"]["stages"] == ("rigid", "affine")
    assert result.labels.shape == scan.shape
    np.testing.assert_array_equal(result.affine, scan.affine)
    assert localization_qc(result.labels).case_passed
    assert sum(entry["present"] for entry in result.metadata["region_availability"].values()) >= 12
