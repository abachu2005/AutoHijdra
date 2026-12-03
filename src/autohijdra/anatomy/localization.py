"""Provisional atlas localization primitives.

These utilities establish geometric plumbing only. They are not an anatomical
validation of an atlas, registration method, or clinical region protocol.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
from typing import Any, Mapping, Protocol

import numpy as np
from numpy.typing import NDArray
from scipy.ndimage import affine_transform, distance_transform_edt

from autohijdra.io import load_nifti
from autohijdra.runtime import array_and_affine

HIJDRA_LABELS: dict[int, str] = {
    1: "interhemispheric_fissure",
    2: "left_lateral_sylvian_fissure",
    3: "right_lateral_sylvian_fissure",
    4: "left_basal_sylvian_fissure",
    5: "right_basal_sylvian_fissure",
    6: "left_suprasellar_cistern",
    7: "right_suprasellar_cistern",
    8: "left_ambient_cistern",
    9: "right_ambient_cistern",
    10: "quadrigeminal_cistern",
    11: "left_lateral_ventricle",
    12: "right_lateral_ventricle",
    13: "third_ventricle",
    14: "fourth_ventricle",
}


def voxel_to_voxel_transform(
    source_affine: NDArray[np.float64], target_affine: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Map source voxel coordinates to target voxel coordinates."""
    return np.linalg.inv(np.asarray(target_affine, dtype=float)) @ np.asarray(source_affine, dtype=float)


def apply_nearest_transform(
    source: NDArray[Any],
    source_affine: NDArray[np.float64],
    target_shape: tuple[int, int, int],
    target_affine: NDArray[np.float64],
    *,
    outside_value: int = 0,
) -> NDArray[Any]:
    """Resample discrete labels onto a target grid using nearest neighbors."""
    target_to_source = voxel_to_voxel_transform(target_affine, source_affine)
    return affine_transform(
        np.asarray(source),
        matrix=target_to_source[:3, :3],
        offset=target_to_source[:3, 3],
        output_shape=target_shape,
        order=0,
        mode="constant",
        cval=outside_value,
        prefilter=False,
    )


@dataclass(frozen=True, slots=True)
class LocalizationResult:
    labels: NDArray[np.int_]
    affine: NDArray[np.float64]
    method: str
    provisional: bool
    metadata: Mapping[str, Any] = field(default_factory=dict)


class AtlasLocalization(Protocol):
    def localize(self, volume: Any) -> LocalizationResult: ...


@dataclass(frozen=True, slots=True)
class SyntheticAtlas:
    """Generate deterministic geometric labels strictly for tests/prototyping."""

    axis: int = 0
    region_count: int = 2

    def localize(self, volume: Any) -> LocalizationResult:
        data, affine = array_and_affine(volume)
        if self.axis not in (0, 1, 2) or self.region_count < 1:
            raise ValueError("axis must be 0..2 and region_count must be positive")
        coordinates = np.arange(data.shape[self.axis])
        bands = np.minimum(
            (coordinates * self.region_count) // max(data.shape[self.axis], 1),
            self.region_count - 1,
        ) + 1
        reshape = [1, 1, 1]
        reshape[self.axis] = data.shape[self.axis]
        labels = np.broadcast_to(bands.reshape(reshape), data.shape).astype(int, copy=True)
        return LocalizationResult(
            labels=labels,
            affine=affine.copy(),
            method="synthetic-geometric-bands",
            provisional=True,
        )


@dataclass(frozen=True, slots=True)
class ProvisionalNormalizedAtlas:
    """Deterministic fourteen-territory scaffold for engineering review.

    This deliberately conservative normalized geometry is not a substitute for
    deformable registration or an anatomically verified Hijdra atlas. It exists
    to exercise native-space ownership, navigation, QC, and physician override.
    """

    def localize(self, volume: Any) -> LocalizationResult:
        data, affine = array_and_affine(volume)
        shape = np.asarray(data.shape, dtype=float)
        grid = np.indices(data.shape, dtype=float)
        coordinates = [(grid[index] + 0.5) / shape[index] for index in range(3)]
        x, y, z = coordinates
        labels = np.zeros(data.shape, dtype=int)

        def ellipsoid(cx: float, cy: float, cz: float, rx: float, ry: float, rz: float) -> NDArray[np.bool_]:
            return (
                ((x - cx) / rx) ** 2
                + ((y - cy) / ry) ** 2
                + ((z - cz) / rz) ** 2
                <= 1.0
            )

        candidates = {
            1: ellipsoid(0.50, 0.34, 0.58, 0.055, 0.19, 0.22),
            2: ellipsoid(0.30, 0.47, 0.54, 0.16, 0.12, 0.19),
            3: ellipsoid(0.70, 0.47, 0.54, 0.16, 0.12, 0.19),
            4: ellipsoid(0.35, 0.53, 0.39, 0.13, 0.12, 0.11),
            5: ellipsoid(0.65, 0.53, 0.39, 0.13, 0.12, 0.11),
            6: ellipsoid(0.45, 0.50, 0.40, 0.08, 0.10, 0.09),
            7: ellipsoid(0.55, 0.50, 0.40, 0.08, 0.10, 0.09),
            8: ellipsoid(0.42, 0.62, 0.40, 0.08, 0.11, 0.10),
            9: ellipsoid(0.58, 0.62, 0.40, 0.08, 0.11, 0.10),
            10: ellipsoid(0.50, 0.70, 0.43, 0.09, 0.10, 0.10),
            11: ellipsoid(0.43, 0.53, 0.58, 0.09, 0.16, 0.15),
            12: ellipsoid(0.57, 0.53, 0.58, 0.09, 0.16, 0.15),
            13: ellipsoid(0.50, 0.56, 0.50, 0.04, 0.09, 0.09),
            14: ellipsoid(0.50, 0.70, 0.32, 0.055, 0.08, 0.08),
        }
        # Smaller, central compartments own overlaps first.
        precedence = (13, 14, 6, 7, 8, 9, 10, 4, 5, 1, 11, 12, 2, 3)
        for region_id in precedence:
            labels[(labels == 0) & candidates[region_id]] = region_id
        return LocalizationResult(
            labels=labels,
            affine=affine.copy(),
            method="provisional-normalized-territories-v1",
            provisional=True,
        )


@dataclass(frozen=True, slots=True)
class HybridPatientAtlas:
    """Register a derived CT-space atlas and refine it with patient evidence."""

    atlas_directory: Path | None = None
    ventricle_label: int = 3
    ivh_label: int = 2

    def _paths(self) -> tuple[Path, Path]:
        root = self.atlas_directory
        if root is None:
            configured = os.environ.get("AUTOHIJDRA_ATLAS_DIR")
            root = Path(configured) if configured else None
        if root is None:
            raise ValueError(
                "No registered anatomy atlas configured; set AUTOHIJDRA_ATLAS_DIR"
            )
        template = root / "template_2mm.nii.gz"
        labels = root / "hijdra_regions_2mm.nii.gz"
        if not template.is_file() or not labels.is_file():
            raise ValueError("configured anatomy atlas is incomplete")
        return template, labels

    @staticmethod
    def _sitk_image(data: NDArray[Any], affine: NDArray[np.float64]) -> Any:
        try:
            import SimpleITK as sitk
        except ImportError as error:
            raise RuntimeError("SimpleITK is required for registered anatomy") from error
        matrix = np.asarray(affine, dtype=float)[:3, :3]
        spacing = np.linalg.norm(matrix, axis=0)
        direction_ras = matrix / spacing
        ras_to_lps = np.diag([-1.0, -1.0, 1.0])
        image = sitk.GetImageFromArray(np.asarray(data).transpose(2, 1, 0))
        image.SetSpacing(tuple(float(value) for value in spacing))
        image.SetDirection(tuple((ras_to_lps @ direction_ras).ravel()))
        image.SetOrigin(tuple((ras_to_lps @ np.asarray(affine)[:3, 3]).tolist()))
        return image

    @classmethod
    def _register(
        cls,
        fixed_data: NDArray[Any],
        fixed_affine: NDArray[np.float64],
        moving_data: NDArray[Any],
        moving_affine: NDArray[np.float64],
    ) -> tuple[Any, dict[str, Any]]:
        import SimpleITK as sitk

        fixed = sitk.Cast(cls._sitk_image(fixed_data, fixed_affine), sitk.sitkFloat32)
        moving = sitk.Cast(cls._sitk_image(moving_data, moving_affine), sitk.sitkFloat32)
        if (
            np.asarray(fixed_data).shape == np.asarray(moving_data).shape
            and np.allclose(fixed_affine, moving_affine, atol=1e-6, rtol=0)
        ):
            return sitk.Transform(3, sitk.sitkIdentity), {
                "metric": None,
                "iterations": 0,
                "stop_condition": "identical physical grids",
            }
        if float(np.ptp(fixed_data)) == 0 or float(np.ptp(moving_data)) == 0:
            raise ValueError("registration requires non-constant fixed and moving images")
        initial = sitk.CenteredTransformInitializer(
            fixed, moving, sitk.Euler3DTransform(),
            sitk.CenteredTransformInitializerFilter.GEOMETRY,
        )
        def configured_registration(transform: Any, iterations: int) -> Any:
            registration = sitk.ImageRegistrationMethod()
            registration.SetMetricAsMattesMutualInformation(numberOfHistogramBins=32)
            registration.SetMetricSamplingStrategy(registration.RANDOM)
            registration.SetMetricSamplingPercentage(0.08, seed=2027)
            registration.SetInterpolator(sitk.sitkLinear)
            registration.SetOptimizerAsGradientDescent(
                learningRate=1.0, numberOfIterations=iterations,
                convergenceMinimumValue=1e-6, convergenceWindowSize=10,
            )
            registration.SetOptimizerScalesFromPhysicalShift()
            registration.SetShrinkFactorsPerLevel([4, 2, 1])
            registration.SetSmoothingSigmasPerLevel([2, 1, 0])
            registration.SmoothingSigmasAreSpecifiedInPhysicalUnitsOn()
            registration.SetInitialTransform(transform, inPlace=False)
            return registration

        rigid_registration = configured_registration(initial, 100)
        rigid = rigid_registration.Execute(fixed, moving)
        rigid_component = (
            rigid.GetBackTransform()
            if isinstance(rigid, sitk.CompositeTransform)
            else rigid
        )
        affine_initial = sitk.AffineTransform(3)
        affine_initial.SetMatrix(rigid_component.GetMatrix())
        affine_initial.SetTranslation(rigid_component.GetTranslation())
        affine_initial.SetCenter(rigid_component.GetCenter())
        registration = configured_registration(affine_initial, 80)
        transform = registration.Execute(fixed, moving)
        return transform, {
            "stages": ("rigid", "affine"),
            "rigid_metric": float(rigid_registration.GetMetricValue()),
            "metric": float(registration.GetMetricValue()),
            "iterations": int(registration.GetOptimizerIteration()),
            "stop_condition": registration.GetOptimizerStopConditionDescription(),
        }

    def localize(
        self,
        volume: Any,
        segmentation_labels: NDArray[np.integer[Any]] | None = None,
    ) -> LocalizationResult:
        data, affine = array_and_affine(volume)
        if not np.isfinite(data).all():
            raise ValueError("CT contains non-finite values")
        template_path, atlas_path = self._paths()
        template = load_nifti(template_path)
        atlas = load_nifti(atlas_path)
        template.validate_mask(atlas)
        transform, diagnostics = self._register(
            data, affine, template.data, template.affine
        )
        import SimpleITK as sitk
        fixed = self._sitk_image(data, affine)
        moving_labels = self._sitk_image(atlas.data.astype(np.uint8), atlas.affine)
        registered_image = sitk.Resample(
            moving_labels, fixed, transform, sitk.sitkNearestNeighbor, 0, sitk.sitkUInt8
        )
        labels = sitk.GetArrayFromImage(registered_image).transpose(2, 1, 0).astype(int)
        present = set(int(value) for value in np.unique(labels) if value)
        if present != set(HIJDRA_LABELS):
            raise ValueError(
                f"registration lost required anatomy: {sorted(set(HIJDRA_LABELS) - present)}"
            )

        if segmentation_labels is not None:
            segmentation = np.asarray(segmentation_labels)
            if segmentation.shape != data.shape:
                raise ValueError("segmentation labels must match the source CT grid")
            patient_ventricles = np.isin(
                segmentation, (self.ventricle_label, self.ivh_label)
            )
            atlas_ventricles = np.isin(labels, (11, 12, 13, 14))
            if np.any(patient_ventricles) and np.any(atlas_ventricles):
                _, indices = distance_transform_edt(
                    ~atlas_ventricles,
                    sampling=np.linalg.norm(np.asarray(affine)[:3, :3], axis=0),
                    return_indices=True,
                )
                nearest = labels[tuple(indices)]
                labels[atlas_ventricles] = 0
                labels[patient_ventricles] = nearest[patient_ventricles]
                diagnostics["patient_ventricle_voxels"] = int(patient_ventricles.sum())
        return LocalizationResult(
            labels=labels,
            affine=np.asarray(affine, dtype=float).copy(),
            method="registered-derived-atlas-patient-refined-v2",
            provisional=True,
            metadata={
                "template": str(template_path.resolve()),
                "atlas": str(atlas_path.resolve()),
                "registration": diagnostics,
                "anatomical_validation": "qualified-review-pending",
            },
        )
