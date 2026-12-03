"""Small, dependency-light runtime contracts."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

import numpy as np
from numpy.typing import NDArray


class FailureCode(StrEnum):
    INVALID_INPUT = "invalid_input"
    MODEL_UNAVAILABLE = "model_unavailable"
    CHECKSUM_MISMATCH = "checksum_mismatch"
    PROCESS_FAILED = "process_failed"
    CANCELLED = "cancelled"
    OUTPUT_MISSING = "output_missing"


@dataclass(slots=True)
class PipelineFailure(RuntimeError):
    """A machine-readable failure safe to surface across pipeline boundaries."""

    code: FailureCode
    message: str
    details: Mapping[str, Any] | None = None

    def __str__(self) -> str:
        return self.message


def array_and_affine(volume: Any) -> tuple[NDArray[Any], NDArray[np.float64]]:
    """Adapt common Volume-like objects without coupling to the domain model."""
    data = None
    for name in ("data", "array", "voxels"):
        if hasattr(volume, name):
            data = getattr(volume, name)
            break
    if data is None and isinstance(volume, np.ndarray):
        data = volume
    affine = getattr(volume, "affine", None)
    if data is None or affine is None:
        raise PipelineFailure(
            FailureCode.INVALID_INPUT,
            "Expected a Volume-like object exposing data/array/voxels and affine",
        )
    arr = np.asarray(data)
    aff = np.asarray(affine, dtype=np.float64)
    if arr.ndim != 3 or aff.shape != (4, 4) or not np.all(np.isfinite(aff)):
        raise PipelineFailure(
            FailureCode.INVALID_INPUT,
            "Volume data must be 3D and affine must be a finite 4x4 matrix",
            {"shape": arr.shape, "affine_shape": aff.shape},
        )
    return arr, aff


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def cache_key(*, input_digest: str, backend: str, model_digest: str, config: Mapping[str, Any]) -> str:
    payload = {
        "input_digest": input_digest,
        "backend": backend,
        "model_digest": model_digest,
        "config": config,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()
