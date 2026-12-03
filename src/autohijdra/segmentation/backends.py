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

from autohijdra.runtime import FailureCode, PipelineFailure, array_and_affine, sha256_file
from autohijdra.io import load_nifti, save_nifti
from autohijdra.volume import Volume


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


class ImportedMaskBackend:
    """Accept a mask only when its voxel grid exactly matches the source."""

    name = "imported-mask"

    def segment(
        self,
        volume: Any,
        mask_volume: Any,
        *,
        foreground_labels: tuple[int, ...] | None = None,
    ) -> SegmentationResult:
        image, image_affine = array_and_affine(volume)
        mask, mask_affine = array_and_affine(mask_volume)
        if image.shape != mask.shape:
            raise PipelineFailure(
                FailureCode.INVALID_INPUT,
                "Imported mask shape does not exactly match source volume",
                {"source_shape": image.shape, "mask_shape": mask.shape},
            )
        if not np.array_equal(image_affine, mask_affine):
            raise PipelineFailure(
                FailureCode.INVALID_INPUT,
                "Imported mask affine does not exactly match source volume",
                {"source_affine": image_affine.tolist(), "mask_affine": mask_affine.tolist()},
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
        return SegmentationResult(
            labels=labels,
            affine=image_affine.copy(),
            backend=self.name,
            metadata={"available_labels": unique, "foreground_labels": declared},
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
            raise PipelineFailure(
                FailureCode.PROCESS_FAILED,
                f"nnU-Net exited with status {process.returncode}",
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
        """Stage one nnU-Net case, run inference, and validate its native grid."""
        with tempfile.TemporaryDirectory(prefix="autohijdra-nnunet-") as temporary:
            root = Path(temporary)
            input_dir = root / "input"
            output_dir = root / "output"
            input_dir.mkdir()
            source = input_dir / "case_0000.nii.gz"
            save_nifti(volume, source)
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
                volume.validate_mask(predicted, atol=1e-5)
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
            prediction_path: Path | None = None
            if artifact_directory is not None:
                destination = Path(artifact_directory)
                destination.mkdir(parents=True, exist_ok=True)
                prediction_path = destination / "segmentation.nii.gz"
                save_nifti(Volume(labels, np.asarray(predicted.affine, dtype=float)), prediction_path)
                (destination / "inference.json").write_text(
                    json.dumps(self.provenance(), indent=2, sort_keys=True) + "\n",
                    encoding="utf-8",
                )
            return SegmentationResult(
                labels=labels,
                affine=np.asarray(predicted.affine, dtype=float),
                backend=self.name,
                metadata={
                    "available_labels": tuple(int(v) for v in np.unique(labels)),
                    "foreground_labels": (1, 2),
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
                },
            )
