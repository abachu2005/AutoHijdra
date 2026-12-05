"""A mask label is ventricle evidence only when its source declares it."""

from pathlib import Path

import numpy as np
import pytest

from autohijdra.anatomy import HybridPatientAtlas
from autohijdra.io import save_nifti
from autohijdra.pipeline import localization_evidence, run_imported_mask_case
from autohijdra.runtime import PipelineFailure
from autohijdra.segmentation import (
    ImportedMaskBackend, SegmentationResult, ventricle_labels_from_names,
)
from autohijdra.volume import Volume

from test_pipeline import known_registration, slab_atlas  # noqa: F401  (fixture)


def result(labels, **metadata) -> SegmentationResult:
    return SegmentationResult(np.asarray(labels), np.eye(4), "test", metadata)


def test_declared_labels_give_localization_the_same_evidence_as_the_model_convention():
    # The supported model: 2 intraventricular blood, 3 ventricle.
    labels = np.array([0, 1, 2, 3, 4, 5, 6, 0, 3])
    atlas = HybridPatientAtlas()
    evidence = localization_evidence(
        result(labels, foreground_labels=(1, 2), ventricle_labels=(2, 3)), atlas)
    ventricle = (atlas.ventricle_label, atlas.ivh_label)
    assert np.array_equal(np.isin(evidence, ventricle), np.isin(labels, (2, 3)))
    assert np.array_equal(evidence == 0, labels == 0)


def test_undeclared_labels_are_never_read_as_ventricle_whatever_their_number():
    # Another convention: 2 intraparenchymal, 3 intraventricular, nothing declared.
    labels = np.array([0, 1, 2, 3, 4, 5])
    atlas = HybridPatientAtlas()
    evidence = localization_evidence(result(labels, foreground_labels=(1, 2, 3, 4, 5)), atlas)
    assert not np.isin(evidence, (atlas.ventricle_label, atlas.ivh_label)).any()
    assert np.array_equal(evidence == 0, labels == 0)   # labelled voxels stay labelled


def test_binary_mask_reaches_localization_unchanged():
    labels = np.array([0, 1, 1, 0])
    evidence = localization_evidence(result(labels, foreground_labels=(1,)), HybridPatientAtlas())
    assert np.array_equal(evidence, labels)


def test_ventricle_labels_follow_documented_class_names_only():
    model = {"0": "background", "1": "SAH", "2": "IVH", "3": "ventricle", "4": "ICH",
             "5": "aneurysm", "6": "SDH"}
    other = {0: "background", 1: "EDH", 2: "IPH", 3: "IVH", 4: "SAH", 5: "SDH"}
    assert ventricle_labels_from_names(model) == (2, 3)
    assert ventricle_labels_from_names(other) == (3,)
    assert ventricle_labels_from_names({1: "blood"}) == ()


def scan(tmp_path: Path, labels: np.ndarray) -> tuple[Path, Path]:
    image = Volume(np.zeros(labels.shape, dtype=np.float32), np.eye(4))
    image_path, mask_path = tmp_path / "image.nii.gz", tmp_path / "mask.nii.gz"
    save_nifti(image, image_path)
    save_nifti(Volume(labels, np.eye(4)), mask_path)
    return image_path, mask_path


def test_imported_mask_refines_ventricles_only_from_declared_labels(
        tmp_path: Path, known_registration) -> None:  # noqa: F811
    shape = (70, 24, 24)
    atlas = slab_atlas(tmp_path / "atlas", shape, np.eye(4))
    labels = np.zeros(shape, dtype=np.uint8)
    labels[5:8, 5:9, 5:9] = 1        # blood in a cistern slab
    labels[20:23, 5:9, 5:9] = 2      # another class of this mask, in a cistern slab
    labels[62, 5:9, 5:9] = 3         # ventricle evidence inside the third-ventricle slab
    image_path, mask_path = scan(tmp_path, labels)

    _, plain = run_imported_mask_case(
        image_path, mask_path, case_id="plain", atlas_directory=atlas, blood_labels=(1,))
    registration = plain["localization"]["metadata"]["registration"]
    assert "ventricle_refinement" not in registration
    assert plain["segmentation"]["ventricle_labels"] == []
    assert {entry["source"] for entry in
            plain["localization"]["metadata"]["region_availability"].values()} == {"atlas"}

    _, declared = run_imported_mask_case(
        image_path, mask_path, case_id="declared", atlas_directory=atlas,
        blood_labels=(1,), ventricle_labels=(3,))
    registration = declared["localization"]["metadata"]["registration"]
    # Only the declared label is ventricle evidence; label 2 is not.
    assert registration["patient_ventricle_voxels"] == int((labels == 3).sum())
    assert declared["segmentation"]["ventricle_labels"] == [3]
    assert declared["dependencies"]["segmentation_labels"]["ventricle_labels"] == (3,)
    availability = declared["localization"]["metadata"]["region_availability"]
    assert availability["third_ventricle"]["source"] == "patient_ventricle"


@pytest.mark.parametrize("ventricle_labels, message", [
    ((0,), "distinct positive integers"),
    ((3, 3), "distinct positive integers"),
])
def test_invalid_ventricle_declaration_is_refused(ventricle_labels, message):
    image = Volume(np.zeros((4, 4, 4), dtype=np.float32), np.eye(4))
    labels = np.zeros((4, 4, 4), dtype=np.uint8)
    labels[1, 1, 1], labels[2, 2, 2] = 1, 3
    with pytest.raises(PipelineFailure, match=message):
        ImportedMaskBackend().segment(
            image, Volume(labels, np.eye(4)), ventricle_labels=ventricle_labels)


def test_declared_label_absent_from_one_mask_is_not_an_error():
    # In a batch, one scan may hold no ventricle label at all.
    image = Volume(np.zeros((4, 4, 4), dtype=np.float32), np.eye(4))
    labels = np.zeros((4, 4, 4), dtype=np.uint8)
    labels[1, 1, 1] = 1
    segmentation = ImportedMaskBackend().segment(
        image, Volume(labels, np.eye(4)), ventricle_labels=(2, 3))
    assert segmentation.ventricle_labels == (2, 3)
