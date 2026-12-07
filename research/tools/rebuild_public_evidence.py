"""Publish and independently rebuild pixel-free historical closure evidence.

``export`` reads canonical private inputs; ``rebuild`` needs only the published
closure directory. Normalized bytes have their own hashes: original worker
hashes are retained as provenance, never asserted to hash normalized bytes.
No inference, patient images, model weights or infrastructure are published.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import re
from types import SimpleNamespace
import zipfile

from research.tools import build_v2_evidence as v2
from research.tools import compare_public_evaluations as compare
from research.tools.build_technical_evidence import (
    checked_file, json_bytes, private_identifiers, redact_document_text,
    refuse_private_identifiers, safe_relative_name,
)

DIRECTORY = "research/reproducibility/closure-v021"
MEMBERS = frozenset({
    "inputs.json", "provenance.json", "frozen_source_maps.json",
    "source_verification.json", "rebuilt_summary.json", "rebuilt_transitions.json",
    "registration_inputs.json", "registration_summary.json",
    "registration_summarizer.py", "frozen_model_registry.json", "README.md",
})
SOURCE_MAP_ROLES = (
    "bhsd-evaluation", "seg-cq500-evaluation", "rio-downstream", "rio-estimates",
)
UPSTREAM_ROLES = {
    "swin-scoring-20261005/cohort.json": "upstream_cohort",
    "swin-replication-v1/run_spec.json": "upstream_prediction_specification",
    "swin-replication-v1/records.json": "upstream_prediction_records",
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_json(path: Path):
    if path.is_symlink():
        raise ValueError("symlink inputs are not permitted")
    return json.loads(path.read_bytes())


def normalize(value, run_directory: str = ""):
    """Retain measurements and public case IDs; normalize paths, not numbers."""
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            normalized_key = normalize(str(key), run_directory)
            if normalized_key in result:
                raise ValueError("normalization key collision")
            result[normalized_key] = normalize(item, run_directory)
        return result
    if isinstance(value, list):
        return [normalize(item, run_directory) for item in value]
    if isinstance(value, str):
        if run_directory:
            value = value.replace(run_directory.rstrip("/") + "/", "<run>/")
        value = value.replace(v2.WORKER_MOUNT, "<worker>/")
        return redact_document_text(value)
    v2.require_public_text(value)
    return value


def frozen_map(value: dict) -> dict:
    """Only the exact frozen anchor can become a repository source path."""
    source, upstream = {}, {}
    for original, sha in value.items():
        if not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise ValueError("invalid frozen source digest")
        if "/source-frozen2/" in original:
            if original.count("/source-frozen2/") != 1:
                raise ValueError("ambiguous frozen anchor")
            name = safe_relative_name(original.split("/source-frozen2/", 1)[1])
            if not (name.startswith("src/autohijdra/") and name.endswith(".py")
                    or name == "src/autohijdra/resources/models.json"
                    or name.startswith("research/tools/") and name.endswith(".py")):
                raise ValueError("non-source frozen member")
            if name.casefold() in {item.casefold() for item in source}:
                raise ValueError("frozen source collision")
            source[name] = sha
        else:
            role = next((role for suffix, role in UPSTREAM_ROLES.items()
                         if original.endswith("/" + suffix)), None)
            if role is None or role in upstream:
                raise ValueError("unknown or duplicate upstream source input")
            upstream[role] = {"original_sha256": sha, "public_input_available": False}
    return {"repository_files": dict(sorted(source.items())),
            "nonpublic_upstream_inputs": dict(sorted(upstream.items()))}


def verify_source(maps: dict, release_source: Path, frozen_registry: bytes | None = None) -> dict:
    """Compare frozen hashes against an extracted public v0.2.0 checkout.

    For the registry, verify the original serialization or reconstruct an
    encoding whose digest matches the frozen digest, then compare parsed JSON.
    Neither route invents byte identity with the public reserialization.
    """
    cohorts = {}
    for cohort, mapping in maps.items():
        rows = {}
        for name, expected in mapping["repository_files"].items():
            data = checked_file(release_source, name).read_bytes()
            actual = digest(data)
            row = {"frozen_sha256": expected, "public_v020_sha256": actual,
                   "comparison": "byte_identical" if actual == expected else "different"}
            if actual != expected and name == "src/autohijdra/resources/models.json":
                parsed = json.loads(data)
                if (frozen_registry is not None and digest(frozen_registry) == expected
                        and json.loads(frozen_registry) == parsed):
                    row["comparison"] = "parsed_json_equal_original_frozen_registry"
                    row["parsed_sha256"] = digest(json_bytes(parsed))
                # json.dump worker encodings: no arbitrary source substitution.
                matched = False
                for indent in (None, 1, 2, 4):
                    for sort_keys in (False, True):
                        for separators in (None, (",", ":")):
                            for newline in ("", "\n"):
                                encoded = (json.dumps(parsed, indent=indent, sort_keys=sort_keys,
                                                      separators=separators) + newline).encode()
                                if digest(encoded) == expected:
                                    matched = True
                if matched:
                    row["comparison"] = "parsed_json_equal_reconstructed_frozen_serialization"
                    row["parsed_sha256"] = digest(json_bytes(parsed))
            rows[name] = row
        cohorts[cohort] = {"files": rows,
                           "nonpublic_upstream_inputs": mapping["nonpublic_upstream_inputs"]}
    passed = all(row["comparison"] != "different"
                 for cohort in cohorts.values() for row in cohort["files"].values())
    return {"release_compared": "v0.2.0", "processing_source_verified": passed,
            "cohorts": cohorts, "does_not_verify_nonpublic_upstream_inputs": True}


def archive_jsons(path: Path, names: list[str]) -> tuple[dict, dict]:
    """Read only positively selected JSON, without extracting any archive."""
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        if len(infos) != len({i.filename.casefold() for i in infos}):
            raise ValueError("duplicate archive members")
        for info in infos:
            safe_relative_name(info.filename)
            mode = (info.external_attr >> 16) & 0o170000
            if info.is_dir() or info.flag_bits & 1 or mode not in (0, 0o100000):
                raise ValueError("encrypted or symlink archive member")
        data, origins = {}, {}
        for name in names:
            info = archive.getinfo(name)
            if info.file_size > 64 * 1024 * 1024:
                raise ValueError("oversized JSON input")
            raw = archive.read(name)
            data[name] = json.loads(raw)
            origins[name] = digest(raw)
        return data, origins


def rebuild(inputs: dict, origins: dict) -> dict:
    """Recompute historical numerical summary and transition decisions."""
    after = inputs["after"]
    # Verify aggregates historically read from worker summaries against the
    # published case-level measurements, not merely against cached outputs.
    import numpy as np
    for directory in v2.COHORT_DIRECTORIES.values():
        records = after[directory + "/records.json"]
        aggregate = after[directory + "/summary.json"].get("class_confusion_by_dataset") or {}
        for dataset, group in aggregate.items():
            blocks = [record["class_confusion"] for record in records
                      if record["dataset_id"] == dataset
                      and (record.get("class_confusion") or {}).get("status") == "available"]
            if len(blocks) != group["cases"]:
                raise ValueError("class confusion case count mismatch")
            counts = np.sum([block["voxel_counts_rows_predicted_columns_reference"]
                             for block in blocks], axis=0).tolist()
            if counts != group["voxel_counts_rows_predicted_columns_reference"]:
                raise ValueError("class confusion voxel aggregate mismatch")
            dice = {}
            for block in blocks:
                if (block["predicted_classes"] != group["predicted_classes"]
                        or block["reference_classes"] != group["reference_classes"]):
                    raise ValueError("class confusion class list mismatch")
                for name, metric in [*block["matched_classes"].items(),
                                     ("all_blood", block["all_blood"])]:
                    if not metric["reference_empty"]:
                        dice.setdefault(name, []).append(metric["dice"])
            recomputed = {name: {"cases": len(values), "mean": float(np.mean(values)),
                                 "median": float(np.median(values))}
                          for name, values in sorted(dice.items())}
            if recomputed != group["dice_over_cases_with_reference_class"]:
                raise ValueError("class confusion Dice aggregate mismatch")
    downstream = after["rio-downstream/records.json"]
    estimated = after["rio-estimates/records.json"]
    rio_summary = after["rio-estimates/summary.json"]
    if (sum(bool(r["exact14_proposals_available"]) for r in downstream)
            != after["rio-downstream/summary.json"]["prediction_exact14_available_cases"]):
        raise ValueError("Rio strict count mismatch")
    completed = [r for r in estimated if r["status"] == "completed"]
    available = sum(row.get("grade") is not None for r in completed
                    for row in r["estimates"]["regions"].values())
    versions = sorted({r["estimates"]["version"] for r in completed})
    if (available != rio_summary["available_estimated_regional_grades"]
            or versions != rio_summary["estimator_versions"]):
        raise ValueError("Rio regional aggregate mismatch")

    def read(name):
        value = after[name]
        if name.endswith("/summary.json"):
            value = {**value, "records_sha256": digest(json_bytes(
                after[name.replace("/summary.json", "/records.json")]))}
        return json_bytes(value)

    cohorts, states = {}, {}
    for name in v2.COHORT_DIRECTORIES:
        cohorts[name], _, states[name] = v2.evaluation_cohort(name, read, set(after))
        # Internal checksum validation used derivative bytes; published
        # provenance explicitly retains the immutable original worker hash.
        directory = v2.COHORT_DIRECTORIES[name]
        cohorts[name]["provenance"]["records_sha256"] = origins["after_members"][
            directory + "/records.json"]
    cohorts["rio-hortega"], _, states["rio-hortega"] = v2.rio_cohort(read, set(after))
    cohorts["rio-hortega"]["provenance"]["downstream_records_sha256"] = origins[
        "after_members"]["rio-downstream/records.json"]
    cohorts["rio-hortega"]["provenance"]["estimates_records_sha256"] = origins[
        "after_members"]["rio-estimates/records.json"]
    tables, provenance = {}, {}
    for name in v2.COHORT_DIRECTORIES:
        old = inputs["before"][name]
        new_spec = after[v2.COHORT_DIRECTORIES[name] + "/run_spec.json"]
        if compare._image_hashes(old["spec"]) != compare._image_hashes(new_spec):
            raise ValueError("before and after image hashes differ")
        flags = compare._manifest_flags(new_spec)
        tables[name] = compare.compare(
            name, compare._states(old["records"], compare.evaluation_state, flags),
            compare._states(after[v2.COHORT_DIRECTORIES[name] + "/records.json"],
                            compare.evaluation_state, flags),
            compare.DEFAULT_DICE_TOLERANCE, inputs["accepted_regressions"])
        tables[name]["same_ct_files_by_sha256"] = True
        provenance[name] = {
            "before": {"directory": old["directory"],
                       "run_spec_sha256": old["summary"]["run_spec_sha256"],
                       "records_sha256": origins["before_members"][old["directory"] + "/records.json"]},
            "after": {"directory": v2.COHORT_DIRECTORIES[name],
                      "run_spec_sha256": after[v2.COHORT_DIRECTORIES[name] + "/summary.json"]["run_spec_sha256"],
                      "records_sha256": origins["after_members"][v2.COHORT_DIRECTORIES[name] + "/records.json"]},
        }
    tables["rio-hortega"] = compare.compare(
        "rio-hortega", compare._states(inputs["rio_before"], compare.rio_state),
        states["rio-hortega"], compare.DEFAULT_DICE_TOLERANCE, inputs["accepted_regressions"])
    provenance["rio-hortega"] = {
        "before": {"records_sha256": origins["rio_before_sha256"]},
        "after": {"records_sha256": origins["after_members"]["rio-estimates/records.json"]},
    }
    compared = {f"{name}:{row['case_id']}" for name, table in tables.items() for row in table["cases"]}
    if set(inputs["accepted_regressions"]) - compared:
        raise ValueError("acceptance names unexamined case")
    regressed = {f"{name}:{row['case_id']}" for name, table in tables.items()
                 for row in table["cases"] if row["regressions"]}
    transitions = {
        **inputs["transition_contract"], "cohorts": tables, "provenance": provenance,
        "accepted_in_advance_not_regressed": sorted(set(inputs["accepted_regressions"]) - regressed),
        "unaccepted_regressions": sum(t["unaccepted_regressions"] for t in tables.values()),
    }
    for name, cohort in cohorts.items():
        table = tables[name]
        cohort["compared_with_v0_1_1"] = {
            key: table[key] for key in ("before", "after", "transitions",
                                        "regression_counts", "unaccepted_regressions")}
        cohort["compared_with_v0_1_1"].update(
            improved_cases=len(table["improved_cases"]), regressed_cases=table["regressed_cases"])
    summary = {
        **inputs["summary_contract"], "cohorts": cohorts,
        "accounted_cases": sum(c["denominator"] for c in cohorts.values()),
        "unaccepted_regressions": transitions["unaccepted_regressions"],
    }
    return {"summary": summary, "transitions": transitions}


def registration_rebuild(directory: Path, inputs: dict) -> dict:
    import numpy as np
    specification = importlib.util.spec_from_file_location(
        "closure_registration_summarizer", checked_file(directory, "registration_summarizer.py"))
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    module.load = lambda _results, stem, suffixes="": next(
        (inputs["runs"][stem + suffix] for suffix in suffixes.split(",")
         if stem + suffix in inputs["runs"]), None)
    args = SimpleNamespace(suffix="-dev3", old_suffix="-dev3q",
                           rerun_suffix="-dev3q", previous_suffix=",")
    centroids = np.asarray(inputs["atlas_centroids_ras_mm"]) * np.array([-1., -1., 1.])
    sha = inputs["historical_localization_sha256"]
    result = {"working_tree_localization_sha256": sha,
              "cohorts": {name: module.summarise(directory, name, args, centroids)
                          for name in module.COHORTS}}
    result["all_runs_used_the_working_tree_localization"] = all(
        module.get(block, "run", "localization_sha256") == sha
        and module.get(block, "old_replay", "run", "localization_sha256", default=sha) == sha
        for block in result["cohorts"].values())
    return module.plain(result)


def export(args) -> dict:
    root = args.repository
    if args.output.exists():
        raise FileExistsError("output must be absent; frozen evidence is never overwritten")
    names = ["preparation.json"] + [f"{role}/{member}" for role in SOURCE_MAP_ROLES
                                    for member in ("records.json", "summary.json", "run_spec.json")]
    after, after_origins = archive_jsons(args.results, names)
    run = after["preparation.json"]["run_directory"]
    maps = {role: frozen_map(after[role + "/run_spec.json"].get(
        "source_files", after[role + "/run_spec.json"].get("source_files_sha256")))
            for role in SOURCE_MAP_ROLES}
    registry = checked_file(root, "src/autohijdra/resources/models.json").read_bytes()
    verification = verify_source(maps, args.release_source, registry)
    if not verification["processing_source_verified"]:
        raise ValueError("frozen source differs from public v0.2.0 source")
    before_names = [f"{directory}/{member}" for directory in (
        "bhsd-evaluation-corrected", "seg-cq500-evaluation-corrected")
                    for member in ("records.json", "summary.json", "run_spec.json")]
    before_data, before_origins = archive_jsons(args.before_archive, before_names)
    before = {}
    for name, directory in zip(v2.COHORT_DIRECTORIES, (
            "bhsd-evaluation-corrected", "seg-cq500-evaluation-corrected")):
        records = before_data[directory + "/records.json"]
        spec = before_data[directory + "/run_spec.json"]
        summary = before_data[directory + "/summary.json"]
        if (summary["records_sha256"] != before_origins[directory + "/records.json"]
                or spec["case_ids"] != [r["case_id"] for r in records]):
            raise ValueError("before records do not match frozen cohort")
        before[name] = {"directory": directory, "records": records, "spec": spec, "summary": summary}
    for role in SOURCE_MAP_ROLES:
        if after[role + "/summary.json"]["records_sha256"] != after_origins[role + "/records.json"]:
            raise ValueError("after canonical records checksum mismatch")
    frozen_summary = read_json(root / "research/reproducibility/v2/public_ct_v2_summary.json")
    frozen_transitions = read_json(root / "research/reproducibility/v2/public_ct_v2_transitions.json")
    inputs = normalize({
        "after": after, "before": before, "rio_before": read_json(args.rio_before),
        "accepted_regressions": read_json(root / v2.DECLARATIONS / "accepted_regressions.json"),
        "summary_contract": {k: v for k, v in frozen_summary.items()
                             if k not in {"cohorts", "accounted_cases", "unaccepted_regressions"}},
        "transition_contract": {k: v for k, v in frozen_transitions.items()
                                if k not in {"cohorts", "provenance", "unaccepted_regressions",
                                             "accepted_in_advance_not_regressed"}},
    }, run)
    origins = {"after_archive_sha256": digest(args.results.read_bytes()),
               "before_archive_sha256": digest(args.before_archive.read_bytes()),
               "rio_before_sha256": digest(args.rio_before.read_bytes()),
               "after_members": after_origins, "before_members": before_origins,
               "historical": True, "new_inference_run": False,
               "normalization": "Paths/endpoints normalized; numerical values and public case IDs retained. "
               "Original SHA256 values do not hash normalized bytes."}
    if origins["after_archive_sha256"] != frozen_summary["results_archive_sha256"]:
        raise ValueError("results archive is not the canonical frozen v2 input")
    rebuilt = rebuild(inputs, origins)
    if rebuilt["summary"] != frozen_summary or rebuilt["transitions"] != frozen_transitions:
        raise ValueError("rebuilt results differ from frozen v2 evidence")
    members = {
        "inputs.json": json_bytes(inputs), "frozen_source_maps.json": json_bytes(maps),
        "source_verification.json": json_bytes(verification),
        "frozen_model_registry.json": registry,
        "rebuilt_summary.json": json_bytes(rebuilt["summary"]),
        "rebuilt_transitions.json": json_bytes(rebuilt["transitions"]),
    }
    registration = {"runs": {}, "original_input_sha256": {}}
    for cohort in ("rio", "bhsd", "cq500"):
        for stem, suffix in (("new-t4", "-dev3"), ("old-t4", "-dev3q"),
                             ("new-t4b", "-dev3q"), ("new-t1", "-dev3q"), ("new-t4", "")):
            name = f"{cohort}-{stem}{suffix}"
            path = args.registration_results / (name + ".json.gz")
            if not path.is_file():
                raise ValueError("missing historical registration input: " + name)
            if path.is_symlink():
                raise ValueError("symlink registration input")
            raw = path.read_bytes()
            registration["runs"][name] = normalize(json.loads(gzip.decompress(raw)))
            registration["original_input_sha256"][name] = digest(raw)
    atlas = read_json(args.registration_closure)["atlas"]["labels"]
    registration["atlas_centroids_ras_mm"] = [atlas[str(label)]["ras_centroid_mm"]
                                             for label in range(1, 15)]
    historical_registration = read_json(root / "research/reproducibility/v2/registration_development_summary.json")
    registration["historical_localization_sha256"] = historical_registration["working_tree_localization_sha256"]
    registration["closure_original_sha256"] = digest(args.registration_closure.read_bytes())
    summarizer = checked_file(root, "infra/azure/registration-fix-summarize.py").read_bytes()
    members["registration_inputs.json"] = json_bytes(registration)
    members["registration_summarizer.py"] = summarizer
    origins["registration_summarizer_original_sha256"] = digest(summarizer)
    # Use isolated staging; a failed verification leaves no publication tree.
    import tempfile
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as temporary:
        staging = Path(temporary) / "closure"
        staging.mkdir()
        (staging / "registration_summarizer.py").write_bytes(summarizer)
        registration_summary = registration_rebuild(staging, registration)
        if registration_summary != historical_registration:
            raise ValueError("registration rebuild differs from historical summary")
        members["registration_summary.json"] = json_bytes(registration_summary)
        origins["normalized_members_sha256"] = {name: digest(data) for name, data in sorted(members.items())}
        members["provenance.json"] = json_bytes(origins)
        members["README.md"] = README.encode()
        refuse_private_identifiers(members, private_identifiers(root))
        for name, data in members.items():
            if name.endswith(".json"):
                v2.require_public_text(json.loads(data))
            (staging / name).write_bytes(data)
        staging.rename(args.output)
    return {"summary_matches_frozen_v2": True, "transitions_match_frozen_v2": True,
            "registration_matches_historical": True, "processing_source_verified": True,
            "accounted_cases": rebuilt["summary"]["accounted_cases"]}


README = """# Historical closure provenance (v0.2.1)
These are pixel-free derivatives of historical v2/v0.1.1 worker records,
not new inference runs. Frozen v2 files are not changed.

From the public source root:

    python -m research.tools.rebuild_public_evidence rebuild --output rebuilt-closure

To compare the frozen processing source against a separately extracted v0.2.0
public source release:

    python -m research.tools.rebuild_public_evidence verify-source --release-source V020_SOURCE

The frozen registry is retained in its original serialization; its parsed JSON
is compared with the public v0.2.0 registry without claiming byte equality.
The numerical summary, per-case transitions and acceptance decisions rebuild
from inputs.json, not the stored rebuilt outputs. Registration tables rebuild
from registration_inputs.json and the recovered, original-byte summarizer.
Only fourteen atlas centroid coordinates are supplied, not atlas pixels.
NumPy is required for registration percentile/landmark calculations.
Hashes of original archives, records, gzip registration inputs and summarizer
are retained in provenance.json. normalized_members_sha256 separately hashes
published derivatives. Those bytes are not claimed identical to worker bytes.
The three upstream Rio cohort/prediction inputs are recorded separately in
frozen_source_maps.json: their hash linkage is retained, but their original
inputs and model predictions are not published. This is a summary/decision
rebuild, not independent reconstruction of the historical Swin inference.
Cohorts are never pooled; no clinical grading accuracy is established.
"""


def main():
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    publish = commands.add_parser("export")
    publish.add_argument("--repository", type=Path, default=root)
    publish.add_argument("--results", type=Path, required=True)
    publish.add_argument("--before-archive", type=Path, required=True)
    publish.add_argument("--rio-before", type=Path, required=True)
    publish.add_argument("--release-source", type=Path, required=True)
    publish.add_argument("--registration-results", type=Path, required=True)
    publish.add_argument("--registration-closure", type=Path, required=True)
    publish.add_argument("--output", type=Path, required=True)
    rebuild_parser = commands.add_parser("rebuild")
    rebuild_parser.add_argument("--input", type=Path, default=root / DIRECTORY)
    rebuild_parser.add_argument("--output", type=Path, required=True)
    verify = commands.add_parser("verify-source")
    verify.add_argument("--input", type=Path, default=root / DIRECTORY)
    verify.add_argument("--release-source", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "export":
        result = export(args)
    elif args.command == "verify-source":
        result = verify_source(read_json(args.input / "frozen_source_maps.json"), args.release_source,
                               checked_file(args.input, "frozen_model_registry.json").read_bytes())
        print(json.dumps(result, indent=2))
        if not result["processing_source_verified"]:
            raise SystemExit(1)
        return
    else:
        origins = read_json(args.input / "provenance.json")
        for name, expected in origins["normalized_members_sha256"].items():
            if digest(checked_file(args.input, name).read_bytes()) != expected:
                raise ValueError("normalized input checksum mismatch")
        result = rebuild(read_json(args.input / "inputs.json"), origins)
        registration = registration_rebuild(args.input, read_json(args.input / "registration_inputs.json"))
        if args.output.exists():
            raise FileExistsError("output must be absent")
        args.output.mkdir(parents=True)
        for key in ("summary", "transitions"):
            (args.output / f"rebuilt_{key}.json").write_bytes(json_bytes(result[key]))
        (args.output / "registration_summary.json").write_bytes(json_bytes(registration))
        result = {"accounted_cases": result["summary"]["accounted_cases"],
                  "unaccepted_regressions": result["transitions"]["unaccepted_regressions"],
                  "registration_rebuilt": True}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
