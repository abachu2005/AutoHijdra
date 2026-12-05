"""Opt-in estimates must never become reviewed scores implicitly."""

from copy import deepcopy
from dataclasses import asdict
import importlib.util
import json
import os
from pathlib import Path
import sys
import types

import numpy as np
import pytest

from autohijdra.application import CREATE_ONLY, CaseStore
from autohijdra.application.corrections import apply_corrections
from autohijdra.application.estimates import apply_estimates, verify_estimate_provenance
from autohijdra.domain import Region
from autohijdra.io import load_nifti, save_nifti
from autohijdra.pipeline import file_sha256
from autohijdra.review import ReviewSession, ReviewStatus
from autohijdra.scoring import ProvisionalHijdraScorer
from autohijdra.volume import Volume


@pytest.fixture
def document(tmp_path):
    shape = (28, 8, 8)
    image = Volume(np.full(shape, 40, dtype=np.float32), np.eye(4))
    labels = np.broadcast_to(
        np.repeat(np.arange(1, 15, dtype=np.uint8), 2)[:, None, None], shape
    ).copy()
    blood = np.zeros(shape, dtype=np.uint8)
    blood[:, 0, 0] = 1
    artifacts = {}
    for key, volume in (
        ("image", image), ("mask", Volume(blood, image.affine)),
        ("localization", Volume(labels, image.affine)),
    ):
        path = tmp_path / f"{key}.nii.gz"
        save_nifti(volume, path)
        artifacts[key] = {"path": str(path), "sha256": file_sha256(path)}
    scorer = ProvisionalHijdraScorer()
    strict = {
        region.value: asdict(scorer.propose(
            region, territory_fraction=1 / 64, localization_valid=True,
        ))
        for region in Region
    }
    evidence = {
        "artifacts": artifacts, "proposals": strict,
        "dependencies": {"scorer": scorer.version},
        "segmentation": {"blood_labels": [1]},
        "localization": {"qc": [{"passed": True}]},
    }
    session = ReviewSession.from_proposals(
        {name: row["grade"] for name, row in strict.items()},
        evidence["dependencies"], case_id="estimate-case", artifact_metadata=evidence,
    )
    return {**session.to_dict(), "evidence": evidence}


@pytest.fixture
def scorer_stub(monkeypatch):
    """Test the integration contract independently of the concurrent scorer."""
    calls = []

    def estimate_case(image, blood, territories, strict_proposals, *, localization_valid,
                      region_valid=None, region_reasons=None, config=None):
        calls.append({
            "image": image, "blood": blood, "territories": territories,
            "strict": deepcopy(strict_proposals), "localization_valid": localization_valid,
            "region_valid": region_valid, "region_reasons": region_reasons,
        })
        grade = (config or {}).get("grade", 2)
        return {
            "version": "test-estimates-v1", "config": {"grade": grade},
            "config_hash": f"test-{grade}",
            "regions": {
                region.value: {
                    "grade": grade if localization_valid else None,
                    "method": "test_heuristic", "reason": "Uncalibrated proxy.",
                    "features": {"test": True},
                }
                for region in Region
            },
            "totals": {
                "cistern": grade * 10 if localization_valid else None,
                "ventricle": grade * 4 if localization_valid else None,
                "total": grade * 14 if localization_valid else None,
            },
            "estimated_region_count": 14 if localization_valid else 0,
            "status": "research_unvalidated", "limitations": ["No accuracy evidence."],
        }

    module = types.ModuleType("autohijdra.scoring.estimates")
    module.estimate_case = estimate_case
    monkeypatch.setitem(sys.modules, module.__name__, module)
    return calls


def test_estimates_are_opt_in_and_never_auto_reviewed(document, scorer_stub):
    original = deepcopy(document)
    result = apply_estimates(document)
    session = ReviewSession.from_dict(result)
    assert document == original
    assert all(r.proposed_grade == 2 for r in session.regions.values())
    assert all(r.reviewed_grade is None for r in session.regions.values())
    assert all(r.status is ReviewStatus.PENDING for r in session.regions.values())
    assert not session.is_complete and not session.approval_valid
    assert result["evidence"]["strict_proposals"] == original["evidence"]["proposals"]
    assert session.artifact_metadata == result["evidence"]
    assert session.dependency_fingerprint != original["dependency_fingerprint"]
    assert scorer_stub[0]["blood"].dtype == bool
    assert scorer_stub[0]["localization_valid"]
    snapshot = session.artifact_metadata
    snapshot["estimates"]["totals"]["total"] = 0
    assert session.artifact_metadata["estimates"]["totals"]["total"] == 28
    assert not session.undo()
    verify_estimate_provenance(result)


def test_real_scorer_integration_and_config_provenance(document):
    from autohijdra.scoring.estimates import EstimateConfig

    config = EstimateConfig()
    result = apply_estimates(document, config=config)
    estimates = result["evidence"]["estimates"]
    assert estimates["status"] == "research_unvalidated"
    assert estimates["estimated_region_count"] == 14
    assert all(row["grade"] is not None for row in estimates["regions"].values())
    assert estimates["config_hash"] == config.config_hash
    assert result["evidence"]["dependencies"]["estimates"]["config_hash"] == config.config_hash
    assert all(row.reviewed_grade is None for row in ReviewSession.from_dict(result).regions.values())
    verify_estimate_provenance(result)


@pytest.mark.parametrize("missing", ["image", "mask", "localization"])
def test_missing_estimate_inputs_rejected(document, scorer_stub, missing):
    document["evidence"]["artifacts"].pop(missing)
    session = ReviewSession.from_dict(document)
    session.set_artifact_metadata(document["evidence"])
    document.update(session.to_dict())
    with pytest.raises(ValueError, match="require image"):
        apply_estimates(document)
    assert not scorer_stub


@pytest.mark.parametrize("artifact", ["image", "mask", "localization"])
def test_changed_estimate_input_rejected(document, scorer_stub, artifact):
    Path(document["evidence"]["artifacts"][artifact]["path"]).write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum"):
        apply_estimates(document)
    assert not scorer_stub


def test_geometry_mismatch_rejected_even_with_matching_hash(document, scorer_stub):
    artifact = document["evidence"]["artifacts"]["localization"]
    volume = load_nifti(Path(artifact["path"]))
    save_nifti(Volume(volume.data, np.diag([2, 1, 1, 1])), Path(artifact["path"]))
    artifact["sha256"] = file_sha256(Path(artifact["path"]))
    session = ReviewSession.from_dict(document)
    session.set_artifact_metadata(document["evidence"])
    document.update(session.to_dict())
    with pytest.raises(ValueError, match="affine"):
        apply_estimates(document)
    assert not scorer_stub


def test_multiclass_blood_selection_and_failed_qc(document, scorer_stub):
    artifact = document["evidence"]["artifacts"]["mask"]
    volume = load_nifti(Path(artifact["path"]))
    data = volume.data.astype(np.uint8) * 2
    data[:, 1, 1] = 3
    save_nifti(Volume(data, volume.affine), Path(artifact["path"]))
    artifact["sha256"] = file_sha256(Path(artifact["path"]))
    document["evidence"]["segmentation"]["blood_labels"] = [2]
    document["evidence"]["localization"]["qc"] = [{"passed": False}]
    session = ReviewSession.from_dict(document)
    session.set_artifact_metadata(document["evidence"])
    document.update(session.to_dict())
    result = apply_estimates(document)
    assert not scorer_stub[0]["localization_valid"]
    np.testing.assert_array_equal(scorer_stub[0]["blood"], data == 2)
    assert result["evidence"]["estimates"]["totals"]["total"] is None


def test_regeneration_stales_review_preserves_finalization_and_strict_inputs(document, scorer_stub):
    first = apply_estimates(document)
    session = ReviewSession.from_dict(first)
    for region in Region:
        session.accept(region.value)
    session.finalize()
    first.update(session.to_dict())
    same = apply_estimates(first)
    restored = ReviewSession.from_dict(same)
    assert not restored.is_complete and not restored.approval_valid
    assert all(r.reviewed_dependency_fingerprint != restored.dependency_fingerprint
               for r in restored.regions.values())
    changed = apply_estimates(first, config={"grade": 3})
    updated = ReviewSession.from_dict(changed)
    assert all(r.status is ReviewStatus.PENDING for r in updated.regions.values())
    assert all(r.reviewed_grade is None for r in updated.regions.values())
    assert updated.revisions == session.revisions
    assert updated.revisions[0].artifact_metadata["estimates"]["totals"]["total"] == 28
    assert scorer_stub[-1]["strict"] == document["evidence"]["proposals"]
    assert changed["evidence"]["dependencies"]["estimates"]["config"] == {"grade": 3}
    assert restored.dependency_fingerprint != updated.dependency_fingerprint


def test_overrides_are_preserved_but_stale(document, scorer_stub):
    session = ReviewSession.from_dict(document)
    region = next(iter(Region)).value
    session.override(region, 1)
    document.update(session.to_dict())
    updated = ReviewSession.from_dict(apply_estimates(document))
    assert updated.regions[region].reviewed_grade == 1
    assert updated.regions[region].status is ReviewStatus.OVERRIDDEN
    assert updated.regions[region].reviewed_dependency_fingerprint != updated.dependency_fingerprint


def test_mask_correction_drops_live_estimates_and_restores_strict_proposals(document, scorer_stub, tmp_path):
    enabled = apply_estimates(document)
    session = ReviewSession.from_dict(enabled)
    for region in Region:
        session.accept(region.value)
    session.finalize()
    enabled.update(session.to_dict())
    blood = load_nifti(Path(enabled["evidence"]["artifacts"]["mask"]["path"]))
    blood.data[:] = 0
    corrected = apply_corrections(enabled, blood, None, tmp_path / "corrected")
    evidence = corrected["evidence"]
    assert "estimates" not in evidence
    assert "strict_proposals" not in evidence
    assert "estimates" not in evidence["dependencies"]
    updated = ReviewSession.from_dict(corrected)
    assert all(r.proposed_grade == 0 for r in updated.regions.values())
    assert all(r.reviewed_grade is None for r in updated.regions.values())
    assert not updated.is_complete
    assert updated.artifact_metadata == evidence
    assert updated.revisions == session.revisions
    assert corrected["evidence_history"][-1]["estimates"]["totals"]["total"] == 28
    regenerated = apply_estimates(corrected)
    assert all(row["grade"] == 0 for row in scorer_stub[-1]["strict"].values())
    assert regenerated["evidence"]["strict_proposals"] == evidence["proposals"]


def test_save_reopen_export_preserves_estimate_evidence(document, scorer_stub, tmp_path):
    from autohijdra.export.writers import export_review_bundle, verify_bundle

    enabled = apply_estimates(document)
    store = CaseStore(tmp_path / "cases")
    store.save_checked("estimate-case", enabled, expected_token=CREATE_ONLY)
    reopened = store.load_versioned("estimate-case").data
    verify_estimate_provenance(reopened)
    session = ReviewSession.from_dict(reopened)
    assert session.artifact_metadata == reopened["evidence"]
    export_review_bundle(session, tmp_path / "export")
    verify_bundle(tmp_path / "export")
    exported = json.loads((tmp_path / "export" / "review.json").read_text())
    assert exported["data"]["artifact_metadata"]["estimates"] == enabled["evidence"]["estimates"]
    assert session.artifact_metadata["estimates"] == enabled["evidence"]["estimates"]
    tampered = deepcopy(reopened)
    tampered["evidence"]["estimates"]["totals"]["total"] = 42
    with pytest.raises(ValueError, match="bound review artifacts"):
        verify_estimate_provenance(tampered)
    # Rebinding metadata does not bypass the estimate result checksum.
    altered = ReviewSession.from_dict(tampered)
    altered.set_artifact_metadata(tampered["evidence"])
    tampered.update(altered.to_dict())
    with pytest.raises(ValueError, match="provenance checksum"):
        verify_estimate_provenance(tampered)


def test_desktop_estimate_opt_in_reopen_and_correction(document, scorer_stub, tmp_path, monkeypatch):
    if any(importlib.util.find_spec(module) is None for module in ("PySide6", "pyqtgraph")):
        pytest.skip("desktop extras are not installed")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets
    from autohijdra.desktop.app import MainWindow

    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    errors = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "critical", lambda *args: errors.append(args[2]))
    store = CaseStore(tmp_path / "cases")
    store.save_checked("estimate-case", document, expected_token=CREATE_ONLY)
    path = store.path_for("estimate-case")
    window = MainWindow(str(path))
    assert window.generate_estimates_button.isEnabled()
    monkeypatch.setattr(
        QtWidgets.QMessageBox, "warning",
        lambda *args: QtWidgets.QMessageBox.StandardButton.Cancel,
    )
    assert not window.generate_estimates()
    assert not scorer_stub
    confirmations = []

    def confirm(*args):
        confirmations.append(args[2])
        return QtWidgets.QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", confirm)
    assert window.generate_estimates(), errors
    assert "uncalibrated proxy" in confirmations[0] and "no accuracy evidence" in confirmations[0]
    assert "Estimated (unreviewed)" in window.estimated_totals_label.text()
    assert "28 /42" in window.estimated_totals_label.text()
    assert "Incomplete" in window.totals_label.text()
    assert "Heuristic" in window.table.item(0, 1).toolTip()
    assert all(r.reviewed_grade is None for r in window.session.regions.values())
    window.close()
    reopened = MainWindow(str(path))
    assert "28 /42" in reopened.estimated_totals_label.text()
    reopened.viewer.blood[0, 0, 0] = 1 - reopened.viewer.blood[0, 0, 0]
    reopened.refresh()
    assert reopened.masks_dirty
    assert not reopened.generate_estimates_button.isEnabled()
    assert "28 /42" not in reopened.estimated_totals_label.text()
    assert not reopened.generate_estimates()
    assert reopened.apply_corrections(), errors
    assert "not generated" in reopened.estimated_totals_label.text()
    assert not reopened.table.item(0, 1).toolTip()
    assert "estimates" not in json.loads(path.read_text())["evidence"]
    reopened.close()
    assert not errors
    assert application is not None
