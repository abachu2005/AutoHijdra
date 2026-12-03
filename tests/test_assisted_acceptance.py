"""Cross-layer acceptance: source CT to persisted reviewer score and export."""

import csv
import json
import os

import numpy as np
import pytest

from autohijdra.domain import Region
from autohijdra.io import save_nifti
from autohijdra.volume import Volume

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.mark.parametrize("grade", [0, 3])
def test_confirmed_extreme_scores_match_desktop_reopen_and_export(tmp_path, grade):
    from PySide6.QtWidgets import QApplication
    from autohijdra.desktop.app import MainWindow

    app = QApplication.instance() or QApplication([])
    ct = tmp_path / "ct.nii.gz"
    save_nifti(Volume(np.zeros((6, 7, 8)), np.eye(4)), ct)
    window = MainWindow()
    assert window.open_manual_ct(ct, output_directory=tmp_path / "cases")
    for row in range(14):
        window.table.selectRow(row)
        window.grade_spin.setValue(grade)
        window.override_selected()
    totals = {"cistern": 10 * grade, "ventricle": 4 * grade, "total": 14 * grade}
    assert window.session.reviewed_totals == totals
    window.finalize()
    assert window.session.is_approved
    path = window.case_path
    assert window.export_selected(tmp_path / "export")
    exported = json.loads((tmp_path / "export" / "review.json").read_text())
    assert exported["reviewed_totals"] == totals
    assert f"{14 * grade} /42" in window.totals_label.text()
    with (tmp_path / "export" / "review.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    assert rows[-1]["reviewed_grade"] == str(14 * grade)
    window.close()
    reopened = MainWindow(str(path))
    assert reopened.session.reviewed_totals == totals
    assert reopened.session.is_approved
    reopened.close()
    app.processEvents()


def test_unknown_ventricle_preserves_only_cisternal_total(tmp_path):
    from PySide6.QtWidgets import QApplication
    from autohijdra.desktop.app import MainWindow

    app = QApplication.instance() or QApplication([])
    ct = tmp_path / "ct.nii.gz"
    save_nifti(Volume(np.zeros((6, 7, 8)), np.eye(4)), ct)
    window = MainWindow()
    window.open_manual_ct(ct, output_directory=tmp_path / "cases")
    for row in range(14):
        window.table.selectRow(row)
        window.grade_spin.setValue(2)
        window.override_selected()
    window.table.selectRow(list(Region).index(Region.FOURTH_VENTRICLE))
    window.mark_ungradable_selected()
    assert window.session.reviewed_totals == {"cistern": 20, "ventricle": None, "total": None}
    window.finalize()
    assert window.session.is_approved
    assert window.export_selected(tmp_path / "export")
    exported = json.loads((tmp_path / "export" / "review.json").read_text())
    assert exported["reviewed_totals"]["total"] is None
    window.close()
    app.processEvents()


def test_changed_ct_blocks_reopen_and_finalization(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QMessageBox
    from autohijdra.desktop.app import MainWindow

    app = QApplication.instance() or QApplication([])
    errors = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *args: errors.append(args[2]))
    ct = tmp_path / "ct.nii.gz"
    save_nifti(Volume(np.zeros((6, 7, 8)), np.eye(4)), ct)
    window = MainWindow()
    window.open_manual_ct(ct, output_directory=tmp_path / "cases")
    path = window.case_path
    stored_ct = window.case_payload["evidence"]["artifacts"]["image"]["path"]
    window.close()
    from pathlib import Path
    save_nifti(Volume(np.ones((6, 7, 8)), np.eye(4)), Path(stored_ct))
    reopened = MainWindow(str(path))
    assert reopened.session is None
    assert errors and "checksum" in errors[-1]
    reopened.close()
    app.processEvents()


def test_failed_finalize_save_keeps_grade_undo(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from autohijdra.desktop.app import MainWindow

    app = QApplication.instance() or QApplication([])
    ct = tmp_path / "ct.nii.gz"
    save_nifti(Volume(np.zeros((6, 7, 8)), np.eye(4)), ct)
    window = MainWindow()
    window.open_manual_ct(ct, output_directory=tmp_path / "cases")
    for row in range(14):
        window.table.selectRow(row)
        window.override_selected()
    undo_count = len(window.session._undo)
    monkeypatch.setattr(window, "save_case", lambda: False)
    window.finalize()
    assert not window.session.revisions
    assert len(window.session._undo) == undo_count
    window.undo()
    assert not window.session.is_complete
    monkeypatch.setattr(window, "_guard_navigation", lambda: True)
    window.close()
    app.processEvents()


def test_desktop_brush_history_budget_and_label_validation():
    from autohijdra.desktop.editing import BrushEditor

    editor = BrushEditor(np.zeros((9, 9, 3), dtype=np.uint8), None, np.ones(3))
    editor.max_history_voxels = 2
    assert not editor.paint("blood", "axial", 1, 4, 4, 5, 1)
    assert not editor.layers["blood"].any()
    with pytest.raises(ValueError, match="label"):
        editor.paint("blood", "axial", 1, 4, 4, 1, 14)
    assert editor.paint("blood", "axial", 1, 4, 4, 1, 1)
    assert editor.undo()
    assert not editor.layers["blood"].any()
