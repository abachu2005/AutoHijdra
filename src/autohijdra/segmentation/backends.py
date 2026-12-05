"""Explicit local segmentation adapters.

No backend downloads models or sends patient data over a network.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import importlib.resources
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Any, Mapping

import numpy as np
from numpy.typing import NDArray

from autohijdra.geometry import ct_to_working, to_native, working_grid
from autohijdra.runtime import FailureCode, PipelineFailure, array_and_affine, sha256_file
from autohijdra.io import load_nifti, save_nifti
from autohijdra.volume import Volume, match_grids


#: Longest cause appended to a backend failure message.
ERROR_LINE_LIMIT = 240


def _last_error_line(stderr: str | None) -> str:
    """Last non-empty stderr line, with directories removed from any path.

    The full stream stays in the failure details; the message carries only
    the cause, so a record says why inference failed without local paths.
    """
    lines = [line.strip() for line in (stderr or "").splitlines() if line.strip()]
    if not lines:
        return ""
    words = [
        word.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1] or word
        for word in lines[-1].split()
    ]
    return " ".join(words)[:ERROR_LINE_LIMIT]


@dataclass(frozen=True, slots=True)
class SegmentationResult:
    labels: NDArray[np.integer[Any]]
    affine: NDArray[np.float64]
    backend: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def mask_for(self, labels: int | tuple[int, ...]) -> NDArray[np.bool_]:
        selected = (labels,) if isinstance(labels, int) else labels
        return np.isin(self.labels, selected)

    @property
    def mask(self) -> NDArray[np.bool_]:
        """Compatibility view for declared foreground labels."""
        foreground = self.metadata.get("foreground_labels")
        if not foreground:
            raise ValueError("segmentation has no declared foreground label semantics")
        return self.mask_for(tuple(int(label) for label in foreground))

    @property
    def ventricle_labels(self) -> tuple[int, ...]:
        """Labels declared to mark a ventricle or blood inside one (may be empty).

        Label numbers carry no meaning by themselves: a label is ventricle
        evidence only when the source of the segmentation says so.
        """
        return tuple(int(label) for label in self.metadata.get("ventricle_labels") or ())


#: Class names that mark a ventricle or blood inside one.
VENTRICLE_CLASS_NAMES = frozenset({"ivh", "ventricle", "ventricles"})


def ventricle_labels_from_names(names: Mapping[Any, str]) -> tuple[int, ...]:
    """Labels whose documented class name is a ventricle or intraventricular blood."""
    return tuple(sorted(
        int(label) for label, name in names.items()
        if str(name).strip().lower() in VENTRICLE_CLASS_NAMES and int(label) != 0
    ))


class ImportedMaskBackend:
    """Accept a mask only when its voxel grid matches the source physically.

    The grids match when the shapes are equal and the affines agree either
    elementwise (1e-5) or within 1 percent of a voxel at every corner, so
    float rounding by another tool is accepted while a real offset is not.
    The mask is never resampled and the source affine stays authoritative.
    """

    name = "imported-mask"

    def segment(
        self,
        volume: Any,
        mask_volume: Any,
        *,
        foreground_labels: tuple[int, ...] | None = None,
        ventricle_labels: tuple[int, ...] | None = None,
    ) -> SegmentationResult:
        image, image_affine = array_and_affine(volume)
        mask, mask_affine = array_and_affine(mask_volume)
        if image.shape != mask.shape:
            raise PipelineFailure(
                FailureCode.INVALID_INPUT,
                "Imported mask shape does not exactly match source volume",
                {"source_shape": image.shape, "mask_shape": mask.shape},
            )
        match = match_grids(image.shape, image_affine, mask.shape, mask_affine)
        if not match.matched:
            raise PipelineFailure(
                FailureCode.INVALID_INPUT,
                f"Imported mask affine does not match source volume ({match.reason})",
                {
                    "source_affine": image_affine.tolist(),
                    "mask_affine": mask_affine.tolist(),
                    "grid_displacement_mm": match.displacement_mm,
                    "grid_tolerance_mm": match.tolerance_mm,
                },
            )
        if not np.all(np.isfinite(mask)):
            raise PipelineFailure(FailureCode.INVALID_INPUT, "Imported mask contains non-finite values")
        labels = np.asarray(mask)
        if not np.all(labels == np.floor(labels)):
            raise PipelineFailure(FailureCode.INVALID_INPUT, "Imported mask labels must be integers")
        labels = labels.astype(np.int16)
        unique = tuple(int(value) for value in np.unique(labels) if value != 0)
        declared = foreground_labels or unique
        if not declared and unique:
            raise PipelineFailure(FailureCode.INVALID_INPUT, "Mask foreground semantics are required")
        if any(type(label) is not int or label <= 0 for label in declared):
            raise PipelineFailure(
                FailureCode.INVALID_INPUT,
                "Declared foreground labels must be positive integers",
                {"declared": declared},
            )
        ventricles = tuple(ventricle_labels or ())
        if (any(type(label) is not int or label <= 0 for label in ventricles)
                or len(set(ventricles)) != len(ventricles)):
            raise PipelineFailure(
                FailureCode.INVALID_INPUT,
                "Declared ventricle labels must be distinct positive integers",
                {"declared": ventricles},
            )
        return SegmentationResult(
            labels=labels,
            affine=image_affine.copy(),
            backend=self.name,
            metadata={
                "available_labels": unique,
                "foreground_labels": declared,
                "ventricle_labels": ventricles,
                "grid_displacement_mm": match.displacement_mm,
                "grid_tolerance_mm": match.tolerance_mm,
            },
        )


@dataclass(frozen=True, slots=True)
class NnUNetConfig:
    executable: str = "nnUNetv2_predict"
    dataset: str = ""
    configuration: str = "3d_fullres"
    fold: str = "all"
    checkpoint_name: str = "checkpoint_final.pth"
    trainer: str | None = None
    plans: str | None = None
    extra_args: tuple[str, ...] = ()
    environment: Mapping[str, str] = field(default_factory=dict)
    allowed_labels: tuple[int, ...] = (0, 1, 2, 3, 4, 5, 6)
    timeout_seconds: float | None = None


class NnUNetBackend:
    """Command adapter around an existing local nnU-Net v2 installation."""

    name = "nnunet-v2-local"

    def __init__(self, config: NnUNetConfig, model_files: Mapping[str | Path, str]) -> None:
        self.config = config
        self.model_files = {Path(path): digest.lower() for path, digest in model_files.items()}

    def validate_local_model(self) -> None:
        if not self.config.dataset:
            raise PipelineFailure(FailureCode.MODEL_UNAVAILABLE, "nnU-Net dataset identifier is required")
        executable = shutil.which(self.config.executable)
        if executable is None:
            raise PipelineFailure(
                FailureCode.MODEL_UNAVAILABLE,
                f"Local nnU-Net executable not found: {self.config.executable}",
            )
        if not self.model_files:
            raise PipelineFailure(FailureCode.MODEL_UNAVAILABLE, "No local model files were configured")
        for path, expected in self.model_files.items():
            if not path.is_file():
                raise PipelineFailure(
                    FailureCode.MODEL_UNAVAILABLE, f"Local model file is missing: {path}", {"path": str(path)}
                )
            actual = sha256_file(path)
            if actual != expected:
                raise PipelineFailure(
                    FailureCode.CHECKSUM_MISMATCH,
                    f"Model checksum mismatch: {path}",
                    {"path": str(path), "expected": expected, "actual": actual},
                )
        results_root = self.config.environment.get("nnUNet_results")
        if not results_root:
            raise PipelineFailure(
                FailureCode.MODEL_UNAVAILABLE,
                "nnUNet_results must be explicitly configured",
            )
        resolved_checkpoint = self.resolved_checkpoint()
        configured_files = {path.resolve() for path in self.model_files}
        if resolved_checkpoint.resolve() not in configured_files:
            raise PipelineFailure(
                FailureCode.MODEL_UNAVAILABLE,
                "The checkpoint selected by nnU-Net is not among the verified model files",
                {"checkpoint": str(resolved_checkpoint)},
            )
        for path, expected in self.companion_files().items():
            if not path.is_file():
                raise PipelineFailure(
                    FailureCode.MODEL_UNAVAILABLE, f"Required model metadata is missing: {path}"
                )
            actual = sha256_file(path)
            if actual != expected:
                raise PipelineFailure(
                    FailureCode.CHECKSUM_MISMATCH,
                    f"Model metadata checksum mismatch: {path}",
                    {"expected": expected, "actual": actual},
                )

    def companion_files(self) -> dict[Path, str]:
        """Pin selected-folder metadata, never bless it by hashing at run time."""
        checkpoint = self.resolved_checkpoint()
        explicit = {path.resolve(): digest for path, digest in self.model_files.items()}
        checkpoint_hash = explicit.get(checkpoint.resolve())
        registry = json.loads(
            importlib.resources.files("autohijdra.resources")
            .joinpath("models.json").read_text(encoding="utf-8")
        )
        pinned = next(
            (
                model.get("companion_sha256", {})
                for model in registry["models"]
                if model.get("sha256") == checkpoint_hash
            ),
            {},
        )
        companions = {}
        for name in ("plans.json", "dataset.json"):
            path = checkpoint.parent.parent / name
            expected = pinned.get(name) or explicit.get(path.resolve())
            if not expected:
                raise PipelineFailure(
                    FailureCode.MODEL_UNAVAILABLE,
                    f"Expected checksum required for selected model metadata: {name}",
                )
            companions[path] = expected
        return companions

    def resolved_checkpoint(self) -> Path:
        """Resolve the checkpoint nnU-Net will select from its results tree."""
        root = Path(self.config.environment.get("nnUNet_results", ""))
        dataset = self.config.dataset
        candidates = sorted(
            root.glob(
                f"Dataset{int(dataset):03d}_*/"
                f"{self.config.trainer or 'nnUNetTrainer'}__"
                f"{self.config.plans or 'nnUNetPlans'}__{self.config.configuration}/"
                f"fold_{self.config.fold}/{self.config.checkpoint_name}"
            )
        )
        if len(candidates) != 1:
            raise PipelineFailure(
                FailureCode.MODEL_UNAVAILABLE,
                "Could not resolve exactly one configured nnU-Net checkpoint",
                {"matches": [str(path) for path in candidates]},
            )
        return candidates[0]

    def provenance(self) -> dict[str, Any]:
        checkpoint = self.resolved_checkpoint()
        return {
            "backend": self.name,
            "dataset": self.config.dataset,
            "configuration": self.config.configuration,
            "fold": self.config.fold,
            "trainer": self.config.trainer or "nnUNetTrainer",
            "plans": self.config.plans or "nnUNetPlans",
            "checkpoint": str(checkpoint),
            "checkpoint_sha256": sha256_file(checkpoint),
            "model_files": {
                str(path.resolve()): digest for path, digest in self.model_files.items()
            },
            "companion_files": {
                str(path.resolve()): {
                    "expected_sha256": digest, "sha256": sha256_file(path)
                }
                for path, digest in self.companion_files().items()
            },
            "command": self.command("<input>", "<output>"),
        }

    def command(self, input_dir: str | Path, output_dir: str | Path) -> list[str]:
        command = [
            self.config.executable,
            "-i", str(Path(input_dir)),
            "-o", str(Path(output_dir)),
            "-d", self.config.dataset,
            "-c", self.config.configuration,
            "-f", self.config.fold,
        ]
        if self.config.trainer:
            command += ["-tr", self.config.trainer]
        if self.config.plans:
            command += ["-p", self.config.plans]
        command.extend(self.config.extra_args)
        command += ["-chk", self.config.checkpoint_name]
        return command

    def run(
        self,
        input_dir: str | Path,
        output_dir: str | Path,
        *,
        cancel_event: threading.Event | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """Run locally, terminating the child when cancellation is requested."""
        self.validate_local_model()
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        environment = os.environ.copy()
        environment.update(self.config.environment)
        started_at = time.monotonic()
        process = subprocess.Popen(
            self.command(input_dir, output_dir),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=environment,
        )
        while True:
            if cancel_event is not None and cancel_event.is_set():
                process.terminate()
                try:
                    stdout, stderr = process.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    stdout, stderr = process.communicate()
                raise PipelineFailure(
                    FailureCode.CANCELLED,
                    "nnU-Net inference was cancelled",
                    {"stdout": stdout, "stderr": stderr},
                )
            try:
                timeout = 0.1
                if self.config.timeout_seconds is not None:
                    elapsed = time.monotonic() - started_at
                    if elapsed >= self.config.timeout_seconds:
                        process.terminate()
                        try:
                            stdout, stderr = process.communicate(timeout=5)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            stdout, stderr = process.communicate()
                        raise PipelineFailure(
                            FailureCode.PROCESS_FAILED,
                            "nnU-Net inference timed out",
                            {"stdout": stdout, "stderr": stderr},
                        )
                    timeout = min(timeout, self.config.timeout_seconds - elapsed)
                stdout, stderr = process.communicate(timeout=timeout)
                break
            except subprocess.TimeoutExpired:
                continue
        if process.returncode != 0:
            cause = _last_error_line(stderr)
            raise PipelineFailure(
                FailureCode.PROCESS_FAILED,
                f"nnU-Net exited with status {process.returncode}"
                + (f": {cause}" if cause else ""),
                {"returncode": process.returncode, "stdout": stdout, "stderr": stderr},
            )
        return subprocess.CompletedProcess(
            args=self.command(input_dir, output_dir),
            returncode=process.returncode,
            stdout=stdout,
            stderr=stderr,
        )

    def segment(
        self,
        volume: Volume,
        *,
        cancel_event: threading.Event | None = None,
        artifact_directory: str | Path | None = None,
    ) -> SegmentationResult:
        """Stage one nnU-Net case, run inference, and return native-grid labels.

        nnU-Net's image reader rejects direction cosines that are not
        orthonormal (gantry tilt). Such a CT is staged on its orthogonal
        working grid and the predicted labels are mapped back to the native
        grid by nearest neighbour. Orthogonal inputs are staged unchanged.
        """
        try:
            grid = working_grid(volume.shape, volume.affine)
        except ValueError as error:
            raise PipelineFailure(
                FailureCode.INVALID_INPUT,
                "Source volume geometry cannot be normalized for nnU-Net",
                {"error": str(error)},
            ) from error
        normalized = grid.mode != "identity"
        staged = ct_to_working(volume, grid)
        normalization = grid.provenance()
        with tempfile.TemporaryDirectory(prefix="autohijdra-nnunet-") as temporary:
            root = Path(temporary)
            input_dir = root / "input"
            output_dir = root / "output"
            input_dir.mkdir()
            source = input_dir / "case_0000.nii.gz"
            save_nifti(staged, source)
            self.run(input_dir, output_dir, cancel_event=cancel_event)
            candidates = sorted(output_dir.glob("case.nii*"))
            if len(candidates) != 1:
                raise PipelineFailure(
                    FailureCode.PROCESS_FAILED,
                    "nnU-Net did not produce exactly one case segmentation",
                    {"outputs": [path.name for path in output_dir.iterdir()]},
                )
            predicted = load_nifti(candidates[0])
            try:
                # The prediction must sit on the grid that was actually staged.
                staged.validate_mask(predicted, atol=1e-5)
            except ValueError as error:
                raise PipelineFailure(
                    FailureCode.INVALID_INPUT,
                    "nnU-Net output does not align with the source volume",
                    {"error": str(error)},
                ) from error
            labels = np.asarray(predicted.data)
            if not np.all(np.isfinite(labels)) or not np.all(labels == np.floor(labels)):
                raise PipelineFailure(
                    FailureCode.PROCESS_FAILED,
                    "nnU-Net output contains invalid labels",
                )
            labels = labels.astype(np.int16)
            unexpected = sorted(set(int(v) for v in np.unique(labels)) - set(self.config.allowed_labels))
            if unexpected:
                raise PipelineFailure(
                    FailureCode.PROCESS_FAILED,
                    "nnU-Net output contains labels outside the configured class map",
                    {"unexpected_labels": unexpected},
                )
            if normalized:
                # Labels return to the native grid; its affine stays authoritative.
                labels = np.asarray(to_native(labels, grid, order=0, cval=0), dtype=np.int16)
                result_affine = np.array(volume.affine, dtype=float, copy=True)
                try:
                    volume.validate_mask(Volume(labels, result_affine))
                except ValueError as error:
                    raise PipelineFailure(
                        FailureCode.PROCESS_FAILED,
                        "nnU-Net labels could not be returned to the native grid",
                        {"error": str(error)},
                    ) from error
            else:
                result_affine = np.asarray(predicted.affine, dtype=float)
            prediction_path: Path | None = None
            if artifact_directory is not None:
                destination = Path(artifact_directory)
                destination.mkdir(parents=True, exist_ok=True)
                prediction_path = destination / "segmentation.nii.gz"
                save_nifti(Volume(labels, result_affine), prediction_path)
                (destination / "inference.json").write_text(
                    json.dumps(
                        {**self.provenance(), "geometry_normalization": normalization},
                        indent=2, sort_keys=True,
                    ) + "\n",
                    encoding="utf-8",
                )
            return SegmentationResult(
                labels=labels,
                affine=result_affine,
                backend=self.name,
                metadata={
                    "available_labels": tuple(int(v) for v in np.unique(labels)),
                    "foreground_labels": (1, 2),
                    "ventricle_labels": (2, 3),
                    "label_names": {
                        0: "background",
                        1: "SAH",
                        2: "IVH",
                        3: "ventricle",
                        4: "ICH",
                        5: "aneurysm",
                        6: "subdural",
                    },
                    "prediction_path": (
                        str(prediction_path.resolve()) if prediction_path is not None else None
                    ),
                    "model_provenance": self.provenance(),
                    "geometry_normalization": normalization,
                },
            )
