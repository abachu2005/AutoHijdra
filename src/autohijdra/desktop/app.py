"""PySide6/pyqtgraph tri-planar case reviewer.

This module is imported lazily by :mod:`autohijdra.desktop`, so the core
package remains usable when the optional desktop dependencies are absent.
"""

# Qt callback boundaries must report every backend failure instead of unwinding
# through the event loop and leaving the user with a partially updated view.
# ruff: noqa: BLE001

from __future__ import annotations

import json
import os
import sys
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from autohijdra.application import CREATE_ONLY, CaseConflictError, CaseStore, assets
from autohijdra.desktop.editing import BrushEditor, DisplayGeometry
from autohijdra.domain import CISTERN_REGIONS, VENTRICLE_REGIONS, Region
from autohijdra.export import export_bundle
from autohijdra.io import (
    inspect_dicom_series,
    load_dicom_series,
    load_nifti,
    save_nifti,
)
from autohijdra.pipeline import run_imported_mask_case, run_local_model_case, verify_evidence_artifacts
from autohijdra.review import ReviewSession, ReviewStatus
from autohijdra.segmentation import NnUNetBackend, NnUNetConfig
from autohijdra.volume import Volume

REGIONS = tuple(region.value for region in Region)
_IMAGE_KEYS = ("image_path", "ct_path", "nifti_path")
_BLOOD_KEYS = ("mask_path", "blood_mask_path", "segmentation_path")
_REGION_KEYS = (
    "region_mask_path",
    "localization_path",
    "territory_mask_path",
    "labels_path",
)


def _display_name(region_id: str) -> str:
    return region_id.replace("_", " ").title()


def _path_from_payload(
    payload: Mapping[str, Any], case_path: Path, keys: tuple[str, ...]
) -> Path | None:
    """Find an explicitly persisted image path without guessing filenames."""
    containers: list[Mapping[str, Any]] = [payload]
    evidence = payload.get("evidence")
    if isinstance(evidence, Mapping):
        containers.append(evidence)
        for name in ("image", "segmentation", "localization", "paths", "artifacts"):
            value = evidence.get(name)
            if isinstance(value, Mapping):
                containers.append(value)
                if name == "artifacts":
                    mapped: dict[str, Any] = {}
                    if isinstance(value.get("image"), Mapping):
                        mapped["image_path"] = value["image"].get("path")
                    if isinstance(value.get("mask"), Mapping):
                        mapped["mask_path"] = value["mask"].get("path")
                    if isinstance(value.get("segmentation"), Mapping):
                        mapped["segmentation_path"] = value["segmentation"].get("path")
                    if isinstance(value.get("localization"), Mapping):
                        mapped["localization_path"] = value["localization"].get("path")
                    # Versioned artifacts supersede legacy convenience paths.
                    containers.insert(0, mapped)
    for container in containers:
        for key in keys:
            raw = container.get(key)
            if not isinstance(raw, str) or not raw.strip():
                continue
            candidate = Path(raw).expanduser()
            if not candidate.is_absolute():
                candidate = case_path.parent / candidate
            if candidate.is_file():
                return candidate
    return None


class PipelineWorker(QtCore.QObject):
    completed = QtCore.Signal(object, object, object)
    failed = QtCore.Signal(str)
    finished = QtCore.Signal()

    def __init__(
        self,
        image_path: Path,
        case_id: str,
        atlas_directory: Path | None,
        artifact_directory: Path,
        *,
        mask_path: Path | None = None,
        backend: NnUNetBackend | None = None,
        blood_labels: tuple[int, ...] | None = None,
    ) -> None:
        super().__init__()
        self.image_path = image_path
        self.case_id = case_id
        self.atlas_directory = atlas_directory
        self.artifact_directory = artifact_directory
        self.mask_path = mask_path
        self.backend = backend
        self.blood_labels = blood_labels
        self.cancel_event = threading.Event()

    @QtCore.Slot()
    def run(self) -> None:
        try:
            # Own inputs in the unique case directory, independent of removable media.
            image = load_nifti(self.image_path)
            self.image_path = self.artifact_directory / "ct.nii.gz"
            save_nifti(image, self.image_path)
            if self.mask_path is not None:
                mask = load_nifti(self.mask_path)
                self.mask_path = self.artifact_directory / "imported-mask.nii.gz"
                save_nifti(mask, self.mask_path)
                session, evidence = run_imported_mask_case(
                    self.image_path,
                    self.mask_path,
                    case_id=self.case_id,
                    atlas_directory=self.atlas_directory,
                    artifact_directory=self.artifact_directory,
                    blood_labels=self.blood_labels,
                )
            elif self.backend is not None:
                session, evidence = run_local_model_case(
                    self.image_path,
                    self.backend,
                    case_id=self.case_id,
                    artifact_directory=self.artifact_directory,
                    atlas_directory=self.atlas_directory,
                    cancel_event=self.cancel_event,
                )
            else:
                raise ValueError("no segmentation backend was configured")
            self.completed.emit(session, evidence, self.image_path)
        except Exception as error:
            self.failed.emit(str(error))
        finally:
            self.finished.emit()

    @QtCore.Slot()
    def cancel(self) -> None:
        self.cancel_event.set()


class PlaneView(QtWidgets.QWidget):
    """One image plane and its slice control."""

    slice_changed = QtCore.Signal(int)
    paint_requested = QtCore.Signal(float, float)
    stroke_started = QtCore.Signal()
    stroke_finished = QtCore.Signal()

    def __init__(self, title: str) -> None:
        super().__init__()
        self.title = title
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        heading = QtWidgets.QLabel(title)
        self.heading = heading
        heading.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        heading.setObjectName("planeHeading")
        layout.addWidget(heading)
        self.plot = pg.PlotWidget()
        self.plot.setBackground("#090c10")
        self.plot.hideAxis("left")
        self.plot.hideAxis("bottom")
        self.plot.setAspectLocked(True)
        self.plot.setMouseEnabled(x=True, y=True)
        self.image_item = pg.ImageItem(axisOrder="row-major")
        self.blood_item = pg.ImageItem(axisOrder="row-major")
        self.region_item = pg.ImageItem(axisOrder="row-major")
        self.edit_mode = False
        self.painting = False
        self.plot.viewport().installEventFilter(self)
        self.plot.addItem(self.image_item)
        self.plot.addItem(self.region_item)
        self.plot.addItem(self.blood_item)
        layout.addWidget(self.plot, 1)
        self.slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.valueChanged.connect(self.slice_changed)
        layout.addWidget(self.slider)
        self.message = QtWidgets.QLabel("No image available")
        self.message.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.message.setAttribute(
            QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents
        )
        layout.addWidget(self.message)

    def eventFilter(self, watched: Any, event: Any) -> bool:
        if watched is self.plot.viewport() and self.edit_mode:
            kind = event.type()
            if (
                kind == QtCore.QEvent.Type.MouseButtonPress
                and event.button() == QtCore.Qt.MouseButton.LeftButton
            ):
                self.painting = True
                self.stroke_started.emit()
            elif kind == QtCore.QEvent.Type.MouseButtonRelease and self.painting:
                self.painting = False
                self.stroke_finished.emit()
                return True
            elif kind != QtCore.QEvent.Type.MouseMove or not self.painting:
                return super().eventFilter(watched, event)
            scene = self.plot.mapToScene(event.position().toPoint())
            position = self.plot.getViewBox().mapSceneToView(scene)
            self.paint_requested.emit(position.x(), position.y())
            return True
        return super().eventFilter(watched, event)

    def set_slice_count(self, count: int) -> None:
        self.slider.blockSignals(True)
        self.slider.setRange(0, max(0, count - 1))
        self.slider.setValue(max(0, count // 2))
        self.slider.blockSignals(False)


class TriPlanarViewer(QtWidgets.QWidget):
    """Three linked orthogonal views of an image and optional label volumes."""

    masks_changed = QtCore.Signal()

    def __init__(self) -> None:
        super().__init__()
        self.image: np.ndarray[Any, Any] | None = None
        self.blood: np.ndarray[Any, Any] | None = None
        self.regions: np.ndarray[Any, Any] | None = None
        self.show_blood = True
        self.show_regions = True
        self.geometry: DisplayGeometry | None = None
        self.editor: BrushEditor | None = None
        self.edit_layer = "blood"
        self.edit_value = 1
        self.brush_diameter = 5.0
        self.edit_mode = False
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.planes = {
            "axial": PlaneView("Axial"),
            "coronal": PlaneView("Coronal"),
            "sagittal": PlaneView("Sagittal"),
        }
        for name, plane in self.planes.items():
            plane.slice_changed.connect(lambda _value, key=name: self.render_plane(key))
            plane.paint_requested.connect(
                lambda x, y, key=name: self.paint_at(key, x, y)
            )
            plane.stroke_started.connect(
                lambda: self.editor.begin() if self.editor else None
            )
            plane.stroke_finished.connect(self._finish_stroke)
            layout.addWidget(plane, 1)

    def set_volumes(
        self,
        image: np.ndarray[Any, Any] | None,
        *,
        blood: np.ndarray[Any, Any] | None = None,
        regions: np.ndarray[Any, Any] | None = None,
        affine: np.ndarray[Any, Any] | None = None,
    ) -> None:
        self.geometry = (
            None
            if image is None
            else DisplayGeometry(
                Volume(np.asarray(image), np.eye(4) if affine is None else affine)
            )
        )
        self.image = None if image is None else self.geometry.display(np.asarray(image))
        self.blood = None if blood is None else self.geometry.display(np.asarray(blood))
        self.regions = (
            None if regions is None else self.geometry.display(np.asarray(regions))
        )
        self.editor = (
            None
            if self.image is None
            else BrushEditor(
                np.zeros(self.image.shape, dtype=np.uint8)
                if self.blood is None
                else self.blood.astype(np.uint8),
                self.regions,
                self.geometry.spacing,
            )
        )
        if self.editor is not None:
            self.blood = self.editor.layers["blood"]
            self.regions = self.editor.layers.get("regions")
        self.set_edit_mode(False)
        if self.image is None:
            for plane in self.planes.values():
                plane.image_item.clear()
                plane.blood_item.clear()
                plane.region_item.clear()
                plane.blood_item.hide()
                plane.region_item.hide()
                plane.slider.setRange(0, 0)
                plane.message.setText("No persisted image path available")
                plane.message.show()
            return
        dimensions = {
            "sagittal": self.image.shape[0],
            "coronal": self.image.shape[1],
            "axial": self.image.shape[2],
        }
        for name, plane in self.planes.items():
            orientation = {
                "axial": "L ← → R · bottom P / top A",
                "coronal": "L ← → R · bottom I / top S",
                "sagittal": "P ← → A · bottom I / top S",
            }
            plane.heading.setText(
                f"{name.title()} — {orientation[name]}"
                if self.geometry.axis_aligned
                else f"{name.title()}-like native oblique plane"
            )
            # On a gantry-tilted scan the acquired slices stay editable; only
            # a view whose own two axes are sheared is read-only.
            plane.message.setText(
                "Sheared view plane: editing disabled here; edit in a view that is not sheared."
                if self.geometry.editable
                else "Oblique/sheared geometry: editing disabled; reorient/resample externally."
            )
            plane.message.setVisible(not self.geometry.plane_editable[name])
            plane.set_slice_count(dimensions[name])
            self.render_plane(name)

    @staticmethod
    def _slice(
        volume: np.ndarray[Any, Any], plane: str, index: int
    ) -> np.ndarray[Any, Any]:
        if plane == "axial":
            result = volume[:, :, index]
        elif plane == "coronal":
            result = volume[:, index, :]
        else:
            result = volume[index, :, :]
        return np.asarray(result).T

    def render_plane(self, name: str) -> None:
        if self.image is None:
            return
        plane = self.planes[name]
        index = plane.slider.value()
        image = self._slice(self.image, name, index)
        finite = image[np.isfinite(image)]
        levels = (-100.0, 200.0)
        if finite.size and (
            float(finite.min()) > levels[0] or float(finite.max()) < levels[1]
        ):
            low, high = np.percentile(finite, (1, 99))
            levels = (float(low), float(high if high > low else low + 1))
        plane.image_item.setImage(image, autoLevels=False, levels=levels)
        self._render_overlay(
            plane.region_item,
            self.regions,
            name,
            index,
            (52, 152, 219),
            self.show_regions,
        )
        self._render_overlay(
            plane.blood_item, self.blood, name, index, (231, 76, 60), self.show_blood
        )
        axes = {"axial": (0, 1), "coronal": (0, 2), "sagittal": (1, 2)}[name]
        width, height = (
            self.image.shape[axis] * self.geometry.spacing[axis] for axis in axes
        )
        rect = QtCore.QRectF(0, 0, width, height)
        for item in (plane.image_item, plane.region_item, plane.blood_item):
            item.setRect(rect)

    def _render_overlay(
        self,
        item: pg.ImageItem,
        volume: np.ndarray[Any, Any] | None,
        plane: str,
        index: int,
        color: tuple[int, int, int],
        visible: bool,
    ) -> None:
        item.setVisible(visible and volume is not None)
        if not visible or volume is None or volume.shape != self.image.shape:
            return
        labels = self._slice(volume, plane, index)
        mask = labels != 0
        rgba = np.zeros((*mask.shape, 4), dtype=np.uint8)
        rgba[mask, :3] = color
        if volume is self.regions:
            # Distinguish territory boundaries while painting categorical labels.
            for label in np.unique(labels[mask]):
                shade = QtGui.QColor.fromHsv((int(label) * 137) % 360, 175, 240)
                rgba[labels == label, :3] = (shade.red(), shade.green(), shade.blue())
        rgba[mask, 3] = 105
        item.setImage(rgba, autoLevels=False)

    def set_overlay_visible(self, overlay: str, visible: bool) -> None:
        if overlay == "blood":
            self.show_blood = visible
        elif overlay == "regions":
            self.show_regions = visible
        for name in self.planes:
            self.render_plane(name)

    def set_edit_mode(self, enabled: bool) -> None:
        self.edit_mode = bool(enabled and self.geometry and self.geometry.editable)
        for name, plane in self.planes.items():
            plane.edit_mode = self.edit_mode and self.geometry.plane_editable[name]
            plane.plot.setMouseEnabled(x=not plane.edit_mode, y=not plane.edit_mode)

    def paint_at(self, name: str, x_mm: float, y_mm: float) -> None:
        if not self.edit_mode or self.editor is None:
            return
        if not self.geometry.plane_editable[name]:
            return
        a, b = {"axial": (0, 1), "coronal": (0, 2), "sagittal": (1, 2)}[name]
        if self.editor.paint(
            self.edit_layer,
            name,
            self.planes[name].slider.value(),
            x_mm / self.geometry.spacing[a] - 0.5,
            y_mm / self.geometry.spacing[b] - 0.5,
            self.brush_diameter,
            self.edit_value,
        ):
            self._render_all()
            self.masks_changed.emit()

    def _finish_stroke(self) -> None:
        if self.editor:
            self.editor.end()
            self.masks_changed.emit()

    def _render_all(self) -> None:
        for name in self.planes:
            self.render_plane(name)


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, case_path: str | None = None) -> None:
        super().__init__()
        self.case_path: Path | None = None
        self.case_token: str | None = None
        self.case_payload: dict[str, Any] = {}
        self.session: ReviewSession | None = None
        self.processing_thread: QtCore.QThread | None = None
        self.processing_worker: PipelineWorker | None = None
        self.model_backend: NnUNetBackend | None = None
        self.atlas_directory: Path | None = None
        self._saved_document: dict[str, Any] | None = None
        self._mask_baseline: dict[str, np.ndarray] = {}
        self._note_drafts: dict[str, str] = {}
        self.setWindowTitle("AutoHijdra Review")
        self.resize(1440, 860)
        self._build_ui()
        self._apply_theme()
        if case_path is not None:
            self.open_case(Path(case_path))
        else:
            self._set_actions_enabled(False)
            self.statusBar().showMessage("Open a saved AutoHijdra case to begin")

    def _build_ui(self) -> None:
        toolbar = QtWidgets.QToolBar("Case")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        open_action = toolbar.addAction("Open")
        open_action.setShortcut(QtGui.QKeySequence.StandardKey.Open)
        open_action.triggered.connect(self.choose_case)
        import_action = toolbar.addAction("Open CT")
        import_action.triggered.connect(self.choose_ct)
        dicom_action = toolbar.addAction("Open DICOM")
        dicom_action.triggered.connect(self.choose_dicom)
        model_action = toolbar.addAction("Model setup")
        model_action.triggered.connect(self.choose_model_profile)
        atlas_action = toolbar.addAction("Atlas setup")
        atlas_action.setToolTip("Choose the folder that holds the anatomy atlas")
        atlas_action.triggered.connect(self.choose_atlas)
        setup_menu = self.menuBar().addMenu("Setup")
        setup_menu.addAction(atlas_action)
        setup_menu.addAction(model_action)
        self.save_action = toolbar.addAction("Save")
        self.save_action.setShortcut(QtGui.QKeySequence.StandardKey.Save)
        self.save_action.triggered.connect(self.save_case)
        toolbar.addSeparator()
        self.undo_action = toolbar.addAction("Undo")
        self.undo_action.setShortcut(QtGui.QKeySequence.StandardKey.Undo)
        self.undo_action.triggered.connect(self.undo)
        self.redo_action = toolbar.addAction("Redo")
        self.redo_action.setShortcut(QtGui.QKeySequence.StandardKey.Redo)
        self.redo_action.triggered.connect(self.redo)
        self.cancel_action = toolbar.addAction("Cancel processing")
        self.cancel_action.setEnabled(False)
        self.cancel_action.triggered.connect(self.cancel_processing)
        toolbar.addSeparator()
        self.blood_toggle = QtWidgets.QCheckBox("Blood overlay")
        self.blood_toggle.setChecked(True)
        self.blood_toggle.toggled.connect(
            lambda checked: self.viewer.set_overlay_visible("blood", checked)
        )
        toolbar.addWidget(self.blood_toggle)
        self.region_toggle = QtWidgets.QCheckBox("Region overlay")
        self.region_toggle.setChecked(True)
        self.region_toggle.toggled.connect(
            lambda checked: self.viewer.set_overlay_visible("regions", checked)
        )
        toolbar.addWidget(self.region_toggle)

        splitter = QtWidgets.QSplitter()
        self.viewer = TriPlanarViewer()
        self.viewer.masks_changed.connect(self.refresh)
        splitter.addWidget(self.viewer)
        review_panel = QtWidgets.QWidget()
        review_layout = QtWidgets.QVBoxLayout(review_panel)
        title = QtWidgets.QLabel("14-region Hijdra review")
        title.setObjectName("panelTitle")
        review_layout.addWidget(title)
        self.table = QtWidgets.QTableWidget(len(REGIONS), 4)
        self.table.setObjectName("reviewTable")
        self.table.setHorizontalHeaderLabels(
            ("Region", "Proposal", "Reviewed", "Status")
        )
        self.table.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.SingleSelection
        )
        self.table.setEditTriggers(
            QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(
            0, QtWidgets.QHeaderView.ResizeMode.Stretch
        )
        for column in (1, 2, 3):
            self.table.horizontalHeader().setSectionResizeMode(
                column, QtWidgets.QHeaderView.ResizeMode.ResizeToContents
            )
        for row, region_id in enumerate(REGIONS):
            self.table.setItem(
                row, 0, QtWidgets.QTableWidgetItem(_display_name(region_id))
            )
            self.table.setItem(row, 1, QtWidgets.QTableWidgetItem("—"))
            self.table.setItem(row, 2, QtWidgets.QTableWidgetItem("—"))
            self.table.setItem(row, 3, QtWidgets.QTableWidgetItem("Pending"))
        self.table.selectRow(0)
        review_layout.addWidget(self.table, 1)
        self.totals_label = QtWidgets.QLabel("Reviewed: incomplete")
        self.totals_label.setWordWrap(True)
        review_layout.addWidget(self.totals_label)
        self.estimated_totals_label = QtWidgets.QLabel("Estimated (unreviewed): not generated")
        self.estimated_totals_label.setWordWrap(True)
        review_layout.addWidget(self.estimated_totals_label)
        self.generate_estimates_button = QtWidgets.QPushButton("Generate research estimates")
        self.generate_estimates_button.clicked.connect(self.generate_estimates)
        review_layout.addWidget(self.generate_estimates_button)
        self.reviewer_edit = QtWidgets.QLineEdit()
        self.reviewer_edit.setPlaceholderText("Reviewer identity")
        review_layout.addWidget(self.reviewer_edit)
        self.case_notes_edit = QtWidgets.QLineEdit()
        self.case_notes_edit.setPlaceholderText("Case review notes")
        self.case_notes_edit.textEdited.connect(self._reviewer_changed)
        review_layout.addWidget(self.case_notes_edit)
        self.amendment_edit = QtWidgets.QLineEdit()
        self.amendment_edit.setPlaceholderText("Amendment reason")
        self.amendment_edit.textEdited.connect(self._reviewer_changed)
        review_layout.addWidget(self.amendment_edit)
        self.note_edit = QtWidgets.QLineEdit()
        self.note_edit.setPlaceholderText(
            "Selected region note (stored with review action)"
        )
        self.note_edit.textEdited.connect(self._note_changed)
        review_layout.addWidget(self.note_edit)
        self.table.currentCellChanged.connect(self._region_selected)
        self.reviewer_edit.textEdited.connect(self._reviewer_changed)

        grade_row = QtWidgets.QHBoxLayout()
        self.grade_spin = QtWidgets.QSpinBox()
        self.grade_spin.setRange(0, 3)
        self.accept_button = QtWidgets.QPushButton("Accept proposal")
        self.override_button = QtWidgets.QPushButton("Override")
        grade_row.addWidget(self.accept_button)
        grade_row.addWidget(self.grade_spin)
        grade_row.addWidget(self.override_button)
        review_layout.addLayout(grade_row)
        disposition_row = QtWidgets.QHBoxLayout()
        self.unknown_button = QtWidgets.QPushButton("Unknown")
        self.ungradable_button = QtWidgets.QPushButton("Ungradable")
        disposition_row.addWidget(self.unknown_button)
        disposition_row.addWidget(self.ungradable_button)
        review_layout.addLayout(disposition_row)
        self.finalize_button = QtWidgets.QPushButton("Finalize and save")
        self.finalize_button.setObjectName("finalizeButton")
        review_layout.addWidget(self.finalize_button)
        self.revision_combo = QtWidgets.QComboBox()
        self.revision_combo.addItem("Current review (draft unless finalized)", None)
        review_layout.addWidget(self.revision_combo)
        self.export_button = QtWidgets.QPushButton("Export selected revision / draft")
        self.export_button.clicked.connect(self.choose_export)
        review_layout.addWidget(self.export_button)
        timing = QtWidgets.QHBoxLayout()
        self.timer_button = QtWidgets.QPushButton("Start timing")
        self.timer_button.clicked.connect(self.toggle_timing)
        self.timer_label = QtWidgets.QLabel("Active review: 0 s")
        timing.addWidget(self.timer_button)
        timing.addWidget(self.timer_label)
        review_layout.addLayout(timing)
        self.clock = QtCore.QTimer(self)
        self.clock.setInterval(1000)
        self.clock.timeout.connect(self._refresh_timer)
        self.clock.start()

        editing = QtWidgets.QHBoxLayout()
        self.edit_tool = QtWidgets.QComboBox()
        self.edit_tool.addItems(
            ("Navigate", "Blood brush", "Blood erase", "Anatomy brush", "Anatomy erase")
        )
        self.edit_tool.currentIndexChanged.connect(self._configure_brush)
        self.brush_size = QtWidgets.QDoubleSpinBox()
        self.brush_size.setRange(0.5, 50.0)
        self.brush_size.setValue(5.0)
        self.brush_size.setSuffix(" mm diameter")
        self.brush_size.valueChanged.connect(self._configure_brush)
        editing.addWidget(self.edit_tool)
        editing.addWidget(self.brush_size)
        review_layout.addLayout(editing)
        mask_history = QtWidgets.QHBoxLayout()
        self.mask_undo_button = QtWidgets.QPushButton("Undo mask")
        self.mask_redo_button = QtWidgets.QPushButton("Redo mask")
        self.mask_undo_button.clicked.connect(lambda: self._mask_history(False))
        self.mask_redo_button.clicked.connect(lambda: self._mask_history(True))
        mask_history.addWidget(self.mask_undo_button)
        mask_history.addWidget(self.mask_redo_button)
        review_layout.addLayout(mask_history)
        self.apply_corrections_button = QtWidgets.QPushButton("Apply Corrections")
        self.apply_corrections_button.clicked.connect(self.apply_corrections)
        review_layout.addWidget(self.apply_corrections_button)
        self.correction_label = QtWidgets.QLabel(
            "Mask edits are drafts until Apply Corrections."
        )
        self.correction_label.setWordWrap(True)
        review_layout.addWidget(self.correction_label)

        self.accept_button.clicked.connect(self.accept_selected)
        self.override_button.clicked.connect(self.override_selected)
        self.unknown_button.clicked.connect(self.mark_unknown_selected)
        self.ungradable_button.clicked.connect(self.mark_ungradable_selected)
        self.finalize_button.clicked.connect(self.finalize)
        review_scroll = QtWidgets.QScrollArea()
        review_scroll.setWidgetResizable(True)
        review_scroll.setWidget(review_panel)
        splitter.addWidget(review_scroll)
        splitter.setSizes((1000, 440))
        self.setCentralWidget(splitter)

    def _apply_theme(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QWidget { background: #151a21; color: #e6edf3; }
            QToolBar { background: #0d1117; border-bottom: 1px solid #30363d; spacing: 10px; }
            QTableWidget { background: #0d1117; alternate-background-color: #161b22;
                           border: 1px solid #30363d; gridline-color: #30363d; }
            QHeaderView::section { background: #21262d; color: #e6edf3; padding: 6px; border: 0; }
            QTableWidget::item:selected { background: #1f6feb; }
            QPushButton { background: #21262d; border: 1px solid #484f58;
                          border-radius: 4px; padding: 7px 10px; }
            QPushButton:hover { background: #30363d; }
            QPushButton:disabled { color: #6e7681; }
            QPushButton#finalizeButton { background: #238636; font-weight: 600; }
            QLabel#panelTitle, QLabel#planeHeading { font-weight: 600; padding: 6px; }
            QStatusBar { background: #0d1117; color: #8b949e; }
            """
        )

    def choose_case(self) -> None:
        filename, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open AutoHijdra case", "", "AutoHijdra case (*.json)"
        )
        if filename:
            self.open_case(Path(filename))

    def choose_ct(self) -> None:
        filename, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open CT NIfTI", "", "NIfTI image (*.nii *.nii.gz)"
        )
        if not filename:
            return
        mode, accepted = QtWidgets.QInputDialog.getItem(
            self,
            "CT workflow",
            "Choose workflow",
            [
                "Manual CT-only review",
                "Import segmentation",
                "Run configured local model",
            ],
            0,
            False,
        )
        if not accepted:
            return
        if mode == "Manual CT-only review":
            self.open_manual_ct(Path(filename))
            return
        if mode == "Run configured local model":
            if self.model_backend is None:
                QtWidgets.QMessageBox.information(
                    self,
                    "No model configured",
                    "Use Model setup, or choose manual CT-only review.",
                )
                return
            atlas = self._require_atlas()
            if atlas is None:
                return
            self.start_processing(Path(filename), atlas, backend=self.model_backend)
            return
        atlas = self._require_atlas()
        if atlas is None:
            return
        mask, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "Select segmentation mask",
            "",
            "NIfTI image (*.nii *.nii.gz)",
        )
        if mask:
            try:
                available = sorted(
                    int(value)
                    for value in np.unique(load_nifti(Path(mask)).data)
                    if value != 0
                )
                blood_labels = (1,)
                if any(label != 1 for label in available):
                    text, accepted = QtWidgets.QInputDialog.getText(
                        self,
                        "Blood label semantics",
                        f"Available nonzero labels: {available}. Enter only blood labels (comma-separated):",
                    )
                    if not accepted:
                        return
                    blood_labels = tuple(
                        int(value.strip()) for value in text.split(",")
                    )
                    if not blood_labels or any(
                        value not in available for value in blood_labels
                    ):
                        raise ValueError(
                            "Select blood labels present in the imported mask."
                        )
            except Exception as error:
                QtWidgets.QMessageBox.critical(self, "Invalid blood labels", str(error))
                return
            self.start_processing(
                Path(filename),
                atlas,
                mask_path=Path(mask),
                blood_labels=blood_labels,
            )

    def open_manual_ct(
        self, image_path: Path, *, output_directory: Path | None = None
    ) -> bool:
        if not self._guard_navigation():
            return False
        try:
            image = load_nifti(image_path)
            case_id = f"case-{uuid4().hex}"
            root = (output_directory or Path.home() / ".autohijdra" / "cases") / case_id
            staged = root / "artifacts" / "ct.nii.gz"
            save_nifti(image, staged)
            session = ReviewSession.from_proposals(
                {region: None for region in REGIONS},
                {"manual_ct": str(staged.resolve())},
                case_id=case_id,
            )
            from autohijdra.export.writers import sha256_file

            evidence = {
                "mode": "manual-ct-only",
                "artifacts": {
                    "image": {
                        "path": str(staged.resolve()),
                        "sha256": sha256_file(staged),
                    }
                },
                "segmentation": {"blood_labels": [1], "backend": "manual"},
                "limitations": [
                    "No automated segmentation or anatomical localization is available.",
                    "No automated grades; every grade requires explicit physician review.",
                ],
            }
            self._processing_complete(session, evidence, staged, root)
            return True
        except Exception as error:
            QtWidgets.QMessageBox.critical(self, "Unable to open CT", str(error))
            return False

    def _usable_atlas(self) -> Path | None:
        """The chosen atlas, else the environment variable, else ~/.autohijdra/atlas."""
        directory = self.atlas_directory or assets.resolve_atlas_directory()
        return directory if assets.atlas_is_complete(directory) else None

    def choose_atlas(self) -> Path | None:
        """Let the user pick the atlas folder; keep it only if it is usable."""
        current = self._usable_atlas()
        selected = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Select anatomy atlas folder", str(current) if current else ""
        )
        if not selected:
            return None
        report = assets.inspect_atlas(Path(selected))
        if not report["valid"]:
            QtWidgets.QMessageBox.critical(
                self,
                "Not a usable atlas",
                f"{selected} is not a usable atlas folder: {'; '.join(report['problems'])}.\n\n"
                f"{assets.ATLAS_HELP}",
            )
            return None
        self.atlas_directory = Path(selected)
        self.statusBar().showMessage(f"Atlas: {self.atlas_directory}")
        return self.atlas_directory

    def _require_atlas(self) -> Path | None:
        """Return a usable atlas, asking for one in a dialog when none is set."""
        atlas = self._usable_atlas()
        if atlas is not None:
            self.atlas_directory = atlas
            return atlas
        answer = QtWidgets.QMessageBox.question(
            self,
            "Anatomy atlas needed",
            "Measuring a blood mask needs the anatomy atlas, and none is configured.\n\n"
            f"{assets.ATLAS_HELP}\n\n"
            "Manual CT-only review needs no atlas.\n\nChoose an atlas folder now?",
            QtWidgets.QMessageBox.StandardButton.Open
            | QtWidgets.QMessageBox.StandardButton.Cancel,
            QtWidgets.QMessageBox.StandardButton.Open,
        )
        if answer != QtWidgets.QMessageBox.StandardButton.Open:
            self.statusBar().showMessage("No anatomy atlas configured")
            return None
        return self.choose_atlas()

    def choose_model_profile(self) -> None:
        filename, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open local model profile", "", "JSON profile (*.json)"
        )
        if not filename:
            return
        try:
            profile = json.loads(Path(filename).read_text(encoding="utf-8"))
            checkpoint = Path(profile["checkpoint"]).expanduser().resolve()
            results = Path(profile["nnunet_results"]).expanduser().resolve()
            configured_atlas = profile.get("atlas_directory") or self._usable_atlas()
            if not configured_atlas:
                raise ValueError(f"the profile names no atlas_directory. {assets.ATLAS_HELP}")
            atlas = Path(configured_atlas).expanduser().resolve()
            config = NnUNetConfig(
                # "~" is expanded; a bare command name is still looked up on PATH.
                executable=os.path.expanduser(str(profile["executable"])),
                dataset=str(profile["dataset"]),
                configuration=str(profile["configuration"]),
                fold=str(profile["fold"]),
                checkpoint_name=str(profile["checkpoint_name"]),
                trainer=profile.get("trainer"),
                plans=profile.get("plans"),
                extra_args=tuple(str(value) for value in profile.get("extra_args", ())),
                environment={
                    "nnUNet_results": str(results),
                    **{
                        str(key): str(value)
                        for key, value in profile.get("environment", {}).items()
                    },
                },
                timeout_seconds=float(profile.get("timeout_seconds", 7200)),
            )
            model_files = {checkpoint: str(profile["checkpoint_sha256"])}
            # Only needed for a checkpoint that the model registry does not pin.
            for name, digest in dict(profile.get("companion_sha256", {})).items():
                if name not in {"plans.json", "dataset.json"}:
                    raise ValueError("companion_sha256 may name only plans.json and dataset.json")
                model_files[checkpoint.parent.parent / name] = str(digest)
            backend = NnUNetBackend(config, model_files)
            backend.validate_local_model()
            if not (atlas / "template_2mm.nii.gz").is_file():
                raise ValueError("atlas_directory has no template_2mm.nii.gz")
            if not (atlas / "hijdra_regions_2mm.nii.gz").is_file():
                raise ValueError("atlas_directory has no hijdra_regions_2mm.nii.gz")
        except Exception as error:
            QtWidgets.QMessageBox.critical(self, "Invalid model profile", str(error))
            return
        self.model_backend = backend
        self.atlas_directory = atlas
        self.statusBar().showMessage(
            f"Verified local model: {checkpoint.name}; atlas: {atlas.name}"
        )

    def choose_dicom(self) -> None:
        directory = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Open DICOM folder"
        )
        if not directory:
            return
        try:
            series = inspect_dicom_series(Path(directory))
            if not series:
                raise ValueError("no supported conventional CT series found")
            labels = [
                f"{item.description or 'CT'} — {item.slice_count} slices — {item.series_instance_uid}"
                for item in series
            ]
            selected, accepted = QtWidgets.QInputDialog.getItem(
                self, "Select CT series", "Series", labels, 0, False
            )
            if not accepted:
                return
            chosen = series[labels.index(selected)]
            root = Path.home() / ".autohijdra" / "cases"
            staged = root / ".imports" / uuid4().hex / "ct.nii.gz"
            save_nifti(
                load_dicom_series(
                    Path(directory), series_instance_uid=chosen.series_instance_uid
                ),
                staged,
            )
        except Exception as error:
            QtWidgets.QMessageBox.critical(self, "Unable to open DICOM", str(error))
            return
        if self.model_backend is None:
            self.open_manual_ct(staged, output_directory=root)
            return
        mode, accepted = QtWidgets.QInputDialog.getItem(
            self,
            "DICOM workflow",
            "Choose workflow",
            ["Manual CT-only review", "Run configured local model"],
            0,
            False,
        )
        if not accepted:
            return
        if mode == "Manual CT-only review":
            self.open_manual_ct(staged, output_directory=root)
            return
        atlas = self._require_atlas()
        if atlas is None:
            return
        self.start_processing(
            staged,
            atlas,
            backend=self.model_backend,
            output_directory=root,
        )

    def start_processing(
        self,
        image_path: Path,
        atlas_directory: Path | None,
        *,
        mask_path: Path | None = None,
        backend: NnUNetBackend | None = None,
        output_directory: Path | None = None,
        blood_labels: tuple[int, ...] | None = None,
    ) -> None:
        if self.processing_thread is not None:
            raise RuntimeError("a processing job is already active")
        if not self._guard_navigation():
            return
        case_id = f"case-{uuid4().hex}"
        root = (output_directory or (Path.home() / ".autohijdra" / "cases")) / case_id
        artifact_directory = root / "artifacts"
        worker = PipelineWorker(
            image_path,
            case_id,
            atlas_directory,
            artifact_directory,
            mask_path=mask_path,
            backend=backend,
            blood_labels=blood_labels,
        )
        thread = QtCore.QThread(self)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.completed.connect(
            lambda session, evidence, source: self._accept_processing_result(
                session, evidence, Path(source), root
            )
        )
        worker.failed.connect(self._processing_failed)
        worker.finished.connect(thread.quit)
        thread.finished.connect(self._processing_finished)
        self.processing_thread = thread
        self.processing_worker = worker
        self._set_actions_enabled(False)
        self.cancel_action.setEnabled(True)
        self.statusBar().showMessage(f"Processing {image_path.name}…")
        thread.start()

    def cancel_processing(self) -> None:
        if self.processing_worker is not None:
            self.processing_worker.cancel()
            self.statusBar().showMessage("Cancellation requested…")

    def _accept_processing_result(
        self,
        session: ReviewSession,
        evidence: dict[str, Any],
        image_path: Path,
        root: Path,
    ) -> None:
        try:
            self._processing_complete(session, evidence, image_path, root)
        except Exception as error:
            self._processing_failed(str(error))

    def _processing_complete(
        self,
        session: ReviewSession,
        evidence: dict[str, Any],
        image_path: Path,
        root: Path,
    ) -> None:
        session.set_artifact_metadata(evidence)
        payload = {**session.to_dict(), "evidence": evidence}
        store = CaseStore(root)
        path = store.path_for(session.case_id or "case")
        image, blood, regions = self._load_case_volumes(payload, path)
        saved = store.save_checked(
            session.case_id or "case", payload, expected_token=CREATE_ONLY
        )
        self.case_path = path
        self.case_token = saved.token
        self.case_payload = payload
        self.session = session
        self.viewer.set_volumes(
            None if image is None else image.data,
            blood=blood,
            regions=regions,
            affine=None if image is None else image.affine,
        )
        self._reset_working_state()
        self._set_actions_enabled(True)
        self.refresh()
        self.statusBar().showMessage(f"Processed and saved {self.case_path.name}")

    def _processing_failed(self, message: str) -> None:
        self.setProperty("last_processing_error", message)
        self.statusBar().showMessage(f"Processing failed: {message}")
        lowered = message.lower()
        if "atlas" in lowered and any(
            word in lowered for word in ("configured", "incomplete", "missing", "does not exist")
        ):
            # A status-bar line is easy to miss; say how to get an atlas.
            QtWidgets.QMessageBox.warning(
                self, "Anatomy atlas needed", f"{message}\n\n{assets.ATLAS_HELP}"
            )

    def _processing_finished(self) -> None:
        if self.processing_worker is not None:
            self.processing_worker.deleteLater()
        if self.processing_thread is not None:
            self.processing_thread.deleteLater()
        self.processing_worker = None
        self.processing_thread = None
        self.cancel_action.setEnabled(False)
        self._set_actions_enabled(self.session is not None)
        self.refresh()

    def open_case(self, path: Path) -> None:
        if not self._guard_navigation():
            return
        try:
            store = CaseStore(path.parent)
            loaded = store.load_versioned(path.stem)
            payload = loaded.data
            if not isinstance(payload, dict):
                raise TypeError("case document must contain a JSON object")
            session = ReviewSession.from_dict(payload)
            evidence = payload.get("evidence", {})
            if "artifacts" in evidence:
                verify_evidence_artifacts(evidence)
                if session.artifact_metadata != evidence:
                    raise ValueError("case evidence does not match bound review artifacts")
                session.verify_artifacts()
            from autohijdra.application.estimates import verify_estimate_provenance

            verify_estimate_provenance(payload)
            image, blood, regions = self._load_case_volumes(payload, path)
        except Exception as error:
            QtWidgets.QMessageBox.critical(self, "Unable to open case", str(error))
            self.statusBar().showMessage(f"Open failed: {error}")
            return
        self.case_path = path
        self.case_token = loaded.token
        self.case_payload = payload
        self.session = session
        self.viewer.set_volumes(
            None if image is None else image.data,
            blood=blood,
            regions=regions,
            affine=None if image is None else image.affine,
        )
        self._reset_working_state()
        self._set_actions_enabled(True)
        self.refresh()
        self.setWindowTitle(f"AutoHijdra Review — {session.case_id or path.stem}")
        image_note = "image loaded" if image is not None else "review data only"
        self.statusBar().showMessage(f"Opened {path.name} ({image_note})")

    @staticmethod
    def _load_case_volumes(payload: Mapping[str, Any], path: Path) -> tuple:
        image_path = _path_from_payload(payload, path, _IMAGE_KEYS)
        # Resolve header geometry with the policy the case was created with.
        geometry = payload.get("evidence", {}).get("geometry")
        policy = geometry.get("header_policy") if isinstance(geometry, Mapping) else None
        policy = policy if isinstance(policy, str) else None
        image = None if image_path is None else load_nifti(image_path, header_policy=policy)
        overlays = []
        for keys in (_BLOOD_KEYS, _REGION_KEYS):
            overlay_path = _path_from_payload(payload, path, keys)
            overlay = (
                None if overlay_path is None
                else load_nifti(overlay_path, header_policy=policy)
            )
            if overlay is not None and image is not None:
                image.validate_mask(overlay)
            overlays.append(
                None if overlay is None or image is None else np.asarray(overlay.data)
            )
        blood, regions = overlays
        if blood is not None:
            labels = (
                payload.get("evidence", {}).get("segmentation", {}).get("blood_labels")
            )
            if labels is None:
                unique = set(np.unique(blood))
                if not unique.issubset({0, 1}):
                    raise ValueError(
                        "multiclass segmentation requires explicit blood_labels metadata"
                    )
                labels = [1]
            blood = np.isin(blood, labels).astype(np.uint8)
        return image, blood, regions

    @staticmethod
    def _load_optional_volume(
        payload: Mapping[str, Any], case_path: Path, keys: tuple[str, ...]
    ) -> np.ndarray[Any, Any] | None:
        path = _path_from_payload(payload, case_path, keys)
        return None if path is None else np.asarray(load_nifti(path).data)

    def _set_actions_enabled(self, enabled: bool) -> None:
        for widget in (
            self.table,
            self.grade_spin,
            self.accept_button,
            self.override_button,
            self.unknown_button,
            self.ungradable_button,
            self.finalize_button,
        ):
            widget.setEnabled(enabled)
        self.save_action.setEnabled(enabled)
        self.generate_estimates_button.setEnabled(enabled and self._can_generate_estimates())
        self.undo_action.setEnabled(False)
        self.redo_action.setEnabled(False)
        self.edit_tool.setEnabled(
            enabled
            and self.viewer.geometry is not None
            and self.viewer.geometry.editable
        )
        self.timer_button.setEnabled(enabled)
        self.export_button.setEnabled(enabled)
        self.reviewer_edit.setEnabled(enabled)
        self.note_edit.setEnabled(enabled)
        self.case_notes_edit.setEnabled(enabled)
        self.amendment_edit.setEnabled(enabled)
        if not enabled:
            self.viewer.set_edit_mode(False)
            self.apply_corrections_button.setEnabled(False)
            self.mask_undo_button.setEnabled(False)
            self.mask_redo_button.setEnabled(False)

    def selected_region_id(self) -> str:
        row = self.table.currentRow()
        return REGIONS[row if 0 <= row < len(REGIONS) else 0]

    def refresh(self) -> None:
        if self.session is None:
            return
        evidence = self.case_payload.get("evidence", {})
        estimates = evidence.get("estimates")
        for row, region_id in enumerate(REGIONS):
            review = self.session.regions[region_id]
            self.table.item(row, 1).setText(
                "—" if review.proposed_grade is None else str(review.proposed_grade)
            )
            tooltip = ""
            if estimates:
                detail = estimates["regions"][region_id]
                strict_grade = evidence["strict_proposals"][region_id].get("grade")
                if strict_grade is None and detail.get("grade") is not None:
                    tooltip = (
                        "Heuristic research estimate — uncalibrated proxy; no accuracy evidence. "
                        f"Method: {detail.get('method', 'unspecified')}. "
                        f"{detail.get('reason', '')}"
                    )
            self.table.item(row, 1).setToolTip(tooltip)
            self.table.item(row, 0).setToolTip(tooltip)
            self.table.item(row, 2).setText(
                "—" if review.reviewed_grade is None else str(review.reviewed_grade)
            )
            status_item = self.table.item(row, 3)
            stale = (
                review.reviewed_dependency_fingerprint is not None
                and review.reviewed_dependency_fingerprint
                != self.session.dependency_fingerprint
            )
            status_item.setText(
                "Stale — re-review" if stale else review.status.value.title()
            )
            colors = {
                ReviewStatus.PENDING: "#d29922",
                ReviewStatus.ACCEPTED: "#3fb950",
                ReviewStatus.OVERRIDDEN: "#58a6ff",
                ReviewStatus.UNKNOWN: "#a371f7",
                ReviewStatus.UNGRADABLE: "#f85149",
            }
            status_item.setForeground(
                QtGui.QColor("#d29922" if stale else colors[review.status])
            )
        self.undo_action.setEnabled(bool(self.session._undo))
        self.redo_action.setEnabled(bool(self.session._redo))
        self.finalize_button.setEnabled(
            self.session.is_complete and not self.masks_dirty
        )
        self.finalize_button.setText(
            "Finalize amendment and save"
            if self.session.revisions
            else "Finalize and save"
        )
        totals = []
        for label, subset, maximum in (
            ("Cistern", CISTERN_REGIONS, 30),
            ("Ventricle", VENTRICLE_REGIONS, 12),
            ("Total", tuple(Region), 42),
        ):
            values = [self.session.regions[r.value] for r in subset]
            valid = all(
                r.reviewed_grade is not None
                and r.reviewed_dependency_fingerprint
                == self.session.dependency_fingerprint
                for r in values
            )
            total = (
                str(sum(r.reviewed_grade for r in values)) if valid else "Incomplete"
            )
            totals.append(f"{label}: {total} /{maximum}")
        self.totals_label.setText("Reviewed — " + " · ".join(totals))
        if self.masks_dirty:
            estimated_text = "Estimated (unreviewed): unavailable while mask edits are unapplied"
        elif estimates:
            estimated_totals = estimates["totals"]
            estimated_text = "Estimated (unreviewed) — " + " · ".join(
                f"{label}: {estimated_totals.get(key) if estimated_totals.get(key) is not None else 'Incomplete'} /{maximum}"
                for label, key, maximum in (
                    ("Cistern", "cistern", 30), ("Ventricle", "ventricle", 12), ("Total", "total", 42)
                )
            )
            estimated_text += "\nResearch unvalidated — uncalibrated proxy; no accuracy evidence."
        else:
            estimated_text = "Estimated (unreviewed): not generated"
        self.estimated_totals_label.setText(estimated_text)
        self.generate_estimates_button.setEnabled(self._can_generate_estimates())
        selected = self.revision_combo.currentData()
        self.revision_combo.blockSignals(True)
        self.revision_combo.clear()
        self.revision_combo.addItem("Current review (draft unless finalized)", None)
        for revision in self.session.revisions:
            self.revision_combo.addItem(
                f"Finalized revision {revision.revision_number}",
                revision.revision_number,
            )
        self.revision_combo.setCurrentIndex(
            max(0, self.revision_combo.findData(selected))
        )
        self.revision_combo.blockSignals(False)
        editor = self.viewer.editor
        self.mask_undo_button.setEnabled(bool(editor and editor._undo))
        self.mask_redo_button.setEnabled(bool(editor and editor._redo))
        self.apply_corrections_button.setEnabled(self.masks_dirty)
        self.correction_label.setText(
            "Unapplied mask edits: Apply Corrections before saving/finalizing. Prior review becomes stale."
            if self.masks_dirty
            else "Masks applied/saved. Anatomy brush uses the selected table region."
        )

    def _apply_review(self, operation: Any) -> None:
        if self.session is None:
            return
        try:
            operation()
        except ValueError as error:
            self.statusBar().showMessage(str(error))
            return
        self.note_edit.setModified(False)
        self._note_drafts.pop(self.selected_region_id(), None)
        self.refresh()

    def accept_selected(self) -> None:
        self._apply_review(
            lambda: self.session.accept(
                self.selected_region_id(), self.note_edit.text() or None
            )
        )

    def override_selected(self) -> None:
        self._apply_review(
            lambda: self.session.override(
                self.selected_region_id(),
                self.grade_spin.value(),
                self.note_edit.text() or None,
            )
        )

    def mark_unknown_selected(self) -> None:
        self._apply_review(
            lambda: self.session.mark_unknown(
                self.selected_region_id(), self.note_edit.text() or None
            )
        )

    def mark_ungradable_selected(self) -> None:
        self._apply_review(
            lambda: self.session.mark_ungradable(
                self.selected_region_id(), self.note_edit.text() or None
            )
        )

    def undo(self) -> None:
        if self.session is not None and self.session.undo():
            self._sync_metadata_widgets()
            self.refresh()

    def redo(self) -> None:
        if self.session is not None and self.session.redo():
            self._sync_metadata_widgets()
            self.refresh()

    def _document(self) -> dict[str, Any]:
        if self.session is None:
            raise RuntimeError("no case is open")
        preserved = {
            key: value
            for key, value in self.case_payload.items()
            if key not in self.session.to_dict()
        }
        return {**preserved, **self.session.to_dict()}

    def save_case(self) -> bool:
        if self.case_path is None or self.session is None:
            return False
        if self.masks_dirty:
            self.statusBar().showMessage(
                "Apply Corrections before saving; mask edits are not yet persisted."
            )
            return False
        if self._note_drafts:
            self.statusBar().showMessage(
                "Store each region note draft using a review action before saving."
            )
            return False
        try:
            self._commit_timing()
            document = self._document()
            from autohijdra.application.estimates import verify_estimate_provenance

            verify_estimate_provenance(document)
            if document.get("evidence", {}).get("estimates") is not None:
                verify_evidence_artifacts(document["evidence"])
            if self.case_token is None:
                raise CaseConflictError("case has no storage version token")
            saved = CaseStore(self.case_path.parent).save_checked(
                self.case_path.stem, document, expected_token=self.case_token
            )
            self.case_token = saved.token
            self.case_payload = document
            self._saved_document = json.loads(json.dumps(document))
        except (OSError, ValueError, CaseConflictError) as error:
            QtWidgets.QMessageBox.critical(self, "Unable to save case", str(error))
            return False
        self.statusBar().showMessage(f"Saved {self.case_path.name}")
        return True

    def finalize(self) -> None:
        if self.session is None:
            return
        if self.masks_dirty:
            self.statusBar().showMessage("Apply Corrections before finalization.")
            return
        self._commit_timing()
        from copy import deepcopy
        previous = deepcopy(self.session)
        try:
            revision = self.session.finalize()
        except ValueError as error:
            self.statusBar().showMessage(str(error))
            return
        if not self.save_case():
            self.session = previous
            self.refresh()
            return
        self.refresh()
        self.statusBar().showMessage(
            f"Finalized revision {revision.revision_number} and saved {self.case_path.name}"
        )

    @property
    def masks_dirty(self) -> bool:
        editor = self.viewer.editor
        return bool(
            editor
            and any(
                not np.array_equal(data, self._mask_baseline.get(layer))
                for layer, data in editor.layers.items()
            )
        )

    @property
    def dirty(self) -> bool:
        return bool(
            self.session
            and (
                self.masks_dirty
                or json.loads(json.dumps(self._document())) != self._saved_document
                or self.session.review_clock_running
                or bool(self._note_drafts)
            )
        )

    def _reset_working_state(self) -> None:
        self._mask_baseline = (
            {layer: data.copy() for layer, data in self.viewer.editor.layers.items()}
            if self.viewer.editor
            else {}
        )
        self._saved_document = json.loads(json.dumps(self._document()))
        self._note_drafts.clear()
        self._sync_metadata_widgets()
        self.edit_tool.setCurrentIndex(0)
        self._region_selected()
        self._refresh_timer()
        for plane in self.viewer.planes.values():
            plane.plot.autoRange()

    def _sync_metadata_widgets(self) -> None:
        self.reviewer_edit.setText(self.session.reviewer_id or "")
        self.case_notes_edit.setText(self.session.notes or "")
        self.amendment_edit.setText(self.session.amendment_reason or "")
        self._region_selected()

    def _region_selected(self, *_args: Any) -> None:
        if self.session is not None:
            region = self.selected_region_id()
            self.note_edit.setText(
                self._note_drafts.get(region, self.session.regions[region].note or "")
            )
        self._configure_brush()

    def _note_changed(self, text: str) -> None:
        if self.session:
            region = self.selected_region_id()
            if text == (self.session.regions[region].note or ""):
                self._note_drafts.pop(region, None)
            else:
                self._note_drafts[region] = text

    def _reviewer_changed(self, *_args: Any) -> None:
        if self.session is not None:
            self.session.set_review_metadata(
                reviewer_id=self.reviewer_edit.text() or None,
                notes=self.case_notes_edit.text() or None,
                amendment_reason=self.amendment_edit.text() or None,
            )
            self.refresh()

    def _configure_brush(self, *_args: Any) -> None:
        if not hasattr(self, "edit_tool"):
            return
        index = self.edit_tool.currentIndex()
        anatomy = index in (3, 4)
        if anatomy and self.viewer.regions is None:
            self.statusBar().showMessage(
                "Anatomy editing unavailable: no anatomical mask exists."
            )
            self.edit_tool.setCurrentIndex(0)
            return
        self.viewer.edit_layer = "regions" if anatomy else "blood"
        self.viewer.edit_value = (
            0
            if index in (2, 4)
            else (REGIONS.index(self.selected_region_id()) + 1 if anatomy else 1)
        )
        self.viewer.brush_diameter = self.brush_size.value()
        self.viewer.set_edit_mode(index != 0)

    def _mask_history(self, redo: bool) -> None:
        editor = self.viewer.editor
        if editor is not None:
            (editor.redo if redo else editor.undo)()
            self.viewer._render_all()
            self.refresh()

    def _can_generate_estimates(self) -> bool:
        artifacts = self.case_payload.get("evidence", {}).get("artifacts", {})
        return bool(
            self.session and self.case_path and self.processing_thread is None
            and not self.masks_dirty
            and self.viewer.image is not None and self.viewer.blood is not None
            and self.viewer.regions is not None
            and "image" in artifacts and "localization" in artifacts
            and ("mask" in artifacts or "segmentation" in artifacts)
        )

    def generate_estimates(self) -> bool:
        if not self._can_generate_estimates():
            self.statusBar().showMessage(
                "Research estimates require CT, blood mask, localization and no unapplied mask edits."
            )
            return False
        if self._note_drafts:
            self.statusBar().showMessage("Store region note drafts before generating estimates.")
            return False
        answer = QtWidgets.QMessageBox.warning(
            self,
            "Unvalidated research estimates",
            "These estimates are an uncalibrated proxy with no accuracy evidence. "
            "They are not validated clinical scores. Existing decisions will require re-review; "
            "no reviewed grades are assigned automatically. Generate and save research estimates?",
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.Cancel,
            QtWidgets.QMessageBox.StandardButton.Cancel,
        )
        if answer != QtWidgets.QMessageBox.StandardButton.Yes:
            return False
        from autohijdra.application.estimates import apply_estimates

        try:
            self._commit_timing()
            document = apply_estimates(self._document())
            session = ReviewSession.from_dict(document)
            if self.case_token is None:
                raise CaseConflictError("case has no storage version token")
            saved = CaseStore(self.case_path.parent).save_checked(
                self.case_path.stem, document, expected_token=self.case_token
            )
        except Exception as error:
            QtWidgets.QMessageBox.critical(self, "Estimates not saved", str(error))
            return False
        self.case_payload, self.session, self.case_token = document, session, saved.token
        self._reset_working_state()
        self.refresh()
        self.statusBar().showMessage(
            "Research estimates saved, not reviewed. Re-review all stale decisions."
        )
        return True

    def apply_corrections(self) -> bool:
        if not self.session or not self.case_path or not self.masks_dirty:
            return False
        if self._note_drafts:
            self.statusBar().showMessage(
                "Store region note drafts using review actions before applying masks."
            )
            return False
        from autohijdra.application.corrections import apply_corrections

        try:
            self._commit_timing()
            geometry = self.viewer.geometry
            document = apply_corrections(
                self._document(),
                geometry.native(self.viewer.blood),
                None
                if self.viewer.regions is None
                else geometry.native(self.viewer.regions),
                self.case_path.parent / "artifacts",
            )
            session = ReviewSession.from_dict(document)
            session.set_artifact_metadata(document["evidence"])
            # Never undo a dependency change independently of its persisted masks.
            session._undo.clear()
            session._redo.clear()
            document.update(session.to_dict())
            saved = CaseStore(self.case_path.parent).save_checked(
                self.case_path.stem, document, expected_token=self.case_token
            )
        except Exception as error:
            QtWidgets.QMessageBox.critical(self, "Corrections not saved", str(error))
            return False
        self.case_payload, self.session, self.case_token = (
            document,
            session,
            saved.token,
        )
        self.viewer.editor._undo.clear()
        self.viewer.editor._redo.clear()
        self._reset_working_state()
        self.refresh()
        self.statusBar().showMessage(
            "Corrections applied and saved. Re-review all stale decisions."
        )
        return True

    def toggle_timing(self) -> None:
        if self.session is None:
            return
        if self.session.review_clock_running:
            self.session.pause_review_clock()
        else:
            self.session.resume_review_clock()
        self._refresh_timer()

    def _commit_timing(self) -> None:
        if self.session:
            self.session.pause_review_clock()
        self._refresh_timer()

    def _refresh_timer(self) -> None:
        elapsed = self.session.review_elapsed_seconds if self.session else 0.0
        running = bool(self.session and self.session.review_clock_running)
        self.timer_label.setText(f"Active review: {elapsed:.0f} s")
        self.timer_button.setText(
            "Pause timing"
            if running
            else "Resume timing"
            if elapsed
            else "Start timing"
        )

    def _guard_navigation(self) -> bool:
        if self.processing_thread is not None:
            self.statusBar().showMessage(
                "Wait for processing to finish, or cancel it first."
            )
            return False
        if not self.dirty:
            return True
        answer = QtWidgets.QMessageBox.warning(
            self,
            "Unsaved review changes",
            "Save changes before leaving? Mask edits require Apply Corrections first. "
            "Region note drafts require a review action. Discard leaves saved revisions unchanged.",
            QtWidgets.QMessageBox.StandardButton.Save
            | QtWidgets.QMessageBox.StandardButton.Discard
            | QtWidgets.QMessageBox.StandardButton.Cancel,
            QtWidgets.QMessageBox.StandardButton.Cancel,
        )
        if answer == QtWidgets.QMessageBox.StandardButton.Discard:
            return True
        if answer == QtWidgets.QMessageBox.StandardButton.Save:
            if self._note_drafts:
                self.statusBar().showMessage(
                    "Store the region note using a review action before saving."
                )
                return False
            return self.save_case()
        return False

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if self._guard_navigation():
            event.accept()
        else:
            event.ignore()

    def choose_export(self) -> None:
        if not self.session:
            return
        directory = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Select export parent folder"
        )
        if directory:
            target = Path(directory) / f"export-{uuid4().hex}"
            self.export_selected(target)

    def export_selected(self, directory: Path) -> bool:
        if not self.session:
            return False
        if self.masks_dirty and self.revision_combo.currentData() is None:
            self.statusBar().showMessage(
                "Apply Corrections before exporting the working draft."
            )
            return False
        try:
            number = self.revision_combo.currentData()
            revision = next(
                (r for r in self.session.revisions if r.revision_number == number), None
            )
            export_bundle(
                self._document(),
                directory,
                dependency_fingerprint=(
                    revision.dependency_fingerprint
                    if revision
                    else self.session.dependency_fingerprint
                ),
                revision_id=revision.revision_id if revision else None,
            )
        except Exception as error:
            QtWidgets.QMessageBox.critical(self, "Unable to export", str(error))
            return False
        self.statusBar().showMessage(f"Exported selected review to {directory}")
        return True


def launch(case_path: str | None = None) -> int:
    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    application.setApplicationName("AutoHijdra")
    window = MainWindow(case_path)
    window.show()
    return application.exec()
