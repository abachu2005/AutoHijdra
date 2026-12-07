#!/usr/bin/env python3
"""Old-versus-new tables of the registration-fix validation.

Reads only the pixel-free JSON result files that the Azure worker uploaded
(``registration-fix-pull.sh`` stores them gzip-compressed) and writes one
summary JSON plus a plain-text report. Nothing here uses a reference
haemorrhage mask: every number is either a property of the transform, of the
scan-derived intracranial mask, of the model prediction, or of the stored
v0.1.1 label maps.

    python infra/azure/registration-fix-summarize.py \
        --results .research-cache/registration-fix-20261203/results \
        --suffix -dev3 --old-suffix -dev3o \
        --out .research-cache/registration-fix-20261203/summary-dev3.json
"""
from __future__ import annotations

import argparse
import collections
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np

COHORTS = ("rio", "bhsd", "cq500")
NOT_HOUNSFIELD = {"ID_a429fd9a_ID_2eabc43f3d"}
VENTRICLES = (11, 12, 13, 14)
# Centroids (RAS mm) of the fourteen atlas regions in template space, from the
# atlas itself (closure-diagnostics q5_q6 "atlas.labels"); loaded at run time.


def load(results: Path, stem: str, suffixes="") -> dict | None:
    """First existing result file ``stem + suffix`` (suffixes: comma-separated)."""
    for suffix in suffixes.split(","):
        for candidate in (results / f"{stem}{suffix}.json.gz", results / f"{stem}{suffix}.json"):
            if candidate.exists():
                opener = gzip.open if candidate.suffix == ".gz" else open
                with opener(candidate, "rt") as handle:
                    return json.load(handle)
    return None


def spread(values) -> dict | None:
    values = [float(v) for v in values if v is not None]
    if not values:
        return None
    q = np.percentile(values, [0, 5, 25, 50, 75, 95, 100])
    return {"n": len(values), "min": q[0], "p5": q[1], "p25": q[2], "median": q[3],
            "p75": q[4], "p95": q[5], "max": q[6]}


def brief(s: dict | None, digits: int = 3) -> str:
    if not s:
        return "n=0"
    return (f"n={s['n']} median {s['median']:.{digits}f} "
            f"[p5 {s['p5']:.{digits}f}, p95 {s['p95']:.{digits}f}] "
            f"range {s['min']:.{digits}f}..{s['max']:.{digits}f}")


def get(row, *keys, default=None):
    for key in keys:
        if not isinstance(row, dict) or row.get(key) is None:
            return default
        row = row[key]
    return row


def overlap_dice(row):
    """Warped template brain against the scan's intracranial mask."""
    return get(row, "registration", "overlap", "dice",
               default=get(row, "new_criteria_on_old_transform", "overlap_dice"))


def all_regions(summary) -> bool:
    return summary is not None and summary.get("missing_labels") == []


def qc_passed(summary) -> bool:
    return bool(get(summary, "qc", "passed", default=False))


def transform_rows(rows) -> dict:
    with_transform = [r for r in rows if r.get("transform")]
    singular = np.array([r["transform"]["scale_singular_values"] for r in with_transform]
                        ).reshape(-1, 3)
    return {
        "cases_with_transform": len(with_transform),
        "smallest_scale_singular_value": spread(singular[:, 0]),
        "middle_scale_singular_value": spread(singular[:, 1]),
        "largest_scale_singular_value": spread(singular[:, 2]),
        "rotation_degrees": spread(r["transform"].get("rotation_degrees") for r in with_transform),
        "overlap_dice_with_intracranial_mask": spread(overlap_dice(r) for r in with_transform),
        "atlas_vs_predicted_ventricle_dice": spread(
            get(r, "ventricle_alignment_pre_refinement", "dice") for r in with_transform
            if get(r, "ventricle_alignment_pre_refinement", "centroid_distance_mm") is not None),
        "atlas_vs_predicted_ventricle_centroid_distance_mm": spread(
            get(r, "ventricle_alignment_pre_refinement", "centroid_distance_mm")
            for r in with_transform),
        "seconds_register": spread(r.get("seconds_register") for r in with_transform),
        "scale_outside_plausible_range": sum(
            1 for row in singular if row[0] < 2 / 3 or row[2] > 1.5),
        "smallest_singular_value_below_0_8": int(np.sum(singular[:, 0] < 0.8)),
    }


def counts(rows, summary_key: str) -> dict:
    """Case counts for label maps stored under ``summary_key`` of each row."""
    summaries = [r.get(summary_key) for r in rows]
    produced = [s for s in summaries if s is not None and "error" not in s]
    return {
        "cases": len(rows),
        "label_map_produced": len(produced),
        "all_14_regions_present": sum(all_regions(s) for s in produced),
        "localization_qc_passed": sum(qc_passed(s) for s in produced),
    }


def landmark_spread(rows, centroids_lps) -> dict | None:
    """Rio only (one common normalised grid): where each case's transform puts
    the fourteen atlas region centroids in scan space, and how far these are
    from their mean over cases. A precision measure that needs no reference."""
    points, names = [], []
    for row in rows:
        transform = row.get("transform")
        if not transform or min(transform["scale_singular_values"]) < 0.05:
            continue                                  # no transform, or a collapsed one
        matrix = np.asarray(transform["matrix_scan_to_template_lps"], float)
        offset = np.asarray(transform["offset_lps_mm"], float)
        points.append(np.linalg.solve(matrix, (centroids_lps - offset).T).T)
        names.append(row["case_id"])
    if len(points) < 3:
        return None
    points = np.asarray(points)                       # case, landmark, 3
    distance = np.linalg.norm(points - points.mean(axis=0), axis=2)
    return {
        "cases": int(points.shape[0]),
        "rms_distance_from_mean_position_mm": float(np.sqrt(np.mean(distance ** 2))),
        "per_case_mean_distance_mm": spread(distance.mean(axis=1)),
        "largest_case_mean_distance_mm": float(distance.mean(axis=1).max()),
        "cases_with_mean_distance_above_2_mm": {
            name: round(float(value), 2)
            for name, value in zip(names, distance.mean(axis=1)) if value > 2.0},
        "per_case_mean_distance_mm_by_case": {
            name: round(float(value), 3) for name, value in zip(names, distance.mean(axis=1))},
    }


def determinism(reference: dict, other: dict | None) -> dict | None:
    if other is None:
        return None
    by_case = {r["case_id"]: r for r in other["cases"]}
    compared = same_status = same_final = same_pre = same_transform = same_metrics = 0
    with_labels = 0
    different = []
    for row in reference["cases"]:
        twin = by_case.get(row["case_id"])
        if twin is None:
            continue
        compared += 1
        checks = {
            "status": row["status"] == twin["status"]
            and row.get("failure_reason") == twin.get("failure_reason"),
            "transform": row.get("transform_parameters_sha256") == twin.get("transform_parameters_sha256"),
            "pre": get(row, "pre_refinement", "sha256") == get(twin, "pre_refinement", "sha256"),
            "final": get(row, "final", "sha256") == get(twin, "final", "sha256"),
            "metrics": json.dumps(get(row, "registration", "stage_metrics"), sort_keys=True)
            == json.dumps(get(twin, "registration", "stage_metrics"), sort_keys=True),
        }
        same_status += checks["status"]
        same_transform += checks["transform"]
        same_pre += checks["pre"]
        same_final += checks["final"]
        same_metrics += checks["metrics"]
        with_labels += get(row, "final", "sha256") is not None
        if not all(checks.values()):
            different.append({"case_id": row["case_id"],
                              "differs": [key for key, ok in checks.items() if not ok]})
    return {
        "other_run": other["name"], "other_partial": other["partial"],
        "threads_reference": reference["itk_global_default_threads_env"],
        "threads_other": other["itk_global_default_threads_env"],
        "cases_compared": compared, "cases_with_final_labels": with_labels,
        "identical_status_and_reason": same_status,
        "identical_transform_parameters": same_transform,
        "identical_registered_labels_sha256": same_pre,
        "identical_final_labels_sha256": same_final,
        "identical_stage_metrics": same_metrics,
        "cases_that_differ": different,
    }


def failure_line(row) -> dict:
    scan = row.get("scan") or {}
    preparation = get(row, "registration", "preparation", default={})
    return {
        "case_id": row["case_id"], "status": row["status"],
        "reason": row.get("failure_reason"),
        "v0_1_1_status": row.get("v0_1_1_status"),
        "v0_1_1_stored_qc_passed": get(row, "stored_v0_1_1", "qc", "passed"),
        "shape": scan.get("shape"),
        "spacing_mm": [round(float(v), 3) for v in scan.get("spacing_mm", [])],
        "grid_kind": scan.get("grid_kind"),
        "tilt_degrees": round(float(scan.get("slice_plane_tilt_from_axial_degrees") or 0), 1),
        "mask_volume_ml": preparation.get("mask_volume_ml"),
        "mask_extent_mm": preparation.get("mask_extent_mm"),
        "scale_singular_values": [round(v, 3) for v in get(
            row, "transform", "scale_singular_values", default=[])],
        "rotation_degrees": get(row, "transform", "rotation_degrees"),
        "overlap_dice": overlap_dice(row),
        "template_brain_fraction_in_field_of_view": get(
            row, "registration", "overlap", "template_brain_fraction_in_field_of_view"),
    }


def _millilitres(row, voxels) -> float:
    return float(voxels) * float(row["scan"]["voxel_volume_mm3"]) / 1000.0


def _grid_groups(rows):
    yield "all grids", rows
    for kind in sorted({r["scan"]["grid_kind"] for r in rows}):
        yield kind, [r for r in rows if r["scan"]["grid_kind"] == kind]


def refinement_new(rows) -> dict:
    ran = [r for r in rows if r.get("ventricle_refinement")]
    sources = collections.Counter()
    fallback = []
    empty_after = collections.Counter()
    deleted = []
    for row in rows:
        final = row.get("final")
        if not final:
            continue
        used = [name for name, source in final["region_sources"].items() if source == "atlas_fallback"]
        if used:
            fallback.append({"case_id": row["case_id"], "regions": used})
        sources.update(final["region_sources"].values())
        lost = [label for label in VENTRICLES
                if label in final["missing_labels"]
                and label not in get(row, "pre_refinement", "missing_labels", default=[])]
        empty_after.update(label for label in VENTRICLES if label in final["missing_labels"])
        if lost:
            deleted.append({"case_id": row["case_id"], "labels": lost,
                            "reasons": final.get("absent_reasons")})
    key = "ventricle_refinement"
    groups = {}
    for label, members in _grid_groups(ran):
        groups[label] = {
            "cases": len(members),
            "cistern_territory_voxels_reassigned": spread(
                r[key]["cistern_territory_voxels_reassigned"] for r in members),
            "cistern_territory_ml_reassigned": spread(
                _millilitres(r, r[key]["cistern_territory_voxels_reassigned"]) for r in members),
            "fraction_of_patient_ventricle_voxels_in_cistern_territory_reassigned": spread(
                r[key]["cistern_territory_voxels_reassigned"] / r[key]["patient_ventricle_voxels"]
                for r in members),
            "cistern_territory_voxels_kept_beyond_distance": spread(
                r[key]["cistern_territory_voxels_kept_beyond_distance"] for r in members),
            "patient_ventricle_voxels_unassigned_beyond_distance": spread(
                r[key]["unassigned_beyond_distance_voxels"] for r in members),
            "patient_ventricle_ml_unassigned_beyond_distance": spread(
                _millilitres(r, r[key]["unassigned_beyond_distance_voxels"]) for r in members),
            "fraction_of_patient_ventricle_voxels_unassigned": spread(
                r[key]["unassigned_beyond_distance_voxels"] / r[key]["patient_ventricle_voxels"]
                for r in members),
            "cases_with_unassigned_voxels": sum(
                r[key]["unassigned_beyond_distance_voxels"] > 0 for r in members),
            "cases_with_more_than_5_percent_unassigned": sum(
                r[key]["unassigned_beyond_distance_voxels"] > 0.05 * r[key]["patient_ventricle_voxels"]
                for r in members),
        }
    return {
        "cases_with_final_labels": sum(1 for r in rows if r.get("final")),
        "cases_where_refinement_ran": len(ran),
        "maximum_distance_mm": sorted({r[key]["maximum_distance_mm"] for r in ran}),
        "by_grid": groups,
        "region_sources": dict(sources),
        "cases_using_atlas_fallback": fallback,
        "ventricle_labels_empty_in_final": {str(k): v for k, v in sorted(empty_after.items())},
        "ventricle_labels_registered_but_deleted_by_refinement": deleted,
        "most_unassigned": sorted(
            ({"case_id": r["case_id"],
              "fraction_unassigned": r[key]["unassigned_beyond_distance_voxels"] / r[key]["patient_ventricle_voxels"],
              "ml_unassigned": _millilitres(r, r[key]["unassigned_beyond_distance_voxels"]),
              "ventricle_centroid_distance_mm": get(r, "ventricle_alignment_pre_refinement", "centroid_distance_mm"),
              "overlap_dice": overlap_dice(r)} for r in ran),
            key=lambda item: -item["fraction_unassigned"])[:8],
    }


def refinement_old(rows) -> dict:
    done = [r for r in rows if r.get("v0_1_1_localize") and "error" not in r["v0_1_1_localize"]]
    ran = [r for r in done
           if get(r, "ventricle_alignment_pre_refinement", "centroid_distance_mm") is not None]
    sources = collections.Counter()
    for row in done:
        sources.update(row["v0_1_1_localize"]["region_sources"].values())

    def effect(row):
        return row["v0_1_1_localize"]["refinement_effect"]

    def patient(row):
        alignment = row["ventricle_alignment_pre_refinement"]
        return alignment["predicted_ventricle_label3_voxels"] + alignment["predicted_ivh_label2_voxels"]

    groups = {}
    for label, members in _grid_groups(ran):
        groups[label] = {
            "cases": len(members),
            "cistern_territory_voxels_overwritten": spread(
                effect(r)["cistern_territory_voxels_overwritten"] for r in members),
            "cistern_territory_ml_overwritten": spread(
                _millilitres(r, effect(r)["cistern_territory_voxels_overwritten"]) for r in members),
            "fraction_of_patient_ventricle_voxels_in_cistern_territory": spread(
                effect(r)["cistern_territory_voxels_overwritten"] / patient(r) for r in members),
        }
    deleted = [{"case_id": r["case_id"],
                "labels": effect(r)["ventricle_labels_registered_but_absent_after_refinement"]}
               for r in done if effect(r)["ventricle_labels_registered_but_absent_after_refinement"]]
    return {
        "cases_with_final_labels": len(done),
        "cases_where_refinement_ran": len(ran),
        "by_grid": groups,
        "region_sources": dict(sources),
        "cases_using_atlas_fallback": sum(
            "atlas_fallback" in r["v0_1_1_localize"]["region_sources"].values() for r in done),
        "ventricle_label_instances_deleted_by_refinement": sum(len(d["labels"]) for d in deleted),
        "cases_with_a_deleted_ventricle_label": deleted,
        "ventricle_labels_empty_in_final": dict(collections.Counter(
            str(label) for r in done for label in VENTRICLES
            if label in r["v0_1_1_localize"]["missing_labels"])),
        "v0_1_1_localize_errors": [
            {"case_id": r["case_id"], "error": r["v0_1_1_localize"]["error"]}
            for r in rows if r.get("v0_1_1_localize") and "error" in r["v0_1_1_localize"]],
    }


def tilt_relation(rows) -> dict:
    """Header geometry against the scale the registration needed (BHSD)."""
    table = []
    for row in rows:
        if row["status"] != "completed" or not row.get("transform"):
            continue
        scan = row["scan"]
        tilt = float(scan["slice_plane_tilt_from_axial_degrees"])
        singular = row["transform"]["scale_singular_values"]
        table.append({
            "case_id": row["case_id"], "grid_kind": scan["grid_kind"], "tilt_degrees": tilt,
            "slice_spacing_mm": float(scan["slice_spacing_mm"]),
            "slice_spacing_times_cos_tilt_mm": float(scan["slice_spacing_mm"]) * float(np.cos(np.radians(tilt))),
            "smallest": singular[0], "largest": singular[2],
            "ratio_largest_to_smallest": singular[2] / singular[0],
            "shear_model_ratio": float(np.sqrt((1 + np.sin(np.radians(tilt))) / (1 - np.sin(np.radians(tilt))))),
        })
    groups = {}
    for label, low, high in (("tilt 0", -1, 0.5), ("tilt 0.5-10", 0.5, 10), ("tilt 10-20", 10, 20),
                             ("tilt 20-25", 20, 25), ("tilt >25", 25, 91)):
        members = [t for t in table if low < t["tilt_degrees"] <= high]
        if not members:
            continue
        groups[label] = {
            "cases": len(members),
            "smallest_singular_value": spread(t["smallest"] for t in members),
            "largest_singular_value": spread(t["largest"] for t in members),
            "ratio_largest_to_smallest": spread(t["ratio_largest_to_smallest"] for t in members),
            "shear_model_ratio": spread(t["shear_model_ratio"] for t in members),
            "slice_spacing_times_cos_tilt_mm": spread(t["slice_spacing_times_cos_tilt_mm"] for t in members),
        }
    tilted = [t for t in table if t["tilt_degrees"] > 0.5]
    correlation = None
    if len(tilted) > 3:
        correlation = float(np.corrcoef([t["shear_model_ratio"] for t in tilted],
                                        [t["ratio_largest_to_smallest"] for t in tilted])[0, 1])
    return {"groups": groups, "tilted_cases": len(tilted),
            "pearson_r_measured_ratio_vs_shear_model_ratio": correlation, "cases": table}


def cistern_breakdown(rows) -> dict | None:
    """Which cistern territories the refinement overwrote (rerun rows only)."""
    done = [r for r in rows if r.get("refinement_effect") and r.get("ventricle_refinement")]
    if not done:
        return None
    names = {1: "interhemispheric_fissure", 2: "left_lateral_sylvian_fissure",
             3: "right_lateral_sylvian_fissure", 4: "left_basal_sylvian_fissure",
             5: "right_basal_sylvian_fissure", 6: "left_suprasellar_cistern",
             7: "right_suprasellar_cistern", 8: "left_ambient_cistern",
             9: "right_ambient_cistern", 10: "quadrigeminal_cistern"}
    out = {"cases": len(done)}
    total = sum(r["refinement_effect"]["cistern_territory_voxels_overwritten"] for r in done)
    for label, name in names.items():
        taken = [r["refinement_effect"]["cistern_territory_voxels_overwritten_per_cistern_label"][str(label)]
                 for r in done]
        registered = [r["refinement_effect"]["registered_voxels_per_cistern_label"][str(label)] for r in done]
        out[name] = {
            "share_of_all_overwritten_voxels": sum(taken) / total if total else None,
            "fraction_of_this_territory_overwritten": spread(
                t / n for t, n in zip(taken, registered) if n),
            "cases_losing_more_than_half_of_this_territory": sum(
                t > 0.5 * n for t, n in zip(taken, registered) if n),
        }
    return out


def csf_evidence(rows) -> dict | None:
    """Do the registered lateral ventricles lie on CSF-like voxels of the scan?"""
    done = [r["ventricle_csf_evidence"] for r in rows
            if get(r, "ventricle_csf_evidence", "brain_minus_ventricle_clipped_hu") is not None]
    if not done:
        return None
    return {
        "cases": len(done),
        "brain_minus_ventricle_clipped_hu": spread(e["brain_minus_ventricle_clipped_hu"] for e in done),
        "csf_like_fraction_lateral_ventricles": spread(e["csf_like_fraction_lateral_ventricles"] for e in done),
        "csf_like_fraction_brain": spread(e["csf_like_fraction_brain"] for e in done),
    }


def csf_paired(old_rows, new_rows, keep=lambda old, new: True) -> dict | None:
    by_case = {r["case_id"]: r for r in old_rows}
    pairs = []
    for row in new_rows:
        twin = by_case.get(row["case_id"])
        a = get(twin, "ventricle_csf_evidence", "brain_minus_ventricle_clipped_hu")
        b = get(row, "ventricle_csf_evidence", "brain_minus_ventricle_clipped_hu")
        fa = get(twin, "ventricle_csf_evidence", "csf_like_fraction_lateral_ventricles")
        fb = get(row, "ventricle_csf_evidence", "csf_like_fraction_lateral_ventricles")
        if None in (a, b, fa, fb) or not keep(twin, row):
            continue
        pairs.append((row["case_id"], a, b, fa, fb))
    if not pairs:
        return None
    a, b, fa, fb = (np.array([p[i] for p in pairs]) for i in (1, 2, 3, 4))
    worse = sorted(((p[0], round(p[1], 2), round(p[2], 2)) for p in pairs if p[2] < p[1] - 1.0),
                   key=lambda item: item[2] - item[1])
    return {
        "pairs": len(pairs),
        "contrast_hu_old_median": float(np.median(a)), "contrast_hu_new_median": float(np.median(b)),
        "contrast_new_higher": int(np.sum(b > a)), "contrast_old_higher": int(np.sum(a > b)),
        "contrast_difference_new_minus_old": spread(b - a),
        "csf_like_fraction_old_median": float(np.median(fa)),
        "csf_like_fraction_new_median": float(np.median(fb)),
        "csf_like_fraction_new_higher": int(np.sum(fb > fa)),
        "csf_like_fraction_old_higher": int(np.sum(fa > fb)),
        "cases_where_new_contrast_is_lower_by_more_than_1_hu (case, old, new)": worse,
    }


def previous_failures(previous: dict | None, rows) -> list | None:
    """What became of the cases an earlier development run did not complete."""
    if previous is None:
        return None
    now = {r["case_id"]: r for r in rows}
    table = []
    for row in previous["cases"]:
        if row["status"] == "completed":
            continue
        current = now.get(row["case_id"], {})
        table.append({
            "case_id": row["case_id"],
            "earlier_reason": (row.get("failure_reason") or "").replace(
                "registration rejected as anatomically implausible: ", "")[:260],
            "earlier_overlap_dice": overlap_dice(row),
            "now_status": current.get("status"),
            "now_overlap_dice": overlap_dice(current),
            "now_scale_singular_values": [round(v, 3) for v in get(
                current, "transform", "scale_singular_values", default=[])],
            "now_reason": (current.get("failure_reason") or "").replace(
                "registration rejected as anatomically implausible: ", "")[:260],
            "slice_spacing_mm": get(current, "scan", "slice_spacing_mm"),
            "slices": get(current, "scan", "shape", default=[None] * 3)[2],
            "tilt_degrees": get(current, "scan", "slice_plane_tilt_from_axial_degrees"),
            "now_ventricle_centroid_distance_mm": get(
                current, "ventricle_alignment_pre_refinement", "centroid_distance_mm"),
            "earlier_ventricle_centroid_distance_mm": get(
                row, "ventricle_alignment_pre_refinement", "centroid_distance_mm"),
        })
    return table


def summarise(results: Path, cohort: str, args, centroids_lps) -> dict:
    suffix = args.suffix
    new = load(results, f"{cohort}-new-t4", suffix)
    if new is None:
        return {"error": f"no result file {cohort}-new-t4{suffix}"}
    old = load(results, f"{cohort}-old-t4", args.old_suffix)
    rows = new["cases"]
    hounsfield = [r for r in rows if r["case_id"] not in NOT_HOUNSFIELD]
    out: dict = {
        "run": {key: new[key] for key in ("name", "source_tag", "localization_sha256", "partial",
                                           "denominator", "itk_global_default_threads_env",
                                           "simpleitk", "atlas_files", "settings")},
        "not_hounsfield_units": [
            {"case_id": r["case_id"], "status": r["status"],
             "scan_intensity_min_max": r.get("scan_intensity_min_max"),
             "overlap_dice": overlap_dice(r)} for r in rows if r["case_id"] in NOT_HOUNSFIELD],
        "header_conflict_loaded_with_qform": [
            {"case_id": r["case_id"], "status": r["status"], "has_prediction": r.get("has_prediction"),
             "overlap_dice": overlap_dice(r),
             "all_14_regions": all_regions(r.get("final"))}
            for r in rows if r.get("header_policy") == "qform"],
        "new": {
            "status": dict(collections.Counter(r["status"] for r in hounsfield)),
            "counts": counts(hounsfield, "final"),
            "accepted_transforms": transform_rows([r for r in hounsfield if r["status"] == "completed"]),
            "all_transforms": transform_rows(hounsfield),
            "accepted_overlap_dice_below_0_8": sum(
                1 for r in hounsfield if r["status"] == "completed" and (overlap_dice(r) or 1) < 0.8),
            "all_overlap_dice_between_0_7_and_0_8": [
                {"case_id": r["case_id"], "status": r["status"], "dice": overlap_dice(r)}
                for r in hounsfield if 0.7 <= (overlap_dice(r) or 0) < 0.8],
            "seconds_localize": spread(r.get("seconds_localize") for r in hounsfield),
            "selected_pitch_start_degrees": dict(collections.Counter(
                str(get(r, "registration", "initialisation", "selected_pitch_degrees"))
                for r in hounsfield)),
            "ventricle_refinement": refinement_new(hounsfield),
        },
        "stored_v0_1_1": {
            "status": dict(collections.Counter(str(r.get("v0_1_1_status")) for r in hounsfield)),
            "counts": counts(hounsfield, "stored_v0_1_1"),
        },
        "failures": [failure_line(r) for r in rows if r["status"] != "completed"],
        "completed_but_incomplete": [
            {"case_id": r["case_id"], "missing_labels": r["final"]["missing_labels"],
             "qc_failed_checks": r["final"]["qc"]["failed_checks"],
             "absent_reasons": r["final"].get("absent_reasons"),
             "fov_coverage_of_missing": {
                 name: value for name, value in r["final"]["fov_coverage"].items()
                 if name in (r["final"].get("absent_reasons") or {})},
             "has_prediction": r.get("has_prediction"),
             "v0_1_1_stored_missing": get(r, "stored_v0_1_1", "missing_labels"),
             "shape": r["scan"]["shape"],
             "template_brain_fraction_in_field_of_view": get(
                 r, "registration", "overlap", "template_brain_fraction_in_field_of_view")}
            for r in rows if r["status"] == "completed"
            and (r["final"]["missing_labels"] or not r["final"]["qc"]["passed"])],
    }
    # Regressions against the stored v0.1.1 result of the same case.
    regressions = []
    for row in hounsfield:
        stored = row.get("stored_v0_1_1")
        if not stored:
            continue
        final = row.get("final")
        worse = []
        if final is None:
            worse.append(f"v0.1.1 produced labels, new run {row['status']}")
        else:
            if qc_passed(stored) and not qc_passed(final):
                worse.append("localization_qc passed in v0.1.1, fails now")
            lost = sorted(set(final["missing_labels"]) - set(stored["missing_labels"]))
            if lost:
                worse.append(f"regions present in v0.1.1 and absent now: {lost}")
        if worse:
            regressions.append({"case_id": row["case_id"], "what": worse,
                                "stored_missing": stored["missing_labels"],
                                "new_missing": get(final, "missing_labels"),
                                "reason": row.get("failure_reason")})
    out["regressions_against_stored_v0_1_1"] = regressions
    gained = [r["case_id"] for r in hounsfield
              if all_regions(r.get("final")) and qc_passed(r.get("final"))
              and not (all_regions(r.get("stored_v0_1_1")) and qc_passed(r.get("stored_v0_1_1")))]
    out["cases_passing_now_that_did_not_pass_in_stored_v0_1_1"] = len(gained)

    # Agreement with the stored v0.1.1 labels where v0.1.1 passed its QC.
    passing_before = [r for r in hounsfield if qc_passed(r.get("stored_v0_1_1"))
                      and all_regions(r.get("stored_v0_1_1"))]
    agreement_keys = ("voxel_agreement", "agreement_on_labelled_voxels", "foreground_dice",
                      "mean_label_dice", "mean_cistern_label_dice_1to10",
                      "mean_label_centroid_shift_mm", "max_label_centroid_shift_mm")
    out["new_vs_stored_v0_1_1_on_previously_passing"] = {
        "cases": len(passing_before),
        "with_new_labels": sum(1 for r in passing_before if r.get("final_vs_stored_v0_1_1")),
        **{key: spread(get(r, "final_vs_stored_v0_1_1", key) for r in passing_before)
           for key in agreement_keys},
        "largest_centroid_shifts": sorted(
            ({"case_id": r["case_id"],
              "max_label_centroid_shift_mm": get(r, "final_vs_stored_v0_1_1", "max_label_centroid_shift_mm"),
              "mean_label_dice": get(r, "final_vs_stored_v0_1_1", "mean_label_dice"),
              "new_overlap_dice": overlap_dice(r),
              "new_brain_dice": r.get("warped_template_brain_vs_scan_nonzero_dice")}
             for r in passing_before if r.get("final_vs_stored_v0_1_1")),
            key=lambda item: -(item["max_label_centroid_shift_mm"] or 0))[:8],
    }
    if cohort == "rio":
        new_spread = landmark_spread([r for r in rows if r["status"] == "completed"], centroids_lps)
        by_case = (new_spread or {}).get("per_case_mean_distance_mm_by_case", {})
        for item in out["new_vs_stored_v0_1_1_on_previously_passing"]["largest_centroid_shifts"]:
            item["new_landmarks_mean_distance_from_cohort_mean_mm"] = by_case.get(item["case_id"])
        shifts = [(get(r, "final_vs_stored_v0_1_1", "mean_label_centroid_shift_mm"), by_case.get(r["case_id"]))
                  for r in passing_before]
        shifts = [(a, b) for a, b in shifts if a is not None and b is not None]
        out["new_vs_stored_v0_1_1_on_previously_passing"]["cases_with_mean_label_shift_above_5_mm"] = {
            "cases": sum(a > 5 for a, b in shifts),
            "their_new_landmark_distance_from_cohort_mean_mm": spread(b for a, b in shifts if a > 5),
        }
        out["new"]["warped_template_brain_vs_stripped_scan_dice"] = spread(
            r.get("warped_template_brain_vs_scan_nonzero_dice") for r in rows)
        out["new"]["landmark_spread"] = landmark_spread(
            [r for r in rows if r["status"] == "completed"], centroids_lps)
    if cohort == "bhsd":
        out["new"]["header_tilt_vs_scale"] = tilt_relation(hounsfield)

    if old is not None:
        old_rows = [r for r in old["cases"] if r["case_id"] not in NOT_HOUNSFIELD]
        by_case = {r["case_id"]: r for r in old_rows}
        plausible = [get(r, "new_criteria_on_old_transform", "plausibility", "passed") for r in old_rows]
        out["old_replay"] = {
            "run": {key: old[key] for key in ("name", "source_tag", "localization_sha256", "partial",
                                               "denominator", "itk_global_default_threads_env")},
            "status_with_current_localize": dict(collections.Counter(r["status"] for r in old_rows)),
            "counts_v0_1_1_localize": counts(old_rows, "v0_1_1_localize"),
            "v0_1_1_transform_plausible_by_new_criteria": sum(1 for p in plausible if p),
            "v0_1_1_transform_implausible_by_new_criteria": sum(1 for p in plausible if p is False),
            "transforms": transform_rows(old_rows),
            "ventricle_refinement": refinement_old(old_rows),
            "replay_vs_stored_v0_1_1_on_previously_passing": {
                key: spread(get(by_case.get(r["case_id"]), "final_vs_stored_v0_1_1", key)
                            for r in passing_before) for key in agreement_keys},
        }
        if cohort == "rio":
            out["old_replay"]["warped_template_brain_vs_stripped_scan_dice"] = spread(
                r.get("warped_template_brain_vs_scan_nonzero_dice") for r in old_rows)
            out["old_replay"]["landmark_spread"] = landmark_spread(old_rows, centroids_lps)
            out["old_replay"]["landmark_spread_cases_plausible_by_new_criteria"] = landmark_spread(
                [r for r in old_rows
                 if get(r, "new_criteria_on_old_transform", "plausibility", "passed")], centroids_lps)
        # Paired comparison on the cases both runs registered.
        paired = [(by_case[r["case_id"]], r) for r in hounsfield
                  if r["case_id"] in by_case and r.get("transform") and by_case[r["case_id"]].get("transform")]
        def paired_difference(function):
            values = [(function(a), function(b)) for a, b in paired]
            values = [(a, b) for a, b in values if a is not None and b is not None]
            if not values:
                return None
            a, b = np.array(values).T
            return {"pairs": len(values), "old_median": float(np.median(a)),
                    "new_median": float(np.median(b)),
                    "new_better": int(np.sum(b > a)), "old_better": int(np.sum(a > b))}
        out["paired_old_vs_new"] = {
            "overlap_dice_with_intracranial_mask (higher is better)": paired_difference(overlap_dice),
            "atlas_vs_predicted_ventricle_dice (higher is better)": paired_difference(
                lambda r: get(r, "ventricle_alignment_pre_refinement", "dice")
                if get(r, "ventricle_alignment_pre_refinement", "centroid_distance_mm") is not None else None),
            "ventricle_centroid_distance_mm (negated: higher is better)": paired_difference(
                lambda r: -get(r, "ventricle_alignment_pre_refinement", "centroid_distance_mm")
                if get(r, "ventricle_alignment_pre_refinement", "centroid_distance_mm") is not None else None),
        }
    repeat = load(results, f"{cohort}-new-t4b", args.rerun_suffix)
    out["determinism"] = {
        "repeat_run_same_threads": determinism(new, repeat),
        "one_thread": determinism(new, load(results, f"{cohort}-new-t1", args.rerun_suffix)),
        "two_threads": determinism(new, load(results, f"{cohort}-new-t2", args.rerun_suffix)),
    }
    for rerun in (repeat, load(results, f"{cohort}-new-t1", args.rerun_suffix)):
        if rerun is not None and out["new"].get("cistern_territories_overwritten") is None:
            out["new"]["cistern_territories_overwritten"] = cistern_breakdown(
                [r for r in rerun["cases"] if r["case_id"] not in NOT_HOUNSFIELD])
    if old is not None:
        out["old_replay"]["cistern_territories_overwritten_current_refinement"] = cistern_breakdown(
            [r for r in old["cases"] if r["case_id"] not in NOT_HOUNSFIELD])
    evidence_run = repeat or load(results, f"{cohort}-new-t1", args.rerun_suffix)
    if evidence_run is not None:
        evidence_rows = [r for r in evidence_run["cases"] if r["case_id"] not in NOT_HOUNSFIELD]
        out["new"]["ventricle_csf_evidence"] = {
            "from_run": evidence_run["name"],
            "accepted": csf_evidence([r for r in evidence_rows if r["status"] == "completed"]),
        }
        if old is not None:
            old_rows = [r for r in old["cases"] if r["case_id"] not in NOT_HOUNSFIELD]
            out["old_replay"]["ventricle_csf_evidence"] = csf_evidence(old_rows)
            accepted = [r for r in evidence_rows if r["status"] == "completed"]
            out["paired_old_vs_new"]["ventricle_csf_evidence_all_accepted_now"] = csf_paired(old_rows, accepted)
            out["paired_old_vs_new"]["ventricle_csf_evidence_where_v0_1_1_passed_qc"] = csf_paired(
                old_rows, accepted,
                lambda twin, row: qc_passed(row.get("stored_v0_1_1")) and all_regions(row.get("stored_v0_1_1")))
    # Accepted cases with the weakest independent evidence, for transparency.
    evidence_by_case = {r["case_id"]: r for r in (evidence_run or {}).get("cases", [])}
    old_by_case = {r["case_id"]: r for r in (old or {}).get("cases", [])}
    watch = []
    for row in hounsfield:
        if row["status"] != "completed":
            continue
        twin = evidence_by_case.get(row["case_id"], {})
        contrast = get(twin, "ventricle_csf_evidence", "brain_minus_ventricle_clipped_hu")
        distance = get(row, "ventricle_alignment_pre_refinement", "centroid_distance_mm")
        flags = []
        if overlap_dice(row) < 0.9:
            flags.append("overlap Dice below 0.9")
        if contrast is not None and contrast < 5.0:
            flags.append("registered lateral ventricles not darker than brain by 5 HU")
        if distance is not None and distance > 15.0:
            flags.append("atlas and predicted ventricle centroids more than 15 mm apart")
        if not flags:
            continue
        alignment = row.get("ventricle_alignment_pre_refinement") or {}
        millilitre = row["scan"]["voxel_volume_mm3"] / 1000.0
        watch.append({
            "case_id": row["case_id"], "flags": flags, "overlap_dice": overlap_dice(row),
            "csf_contrast_hu": contrast,
            "csf_contrast_hu_v0_1_1_transform": get(
                old_by_case.get(row["case_id"]), "ventricle_csf_evidence", "brain_minus_ventricle_clipped_hu"),
            "csf_like_fraction_lateral_ventricles": get(
                twin, "ventricle_csf_evidence", "csf_like_fraction_lateral_ventricles"),
            "ventricle_centroid_distance_mm": distance,
            "ventricle_dice": alignment.get("dice"),
            "predicted_ventricle_ml": (alignment.get("predicted_ventricle_label3_voxels") or 0) * millilitre,
            "predicted_ivh_ml": (alignment.get("predicted_ivh_label2_voxels") or 0) * millilitre,
            "template_brain_fraction_in_field_of_view": get(
                row, "registration", "overlap", "template_brain_fraction_in_field_of_view"),
            "mask_volume_ml": get(row, "registration", "preparation", "mask_volume_ml"),
            "scale_singular_values": [round(v, 3) for v in row["transform"]["scale_singular_values"]],
        })
    out["accepted_cases_with_weakest_independent_evidence"] = watch
    out["earlier_development_run_failures"] = previous_failures(
        load(results, f"{cohort}-new-t4", args.previous_suffix), rows)
    return out


def plain(value):
    if isinstance(value, dict):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    return value


def report(summary: dict) -> str:
    lines = []
    for cohort in COHORTS:
        s = summary["cohorts"].get(cohort)
        if not s or "error" in s:
            lines.append(f"## {cohort}: {s}")
            continue
        run = s["run"]
        lines.append(f"## {cohort}: {run['name']} tag {run['source_tag']} sha {run['localization_sha256'][:16]} "
                     f"partial={run['partial']} n={run['denominator']}")
        lines.append(f"not HU: {s['not_hounsfield_units']}")
        lines.append(f"header conflict (qform): {s['header_conflict_loaded_with_qform']}")
        lines.append(f"stored v0.1.1 status {s['stored_v0_1_1']['status']} counts {s['stored_v0_1_1']['counts']}")
        if "old_replay" in s:
            o = s["old_replay"]
            lines.append(f"old replay: v0.1.1 localize counts {o['counts_v0_1_1_localize']}; "
                         f"plausible by new criteria {o['v0_1_1_transform_plausible_by_new_criteria']}, "
                         f"implausible {o['v0_1_1_transform_implausible_by_new_criteria']}")
        lines.append(f"new: status {s['new']['status']} counts {s['new']['counts']}")
        for label, block in (("old replay", get(s, "old_replay", "transforms")),
                             ("new accepted", s["new"]["accepted_transforms"]),
                             ("new all", s["new"]["all_transforms"])):
            if not block:
                continue
            lines.append(f"  [{label}] transforms {block['cases_with_transform']}; scale outside [2/3, 1.5]: "
                         f"{block['scale_outside_plausible_range']}; smallest sv < 0.8: "
                         f"{block['smallest_singular_value_below_0_8']}")
            for key in ("smallest_scale_singular_value", "middle_scale_singular_value",
                        "largest_scale_singular_value", "rotation_degrees",
                        "overlap_dice_with_intracranial_mask", "atlas_vs_predicted_ventricle_dice",
                        "atlas_vs_predicted_ventricle_centroid_distance_mm", "seconds_register"):
                lines.append(f"    {key}: {brief(block[key])}")
        lines.append(f"  new seconds_localize: {brief(s['new']['seconds_localize'], 1)}")
        lines.append(f"  pitch starts selected: {s['new']['selected_pitch_start_degrees']}")
        lines.append(f"  accepted with dice < 0.8: {s['new']['accepted_overlap_dice_below_0_8']}; "
                     f"dice in [0.7, 0.8): {s['new']['all_overlap_dice_between_0_7_and_0_8']}")
        if "paired_old_vs_new" in s:
            for key, value in s["paired_old_vs_new"].items():
                lines.append(f"  paired {key}: {value}")
        if cohort == "rio":
            lines.append(f"  brain dice new: {brief(s['new']['warped_template_brain_vs_stripped_scan_dice'])}")
            lines.append("  landmark spread new: " + json.dumps(plain(
                {k: v for k, v in s['new']['landmark_spread'].items() if k != 'per_case_mean_distance_mm_by_case'})))
            if "old_replay" in s:
                o = s["old_replay"]
                lines.append(f"  brain dice old: {brief(o['warped_template_brain_vs_stripped_scan_dice'])}")
                for label, key in (("old", "landmark_spread"),
                                   ("old (plausible only)", "landmark_spread_cases_plausible_by_new_criteria")):
                    lines.append(f"  landmark spread {label}: " + json.dumps(plain(
                        {k: v for k, v in (o[key] or {}).items() if k != 'per_case_mean_distance_mm_by_case'})))
        a = s["new_vs_stored_v0_1_1_on_previously_passing"]
        lines.append(f"  new vs stored v0.1.1 on previously passing: cases {a['cases']}, with new labels {a['with_new_labels']}")
        for key in ("voxel_agreement", "agreement_on_labelled_voxels", "foreground_dice", "mean_label_dice",
                    "mean_label_centroid_shift_mm", "max_label_centroid_shift_mm"):
            line = f"    {key}: new {brief(a[key])}"
            if "old_replay" in s:
                line += f" | old replay {brief(s['old_replay']['replay_vs_stored_v0_1_1_on_previously_passing'][key])}"
            lines.append(line)
        lines.append(f"    largest shifts: {json.dumps(plain(a['largest_centroid_shifts']))[:2600]}")
        if "cases_with_mean_label_shift_above_5_mm" in a:
            lines.append(f"    mean label shift > 5 mm: {json.dumps(plain(a['cases_with_mean_label_shift_above_5_mm']))}")
        for label, r in (("new", s["new"]["ventricle_refinement"]),
                         ("old", get(s, "old_replay", "ventricle_refinement"))):
            if not r:
                continue
            lines.append(f"  refinement {label}: " + json.dumps(plain(
                {k: v for k, v in r.items() if k != "by_grid"}))[:2500])
            for grid, group in r["by_grid"].items():
                lines.append(f"    [{grid}] cases {group['cases']}")
                for key, value in group.items():
                    if isinstance(value, dict):
                        lines.append(f"      {key}: {brief(value, 3 if 'fraction' in key or '_ml_' in key else 0)}")
                    elif key != "cases":
                        lines.append(f"      {key}: {value}")
        if cohort == "bhsd":
            t = s["new"]["header_tilt_vs_scale"]
            lines.append(f"  tilt relation: tilted {t['tilted_cases']} r={t['pearson_r_measured_ratio_vs_shear_model_ratio']}")
            for label, group in t["groups"].items():
                lines.append(f"    {label}: n={group['cases']} smallest {brief(group['smallest_singular_value'])}; "
                             f"largest {brief(group['largest_singular_value'])}; ratio {brief(group['ratio_largest_to_smallest'])}; "
                             f"model ratio {brief(group['shear_model_ratio'])}; spacing*cos {brief(group['slice_spacing_times_cos_tilt_mm'])}")
        lines.append(f"  regressions vs stored v0.1.1: {json.dumps(plain(s['regressions_against_stored_v0_1_1']))[:3000]}")
        lines.append(f"  passing now, not in stored v0.1.1: {s['cases_passing_now_that_did_not_pass_in_stored_v0_1_1']}")
        if s["new"].get("ventricle_csf_evidence"):
            lines.append(f"  CSF evidence new ({s['new']['ventricle_csf_evidence']['from_run']}): "
                         + json.dumps(plain({k: (brief(v) if isinstance(v, dict) else v) for k, v in
                                             (s['new']['ventricle_csf_evidence']['accepted'] or {}).items()})))
            if get(s, "old_replay", "ventricle_csf_evidence"):
                lines.append("  CSF evidence old: " + json.dumps(plain(
                    {k: (brief(v) if isinstance(v, dict) else v)
                     for k, v in s["old_replay"]["ventricle_csf_evidence"].items()})))
        if s["new"].get("cistern_territories_overwritten"):
            lines.append("  cistern territories overwritten (new): " + json.dumps(plain(
                {k: (v if not isinstance(v, dict) else {
                    "share": round(v["share_of_all_overwritten_voxels"] or 0, 3),
                    "median_fraction_of_territory": round(v["fraction_of_this_territory_overwritten"]["median"], 3),
                    "p95": round(v["fraction_of_this_territory_overwritten"]["p95"], 3),
                    "cases_over_half": v["cases_losing_more_than_half_of_this_territory"]})
                 for k, v in s["new"]["cistern_territories_overwritten"].items()})))
        if s.get("earlier_development_run_failures"):
            lines.append(f"  earlier development run failures ({len(s['earlier_development_run_failures'])}):")
            for item in s["earlier_development_run_failures"]:
                lines.append("    " + json.dumps(plain(item))[:1100])
        watch = s["accepted_cases_with_weakest_independent_evidence"]
        lines.append(f"  accepted with weakest independent evidence ({len(watch)}):")
        for item in watch:
            lines.append("    " + json.dumps(plain({k: (round(v, 3) if isinstance(v, float) else v)
                                                   for k, v in item.items()})))
        lines.append(f"  failures ({len(s['failures'])}):")
        for item in s["failures"]:
            lines.append("    " + json.dumps(plain(item))[:900])
        lines.append(f"  completed but incomplete ({len(s['completed_but_incomplete'])}):")
        for item in s["completed_but_incomplete"]:
            lines.append("    " + json.dumps(plain(item))[:700])
        for label, d in s["determinism"].items():
            if d:
                lines.append(f"  determinism {label}: " + json.dumps(plain(d))[:900])
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--closure", type=Path,
                        default=Path(".research-cache/closure-diagnostics-20261203/q5_q6_bhsd_registration.json"))
    parser.add_argument("--suffix", default="-dev3")
    parser.add_argument("--old-suffix", default="-dev3q",
                        help="suffixes of the v0.1.1 replay runs, first existing wins")
    parser.add_argument("--rerun-suffix", default="-dev3q",
                        help="suffixes of the determinism reruns (t4b, t1)")
    parser.add_argument("--previous-suffix", default=",",
                        help="suffix of the earlier development run (default: none, i.e. dev1)")
    parser.add_argument("--localization", type=Path, default=Path("src/autohijdra/anatomy/localization.py"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    atlas_labels = json.loads(args.closure.read_text())["atlas"]["labels"]
    centroids_ras = np.array([atlas_labels[str(label)]["ras_centroid_mm"] for label in range(1, 15)])
    centroids_lps = centroids_ras * np.array([-1.0, -1.0, 1.0])
    working_tree = hashlib.sha256(args.localization.read_bytes()).hexdigest()
    summary = {
        "working_tree_localization_sha256": working_tree,
        "cohorts": {cohort: summarise(args.results, cohort, args, centroids_lps)
                    for cohort in COHORTS},
    }
    summary["all_runs_used_the_working_tree_localization"] = all(
        get(block, "run", "localization_sha256") == working_tree
        and get(block, "old_replay", "run", "localization_sha256", default=working_tree) == working_tree
        for block in summary["cohorts"].values())
    args.out.write_text(json.dumps(plain(summary), indent=1))
    print(f"working tree localization.py sha256 {working_tree}; "
          f"all runs used it: {summary['all_runs_used_the_working_tree_localization']}")
    print(report(summary))


if __name__ == "__main__":
    main()
