from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest

from autohijdra.application.corrections import MaskEditor, apply_corrections
from autohijdra.domain import Region
from autohijdra.export.writers import export_review_bundle, verify_bundle
from autohijdra.io import save_nifti
from autohijdra.pipeline import run_manual_case, file_sha256
from autohijdra.review import ReviewSession
from autohijdra.volume import Volume


def test_physical_brush_sparse_undo_and_redo():
    editor = MaskEditor(np.zeros((9, 9, 3)), np.diag([1, 2, 3, 1]))
    count = editor.paint((4, 4, 1), axis=2, radius_mm=2, label=1)
    assert count == 7
    assert editor.data[6, 4, 1] == editor.data[4, 5, 1] == 1
    assert editor.data[4, 6, 1] == 0
    assert editor.undo()
    assert not editor.data.any()
    assert editor.redo()
    assert editor.data.sum() == 7
    editor.paint((4, 4, 1), axis=2, radius_mm=1, label=0)
    assert not editor.data[4, 4, 1]


def test_editor_rejects_labels_shear_and_oversized_history():
    with pytest.raises(ValueError):
        MaskEditor(np.full((2, 2, 2), 1.5), np.eye(4))
    # Voxel axes 0 and 1 are sheared against each other: the plane they span
    # cannot take a planar brush, the two planes containing axis 2 can.
    affine = np.eye(4)
    affine[0, 1] = .2
    sheared = MaskEditor(np.zeros((5, 5, 5)), affine)
    assert sheared.editable_axes == (0, 1)
    with pytest.raises(ValueError, match="sheared"):
        sheared.paint((2, 2, 2), axis=2, radius_mm=1, label=1)
    assert not sheared.data.any()
    # Axis 1 steps 1.0198 mm, beyond the 1 mm radius; axis 2 steps exactly 1 mm.
    assert sheared.paint((2, 2, 2), axis=0, radius_mm=1, label=1) == 3
    assert sheared.data[2, 2, 1] and sheared.data[2, 2, 3] and not sheared.data[2, 1, 2]
    # No plane has orthogonal in-plane axes: nothing is editable at all.
    skewed = np.eye(4)
    skewed[:3, :3] = [[1, .2, .2], [0, 1, .2], [0, 0, 1]]
    with pytest.raises(ValueError, match="sheared"):
        MaskEditor(np.zeros((2, 2, 2)), skewed)
    editor = MaskEditor(np.zeros((9, 9, 3)), np.eye(4), history_bytes=1)
    with pytest.raises(ValueError, match="budget"):
        editor.paint((4, 4, 1), axis=2, radius_mm=1, label=1)
    assert not editor.data.any()


def test_gantry_tilt_slices_are_editable_with_a_physical_brush():
    """On a tilted CT the acquired slice plane has orthogonal in-plane axes."""
    angle = np.radians(8)
    affine = np.eye(4)
    affine[:3, 0] = (-0.5, 0, 0)
    affine[:3, 1] = (0, 1.0 * np.cos(angle), 1.0 * np.sin(angle))
    affine[:3, 2] = (0, 0, 3.0)
    editor = MaskEditor(np.zeros((21, 21, 5)), affine)
    # Axes 1 and 2 are sheared against each other, so only the plane of
    # constant axis 0 is refused.
    assert editor.editable_axes == (1, 2)
    count = editor.paint((10, 10, 2), axis=2, radius_mm=2, label=1)
    occupied = np.argwhere(editor.data)
    assert np.all(occupied[:, 2] == 2)
    # A 2 mm disc on a 0.5 x 1.0 mm in-plane grid: 4 voxels along axis 0,
    # 2 along axis 1.
    assert editor.data[14, 10, 2] and not editor.data[15, 10, 2]
    assert editor.data[10, 12, 2] and not editor.data[10, 13, 2]
    reference = MaskEditor(np.zeros((21, 21, 5)), np.diag([0.5, 1.0, 3.0, 1.0]))
    assert count == reference.paint((10, 10, 2), axis=2, radius_mm=2, label=1)
    np.testing.assert_array_equal(editor.data, reference.data)
    assert editor.undo() and not editor.data.any()
    with pytest.raises(ValueError, match="sheared"):
        editor.paint((10, 10, 2), axis=0, radius_mm=2, label=1)
    assert not editor.data.any()


def test_manual_and_correction_preserve_final_revision(tmp_path):
    image = Volume(np.zeros((8, 8, 8)), np.eye(4))
    path = tmp_path / "ct.nii.gz"
    save_nifti(image, path)
    session, evidence = run_manual_case(path, case_id="manual")
    assert all(r.proposed_grade is None for r in session.regions.values())
    for region in Region:
        session.override(region.value, 1)
    session.finalize()
    document = {**session.to_dict(), "evidence": evidence}
    original = deepcopy(document)
    blood = Volume(np.zeros(image.shape), image.affine)
    blood.data[1, 1, 1] = 1
    result = apply_corrections(document, blood, None, tmp_path)
    assert document == original
    updated = ReviewSession.from_dict(result)
    assert not updated.approval_valid
    assert not updated.is_complete
    assert updated.revisions == session.revisions
    assert not updated.undo()
    assert result["evidence_history"] == [evidence]
    mask = result["evidence"]["artifacts"]["mask"]
    assert file_sha256(Path(mask["path"])) == mask["sha256"]
    assert updated.artifact_metadata["artifacts"]["mask"] == mask
    export_review_bundle(updated, tmp_path / "historic-export",
                         revision_id=session.revisions[0].revision_id)
    verify_bundle(tmp_path / "historic-export")
    for region in Region:
        updated.override(region.value, 3)
    updated.finalize()
    assert updated.revisions[-1].artifact_metadata["artifacts"]["mask"] == mask
    assert updated.reviewed_totals == {"cistern": 30, "ventricle": 12, "total": 42}
    with pytest.raises(ValueError, match="invent"):
        apply_corrections(document, blood, Volume(np.ones(image.shape), image.affine), tmp_path)


def test_correction_rejects_changed_ct_and_bad_geometry(tmp_path):
    path = tmp_path / "ct.nii.gz"
    image = Volume(np.zeros((3, 3, 3)), np.eye(4))
    save_nifti(image, path)
    session, evidence = run_manual_case(path, case_id="x")
    document = {**session.to_dict(), "evidence": evidence}
    with pytest.raises(ValueError, match="affine"):
        apply_corrections(document, Volume(image.data, np.diag([2, 1, 1, 1])), None, tmp_path)
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum"):
        apply_corrections(document, image, None, tmp_path)


def test_corrected_regions_remeasure_without_overwriting_source(tmp_path):
    image = Volume(np.zeros((28, 8, 8)), np.eye(4))
    ct = tmp_path / "ct.nii.gz"
    original_mask = tmp_path / "blood.nii.gz"
    original_regions = tmp_path / "regions.nii.gz"
    save_nifti(image, ct)
    save_nifti(Volume(np.zeros(image.shape, dtype=np.uint8), image.affine), original_mask)
    labels = np.repeat(np.arange(1, 15, dtype=np.uint8), 2)[:, None, None]
    labels = np.broadcast_to(labels, image.shape).copy()
    save_nifti(Volume(labels, image.affine), original_regions)
    session, evidence = run_manual_case(ct, case_id="corrected")
    for name, path in (("mask", original_mask), ("localization", original_regions)):
        evidence["artifacts"][name] = {"path": str(path), "sha256": file_sha256(path)}
    session.regions[Region.INTERHEMISPHERIC_FISSURE.value].proposed_grade = 3
    session.accept(Region.INTERHEMISPHERIC_FISSURE.value)
    source_hashes = {p: file_sha256(p) for p in (ct, original_mask, original_regions)}
    blood = np.zeros(image.shape, dtype=np.uint8)
    blood[0, 0, 0] = 1
    result = apply_corrections({**session.to_dict(), "evidence": evidence},
                               Volume(blood, image.affine), None, tmp_path)
    assert result["evidence"]["measurements"]["foreground_voxels"] == 1
    assert len(result["evidence"]["proposals"]) == 14
    assert all(file_sha256(p) == digest for p, digest in source_hashes.items())
    assert result["evidence"]["artifacts"]["mask"]["path"] != str(original_mask)
    assert result["evidence"]["artifacts"]["localization"]["path"] != str(original_regions)
    restored = ReviewSession.from_dict(result)
    assert not restored.is_complete
    assert not restored.approval_valid


@pytest.mark.parametrize("axis", [0, 1, 2])
def test_brush_preserves_source_plane_under_axis_reflection(axis):
    editor = MaskEditor(np.zeros((7, 7, 7)), np.diag([-1, 2, -3, 1]))
    editor.paint((3, 3, 3), axis=axis, radius_mm=3, label=1)
    occupied = np.argwhere(editor.data)
    assert np.all(occupied[:, axis] == 3)
    assert editor.undo()
    assert not editor.data.any()
