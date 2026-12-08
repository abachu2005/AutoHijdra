"""Acquire public assets and verify real, cohort-separated researcher workflows.

Private data, subprocess logs, predictions and review bundles remain under --root.
Only positively constructed pixel-free reports are written under --report.
"""
from __future__ import annotations

import argparse
from collections import Counter
import http.client
from importlib import metadata
import json
import os
from pathlib import Path, PurePosixPath
import platform
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile

from research.tools.public_evaluation_config import sha, save
from research.tools.stage_public_archives import SOURCES, digest, stage

SOURCE = Path(__file__).resolve().parents[2]
MODEL_ID = "charite-asah-multiclass-3d"
EXTRA_ARGS = ["--disable_tta", "-npp", "1", "-nps", "1"]
# Fixed before inference. Differences are reported, not silently accepted.
DICE_TOLERANCE = 0.005
MEAN_DICE_TOLERANCE = 0.001
DENOMINATORS = {"bhsd": 109, "seg-cq500": 51, "rio-reference": 100}
V2_RECORDS_SHA256 = "4f3bd254d571147dfd98ebc700cd99cb023be2be55af4c0558a58647e1a13582"
REQUIRED_PUBLIC_MEMBERS = (
    "research/tools/verify_real_public_workflow.py",
    "research/tests/test_real_public_workflow.py",
    ".github/workflows/public-data-verification.yml",
    "docs/PUBLIC_DATA_REPRODUCTION.md",
    "research/tools/stage_public_archives.py",
    "research/tools/prepare_public_worker_evaluation.py",
    "research/tools/prepare_seg_cq500_evaluation.py",
    "research/tools/public_evaluation_config.py",
    "research/tools/run_public_ct_evaluation.py",
    "research/tools/compare_public_evaluations.py",
    "research/tools/build_v2_evidence.py",
    "research/protocols/public_ct_v2/case_header_policies.json",
    "research/protocols/public_ct_v2/flag_cases.json",
    "research/reproducibility/v2/public_ct_v2_records.zip",
    "resources/datasets.json",
)
# Pixel-free score names from the frozen v2 record schema. Do not import the
# application domain here: audit comparison needs no inference/model runtime.
SCORE_REGIONS = (
    "interhemispheric_fissure", "left_lateral_sylvian_fissure",
    "right_lateral_sylvian_fissure", "left_basal_sylvian_fissure",
    "right_basal_sylvian_fissure", "left_suprasellar_cistern",
    "right_suprasellar_cistern", "left_ambient_cistern", "right_ambient_cistern",
    "quadrigeminal_cistern", "left_lateral_ventricle", "right_lateral_ventricle",
    "third_ventricle", "fourth_ventricle",
)
SCORE_TOTALS = {"cistern": 30, "ventricle": 12, "total": 42}


def download(url: str, destination: Path, algorithm: str, expected: str,
             *, attempts: int = 4, size: int | None = None) -> dict:
    """Resume a partial HTTPS object; promote only checksum-verified bytes.

    A server ignoring Range restarts the partial, never appends a second object.
    Interrupted transfers keep their partial; corrupt complete objects are
    replaced after a fresh verified transfer. Checksums, not HTTP status, decide.
    """
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and digest(destination, algorithm) == expected:
        if size is None or destination.stat().st_size == size:
            return {"sha256": sha(destination), "bytes": destination.stat().st_size}
    partial = destination.with_name(destination.name + ".partial")
    error = None
    for _ in range(attempts):
        offset = partial.stat().st_size if partial.exists() else 0
        if offset and digest(partial, algorithm) == expected:
            if size is None or offset == size:
                partial.replace(destination)
                return {"sha256": sha(destination), "bytes": offset}
        headers = {"User-Agent": "AutoHijdra-public-verification", "Accept-Encoding": "identity"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers),
                                        timeout=180) as response:
                resumed = response.status == 206
                if resumed and not response.headers.get("Content-Range", "").startswith(
                        f"bytes {offset}-"):
                    raise ValueError("server returned a different range")
                with partial.open("ab" if resumed and offset else "wb") as stream:
                    while chunk := response.read(1024 * 1024):
                        stream.write(chunk)
            if ((size is not None and partial.stat().st_size != size)
                    or digest(partial, algorithm) != expected):
                partial.unlink()
                raise ValueError("download checksum or size mismatch")
            partial.replace(destination)
            return {"sha256": sha(destination), "bytes": destination.stat().st_size}
        except (OSError, ValueError, http.client.HTTPException) as exc:
            error = exc
            if isinstance(exc, urllib.error.HTTPError) and exc.code == 416:
                partial.unlink(missing_ok=True)
    raise RuntimeError("public download failed after bounded retries") from error


def model_description(root: Path, threads: int) -> dict:
    if not 1 <= threads <= 4:
        raise ValueError("CPU threads must be between 1 and 4")
    return {
        "atlas_directory": str(root / "atlas"),
        "model": {"id": MODEL_ID, "nnunet_results": str(root / "models"),
                  "executable": "nnUNetv2_predict", "device": "cpu",
                  "threads": threads, "extra_args": list(EXTRA_ARGS),
                  "timeout_seconds": 1800},
    }


def command(module: str, *args: str) -> list[str]:
    return [sys.executable, "-m", module, *map(str, args)]


def execute(argv: list[str], root: Path, name: str, commands: list[dict]) -> None:
    """Keep unrestricted subprocess output private, including error messages."""
    log = root / "private-logs" / f"{name}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    with log.open("w") as stream:
        process = subprocess.run(argv, cwd=SOURCE, stdout=stream, stderr=subprocess.STDOUT)
    commands.append({"step": name, "exit_code": process.returncode,
                     "seconds": time.monotonic() - started, "log_sha256": sha(log)})
    if process.returncode:
        raise RuntimeError(f"workflow step failed: {name}; inspect private log locally")


def setup_assets(root: Path, commands: list[dict]) -> dict:
    from autohijdra.application import assets
    registered = assets.registered_model(MODEL_ID)
    downloaded = []
    for item in assets.model_files(registered):
        if not item.url or not item.sha256:
            raise ValueError("model registry must pin every model file")
        downloaded.append(download(item.url, root / "models" / item.relative_path,
                                   "sha256", item.sha256, size=item.size_bytes))
    execute(command("autohijdra", "models", "fetch", "--destination", root / "models",
                    "--accept-noncommercial-license"), root, "model-fetch", commands)
    execute(command("autohijdra", "models", "verify", root / "models",
                    "--model-id", MODEL_ID), root, "model-verify", commands)
    if not (root / "atlas").exists():
        from autohijdra.application import atlas_builder
        for name, relative in atlas_builder.SOURCE_PATHS.items():
            download(atlas_builder.SOURCE_DOWNLOAD_BASE + "/" + relative,
                     root / "atlas-sources" / name, "sha256",
                     atlas_builder.SOURCE_HASHES[name])
        staging = root / "atlas-staging"
        if staging.exists():
            shutil.rmtree(staging)
        execute(command("autohijdra", "atlas", "build", "--source", root / "atlas-sources",
                        "--destination", staging, "--accept-noncommercial-license"),
                root, "atlas-build", commands)
        staging.replace(root / "atlas")
    execute(command("autohijdra", "atlas", "verify", root / "atlas"),
            root, "atlas-verify", commands)
    atlas = assets.inspect_atlas(root / "atlas")
    if not atlas["valid"] or not atlas["reference_build"]:
        raise ValueError("atlas is not the pinned reference build")
    return {"model_files": downloaded, "atlas_files": atlas["files"]}


def acquire(cohort: str, root: Path) -> dict:
    key = "seg_cq500" if cohort == "seg-cq500" else cohort
    spec = SOURCES[key]
    algorithm = "sha256" if "sha256" in spec else "md5"
    result = download(spec["url"], root / "datasets" / key / "upstream.zip",
                      algorithm, spec[algorithm])
    # Use the published extraction command's implementation, including its
    # path/symlink/CRC/budget checks. Re-extraction repairs interrupted outputs.
    staged = stage(key, root / "datasets", accept_dataset_terms=True)
    return {**result, "files": len(staged["inventory"])}


def prepare(cohort: str, root: Path, threads: int, commands: list[dict]) -> Path:
    model = root / "model.json"
    save(model, model_description(root, threads))
    common = ["--root", root, "--model-config", model, "--header-policy", "auto",
              "--run-name", "real-public"]
    if cohort == "bhsd":
        for kind in ("case_header_policies", "flag_cases"):
            declarations = json.loads((SOURCE / f"research/protocols/public_ct_v2/{kind}.json")
                                      .read_text())["bhsd"]
            destination = root / f"bhsd-{kind}.json"
            save(destination, declarations)
            common += ["--" + kind.replace("_", "-"), destination]
        module = "prepare_public_worker_evaluation"
        extra = ["--expect-bhsd-cases", "192"]
    else:
        module = "prepare_seg_cq500_evaluation"
        extra = ["--expect-pairs", "51"]
    execute(command("research.tools." + module, *common, *extra),
            root, "prepare-" + cohort, commands)
    run = root / "artifacts/real-public"
    manifest = json.loads((run / f"{cohort}-manifest.json").read_text())
    if len(manifest["cases"]) != DENOMINATORS[cohort]:
        raise ValueError("selected cohort differs from fixed denominator")
    return run / f"{cohort}-config.json"


def scoring_state(record: dict) -> dict:
    """Select only bounded grades, totals and availability; never free text.

    Missing outputs stay missing, and explicit abstentions stay JSON null.
    Inspect stored outputs even on failed records; status accounting is separate.
    The frozen records contain strict summary grades, not raw evidence proposals.
    """
    downstream = record.get("downstream") or {}
    estimates = downstream.get("estimates")
    strict = downstream.get("strict")

    def select(block: dict | None, *, estimated: bool) -> dict | None:
        if block is None:
            return None
        result = (block.get("result") or {}) if estimated else block
        regions = (result.get("regions") or {}) if estimated else (result.get("grades") or {})
        grades = {}
        for name in SCORE_REGIONS:
            if name not in regions:
                continue
            value = regions[name].get("grade") if estimated else regions[name]
            # A missing grade is not an explicit null abstention.
            if estimated and "grade" not in regions[name]:
                continue
            if value is not None and (type(value) is not int or not 0 <= value <= 3):
                raise ValueError("invalid regional score in comparison")
            grades[name] = value
        totals = {}
        for name, maximum in SCORE_TOTALS.items():
            source = result.get("totals") or {}
            if name not in source:
                continue
            value = source[name]
            if value is not None and (type(value) is not int or not 0 <= value <= maximum):
                raise ValueError("invalid score total in comparison")
            totals[name] = value
        selected = {"grades": grades, "totals": totals}
        for name in ("complete", "available_region_count", "clinician_confirmed"):
            if name not in block:
                continue
            value = block[name]
            valid = (type(value) is int and 0 <= value <= 14
                     if name == "available_region_count" else type(value) is bool)
            if value is not None and not valid:
                raise ValueError("invalid score availability in comparison")
            selected[name] = value
        return selected

    return {"estimates": select(estimates, estimated=True),
            "strict_proposals": select(strict, estimated=False)}


def scoring_differences(before: dict, after: dict) -> list[dict]:
    """Exact, labeled deltas, including missing-vs-null output transitions."""
    differences = []

    def visit(a: object, b: object, field: str, a_present=True, b_present=True) -> None:
        if isinstance(a, dict) and isinstance(b, dict) and a_present and b_present:
            for name in sorted(a.keys() | b.keys()):
                visit(a.get(name), b.get(name), f"{field}.{name}" if field else name,
                      name in a, name in b)
        elif a_present != b_present or type(a) is not type(b) or a != b:
            differences.append({
                "field": field, "before": a, "after": b,
                "before_present": a_present, "after_present": b_present,
                "absolute_difference": abs(a - b) if type(a) is int and type(b) is int else None,
            })

    visit(before, after, "")
    return differences


def compare_records(cohort: str, records: list[dict], frozen: list[dict]) -> dict:
    """Compare identity, accounting, Dice and exact scores, without pixels."""
    from research.tools.compare_public_evaluations import evaluation_state
    from research.tools.build_v2_evidence import metric_summary
    if len(records) != DENOMINATORS[cohort] or len(frozen) != DENOMINATORS[cohort]:
        raise ValueError("incorrect fixed denominator")
    before = {r["case_id"]: r for r in frozen}
    after = {r["case_id"]: r for r in records}
    if len(after) != len(records) or len(before) != len(frozen) or before.keys() != after.keys():
        raise ValueError("case identity changed or duplicated")
    rows = []
    for identifier in sorted(before):
        old, new = before[identifier], after[identifier]
        old_hash = (old.get("artifacts", {}).get("image") or {}).get("sha256")
        new_hash = (new.get("artifacts", {}).get("image") or {}).get("sha256")
        if old_hash is not None and old_hash != new_hash:
            raise ValueError("CT input hash differs from frozen v2")
        old_reference = (old.get("artifacts", {}).get("reference") or {}).get("sha256")
        new_reference = (new.get("artifacts", {}).get("reference") or {}).get("sha256")
        if old_reference is not None and old_reference != new_reference:
            raise ValueError("reference input hash differs from frozen v2")
        a, b = evaluation_state(old), evaluation_state(new)
        # Free-text reasons and filesystem paths are intentionally not exported.
        a, b = ({k: v for k, v in state.items() if k not in {"reason", "flags"}}
                for state in (a, b))
        delta = (abs(a["union_dice"] - b["union_dice"])
                 if a["union_dice"] is not None and b["union_dice"] is not None else None)
        accounting = any(a[k] != b[k] for k in
                         ("status", "segmentation_scored", "downstream",
                          "estimate_complete", "available_regions"))
        old_failure, new_failure = old.get("failure_code"), new.get("failure_code")
        accounting = accounting or old_failure != new_failure
        old_scores, new_scores = scoring_state(old), scoring_state(new)
        score_deltas = scoring_differences(old_scores, new_scores)
        rows.append({"case_id": identifier, "ct_sha256": new_hash,
                     "frozen_ct_identity_verified": old_hash is not None,
                     "reference_sha256": new_reference,
                     "before": a, "after": b, "dice_absolute_difference": delta,
                     "before_failure_code": old_failure, "after_failure_code": new_failure,
                     "accounting_changed": accounting,
                     "before_scoring": old_scores, "after_scoring": new_scores,
                     "scoring_differences": score_deltas,
                     "scoring_changed": bool(score_deltas),
                     "outside_dice_tolerance": delta is not None and delta > DICE_TOLERANCE})
    historical, current = metric_summary(frozen), metric_summary(records)
    old_mean, new_mean = (s.get("metrics", {}).get("dice", {}).get("mean")
                          for s in (historical, current))
    mean_delta = (abs(old_mean - new_mean)
                  if old_mean is not None and new_mean is not None else None)
    passed = (not any(r["accounting_changed"] or r["outside_dice_tolerance"]
                      or r["scoring_changed"] for r in rows)
              and mean_delta is not None and mean_delta <= MEAN_DICE_TOLERANCE)
    return {"status": "within_prespecified_tolerances" if passed else "differences_require_review",
            "cohort": cohort, "denominator": len(rows), "case_transitions": rows,
            "frozen_metrics": historical, "current_metrics": current,
            "mean_dice_absolute_difference": mean_delta,
            "status_counts": dict(Counter(r["status"] for r in records)),
            "identity_limitation": "Frozen refused-case records have no input artifact hashes; "
            "their identity is checked by case ID and the checksum-pinned public archive, "
            "not a historical per-case CT hash."}


def review_real_mask(image: Path, mask: Path, output: Path, *, labels=(3, 4),
                     header_policy="auto", atlas: Path | None = None,
                     normalized_reference: bool = False) -> dict:
    """Exercise immutable correction, all fourteen grades, export and reopening.

    Grades are scripted exercise values, not expert ratings. Río uses an
    explicitly geometry-only scaffold because its normalized CT is not HU.
    """
    import numpy as np
    from autohijdra.application import CaseStore
    from autohijdra.application.corrections import MaskEditor, apply_corrections
    from autohijdra.anatomy.localization import ProvisionalNormalizedAtlas
    from autohijdra.export import export_review_bundle, verify_bundle
    from autohijdra.io import load_nifti, save_nifti
    from autohijdra.pipeline import (run_imported_mask_case, run_manual_case,
                                     verify_evidence_artifacts)
    from autohijdra.review import ReviewSession
    from autohijdra.volume import Volume

    # Completed demos can be safely verified/reused after a later stage fails.
    receipt = output / "completion.json"
    if receipt.exists():
        result = json.loads(receipt.read_text())
        store = CaseStore(output / "cases")
        loaded = store.load("reference-demo")
        reopened = ReviewSession.from_dict(loaded)
        verify_evidence_artifacts(loaded["evidence"])
        verify_bundle(output / "export")
        if (not reopened.is_approved or reopened.revisions[-1].revision_hash !=
                result["final_revision_sha256"]
                or result["source_hashes"] != {"ct": sha(image), "reference": sha(mask)}):
            raise ValueError("completed demo changed")
        return result
    if output.exists():
        # Interrupted demo has no promoted receipt; preserve its immutable
        # artifacts for diagnosis and start a new transaction.
        output.rename(output.with_name(output.name + f"-interrupted-{time.time_ns()}"))
    output.mkdir(parents=True)
    if normalized_reference:
        session, evidence = run_manual_case(image, case_id="reference-demo",
                                            header_policy=header_policy)
        volume = load_nifti(image, header_policy=header_policy)
        reference = load_nifti(mask, header_policy=header_policy)
        volume.validate_mask(reference)
        scaffold = ProvisionalNormalizedAtlas().localize(volume)
        territory = output / "geometry-only-regions.nii.gz"
        save_nifti(Volume(scaffold.labels.astype(np.uint8), volume.affine), territory)
        evidence["artifacts"].update(
            mask={"path": str(mask), "sha256": sha(mask)},
            localization={"path": str(territory), "sha256": sha(territory)})
        evidence["localization"] = {"method": scaffold.method, "provisional": True}
        evidence["limitations"].append("Geometry-only scaffold, not HU atlas registration.")
        session.set_artifact_metadata(evidence)
    else:
        session, evidence = run_imported_mask_case(
            image, mask, case_id="reference-demo", blood_labels=labels,
            ventricle_labels=(3,) if 3 in labels else (), atlas_directory=atlas,
            artifact_directory=output / "import-artifacts", header_policy=header_policy)
    original_hashes = {"ct": sha(image), "reference": sha(mask)}
    store = CaseStore(output / "cases")
    store.save(session.case_id, {**session.to_dict(), "evidence": evidence})
    # Finalize before correction to verify preserved historical revision and
    # mandatory invalidation. No scripted grades are claimed to be clinical.
    session.set_review_metadata(reviewer_id="automated-workflow-not-a-clinician",
                                notes="Scripted grades; software evidence only")
    for i, name in enumerate(session.regions):
        session.override(name, i % 4)
    revision = session.finalize()
    document = {**session.to_dict(), "evidence": evidence}
    blood = load_nifti(mask, header_policy=header_policy)
    binary = np.isin(blood.data, labels).astype(np.uint8)
    editor = MaskEditor(binary, blood.affine)
    foreground = np.argwhere(binary)
    if not foreground.size:
        raise ValueError("real demo reference has no foreground")
    center = tuple(int(v) for v in foreground[len(foreground) // 2])
    changed = editor.paint(center, axis=editor.editable_axes[-1], radius_mm=1, label=0)
    if not changed or not editor.undo() or not editor.redo():
        raise ValueError("correction/undo/redo was not exercised")
    corrected = apply_corrections(
        document, Volume(editor.data, blood.affine), None, output / "corrections")
    updated = ReviewSession.from_dict(corrected)
    if updated.is_approved or updated.is_complete or updated.revisions[-1] != revision:
        raise ValueError("correction did not invalidate review/preserve historical revision")
    regional = corrected["evidence"].get("measurements", {}).get("regional_volume_ml", {})
    if len(corrected["evidence"]["proposals"]) != 14 or not regional:
        raise ValueError("regional evidence was not regenerated")
    for i, name in enumerate(updated.regions):
        updated.override(name, (i + 1) % 4)
    final = updated.finalize()
    store.save(updated.case_id, {**updated.to_dict(), "evidence": corrected["evidence"],
                                "evidence_history": corrected["evidence_history"]})
    export_review_bundle(updated, output / "export")
    verify_bundle(output / "export")
    loaded = store.load(updated.case_id)
    reopened = ReviewSession.from_dict(loaded)
    verify_evidence_artifacts(loaded["evidence"])
    if (not reopened.is_approved or reopened.revisions[-1].revision_hash != final.revision_hash
            or reopened.reviewed_totals != updated.reviewed_totals
            or original_hashes != {"ct": sha(image), "reference": sha(mask)}):
        raise ValueError("reopen/export changed provenance")
    result = {"status": "passed", "source_hashes": original_hashes,
            "evidence_type": "real_reference_mask_automated_software_workflow",
            "normalized_geometry_only": normalized_reference,
            "changed_voxels": changed,
            "regional_evidence_inspected": len(corrected["evidence"]["proposals"]),
            "regions_with_nonzero_blood_volume": len(regional),
            "final_revision_sha256": final.revision_hash,
            "reviewed_totals_scripted_not_expert": reopened.reviewed_totals,
            "historical_revision_preserved": True, "correction_invalidated_review": True,
            "export_verified": True, "reopen_verified": True,
            "model_inference": False, "clinical_validation": False}
    save(receipt, result)
    return result


def safe_archive_name(name: str, *, symlink: bool = False) -> None:
    path = PurePosixPath(name)
    if (symlink or path.is_absolute() or ".." in path.parts or "\\" in name
            or ":" in name or "\x00" in name):
        raise ValueError("unsafe archive member")


def acquire_rio(root: Path) -> dict:
    import rarfile
    dataset = next(d for d in json.loads((SOURCE / "resources/datasets.json").read_text())
                   ["datasets"] if d["id"] == "rio_hortega_sah_segmentation")
    spec = dataset["files"][0]
    destination = root / "datasets/rio-reference"
    result = download(spec["download_url"], destination / "upstream.rar", "md5",
                      spec["checksum"]["value"], size=spec["size_bytes"])
    extracted = destination / "extracted"
    # Validate every member before extraction; archive remains outside artifacts.
    with rarfile.RarFile(destination / "upstream.rar") as archive:
        members = archive.infolist()
        for item in members:
            safe_archive_name(item.filename, symlink=item.is_symlink())
        if sum(item.file_size for item in members) > 4 * 1024**3:
            raise ValueError("Río extraction budget exceeded")
        temporary = destination / "extracting"
        if temporary.exists():
            shutil.rmtree(temporary)
        temporary.mkdir()
        archive.extractall(temporary)  # rarfile/unar verifies checksums
    if extracted.exists():
        shutil.rmtree(extracted)
    temporary.replace(extracted)
    return result


def rio_reference(root: Path, report: Path) -> dict:
    import numpy as np
    from autohijdra.anatomy.localization import ProvisionalNormalizedAtlas
    from autohijdra.io import load_nifti
    from autohijdra.measurements import measure_regions
    acquired = acquire_rio(root)
    data = root / "datasets/rio-reference/extracted/subarachnoid_hemorrhage_rhuh"
    rows = []
    for index in range(1, 101):
        identifier = f"sah_rhuh_{index:03}"
        image, mask = (data / identifier / f"{identifier}_{kind}.nii.gz"
                       for kind in ("ct", "seg"))
        row = {"case_id": identifier, "status": "failed"}
        try:
            row.update(ct_sha256=sha(image), reference_sha256=sha(mask))
            ct, reference = load_nifti(image), load_nifti(mask)
            ct.validate_mask(reference)
            labels = np.unique(reference.data)
            if not np.isin(labels, (0, 1)).all():
                raise ValueError("Río reference is not verified binary")
            scaffold = ProvisionalNormalizedAtlas().localize(ct)
            measured = measure_regions(reference.data != 0, scaffold.labels, ct.affine)
            row.update(status="completed", foreground_voxels=int(np.count_nonzero(reference.data)),
                       regional_volume_ml={str(k): v for k, v in measured.regional_volume_ml.items()},
                       conserved=bool(measured.conserved))
        except (OSError, ValueError):
            row["failure_class"] = "input_or_geometry_refusal"
        rows.append(row)
    if len(rows) != DENOMINATORS["rio-reference"]:
        raise ValueError("Río denominator changed")
    # Fixed first case, no selection using performance or regional success.
    first = data / "sah_rhuh_001"
    demo = review_real_mask(first / "sah_rhuh_001_ct.nii.gz",
                            first / "sah_rhuh_001_seg.nii.gz",
                            root / "reviews/rio-reference", labels=(1,),
                            normalized_reference=True)
    result = {"cohort": "rio-reference", "denominator": 100, "records": rows,
              "status_counts": dict(Counter(row["status"] for row in rows)),
              "acquisition": acquired, "review_workflow": demo,
              "route": "public_reference_masks_geometry_only",
              "model_inference": False, "historical_swin_reproduction": False,
              "clinical_validation": False,
              "status": "passed" if all(r["status"] == "completed" for r in rows) else "failed"}
    save(report / "rio-reference.json", result)
    return result


def review_cohort_case(cohort: str, run: Path, root: Path) -> dict:
    """Exercise the fixed first prepared case in each inference cohort."""
    cases = json.loads((run / f"{cohort}-manifest.json").read_text())["cases"]
    item = cases[0]
    return review_real_mask(Path(item["image"]), Path(item["reference"]),
                            root / "reviews" / cohort,
                            labels=(1,) if cohort == "seg-cq500" else (3, 4),
                            header_policy=item.get("header_policy", "auto"),
                            atlas=root / "atlas")


def source_hashes() -> dict:
    missing = [name for name in REQUIRED_PUBLIC_MEMBERS if not (SOURCE / name).is_file()]
    if missing:
        raise ValueError("published checkout is missing required reproduction tooling")
    files = {p for directory in ("src/autohijdra", "research/tools")
             for p in (SOURCE / directory).rglob("*.py")}
    files.update(SOURCE / name for name in REQUIRED_PUBLIC_MEMBERS)
    files.add(SOURCE / "src/autohijdra/resources/models.json")
    return {p.relative_to(SOURCE).as_posix(): sha(p) for p in sorted(files)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cohort", choices=tuple(DENOMINATORS), required=True)
    parser.add_argument("--root", type=Path, required=True,
                        help="private working directory outside the checkout")
    parser.add_argument("--report", type=Path, required=True,
                        help="directory containing only publishable JSON reports")
    parser.add_argument("--threads", type=int, choices=range(1, 5), default=2)
    parser.add_argument("--accept-dataset-terms", action="store_true")
    parser.add_argument("--accept-noncommercial-license", action="store_true")
    args = parser.parse_args(argv)
    if not args.accept_dataset_terms or not args.accept_noncommercial_license:
        parser.error("explicit accepted dataset and asset terms are required")
    root, report = args.root.resolve(), args.report.resolve()
    if (root == report or report.is_relative_to(root) or root.is_relative_to(report)
            or root.is_relative_to(SOURCE) or report.is_relative_to(SOURCE)):
        parser.error("private root and report must be separate, outside the checkout")
    root.mkdir(parents=True, exist_ok=True)
    report.mkdir(parents=True, exist_ok=True)
    os.environ.update({key: str(args.threads) for key in
                       ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS",
                        "NUMEXPR_NUM_THREADS", "TORCH_NUM_THREADS")})
    os.environ["ITK_GLOBAL_DEFAULT_NUMBER_OF_THREADS"] = "1"
    # Linux affinity also bounds effective concurrent CPU use of third-party
    # subprocesses even if their own thread pool ignores environment settings.
    if hasattr(os, "sched_getaffinity"):
        available = sorted(os.sched_getaffinity(0))
        os.sched_setaffinity(0, set(available[:args.threads]))
    frozen_sources = source_hashes()
    spec = {"schema_version": "real-public-workflow-v1", "cohort": args.cohort,
            "threads": args.threads, "device": "cpu", "extra_args": EXTRA_ARGS,
            "dice_absolute_tolerance": DICE_TOLERANCE,
            "mean_dice_absolute_tolerance": MEAN_DICE_TOLERANCE,
            "accounting_tolerance": 0, "denominator": DENOMINATORS[args.cohort],
            "scoring_tolerance": 0,
            "scoring_comparison": "exact_estimated_grades_totals_and_strict_proposals",
            "source_files": frozen_sources, "clinical_validation": False}
    spec_path = root / "verification-spec.json"
    if spec_path.exists() and json.loads(spec_path.read_text()) != spec:
        raise ValueError("verification specification changed; use a new private root")
    save(spec_path, spec)  # Frozen before acquisition or inference.
    save(report / "verification-spec.json", spec)
    commands = []
    started = time.monotonic()
    result = {"status": "failed", "cohort": args.cohort, "clinical_validation": False}
    exit_code = 1
    try:
        if args.cohort == "rio-reference":
            result.update(rio_reference(root, report))
            exit_code = 0 if result["status"] == "passed" else 1
        else:
            assets = setup_assets(root, commands)
            acquired = acquire(args.cohort, root)
            config = prepare(args.cohort, root, args.threads, commands)
            execute(command("research.tools.run_public_ct_evaluation", config),
                    root, "evaluate-" + args.cohort, commands)
            run = root / "artifacts/real-public"
            from research.tools.compare_public_evaluations import load_cohort
            actual = load_cohort(None, run, args.cohort)
            frozen_archive = SOURCE / "research/reproducibility/v2/public_ct_v2_records.zip"
            if sha(frozen_archive) != V2_RECORDS_SHA256:
                raise ValueError("frozen v2 evidence changed")
            with zipfile.ZipFile(frozen_archive) as archive:
                frozen = json.loads(archive.read(args.cohort + "-records.json"))
            comparison = compare_records(args.cohort, actual["records"], frozen)
            save(report / "comparison.json", comparison)
            # Also exercise native runner resume verification, without rerunning
            # completed inference or silently retrying failed cases.
            record_hash = sha(run / actual["directory"] / "records.json")
            execute(command("research.tools.run_public_ct_evaluation", config),
                    root, "resume-" + args.cohort, commands)
            if sha(run / actual["directory"] / "records.json") != record_hash:
                raise ValueError("terminal records changed during resume")
            demo = review_cohort_case(args.cohort, run, root)
            result.update(assets=assets, acquisition=acquired, comparison_status=comparison["status"],
                          terminal_records_sha256=record_hash, resume_verified=True,
                          review_workflow=demo,
                          status="passed" if comparison["status"] ==
                          "within_prespecified_tolerances" else "differences_require_review")
            exit_code = 0 if result["status"] == "passed" else 2
        if frozen_sources != source_hashes():
            raise ValueError("source changed during verification")
    except Exception as exc:
        # Do not publish arbitrary exception text: it can contain file paths,
        # upstream identifiers, patient data, or third-party output.
        result.update(status="failed", failure_class=type(exc).__name__)
        exit_code = 1
        save(root / "private-failure.json", {"type": type(exc).__name__, "message": str(exc)})
    versions = {}
    for name in ("autohijdra", "numpy", "nibabel", "SimpleITK", "torch", "nnunetv2", "rarfile"):
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = "not-installed"
    result.update(commands=commands, seconds=time.monotonic() - started,
                  runtime={"python": platform.python_version(), "system": platform.system(),
                           "machine": platform.machine(), "cpu_count": os.cpu_count(),
                           "packages": versions},
                  verification_spec_sha256=sha(spec_path))
    save(report / "verification.json", result)
    print(json.dumps({"cohort": args.cohort, "status": result["status"]}), flush=True)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
