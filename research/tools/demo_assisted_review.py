"""Automated Qt walkthrough with unmistakably synthetic data and screenshots.

This is developer verification, not a physician usability study.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from PySide6 import QtCore, QtTest, QtWidgets

from autohijdra.desktop.app import MainWindow
from autohijdra.io import save_nifti
from autohijdra.volume import Volume


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    xx, yy, zz = np.indices((96, 96, 24))
    radial = ((xx - 48) / 38) ** 2 + ((yy - 48) / 42) ** 2
    data = np.full(radial.shape, -1000, dtype=np.float32)
    data[radial < 1] = 35
    data[(radial > .9) & (radial < 1)] = 700
    data[((xx - 42) ** 2 + (yy - 50) ** 2 < 25) & (zz > 9) & (zz < 15)] = 70
    source = root / "SYNTHETIC_NOT_A_PATIENT.nii.gz"
    save_nifti(Volume(data, np.diag([1, 1, 3, 1])), source)
    window = MainWindow()
    window.resize(1450, 960)
    window.show()
    assert window.open_manual_ct(source, output_directory=root / "cases")
    window.setWindowTitle("SYNTHETIC DEVELOPER WALKTHROUGH — Not a Patient")
    window.reviewer_edit.setText("synthetic-developer")
    window.case_notes_edit.setText("Synthetic fixture; not clinical or usability evidence")
    window._reviewer_changed()
    window.edit_tool.setCurrentText("Blood brush")
    window.viewer.paint_at("axial", 42, 50)
    assert window.masks_dirty
    QtTest.QTest.mouseClick(window.apply_corrections_button, QtCore.Qt.MouseButton.LeftButton)
    assert not window.masks_dirty
    clock = [100.0]
    window.session._clock = lambda: clock[0]
    QtTest.QTest.mouseClick(window.timer_button, QtCore.Qt.MouseButton.LeftButton)
    for row in range(14):
        window.table.selectRow(row)
        window.grade_spin.setValue(row % 4)
        QtTest.QTest.mouseClick(window.override_button, QtCore.Qt.MouseButton.LeftButton)
        application.processEvents()
    clock[0] = 112.0
    QtTest.QTest.mouseClick(window.finalize_button, QtCore.Qt.MouseButton.LeftButton)
    assert window.session.is_approved
    assert window.session.reviewed_totals == {"cistern": 13, "ventricle": 6, "total": 19}
    assert window.export_selected(root / "export")
    application.processEvents()
    window.grab().save(str(root / "SYNTHETIC_finalized_review.png"))
    path = window.case_path
    first_revision = window.session.revisions[-1].revision_hash
    window.close()
    reopened = MainWindow(str(path))
    reopened.show()
    application.processEvents()
    assert reopened.session.revisions[-1].revision_hash == first_revision
    assert reopened.session.reviewed_totals["total"] == 19
    assert reopened.session.is_approved
    reopened.close()
    record = {
        "data": "SYNTHETIC_NOT_A_PATIENT",
        "verification": "automated Qt developer walkthrough",
        "physician_usability": False, "clinical_validation": False,
        "timing": "simulated clock, not measured human effort",
        "case_path": str(path), "final_revision_hash": first_revision,
        "reviewed_totals": {"cistern": 13, "ventricle": 6, "total": 19},
        "outcome": "passed",
    }
    (root / "walkthrough.json").write_text(json.dumps(record, indent=2) + "\n")
    print(json.dumps(record, indent=2))


if __name__ == "__main__":
    main()
