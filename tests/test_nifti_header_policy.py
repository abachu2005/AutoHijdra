"""qform/sform resolution: explicit policy, physical tolerance, shear precedence."""

import json

import nibabel as nib
import numpy as np
import pytest
from typer.testing import CliRunner

from autohijdra.cli import app
from autohijdra.io import inspect_nifti_geometry, load_nifti, save_nifti
from autohijdra.io.nifti import (
    HEADER_AGREEMENT_VOXEL_FRACTION,
    HEADER_POLICY_ENV,
    resolve_header_policy,
)
from autohijdra.pipeline import run_manual_case
from autohijdra.volume import Volume

SHAPE = (24, 24, 10)


def sheared_affine():
    """Gantry tilt of about 8 degrees, as reported for Seg-CQ500."""
    affine = np.eye(4)
    affine[:3, :3] = np.array([[-0.4648, 0, 0], [0, 0.4603, 0.0647], [0, 0, 0.6312]]).T
    affine[:3, 3] = (110.0, -120.0, -40.0)
    return affine


def write_tilted(path, *, qform_code=1):
    """What standard tools write for a tilted scan: a sheared sform and, since
    a quaternion cannot store shear, its shear-stripped qform."""
    image = nib.Nifti1Image(np.zeros(SHAPE, dtype=np.int16), sheared_affine())
    image.set_sform(sheared_affine(), code=1)
    image.set_qform(sheared_affine(), code=qform_code, strip_shears=True)
    nib.save(image, path)
    return path


def write_translated(path, millimetres=5.0):
    sform = np.diag([0.5, 0.5, 2.0, 1.0])
    qform = sform.copy()
    qform[0, 3] = millimetres
    image = nib.Nifti1Image(np.zeros(SHAPE, dtype=np.int16), sform)
    image.set_sform(sform, code=1)
    image.set_qform(qform, code=1)
    nib.save(image, path)
    return path, sform, qform


def test_shear_explained_conflict_loads_with_the_sform_under_auto(tmp_path, monkeypatch):
    monkeypatch.delenv(HEADER_POLICY_ENV, raising=False)
    path = write_tilted(tmp_path / "tilted.nii.gz")
    header = nib.load(path)
    # The two transforms really do disagree, by far more than float rounding.
    assert not np.allclose(header.get_qform(), header.get_sform(), atol=1e-3, rtol=1e-5)
    volume = load_nifti(path)
    np.testing.assert_allclose(volume.affine, sheared_affine(), atol=1e-5)
    np.testing.assert_array_equal(volume.affine, load_nifti(path, header_policy="auto").affine)
    np.testing.assert_array_equal(volume.affine, load_nifti(path, header_policy="sform").affine)
    stripped = load_nifti(path, header_policy="qform").affine
    assert not np.allclose(stripped, volume.affine, atol=1e-3)
    direction = stripped[:3, :3] / np.linalg.norm(stripped[:3, :3], axis=0)
    np.testing.assert_allclose(direction.T @ direction, np.eye(3), atol=1e-6)
    with pytest.raises(ValueError, match="conflicting NIfTI qform and sform"):
        load_nifti(path, header_policy="strict")

    facts = inspect_nifti_geometry(path)
    assert json.loads(json.dumps(facts, allow_nan=False)) == facts
    assert facts["qform_code"] == facts["sform_code"] == 1
    assert facts["conflict"] and facts["conflict_explained_by_shear"]
    assert facts["resolution"] == "sform" and facts["header_policy"] == "auto"
    assert facts["grid_kind"] == "sheared"
    assert facts["shear_angle_degrees"] == pytest.approx(8.0, abs=0.05)
    assert facts["spacing_mm"] == pytest.approx([0.4648, 0.46482, 0.6312], abs=1e-4)
    assert facts["conflict_displacement_mm"] > 0.4
    assert facts["conflict_tolerance_mm"] == pytest.approx(
        HEADER_AGREEMENT_VOXEL_FRACTION * 0.4648, rel=1e-3)
    assert facts["shear_residual_mm"] < facts["conflict_tolerance_mm"]
    assert facts["shape"] == list(SHAPE)
    assert inspect_nifti_geometry(path, header_policy="strict")["resolution"] == "unresolved"
    assert inspect_nifti_geometry(path, header_policy="qform")["grid_kind"] != "sheared"


def test_unexplained_conflict_needs_an_explicit_choice(tmp_path, monkeypatch):
    monkeypatch.delenv(HEADER_POLICY_ENV, raising=False)
    path, sform, qform = write_translated(tmp_path / "translated.nii.gz")
    with pytest.raises(ValueError) as error:
        load_nifti(path)
    message = str(error.value)
    assert message.startswith("conflicting NIfTI qform and sform")
    assert "5.000 mm" in message
    assert "header_policy='sform'" in message and "header_policy='qform'" in message
    assert HEADER_POLICY_ENV in message and "--header-policy" in message
    with pytest.raises(ValueError, match="resolve geometry before review"):
        load_nifti(path, header_policy="strict")
    from_sform = load_nifti(path, header_policy="sform").affine
    from_qform = load_nifti(path, header_policy="qform").affine
    np.testing.assert_allclose(from_sform, sform, atol=1e-6)
    np.testing.assert_allclose(from_qform, qform, atol=1e-6)
    assert not np.allclose(from_sform, from_qform)

    facts = inspect_nifti_geometry(path)
    assert facts["conflict"] and facts["conflict_explained_by_shear"] is False
    assert facts["resolution"] == "unresolved"
    assert facts["conflict_displacement_mm"] == pytest.approx(5.0)
    assert inspect_nifti_geometry(path, header_policy="qform")["resolution"] == "qform"


def test_environment_variable_sets_the_default_and_an_argument_overrides_it(
        tmp_path, monkeypatch):
    path, sform, qform = write_translated(tmp_path / "translated.nii.gz")
    monkeypatch.setenv(HEADER_POLICY_ENV, "qform")
    assert resolve_header_policy() == "qform"
    np.testing.assert_allclose(load_nifti(path).affine, qform, atol=1e-6)
    np.testing.assert_allclose(load_nifti(path, header_policy="sform").affine, sform, atol=1e-6)
    with pytest.raises(ValueError, match="conflicting"):
        load_nifti(path, header_policy="auto")
    monkeypatch.setenv(HEADER_POLICY_ENV, "nearest")
    with pytest.raises(ValueError, match="unknown NIfTI header policy"):
        load_nifti(path)
    with pytest.raises(ValueError, match="unknown NIfTI header policy"):
        load_nifti(path, header_policy="trust-me")


@pytest.mark.parametrize("policy", ["auto", "strict", "sform", "qform"])
def test_consistent_headers_load_identically_under_every_policy(tmp_path, policy, monkeypatch):
    monkeypatch.delenv(HEADER_POLICY_ENV, raising=False)
    affine = np.diag([0.5, 0.5, 2.0, 1.0])
    affine[:3, 3] = (-120.0, 310.5, 42.0)
    image = nib.Nifti1Image(np.zeros(SHAPE, dtype=np.int16), affine)
    image.set_sform(affine, code=1)
    image.set_qform(affine, code=1)
    path = tmp_path / "consistent.nii.gz"
    nib.save(image, path)
    np.testing.assert_array_equal(
        load_nifti(path, header_policy=policy).affine, np.asarray(nib.load(path).affine))
    facts = inspect_nifti_geometry(path, header_policy=policy)
    assert not facts["conflict"] and facts["resolution"] == "sform"
    assert facts["conflict_displacement_mm"] < facts["conflict_tolerance_mm"]
    assert facts["grid_kind"] == "axis_aligned"


def test_previous_elementwise_agreement_still_agrees(tmp_path, monkeypatch):
    """A 0.9 micrometre-per-voxel direction difference passed the old
    elementwise test (atol 1e-3) although it moves a far corner by more than
    1 percent of a voxel; it must keep loading."""
    monkeypatch.delenv(HEADER_POLICY_ENV, raising=False)
    sform = np.diag([0.5, 0.5, 2.0, 1.0])
    qform = sform.copy()
    qform[0, 0] += 9e-4
    shape = (200, 8, 4)
    image = nib.Nifti1Image(np.zeros(shape, dtype=np.int16), sform)
    image.set_sform(sform, code=1)
    image.set_qform(qform, code=1)
    path = tmp_path / "near.nii.gz"
    nib.save(image, path)
    facts = inspect_nifti_geometry(path, header_policy="strict")
    assert facts["conflict_displacement_mm"] > facts["conflict_tolerance_mm"]
    assert not facts["conflict"]
    np.testing.assert_allclose(load_nifti(path, header_policy="strict").affine, sform)


def test_files_written_by_save_nifti_have_no_conflict(tmp_path, monkeypatch):
    monkeypatch.delenv(HEADER_POLICY_ENV, raising=False)
    path = tmp_path / "saved.nii.gz"
    save_nifti(Volume(np.zeros(SHAPE, dtype=np.int16), sheared_affine()), path)
    facts = inspect_nifti_geometry(path, header_policy="strict")
    assert facts["qform_code"] == 0 and not facts["conflict"]
    assert facts["grid_kind"] == "sheared" and facts["resolution"] == "sform"
    np.testing.assert_allclose(
        load_nifti(path, header_policy="strict").affine, sheared_affine(), atol=1e-5)


def test_units_scale_the_reported_conflict(tmp_path, monkeypatch):
    monkeypatch.delenv(HEADER_POLICY_ENV, raising=False)
    sform = np.diag([0.0005, 0.0005, 0.002, 1.0])
    qform = sform.copy()
    qform[0, 3] = 0.005
    image = nib.Nifti1Image(np.zeros(SHAPE, dtype=np.int16), sform)
    image.set_sform(sform, code=1)
    image.set_qform(qform, code=1)
    image.header.set_xyzt_units("meter")
    path = tmp_path / "meters.nii.gz"
    nib.save(image, path)
    facts = inspect_nifti_geometry(path, header_policy="sform")
    assert facts["conflict_displacement_mm"] == pytest.approx(5.0, rel=1e-4)
    assert facts["spacing_mm"] == pytest.approx([0.5, 0.5, 2.0], rel=1e-4)
    np.testing.assert_allclose(
        load_nifti(path, header_policy="sform").affine, np.diag([0.5, 0.5, 2.0, 1.0]),
        rtol=1e-5)


def test_pipeline_records_the_policy_used(tmp_path, monkeypatch):
    monkeypatch.delenv(HEADER_POLICY_ENV, raising=False)
    path, _, _ = write_translated(tmp_path / "translated.nii.gz")
    with pytest.raises(ValueError, match="conflicting"):
        run_manual_case(path, case_id="conflict")
    _, evidence = run_manual_case(path, case_id="conflict", header_policy="qform")
    assert evidence["geometry"]["header_policy"] == "qform"
    assert evidence["geometry"]["image_header"]["resolution"] == "qform"
    assert evidence["geometry"]["image_header"]["conflict_displacement_mm"] == pytest.approx(5.0)
    json.dumps(evidence, allow_nan=False)


def test_cli_exposes_header_policy_on_every_nifti_loading_command(tmp_path, monkeypatch):
    monkeypatch.delenv(HEADER_POLICY_ENV, raising=False)
    runner = CliRunner(env={"COLUMNS": "240", "TERM": "dumb", "NO_COLOR": "1"})
    for command in ("run", "imported-mask", "batch"):
        result = runner.invoke(app, [command, "--help"])
        assert result.exit_code == 0
        assert "--header-policy" in result.output
    image = tmp_path / "ct.nii.gz"
    save_nifti(Volume(np.zeros((4, 4, 4), dtype=np.int16), np.eye(4)), image)
    atlas = tmp_path / "atlas"
    atlas.mkdir()
    result = runner.invoke(app, [
        "imported-mask", str(image), str(image), "--atlas-directory", str(atlas),
        "--output", str(tmp_path / "cases"), "--header-policy", "nearest",
    ])
    assert result.exit_code == 2
    assert "unknown NIfTI header policy" in result.output


def _world_sheared_oblique(tilt_degrees=23.0, pixel=0.68359375, step=5.0187):
    """Header pattern measured in three BHSD volumes: the sform is a rigid
    oblique grid sheared in world space, so its axis lengths differ from pixdim."""
    tilt = np.radians(tilt_degrees)
    affine = np.eye(4)
    affine[:3, 0] = (-pixel, 0.0, 0.0)
    affine[:3, 1] = (0.0, pixel / np.cos(tilt), pixel * np.sin(tilt))
    affine[:3, 2] = (0.0, 0.0, step * np.cos(tilt))
    affine[:3, 3] = (234.0, -307.0, 40.5)
    return affine, (pixel, pixel, step)


def test_reference_implementation_quaternion_is_explained_by_shear(tmp_path, monkeypatch):
    """A qform written by the NIfTI C library for a gantry-tilted sform."""
    from autohijdra.geometry import quaternion_approximation

    monkeypatch.delenv(HEADER_POLICY_ENV, raising=False)
    tilt = np.radians(14.5)
    sform = np.eye(4)
    sform[:3, :3] = np.array(
        [[-0.5, 0, 0], [0, 0.5 * np.cos(tilt), 0.5 * np.sin(tilt)], [0, 0, 5.0]]).T
    image = nib.Nifti1Image(np.zeros((64, 64, 32), dtype=np.int16), sform)
    image.set_sform(sform, code=1)
    image.set_qform(quaternion_approximation(sform), code=1)
    path = tmp_path / "tilted.nii.gz"
    nib.save(image, path)
    facts = inspect_nifti_geometry(path)
    assert facts["conflict"] and facts["conflict_explained_by_shear"]
    assert facts["resolution"] == "sform" and facts["conflict_spacing_only"] is None
    np.testing.assert_allclose(load_nifti(path).affine, sform, atol=1e-5)


def test_headers_that_disagree_on_spacing_need_an_explicit_choice(tmp_path, monkeypatch):
    from autohijdra.geometry import quaternion_approximation

    monkeypatch.delenv(HEADER_POLICY_ENV, raising=False)
    sform, zooms = _world_sheared_oblique()
    qform = quaternion_approximation(sform)
    qform[:3, :3] *= np.asarray(zooms) / np.linalg.norm(qform[:3, :3], axis=0)
    image = nib.Nifti1Image(np.zeros((64, 64, 30), dtype=np.int16), sform)
    image.set_sform(sform, code=1)
    image.set_qform(qform, code=1)
    path = tmp_path / "inconsistent.nii.gz"
    nib.save(image, path)
    facts = inspect_nifti_geometry(path)
    assert facts["conflict"] and facts["resolution"] == "unresolved"
    assert facts["conflict_explained_by_shear"] is False and facts["conflict_spacing_only"] is True
    assert facts["conflict_spacing_mm"]["qform"] == pytest.approx(list(zooms), rel=1e-5)
    assert facts["conflict_spacing_mm"]["sform"][1] == pytest.approx(0.7892, abs=5e-4)
    with pytest.raises(ValueError, match="different voxel spacings"):
        load_nifti(path)
    np.testing.assert_allclose(load_nifti(path, header_policy="qform").affine, qform, atol=1e-5)
    np.testing.assert_allclose(load_nifti(path, header_policy="sform").affine, sform, atol=1e-5)
