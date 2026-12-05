"""NIfTI loading and saving without losing affine geometry."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import nibabel as nib
import numpy as np

from autohijdra.geometry import classify_grid, corner_displacement_mm, quaternion_approximation
from autohijdra.volume import Volume


#: qform and sform agree when no corner voxel centre differs by more than this
#: fraction of the smallest voxel spacing.
HEADER_AGREEMENT_VOXEL_FRACTION = 0.01
HEADER_POLICIES = ("auto", "strict", "sform", "qform")
HEADER_POLICY_ENV = "AUTOHIJDRA_NIFTI_HEADER_POLICY"
_STRICT_MESSAGE = "conflicting NIfTI qform and sform; resolve geometry before review"


def resolve_header_policy(header_policy: str | None = None) -> str:
    """Explicit argument, else ``AUTOHIJDRA_NIFTI_HEADER_POLICY``, else ``auto``."""
    policy = header_policy if header_policy is not None else os.environ.get(HEADER_POLICY_ENV)
    policy = "auto" if policy is None or policy == "" else str(policy).strip().lower()
    if policy not in HEADER_POLICIES:
        raise ValueError(
            f"unknown NIfTI header policy {policy!r}; choose one of {', '.join(HEADER_POLICIES)}"
        )
    return policy


def _unit_factor(image: Any) -> float:
    # Unknown units follow the legacy mm convention; explicitly declared units
    # are converted before brush sizing and physical measurements.
    return {"meter": 1000.0, "micron": 0.001}.get(image.header.get_xyzt_units()[0], 1.0)


def _within(shape: tuple[int, ...], first: np.ndarray, second: np.ndarray) -> tuple[bool, float, float]:
    """Physical agreement of two header transforms: (agree, displacement, tolerance)."""
    with np.errstate(over="ignore", invalid="ignore"):
        spacing = min(
            float(np.linalg.norm(first[:3, :3], axis=0).min()),
            float(np.linalg.norm(second[:3, :3], axis=0).min()),
        )
    tolerance = HEADER_AGREEMENT_VOXEL_FRACTION * spacing
    grid_shape = (tuple(shape) + (1, 1, 1))[:3]
    displacement = corner_displacement_mm(grid_shape, first, second)
    return displacement <= tolerance, displacement, tolerance


def _header_facts(image: Any, policy: str) -> dict[str, Any]:
    """Measure the header transforms and decide which one describes the grid.

    ``resolution`` is ``sform``/``qform`` (the transform used), ``header`` (the
    nibabel fallback when neither code is set) or ``unresolved`` (a conflict
    the selected policy refuses to settle).
    """
    factor = _unit_factor(image)
    qform, qcode = image.get_qform(coded=True)
    sform, scode = image.get_sform(coded=True)
    qcode, scode = int(qcode), int(scode)
    facts: dict[str, Any] = {
        "header_policy": policy,
        "qform_code": qcode,
        "sform_code": scode,
        "spatial_unit": str(image.header.get_xyzt_units()[0]),
        "header_agreement_voxel_fraction": HEADER_AGREEMENT_VOXEL_FRACTION,
        "conflict": False,
        "conflict_displacement_mm": None,
        "conflict_tolerance_mm": None,
        "conflict_explained_by_shear": None,
        "shear_residual_mm": None,
        "conflict_spacing_only": None,
        "conflict_spacing_mm": None,
    }
    affine = np.asarray(image.affine, dtype=np.float64)
    resolution = "sform" if scode else ("qform" if qcode else "header")
    if qcode and scode:
        qform = np.asarray(qform, dtype=np.float64)
        sform = np.asarray(sform, dtype=np.float64)
        agree, displacement, tolerance = _within(image.shape, qform, sform)
        facts["conflict_displacement_mm"] = displacement * factor
        facts["conflict_tolerance_mm"] = tolerance * factor
        # Everything accepted by the historical elementwise test still agrees.
        agree = agree or bool(np.allclose(qform, sform, atol=1e-3, rtol=1e-5))
        if not agree:
            facts["conflict"] = True
            # A quaternion qform cannot encode shear. Standard writers store a
            # sheared sform next to its shear-stripped qform; that pair is one
            # geometry, and the NIfTI-1 standard gives the sform precedence.
            stripped_header = image.header.copy()
            stripped_header.set_qform(sform, code=qcode, strip_shears=True)
            stripped = np.asarray(stripped_header.get_qform(), dtype=np.float64)
            explained, residual, _ = _within(image.shape, qform, stripped)
            if not explained:
                # The NIfTI reference implementation strips shear differently
                # (polar factor of the unit voxel axes, axis lengths kept).
                explained, residual, _ = _within(
                    image.shape, qform, quaternion_approximation(sform))
            facts["conflict_explained_by_shear"] = bool(explained)
            facts["shear_residual_mm"] = residual * factor
            if not explained:
                # Same orientation but different voxel spacings means the two
                # transforms disagree about physical size, not only about shear.
                rescaled = quaternion_approximation(sform)
                rescaled[:3, :3] *= (
                    np.linalg.norm(qform[:3, :3], axis=0)
                    / np.linalg.norm(rescaled[:3, :3], axis=0)
                )
                facts["conflict_spacing_only"] = bool(_within(image.shape, qform, rescaled)[0])
                facts["conflict_spacing_mm"] = {
                    name: [float(f"{value * factor:.6g}")
                           for value in np.linalg.norm(matrix[:3, :3], axis=0)]
                    for name, matrix in (("sform", sform), ("qform", qform))
                }
            if policy == "sform":
                resolution, affine = "sform", sform
            elif policy == "qform":
                resolution, affine = "qform", qform
            elif policy == "auto" and explained:
                resolution, affine = "sform", sform
            else:
                resolution = "unresolved"
    affine = np.array(affine, dtype=np.float64, copy=True)
    affine[:3, :] *= factor
    facts["resolution"] = resolution
    facts["_affine"] = affine
    return facts


def _conflict_error(facts: dict[str, Any]) -> ValueError:
    if facts["header_policy"] == "strict":
        return ValueError(_STRICT_MESSAGE)
    spacing = facts.get("conflict_spacing_mm")
    detail = "the difference is not explained by shear"
    if facts.get("conflict_spacing_only") and spacing:
        detail = (
            "the two transforms share an orientation but state different voxel spacings "
            f"(sform {spacing['sform']} mm, qform {spacing['qform']} mm)"
        )
    return ValueError(
        "conflicting NIfTI qform and sform: corner voxel centres differ by "
        f"{facts['conflict_displacement_mm']:.3f} mm (tolerance "
        f"{facts['conflict_tolerance_mm']:.4f} mm) and {detail}. "
        "Check which transform describes the scan, then choose "
        "header_policy='sform' or header_policy='qform' (CLI --header-policy, or "
        f"environment variable {HEADER_POLICY_ENV})."
    )


def load_nifti(path: Path, *, header_policy: str | None = None) -> Volume:
    """Load a NIfTI volume, resolving its qform/sform by an explicit policy.

    ``auto`` (default, or ``AUTOHIJDRA_NIFTI_HEADER_POLICY``) accepts agreeing
    headers and uses the sform when the qform is only its shear-stripped
    version (gantry tilt); any other conflict is an error. ``strict`` rejects
    every conflict, ``sform``/``qform`` use the named transform.
    """
    policy = resolve_header_policy(header_policy)
    image = nib.load(str(path))
    facts = _header_facts(image, policy)
    if facts["resolution"] == "unresolved":
        raise _conflict_error(facts)
    data = np.asanyarray(image.dataobj)
    if not np.isfinite(data).all():
        raise ValueError("NIfTI contains nonfinite intensities or labels")
    return Volume(data=data, affine=facts["_affine"])


def inspect_nifti_geometry(path: Path, *, header_policy: str | None = None) -> dict[str, Any]:
    """JSON-serialisable header geometry facts; never reads voxel data.

    An unresolved conflict is reported (``resolution: "unresolved"``), not
    raised, so pipelines can record why a later load fails.
    """
    policy = resolve_header_policy(header_policy)
    image = nib.load(str(path))
    facts = _header_facts(image, policy)
    affine = facts.pop("_affine")
    facts["shape"] = [int(value) for value in image.shape]
    try:
        facts.update(classify_grid(affine).as_dict())
    except ValueError as error:
        facts.update(grid_kind="invalid", spacing_mm=None, shear_angle_degrees=None,
                     geometry_error=str(error))
    for key in ("conflict_displacement_mm", "conflict_tolerance_mm", "shear_residual_mm"):
        if facts[key] is not None:
            facts[key] = float(f"{facts[key]:.6g}")
    return facts


def save_nifti(volume: Volume, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = nib.Nifti1Image(volume.data, volume.affine)
    image.header.set_xyzt_units("mm")
    nib.save(image, str(path))
