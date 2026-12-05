"""Offscreen desktop tests; skipped when the optional GUI stack is absent."""

from __future__ import annotations

import importlib.util
import json
import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest

from autohijdra.domain import Region
from autohijdra.io import save_nifti
from autohijdra.review import ReviewSession, ReviewStatus
from autohijdra.volume import Volume


def _gui():
    if (
        importlib.util.find_spec("PySide6") is None
        or importlib.util.find_spec("pyqtgraph") is None
    ):
        pytest.skip("desktop extras are not installed")
    from PySide6 import QtWidgets

    from autohijdra.desktop.app import MainWindow

    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    return application, MainWindow


def _case(tmp_path, *, with_image: bool = False):
    proposals = {region.value: index % 4 for index, region in enumerate(Region)}
    session = ReviewSession.from_proposals(
        proposals, {"model": "test"}, case_id="case-1"
    )
    payload = {**session.to_dict(), "evidence": {"kept": True}}
    if with_image:
        image_path = tmp_path / "ct.nii.gz"
        mask_path = tmp_path / "blood.nii.gz"
        region_path = tmp_path / "regions.nii.gz"
        affine = np.eye(4)
        image = np.linspace(-100, 200, 8 * 9 * 10).reshape((8, 9, 10))
        blood = np.zeros(image.shape, dtype=np.uint8)
        blood[2:5, 3:6, 4:7] = 1
        regions = np.zeros(image.shape, dtype=np.uint8)
        regions[1:7, 2:8, 3:9] = 2
        save_nifti(Volume(image, affine), image_path)
        save_nifti(Volume(blood, affine), mask_path)
        save_nifti(Volume(regions, affine), region_path)
        payload["evidence"].update(
            {
                "image_path": image_path.name,
                "mask_path": mask_path.name,
                "localization_path": region_path.name,
            }
        )
    case_path = tmp_path / "case-1.json"
    case_path.write_text(json.dumps(payload), encoding="utf-8")
    return case_path


def test_window_loads_exact_regions_and_tri_planar_image(tmp_path):
    _application, MainWindow = _gui()

    window = MainWindow(str(_case(tmp_path, with_image=True)))

    assert window.session is not None
    assert window.table.rowCount() == 14
    assert set(window.session.regions) == {region.value for region in Region}
    assert window.viewer.image is not None
    assert window.viewer.image.shape == (8, 9, 10)
    assert window.viewer.planes["axial"].slider.maximum() == 9
    assert window.viewer.planes["coronal"].slider.maximum() == 8
    assert window.viewer.planes["sagittal"].slider.maximum() == 7
    window.blood_toggle.setChecked(False)
    assert not window.viewer.planes["axial"].blood_item.isVisible()
    window.close()


def test_review_actions_undo_redo_finalize_and_save(tmp_path):
    _application, MainWindow = _gui()

    case_path = _case(tmp_path)
    window = MainWindow(str(case_path))
    first = next(iter(Region)).value
    second = tuple(Region)[1].value
    third = tuple(Region)[2].value
    fourth = tuple(Region)[3].value

    window.table.selectRow(0)
    window.accept_selected()
    assert window.session.regions[first].status is ReviewStatus.ACCEPTED
    window.table.selectRow(1)
    window.grade_spin.setValue(3)
    window.override_selected()
    assert window.session.regions[second].reviewed_grade == 3
    window.table.selectRow(2)
    window.mark_unknown_selected()
    assert window.session.regions[third].status is ReviewStatus.UNKNOWN
    window.table.selectRow(3)
    window.mark_ungradable_selected()
    assert window.session.regions[fourth].status is ReviewStatus.UNGRADABLE

    window.undo()
    assert window.session.regions[fourth].status is ReviewStatus.PENDING
    window.redo()
    assert window.session.regions[fourth].status is ReviewStatus.UNGRADABLE

    for row, region in enumerate(tuple(Region)[4:], start=4):
        window.table.selectRow(row)
        window.accept_selected()
        assert window.session.regions[region.value].status is ReviewStatus.ACCEPTED
    assert window.session.is_complete
    window.finalize()

    saved = json.loads(case_path.read_text(encoding="utf-8"))
    assert saved["approval_valid"]
    assert len(saved["revisions"]) == 1
    assert saved["evidence"] == {"kept": True}
    window.close()


def test_desktop_runs_imported_pipeline_in_background(tmp_path):
    application, MainWindow = _gui()
    atlas = tmp_path / "atlas"
    affine = np.eye(4)
    image = Volume(np.zeros((28, 20, 16), dtype=np.float32), affine)
    mask_data = np.zeros(image.shape, dtype=np.uint8)
    mask_data[4:20, 4:16, 4:12] = 1
    region_data = np.zeros(image.shape, dtype=np.uint8)
    for region_id, indices in enumerate(np.array_split(np.arange(28), 14), start=1):
        region_data[indices] = region_id
    image_path = tmp_path / "ct.nii.gz"
    mask_path = tmp_path / "mask.nii.gz"
    save_nifti(image, image_path)
    save_nifti(Volume(mask_data, affine), mask_path)
    save_nifti(image, atlas / "template_2mm.nii.gz")
    save_nifti(Volume(region_data, affine), atlas / "hijdra_regions_2mm.nii.gz")

    window = MainWindow()
    window.start_processing(
        image_path, atlas, mask_path=mask_path, output_directory=tmp_path / "cases"
    )
    deadline = time.monotonic() + 15
    while window.processing_thread is not None and time.monotonic() < deadline:
        application.processEvents()
        time.sleep(0.01)

    assert window.processing_thread is None
    assert window.property("last_processing_error") is None, window.property(
        "last_processing_error"
    )
    assert window.session is not None
    assert window.case_path is not None and window.case_path.is_file()
    assert window.viewer.image is not None
    assert window.viewer.regions is not None
    assert np.count_nonzero(window.viewer.blood) == np.count_nonzero(mask_data)
    original_fingerprint = window.session.dependency_fingerprint
    window.edit_tool.setCurrentText("Anatomy brush")
    window.viewer.paint_at("axial", 0.5, 0.5)
    # The selected first region already occupies x=0; paint a different label.
    window.table.selectRow(13)
    window.viewer.paint_at("axial", 0.5, 0.5)
    assert window.masks_dirty
    assert window.apply_corrections()
    assert window.session.dependency_fingerprint != original_fingerprint
    window.close()


def test_manual_ct_edit_apply_review_amend_export_reopen(tmp_path, monkeypatch):
    _application, MainWindow = _gui()
    from PySide6 import QtWidgets

    from autohijdra.io import load_nifti

    errors = []
    monkeypatch.setattr(
        QtWidgets.QMessageBox, "critical", lambda *args: errors.append(args[2])
    )
    image_path = tmp_path / "ct.nii.gz"
    affine = np.diag([-2.0, 1.0, 3.0, 1.0])
    save_nifti(Volume(np.zeros((8, 9, 10), np.float32), affine), image_path)
    window = MainWindow()
    assert window.open_manual_ct(image_path, output_directory=tmp_path / "cases")
    path = window.case_path
    assert window.viewer.regions is None
    assert all(r.proposed_grade is None for r in window.session.regions.values())
    assert not window.dirty
    window.edit_tool.setCurrentText("Anatomy brush")
    assert window.edit_tool.currentText() == "Navigate"
    window.edit_tool.setCurrentText("Blood brush")
    window.viewer.paint_at("axial", 7.0, 4.5)
    assert window.masks_dirty
    assert not window.save_case()
    window._mask_history(False)
    assert not window.masks_dirty
    window._mask_history(True)
    assert window.masks_dirty
    expected = window.viewer.geometry.native(window.viewer.blood)
    assert window.apply_corrections(), errors
    saved = json.loads(path.read_text())
    mask = load_nifti(saved["evidence"]["artifacts"]["mask"]["path"])
    np.testing.assert_array_equal(mask.data, expected.data)
    np.testing.assert_array_equal(mask.affine, affine)
    assert not window.dirty
    window.reviewer_edit.setText("reviewer-1")
    window.case_notes_edit.setText("Research only")
    window._reviewer_changed()
    clock = [10.0]
    window.session._clock = lambda: clock[0]
    window.toggle_timing()
    clock[0] = 22.0
    window.toggle_timing()
    for row in range(14):
        window.table.selectRow(row)
        window.grade_spin.setValue(1)
        window.note_edit.setText("Reviewed directly")
        window.override_selected()
    assert "10 /30" in window.totals_label.text()
    assert "4 /12" in window.totals_label.text()
    assert "14 /42" in window.totals_label.text()
    window.finalize()
    assert window.session.revisions[0].active_review_seconds == 12
    original_hash = window.session.revisions[0].revision_hash
    window.table.selectRow(0)
    window.grade_spin.setValue(3)
    window.override_selected()
    window.amendment_edit.setText("Corrected region grade")
    window._reviewer_changed()
    window.finalize()
    assert len(window.session.revisions) == 2
    assert window.session.revisions[0].revision_hash == original_hash
    window.revision_combo.setCurrentIndex(1)
    assert window.export_selected(tmp_path / "export"), errors
    exported = json.loads((tmp_path / "export" / "review.json").read_text())
    assert exported["reviewed_totals"]["total"] == 14
    assert exported["review_state"] == "finalized"
    assert not errors
    window.close()
    reopened = MainWindow(str(path))
    assert reopened.session.reviewer_id == "reviewer-1"
    assert reopened.session.notes == "Research only"
    assert len(reopened.session.revisions) == 2
    assert not reopened.dirty
    reopened.close()
    another = MainWindow()
    assert another.open_manual_ct(image_path, output_directory=tmp_path / "cases")
    assert another.case_path.parent != path.parent
    another.close()


def test_geometry_orientation_physical_aspect_and_oblique_edit_guard(tmp_path):
    _application, MainWindow = _gui()
    from autohijdra.desktop.editing import DisplayGeometry

    data = np.arange(4 * 5 * 6, dtype=np.int16).reshape((4, 5, 6))
    affine = np.array([[0, -2, 0, 8], [0, 0, 3, -9], [-4, 0, 0, 12], [0, 0, 0, 1.0]])
    geometry = DisplayGeometry(Volume(data, affine))
    assert geometry.editable
    displayed = geometry.display(data)
    assert displayed.shape == (5, 6, 4)
    np.testing.assert_array_equal(geometry.native(displayed).data, data)
    window = MainWindow()
    window.viewer.set_volumes(data, affine=affine)
    axial = window.viewer.planes["axial"]
    rectangle = axial.image_item.mapRectToParent(axial.image_item.boundingRect())
    assert rectangle.width() == pytest.approx(10)
    assert rectangle.height() == pytest.approx(18)
    assert "L ← → R" in axial.heading.text()
    oblique = np.eye(4)
    angle = np.pi / 6
    oblique[:2, :2] = [[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]]
    window.viewer.set_volumes(data, affine=oblique)
    window.viewer.set_edit_mode(True)
    assert not window.viewer.edit_mode
    assert "editing disabled" in axial.message.text()
    assert "L ← → R" not in axial.heading.text()
    window.close()


def test_gantry_tilt_keeps_unsheared_view_planes_editable(tmp_path):
    _application, MainWindow = _gui()
    from autohijdra.desktop.editing import DisplayGeometry

    # Tilted CT: the in-plane y axis leans 8 degrees towards z, slices are
    # stacked straight along z. Only the y-z (sagittal) view is sheared.
    angle = np.radians(8)
    affine = np.eye(4)
    affine[:3, 0] = (-0.5, 0.0, 0.0)
    affine[:3, 1] = (0.0, 0.5 * np.cos(angle), 0.5 * np.sin(angle))
    affine[:3, 2] = (0.0, 0.0, 3.0)
    data = np.zeros((20, 20, 6), dtype=np.int16)
    geometry = DisplayGeometry(Volume(data, affine))
    assert not geometry.axis_aligned
    assert geometry.plane_editable == {"axial": True, "coronal": True, "sagittal": False}
    assert geometry.editable
    np.testing.assert_array_equal(geometry.native(geometry.display(data)).affine, affine)

    window = MainWindow()
    viewer = window.viewer
    viewer.set_volumes(data, blood=np.zeros(data.shape, dtype=np.uint8), affine=affine)
    viewer.set_edit_mode(True)
    assert viewer.edit_mode
    assert viewer.planes["axial"].edit_mode and viewer.planes["coronal"].edit_mode
    assert not viewer.planes["sagittal"].edit_mode
    assert not viewer.planes["axial"].message.isVisibleTo(window)
    assert "Sheared view plane" in viewer.planes["sagittal"].message.text()
    assert viewer.planes["sagittal"].message.isVisibleTo(window)
    assert "native oblique plane" in viewer.planes["axial"].heading.text()
    # The physical brush works on the acquired slices and is refused on the
    # sheared view.
    viewer.brush_diameter = 2.0
    viewer.paint_at("sagittal", 5.0, 9.0)
    assert not viewer.editor.layers["blood"].any()
    viewer.planes["axial"].slider.setValue(3)
    viewer.paint_at("axial", 5.25, 5.25)
    painted = np.argwhere(viewer.editor.layers["blood"])
    assert len(painted) == 13  # 2 mm disc on a 0.5 mm in-plane grid
    assert np.all(painted[:, 2] == 3)

    # No view has orthogonal in-plane axes: fully read-only, as before.
    skewed = np.eye(4)
    skewed[:3, :3] = [[1, .2, .2], [0, 1, .2], [0, 0, 1]]
    assert not DisplayGeometry(Volume(data, skewed)).editable
    viewer.set_volumes(data, affine=skewed)
    viewer.set_edit_mode(True)
    assert not viewer.edit_mode
    assert "Oblique/sheared geometry: editing disabled" in viewer.planes["axial"].message.text()
    window.close()


def test_multiclass_overlay_filters_blood_and_rejects_affine_mismatch(tmp_path):
    _application, MainWindow = _gui()
    from autohijdra.io import load_nifti

    case = _case(tmp_path, with_image=True)
    payload = json.loads(case.read_text())
    mask = load_nifti(tmp_path / "blood.nii.gz")
    labels = mask.data.astype(np.uint8)
    labels[0, 0, 0] = 5
    save_nifti(Volume(labels, mask.affine), tmp_path / "blood.nii.gz")
    payload["evidence"]["segmentation"] = {"blood_labels": [1]}
    _, blood, _ = MainWindow._load_case_volumes(payload, case)
    assert blood[0, 0, 0] == 0
    assert blood.sum() == 27
    shifted = mask.affine.copy()
    shifted[0, 3] = 1
    save_nifti(Volume(labels, shifted), tmp_path / "blood.nii.gz")
    with pytest.raises(ValueError, match="affine"):
        MainWindow._load_case_volumes(payload, case)


def test_dirty_close_cancel_and_discard(tmp_path, monkeypatch):
    _application, MainWindow = _gui()
    from PySide6 import QtWidgets

    window = MainWindow(str(_case(tmp_path)))
    window.accept_selected()
    assert window.dirty
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "warning",
        lambda *args: QtWidgets.QMessageBox.StandardButton.Cancel,
    )
    assert not window.close()
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "warning",
        lambda *args: QtWidgets.QMessageBox.StandardButton.Discard,
    )
    assert window.close()


def test_physical_brush_stroke_undo_redo_and_anatomy():
    from autohijdra.desktop.editing import BrushEditor

    blood = np.zeros((11, 11, 3), np.uint8)
    editor = BrushEditor(blood, blood.copy(), np.array([2, 1, 4]))
    editor.begin()
    assert editor.paint("blood", "axial", 1, 5, 5, 4, 1)
    assert editor.layers["blood"][6, 5, 1] == 1
    assert editor.layers["blood"][5, 7, 1] == 1
    assert editor.layers["blood"][7, 5, 1] == 0
    assert editor.paint("blood", "axial", 1, 7, 5, 4, 1)
    editor.end()
    assert len(editor._undo) == 1
    final = editor.layers["blood"].copy()
    editor.undo()
    assert not editor.layers["blood"].any()
    editor.redo()
    np.testing.assert_array_equal(editor.layers["blood"], final)
    editor.paint("regions", "coronal", 5, 5, 1, 4, 14)
    assert editor.layers["regions"][5, 5, 1] == 14
    editor.paint("regions", "coronal", 5, 5, 1, 4, 0)
    assert editor.layers["regions"][5, 5, 1] == 0


def test_dicom_without_model_falls_back_to_manual(tmp_path, monkeypatch):
    _application, MainWindow = _gui()
    from types import SimpleNamespace

    from PySide6 import QtWidgets

    from autohijdra.desktop import app

    monkeypatch.setattr(app.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(
        QtWidgets.QFileDialog, "getExistingDirectory", lambda *args: str(tmp_path)
    )
    monkeypatch.setattr(
        app,
        "inspect_dicom_series",
        lambda directory: [
            SimpleNamespace(
                description="CT", slice_count=3, series_instance_uid="1.2.3"
            )
        ],
    )
    monkeypatch.setattr(
        QtWidgets.QInputDialog, "getItem", lambda *args: (args[3][0], True)
    )
    monkeypatch.setattr(
        app,
        "load_dicom_series",
        lambda *args, **kwargs: Volume(np.zeros((4, 5, 3)), np.eye(4)),
    )
    window = MainWindow()
    window.choose_dicom()
    assert window.case_payload["evidence"]["mode"] == "manual-ct-only"
    assert window.viewer.image.shape == (4, 5, 3)
    assert window.case_path.is_file()
    assert not window.dirty
    window.close()


def test_mouse_brush_event_and_note_drafts(tmp_path, monkeypatch):
    application, MainWindow = _gui()
    from PySide6 import QtCore, QtTest, QtWidgets

    window = MainWindow(str(_case(tmp_path, with_image=True)))
    window.show()
    application.processEvents()
    window.edit_tool.setCurrentText("Blood brush")
    window.brush_size.setValue(1)
    plane = window.viewer.planes["axial"]
    point = plane.plot.getViewBox().mapViewToScene(QtCore.QPointF(0.5, 0.5))
    pixel = plane.plot.mapFromScene(point)
    QtTest.QTest.mouseClick(
        plane.plot.viewport(), QtCore.Qt.MouseButton.LeftButton, pos=pixel
    )
    assert window.viewer.blood[0, 0, plane.slider.value()] == 1
    assert len(window.viewer.editor._undo) == 1
    window.note_edit.setText("draft note")
    window._note_changed("draft note")
    window.table.selectRow(1)
    window.table.selectRow(0)
    assert window.note_edit.text() == "draft note"
    assert window.dirty
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "warning",
        lambda *args: QtWidgets.QMessageBox.StandardButton.Discard,
    )
    window.close()


def test_apply_corrections_conflict_preserves_draft(tmp_path, monkeypatch):
    _application, MainWindow = _gui()
    from PySide6 import QtWidgets

    errors = []
    monkeypatch.setattr(
        QtWidgets.QMessageBox, "critical", lambda *args: errors.append(args[2])
    )
    image_path = tmp_path / "ct.nii.gz"
    save_nifti(Volume(np.zeros((4, 5, 6)), np.eye(4)), image_path)
    window = MainWindow()
    window.open_manual_ct(image_path, output_directory=tmp_path / "cases")
    original_session = window.session
    window.edit_tool.setCurrentText("Blood brush")
    window.viewer.paint_at("axial", 1.5, 1.5)
    payload = json.loads(window.case_path.read_text())
    payload["external_edit"] = True
    window.case_path.write_text(json.dumps(payload))
    assert not window.apply_corrections()
    assert window.masks_dirty
    assert window.session is original_session
    assert errors
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "warning",
        lambda *args: QtWidgets.QMessageBox.StandardButton.Discard,
    )
    window.close()


# --- Atlas setup is reachable and a missing atlas is explained in a dialog ---


def _tiny_atlas(directory):
    import nibabel as nib

    directory.mkdir(parents=True, exist_ok=True)
    regions = np.zeros((4, 4, 4), dtype=np.uint8)
    regions.flat[:15] = np.arange(15)
    nib.save(nib.Nifti1Image(np.zeros((4, 4, 4), dtype=np.float32), np.eye(4)),
             directory / "template_2mm.nii.gz")
    nib.save(nib.Nifti1Image(regions, np.eye(4)), directory / "hijdra_regions_2mm.nii.gz")
    return directory


def _no_user_atlas(monkeypatch, tmp_path):
    from autohijdra.application import assets

    monkeypatch.delenv(assets.ATLAS_ENVIRONMENT_VARIABLE, raising=False)
    monkeypatch.setattr(assets, "default_atlas_directory", lambda: tmp_path / "no-user-atlas")
    return assets


def test_atlas_setup_is_in_the_toolbar_and_the_setup_menu(tmp_path, monkeypatch):
    _application, MainWindow = _gui()
    from PySide6 import QtWidgets

    assets = _no_user_atlas(monkeypatch, tmp_path)
    window = MainWindow()
    menus = {action.text(): action.menu() for action in window.menuBar().actions()}
    assert "Setup" in menus
    assert [action.text() for action in menus["Setup"].actions()] == [
        "Atlas setup", "Model setup"]
    toolbar_actions = [action.text() for toolbar in window.findChildren(QtWidgets.QToolBar)
                       for action in toolbar.actions()]
    assert "Atlas setup" in toolbar_actions

    # Triggering the action opens the folder chooser; an unusable folder is refused.
    shown = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "critical",
                        lambda parent, title, text: shown.append((title, text)))
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setattr(QtWidgets.QFileDialog, "getExistingDirectory", lambda *args: str(empty))
    next(action for action in menus["Setup"].actions() if action.text() == "Atlas setup").trigger()
    assert window.atlas_directory is None
    assert shown and shown[0][0] == "Not a usable atlas"
    assert "missing template_2mm.nii.gz" in shown[0][1] and "autohijdra atlas build" in shown[0][1]

    atlas = _tiny_atlas(tmp_path / "atlas")
    monkeypatch.setattr(QtWidgets.QFileDialog, "getExistingDirectory", lambda *args: str(atlas))
    assert window.choose_atlas() == atlas
    assert window.atlas_directory == atlas and len(shown) == 1
    # Cancelling the chooser keeps the current choice.
    monkeypatch.setattr(QtWidgets.QFileDialog, "getExistingDirectory", lambda *args: "")
    assert window.choose_atlas() is None and window.atlas_directory == atlas
    assert assets.inspect_atlas(atlas)["valid"]
    window.close()


def test_missing_atlas_is_explained_in_a_dialog_not_only_the_status_bar(tmp_path, monkeypatch):
    _application, MainWindow = _gui()
    from PySide6 import QtWidgets

    assets = _no_user_atlas(monkeypatch, tmp_path)
    window = MainWindow()
    asked = []
    buttons = QtWidgets.QMessageBox.StandardButton

    def question(parent, title, text, *args):
        asked.append((title, text))
        return answers.pop(0)

    monkeypatch.setattr(QtWidgets.QMessageBox, "question", question)
    answers = [buttons.Cancel]
    assert window._require_atlas() is None
    assert asked[0][0] == "Anatomy atlas needed"
    assert "autohijdra atlas build" in asked[0][1] and "Manual CT-only review" in asked[0][1]
    assert window.statusBar().currentMessage() == "No anatomy atlas configured"

    # "Open" goes straight to the folder chooser.
    atlas = _tiny_atlas(tmp_path / "atlas")
    monkeypatch.setattr(QtWidgets.QFileDialog, "getExistingDirectory", lambda *args: str(atlas))
    answers = [buttons.Open]
    assert window._require_atlas() == atlas and len(asked) == 2
    # Once an atlas is usable nothing is asked again.
    assert window._require_atlas() == atlas and len(asked) == 2

    # The environment variable is honoured without any dialog.
    other = MainWindow()
    monkeypatch.setenv(assets.ATLAS_ENVIRONMENT_VARIABLE, str(atlas))
    assert other._require_atlas() == atlas and len(asked) == 2

    # A background failure that is about the atlas also raises a dialog.
    warned = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning",
                        lambda parent, title, text: warned.append((title, text)))
    other._processing_failed("Atlas directory is incomplete: missing hijdra_regions_2mm.nii.gz")
    assert warned and "autohijdra atlas build" in warned[0][1]
    other._processing_failed("Mask grid does not match the image")
    assert len(warned) == 1
    window.close()
    other.close()


def test_model_profile_expands_the_home_directory_in_the_executable(tmp_path, monkeypatch):
    _application, MainWindow = _gui()
    import hashlib

    from PySide6 import QtWidgets

    _no_user_atlas(monkeypatch, tmp_path)
    home = tmp_path / "home"
    # The file is found, never run: Windows finds a command by its extension.
    command = "nnUNetv2_predict.exe" if os.name == "nt" else "nnUNetv2_predict"
    executable = home / "envs/nnunet/bin" / command
    executable.parent.mkdir(parents=True)
    executable.write_text("#!/bin/sh\n")
    executable.chmod(0o755)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    fold = home / "models/Dataset001_SAH/nnUNetTrainer__nnUNetPlans__3d_fullres/fold_0"
    fold.mkdir(parents=True)
    (fold / "custom.pth").write_bytes(b"synthetic checkpoint")
    (fold.parent / "plans.json").write_text("{}")
    (fold.parent / "dataset.json").write_text("{}")
    _tiny_atlas(home / "atlas")

    def sha(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    profile = tmp_path / "profile.json"
    profile.write_text(json.dumps({
        "executable": f"~/envs/nnunet/bin/{command}",
        "nnunet_results": "~/models", "checkpoint": "~/models/Dataset001_SAH/"
        "nnUNetTrainer__nnUNetPlans__3d_fullres/fold_0/custom.pth",
        "checkpoint_sha256": sha(fold / "custom.pth"),
        "companion_sha256": {"plans.json": sha(fold.parent / "plans.json"),
                             "dataset.json": sha(fold.parent / "dataset.json")},
        "dataset": "001", "configuration": "3d_fullres", "fold": "0",
        "checkpoint_name": "custom.pth", "atlas_directory": "~/atlas",
        "extra_args": ["-device", "cpu"],
    }))
    errors = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "critical",
                        lambda parent, title, text: errors.append(text))
    monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileName",
                        lambda *args: (str(profile), ""))
    window = MainWindow()
    window.choose_model_profile()
    assert not errors, errors
    assert Path(window.model_backend.config.executable) == executable
    assert window.model_backend.config.extra_args == ("-device", "cpu")
    assert window.atlas_directory == (home / "atlas").resolve()
    window.close()
