"""Native-grid, physical-size editing for the desktop's canonical RAS views.

Display orientation is a permutation/flip only: no interpolation of CT or labels.
Edits are returned on the original grid for the correction service.
"""

from __future__ import annotations

import numpy as np
from nibabel.orientations import apply_orientation, inv_ornt_aff, io_orientation

from autohijdra.volume import Volume


#: In-plane display voxel axes of each canonical view.
DISPLAY_PLANE_AXES = {"axial": (0, 1), "coronal": (0, 2), "sagittal": (1, 2)}


class DisplayGeometry:
    def __init__(self, volume: Volume) -> None:
        self.native_shape = volume.shape
        self.native_affine = volume.affine.copy()
        self.orientation = io_orientation(volume.affine)
        self.affine = volume.affine @ inv_ornt_aff(self.orientation, volume.shape)
        self.spacing = np.linalg.norm(self.affine[:3, :3], axis=0)
        # Canonical anatomical headings are only true for axis-aligned grids.
        self.axis_aligned = bool(
            np.allclose(self.affine[:3, :3], np.diag(self.spacing), atol=1e-5, rtol=0)
        )
        # A brush disk on a display plane is a physical disk when that plane's
        # two voxel axes are orthogonal. Gantry tilt shears only the stacking
        # axis, so the acquired slice plane stays editable on a tilted scan.
        # Rotated (oblique) orthogonal grids keep the existing read-only guard.
        directions = self.affine[:3, :3] / self.spacing
        gram = directions.T @ directions
        sheared = not np.allclose(gram, np.eye(3), atol=1e-5, rtol=0)
        self.plane_editable = {
            plane: self.axis_aligned or (sheared and abs(float(gram[a, b])) <= 1e-5)
            for plane, (a, b) in DISPLAY_PLANE_AXES.items()
        }
        self.editable = any(self.plane_editable.values())

    def display(self, data: np.ndarray) -> np.ndarray:
        if data.shape != self.native_shape:
            raise ValueError("overlay shape does not match CT")
        return np.array(apply_orientation(data, self.orientation), copy=True)

    def native(self, data: np.ndarray) -> Volume:
        # Invert the exact permutation and flips, without resampling.
        inverse = np.empty_like(self.orientation)
        for native_axis, (display_axis, direction) in enumerate(self.orientation):
            inverse[int(display_axis)] = (native_axis, direction)
        return Volume(
            np.array(apply_orientation(data, inverse), copy=True),
            self.native_affine.copy(),
        )


class BrushEditor:
    """Sparse, bounded undo history shared across blood and anatomy layers."""

    def __init__(
        self, blood: np.ndarray, regions: np.ndarray | None, spacing: np.ndarray
    ):
        self.layers = {"blood": blood.copy()}
        if regions is not None:
            self.layers["regions"] = regions.copy()
        self.spacing = np.asarray(spacing, dtype=float)
        self._undo: list[tuple] = []
        self._redo: list[tuple] = []
        self._stroke: dict[tuple[str, int], tuple[int, int]] | None = None
        self.max_history_voxels = 100_000

    def begin(self) -> None:
        self._stroke = {}

    def paint(
        self,
        layer: str,
        plane: str,
        index: int,
        x: float,
        y: float,
        diameter_mm: float,
        value: int,
    ) -> bool:
        """Paint a 2-D disk; x/y are canonical voxel-centre coordinates."""
        if layer not in self.layers:
            raise ValueError("no anatomy mask is available")
        if type(value) is not int or not 0 <= value <= (14 if layer == "regions" else 1):
            raise ValueError("invalid mask label")
        if not np.isfinite(diameter_mm) or diameter_mm <= 0:
            raise ValueError("brush diameter must be positive")
        axes = {"axial": (0, 1, 2), "coronal": (0, 2, 1), "sagittal": (1, 2, 0)}
        a, b, fixed = axes[plane]
        data = self.layers[layer]
        if not (0 <= index < data.shape[fixed]):
            return False
        radius = diameter_mm / 2
        low_a = max(0, int(np.ceil(x - radius / self.spacing[a])))
        high_a = min(data.shape[a] - 1, int(np.floor(x + radius / self.spacing[a])))
        low_b = max(0, int(np.ceil(y - radius / self.spacing[b])))
        high_b = min(data.shape[b] - 1, int(np.floor(y + radius / self.spacing[b])))
        aa, bb = np.meshgrid(
            np.arange(low_a, high_a + 1), np.arange(low_b, high_b + 1), indexing="ij"
        )
        inside = ((aa - x) * self.spacing[a]) ** 2 + (
            (bb - y) * self.spacing[b]
        ) ** 2 <= radius**2
        coords = [None, None, None]
        coords[a], coords[b] = aa[inside], bb[inside]
        coords[fixed] = np.full(inside.sum(), index, dtype=int)
        flat = np.ravel_multi_index(tuple(coords), data.shape)
        old = data.ravel()[flat]
        changed = old != value
        flat, old = flat[changed], old[changed].copy()
        if not flat.size:
            return False
        if self._stroke is None:
            self.begin()
            standalone = True
        else:
            standalone = False
        # Bound a held drag as well as completed undo history. Finish the
        # current stroke when its budget is reached; further painting can
        # begin a new stroke without allocating unbounded Python dictionaries.
        added = sum((layer, int(voxel)) not in self._stroke for voxel in flat)
        if len(self._stroke) + added > self.max_history_voxels:
            self.end()
            return False
        for voxel, previous in zip(flat, old):
            key = (layer, int(voxel))
            first = self._stroke.get(key, (int(previous), value))[0]
            self._stroke[key] = (first, value)
        data.ravel()[flat] = value
        if standalone:
            self.end()
        return True

    def end(self) -> None:
        if self._stroke:
            entries = tuple(
                (layer, index, old, new)
                for (layer, index), (old, new) in self._stroke.items()
                if old != new
            )
            if entries:
                self._undo.append(entries)
                self._undo = self._undo[-100:]
                while sum(len(item) for item in self._undo) > self.max_history_voxels:
                    self._undo.pop(0)
                self._redo.clear()
        self._stroke = None

    def undo(self) -> bool:
        self.end()
        if not self._undo:
            return False
        entries = self._undo.pop()
        for layer, index, old, _new in entries:
            self.layers[layer].ravel()[index] = old
        self._redo.append(entries)
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        entries = self._redo.pop()
        for layer, index, _old, new in entries:
            self.layers[layer].ravel()[index] = new
        self._undo.append(entries)
        return True
