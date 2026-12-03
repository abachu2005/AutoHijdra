"""Import, validate, and freeze AutoHijdra research data."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable

from openpyxl import load_workbook

try:
    from .build_redcap import build_dictionary, build_import_example, build_repeat_mapping
    from .build_workbooks import build_blinded, build_linkage, build_main
    from .evidence import build_evidence_bundle
    from .schema import fields_for_sheet, load_schema, sheet_map, validate_schema
except ImportError:
    from build_redcap import build_dictionary, build_import_example, build_repeat_mapping
    from build_workbooks import build_blinded, build_linkage, build_main
    from evidence import build_evidence_bundle
    from schema import fields_for_sheet, load_schema, sheet_map, validate_schema

ROOT = Path(__file__).resolve().parents[2]
SENSITIVE_PATTERN = re.compile(
    r"(patient_name|patient_id|mrn|medical_record|accession|birth_date|date_of_birth|source_path|dicom_path)",
    re.IGNORECASE,
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def calculate_totals(grades: dict[str, Any], schema: dict[str, Any]) -> tuple[int | None, int | None, int | None]:
    cistern = [grades.get(region["id"]) for region in schema["regions"] if region["group"] == "cistern"]
    ventricle = [grades.get(region["id"]) for region in schema["regions"] if region["group"] == "ventricle"]
    valid = lambda values: all(type(value) is int and 0 <= value <= 3 for value in values)
    cistern_total = sum(cistern) if valid(cistern) else None
    ventricle_total = sum(ventricle) if valid(ventricle) else None
    total = cistern_total + ventricle_total if cistern_total is not None and ventricle_total is not None else None
    return cistern_total, ventricle_total, total


def _payload_data(payload: dict[str, Any]) -> dict[str, Any]:
    data = payload.get("data", payload)
    if not isinstance(data, dict):
        raise ValueError("JSON export data must be an object")
    return data


def _region_map(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    regions = data.get("regions")
    if isinstance(regions, dict):
        return {str(key): value if isinstance(value, dict) else {"grade": value} for key, value in regions.items()}
    if isinstance(regions, list):
        return {
            str(item.get("region_id") or item.get("region")): item
            for item in regions if isinstance(item, dict) and (item.get("region_id") or item.get("region"))
        }
    grades = data.get("grades")
    if isinstance(grades, list):
        return {
            str(item.get("region")): item for item in grades
            if isinstance(item, dict) and item.get("region")
        }
    raise ValueError("Export must contain a regions mapping/list or grades list")


def import_json(workbook: Path, source: Path, study_id: str, scan_id: str, run_id: str) -> dict[str, Any]:
    schema = load_schema()
    payload = json.loads(source.read_text(encoding="utf-8"))
    data = _payload_data(payload)
    regions = _region_map(data)
    expected = {region["id"] for region in schema["regions"]}
    unknown = set(regions) - expected
    if unknown:
        raise ValueError(f"Unknown region IDs: {sorted(unknown)}")
    wb = load_workbook(workbook)
    ws = wb["AUTOHIJDRA_OUTPUT"]
    headers = {cell.value: cell.column for cell in ws[1] if cell.value}
    row = next(
        (candidate for candidate in range(2, ws.max_row + 1)
         if ws.cell(candidate, headers["run_id"]).value in (None, "")),
        ws.max_row + 1,
    )
    base = {
        "study_id": study_id,
        "scan_id": scan_id,
        "run_id": run_id,
        "created_at": payload.get("exported_at") or datetime.now(UTC).isoformat(),
        "overall_status": "warning" if len(regions) < 14 else "passed",
    }
    for name, value in base.items():
        ws.cell(row, headers[name]).value = value
    grade_values: dict[str, Any] = {}
    for region in schema["regions"]:
        record = regions.get(region["id"], {})
        grade = record.get("automated_grade", record.get("proposed_grade", record.get("grade")))
        grade_values[region["id"]] = grade
        ws.cell(row, headers[f"{region['id']}_grade"]).value = grade
        status = "proposed" if type(grade) is int else (
            "abstained" if record.get("status") in {"abstained", "ungradable"} else "missing"
        )
        ws.cell(row, headers[f"{region['id']}_status"]).value = status
        for source_name, target_suffix in (("blood_ml", "blood_ml"), ("blood_volume_ml", "blood_ml"),
                                            ("territory_fraction", "territory_fraction"), ("filling_fraction", "territory_fraction")):
            if source_name in record:
                ws.cell(row, headers[f"{region['id']}_{target_suffix}"]).value = record[source_name]
    wb.save(workbook)
    source_hash = sha256(source)
    archive = workbook.parent / f"{workbook.stem}_sources" / run_id
    archive.mkdir(parents=True, exist_ok=True)
    preserved = archive / "source.json"
    if preserved.exists() and sha256(preserved) != source_hash:
        raise FileExistsError(f"Refusing to replace preserved source for run_id {run_id}")
    if not preserved.exists():
        shutil.copy2(source, preserved)
    import_manifest = {
        "workbook": str(workbook),
        "source": str(source),
        "preserved_source": str(preserved),
        "source_sha256": source_hash,
        "row": row,
        "totals": calculate_totals(grade_values, schema),
    }
    (archive / "import_manifest.json").write_text(
        json.dumps(import_manifest, indent=2, default=str) + "\n", encoding="utf-8"
    )
    return import_manifest


def _rows(ws: Any) -> Iterable[tuple[int, dict[str, Any]]]:
    headers = [cell.value for cell in ws[1]]
    for row_number, cells in enumerate(ws.iter_rows(min_row=2, values_only=True), 2):
        row = dict(zip(headers, cells))
        # Generated templates pre-seed calculated columns with formulas. Those
        # formula-only rows are capacity, not study records.
        if any(value not in (None, "") and not (isinstance(value, str) and value.startswith("="))
               for value in row.values()):
            yield row_number, row


def validate_workbook(path: Path, blinded_path: Path | None = None) -> dict[str, Any]:
    schema = load_schema()
    issues: list[dict[str, Any]] = [
        {"severity": "error", "code": "schema", "message": message} for message in validate_schema(schema)
    ]
    wb = load_workbook(path, data_only=False)
    sheets = sheet_map(schema)
    for name, definition in sheets.items():
        if name not in wb.sheetnames:
            issues.append({"severity": "error", "code": "missing_sheet", "sheet": name})
            continue
        ws = wb[name]
        headers = [cell.value for cell in ws[1]]
        expected = [field.name for field in fields_for_sheet(definition, schema)]
        missing = sorted(set(expected) - set(headers))
        if missing:
            issues.append({"severity": "error", "code": "missing_fields", "sheet": name, "fields": missing})
        seen: dict[tuple[Any, ...], int] = {}
        for row_number, row in _rows(ws):
            key = tuple(row.get(field) for field in definition["unique_key"])
            if any(value in (None, "") for value in key):
                issues.append({"severity": "error", "code": "missing_key", "sheet": name, "row": row_number})
            elif key in seen:
                issues.append({"severity": "error", "code": "duplicate_key", "sheet": name,
                               "row": row_number, "first_row": seen[key], "key": key})
            else:
                seen[key] = row_number
            for field in fields_for_sheet(definition, schema):
                value = row.get(field.name)
                if field.kind.startswith(("integer:", "decimal:")) and value not in (None, ""):
                    _, minimum, maximum = field.kind.split(":")
                    if type(value) not in (int, float) or not float(minimum) <= value <= float(maximum):
                        issues.append({"severity": "error", "code": "range", "sheet": name,
                                       "row": row_number, "field": field.name, "value": value})
                if field.kind.startswith("choice:") and value not in (None, ""):
                    key_name = field.kind.split(":", 1)[1]
                    allowed = ({region["id"] for region in schema["regions"]} if key_name == "regions"
                               else set(schema["choices"][key_name]))
                    if value not in allowed:
                        issues.append({"severity": "error", "code": "choice", "sheet": name,
                                       "row": row_number, "field": field.name, "value": value})
        if name in {"AUTOHIJDRA_OUTPUT", "ASSISTED_REVIEW"}:
            for row_number, row in _rows(ws):
                suffix = "_grade" if name == "AUTOHIJDRA_OUTPUT" else "_reviewed"
                grades = {region["id"]: row.get(region["id"] + suffix) for region in schema["regions"]}
                totals = calculate_totals(grades, schema)
                for field, expected_value in zip(("cisternal_total", "ventricular_total", "hijdra_total"), totals):
                    formula = row.get(field)
                    if formula is not None and not (isinstance(formula, str) and formula.startswith("=")):
                        issues.append({"severity": "error", "code": "formula_overwritten", "sheet": name,
                                       "row": row_number, "field": field})
                if name == "ASSISTED_REVIEW" and row.get("approval_valid") == "yes":
                    if any(row.get(region["id"] + "_status") == "pending" for region in schema["regions"]):
                        issues.append({"severity": "error", "code": "stale_approval", "sheet": name, "row": row_number})
                for region in schema["regions"]:
                    grade = grades[region["id"]]
                    status = row.get(region["id"] + "_status")
                    if name == "AUTOHIJDRA_OUTPUT":
                        contradictory = (status == "proposed" and grade in (None, "")) or (
                            status in {"missing", "abstained"} and grade not in (None, "")
                        )
                    else:
                        contradictory = (status in {"accepted", "overridden"} and grade in (None, "")) or (
                            status in {"pending", "unknown", "ungradable"} and grade not in (None, "")
                        )
                    if contradictory:
                        issues.append({"severity": "error", "code": "contradictory_status", "sheet": name,
                                       "row": row_number, "region": region["id"]})
                if name == "ASSISTED_REVIEW":
                    started, completed = row.get("review_started_at"), row.get("review_completed_at")
                    if started and completed and str(completed) < str(started):
                        issues.append({"severity": "error", "code": "inconsistent_dates",
                                       "sheet": name, "row": row_number})
                    if row.get("approval_valid") == "yes" and not row.get("dependency_fingerprint"):
                        issues.append({"severity": "error", "code": "missing_dependency",
                                       "sheet": name, "row": row_number})

    known_study_ids = {row["study_id"] for _, row in _rows(wb["SCREENING_LOG"]) if row.get("study_id")}
    known_scans = {
        (row.get("study_id"), row.get("scan_id")) for _, row in _rows(wb["IMAGING_INVENTORY"])
        if row.get("study_id") and row.get("scan_id")
    }
    known_runs = {
        (row.get("study_id"), row.get("scan_id"), row.get("run_id")) for _, row in _rows(wb["PROCESSING_QC"])
        if row.get("study_id") and row.get("scan_id") and row.get("run_id")
    }
    for child in ("CASE_DATA", "IMAGING_INVENTORY", "PROCESSING_QC", "AUTOHIJDRA_OUTPUT", "ASSISTED_REVIEW", "OUTCOMES"):
        if child in wb.sheetnames:
            for row_number, row in _rows(wb[child]):
                if row.get("study_id") and row["study_id"] not in known_study_ids:
                    issues.append({"severity": "error", "code": "orphan_study", "sheet": child, "row": row_number})
                if child in {"PROCESSING_QC", "AUTOHIJDRA_OUTPUT", "ASSISTED_REVIEW"} and (
                    row.get("study_id"), row.get("scan_id")
                ) not in known_scans:
                    issues.append({"severity": "error", "code": "orphan_scan", "sheet": child, "row": row_number})
                if child in {"AUTOHIJDRA_OUTPUT", "ASSISTED_REVIEW"} and (
                    row.get("study_id"), row.get("scan_id"), row.get("run_id")
                ) not in known_runs:
                    issues.append({"severity": "error", "code": "orphan_run", "sheet": child, "row": row_number})
                if child == "PROCESSING_QC":
                    stage_values = [row.get(field) for field in (
                        "ingest_status", "segmentation_status", "localization_status",
                        "measurement_status", "scoring_status"
                    )]
                    if "failed" in stage_values and not row.get("failure_code"):
                        issues.append({"severity": "error", "code": "missing_failure_code",
                                       "sheet": child, "row": row_number})

    forbidden = [name for name in wb.sheetnames if SENSITIVE_PATTERN.search(name)]
    for ws in wb.worksheets:
        forbidden.extend(str(cell.value) for cell in ws[1] if cell.value and SENSITIVE_PATTERN.search(str(cell.value)))
    if forbidden:
        issues.append({"severity": "error", "code": "identifier_leakage", "fields": forbidden})
    if blinded_path:
        blind = load_workbook(blinded_path, read_only=True)
        names = [str(cell.value) for ws in blind.worksheets for cell in next(ws.iter_rows(min_row=1, max_row=1))]
        leaks = [name for name in names if any(term in name.lower() for term in ("proposed", "automated", "assisted", "overlay"))]
        if leaks:
            issues.append({"severity": "error", "code": "blinding_leakage", "fields": leaks})
    return {
        "workbook": str(path),
        "checked_at": datetime.now(UTC).isoformat(),
        "valid": not any(issue["severity"] == "error" for issue in issues),
        "issues": issues,
    }


def _selected(value: Any, rule: str, name: str) -> bool:
    if rule.startswith(f"{name}="):
        return str(value) == rule.split("=", 1)[1]
    raise ValueError(f"{name} selection must use explicit syntax {name}=VALUE")


def freeze(workbook: Path, output: Path, run: str, revision: str, reference: str, split: str) -> dict[str, Any]:
    if split not in {"development", "validation", "test", "unassigned"}:
        raise ValueError("split must be development, validation, test, or unassigned")
    report = validate_workbook(workbook)
    if not report["valid"]:
        raise ValueError("Workbook validation failed; run validate and resolve errors before freezing")
    schema = load_schema()
    wb = load_workbook(workbook, data_only=False)
    cases = {row["study_id"]: row for _, row in _rows(wb["CASE_DATA"]) if row.get("analysis_split") == split}
    scans = {(row["study_id"], row["scan_id"]): row for _, row in _rows(wb["IMAGING_INVENTORY"])}
    outputs = [row for _, row in _rows(wb["AUTOHIJDRA_OUTPUT"]) if _selected(row.get("run_id"), run, "run")]
    reviews = [row for _, row in _rows(wb["ASSISTED_REVIEW"]) if _selected(row.get("revision_id"), revision, "revision")]
    review_by_run = {(row["study_id"], row["scan_id"], row["run_id"]): row for row in reviews}
    output.mkdir(parents=True, exist_ok=True)
    patient_path = output / "patient_scan_analysis.csv"
    region_path = output / "regional_analysis.csv"
    excluded = {"source_reference", "source_file_sha256", "image_quality_note", "failure_detail", "reader_id"}
    patient_rows: list[dict[str, Any]] = []
    region_rows: list[dict[str, Any]] = []
    for auto in outputs:
        if auto["study_id"] not in cases:
            continue
        key = (auto["study_id"], auto["scan_id"])
        review = review_by_run.get((*key, auto["run_id"]))
        merged = {**cases[auto["study_id"]], **scans.get(key, {}), **auto}
        if review:
            merged.update({f"review_{k}": v for k, v in review.items() if k not in {"study_id", "scan_id", "run_id"}})
        patient_rows.append({k: v for k, v in merged.items()
                             if k not in excluded and not k.endswith("reader_id")
                             and not SENSITIVE_PATTERN.search(k)
                             and not any(region["id"] in k for region in schema["regions"])})
        for region in schema["regions"]:
            region_rows.append({
                "study_id": auto["study_id"], "scan_id": auto["scan_id"], "run_id": auto["run_id"],
                "revision_id": review.get("revision_id") if review else None, "reference_selection": reference,
                "analysis_split": split, "region_id": region["id"], "region_group": region["group"],
                "automated_grade": auto.get(region["id"] + "_grade"),
                "automated_status": auto.get(region["id"] + "_status"),
                "reviewed_grade": review.get(region["id"] + "_reviewed") if review else None,
                "review_status": review.get(region["id"] + "_status") if review else None,
            })
    for path, rows in ((patient_path, patient_rows), (region_path, region_rows)):
        fieldnames = sorted({key for row in rows for key in row})
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
    manifest = {
        "freeze_schema_version": "1.0.0",
        "frozen_at": datetime.now(UTC).isoformat(),
        "source_workbook": workbook.name,
        "source_workbook_sha256": sha256(workbook),
        "schema_sha256": sha256(ROOT / "research" / "schema" / "study_schema.json"),
        "selection": {"run": run, "revision": revision, "reference": reference, "split": split},
        "counts": {"patient_scan_rows": len(patient_rows), "regional_rows": len(region_rows)},
        "files": {patient_path.name: sha256(patient_path), region_path.name: sha256(region_path)},
        "privacy": "Direct identifiers, paths, source references, free-text notes, and reader IDs excluded by default.",
    }
    manifest_path = output / "freeze_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, default=str) + "\n", encoding="utf-8")
    return manifest


def build_all() -> None:
    schema = load_schema()
    templates = ROOT / "research" / "templates"
    redcap = ROOT / "research" / "redcap"
    templates.mkdir(parents=True, exist_ok=True)
    redcap.mkdir(parents=True, exist_ok=True)
    build_main(schema, templates / "AutoHijdra_Study_Workbook.xlsx")
    build_main(schema, templates / "AutoHijdra_Study_Workbook_SYNTHETIC.xlsx", synthetic=True)
    build_blinded(schema, templates / "AutoHijdra_Blinded_Reference_Template.xlsx")
    build_blinded(schema, templates / "AutoHijdra_Blinded_Reference_SYNTHETIC.xlsx", synthetic=True)
    build_linkage(templates / "AutoHijdra_Restricted_Linkage_Template.xlsx")
    build_dictionary(redcap / "AutoHijdra_Data_Dictionary.csv")
    build_dictionary(redcap / "AutoHijdra_Blinded_Reference_Data_Dictionary.csv", blinded=True)
    build_repeat_mapping(redcap / "repeating_instruments.csv")
    build_import_example(redcap / "synthetic_repeat_import.csv")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build", help="Regenerate workbooks and REDCap files")
    importer = commands.add_parser("import-json", help="Import an AutoHijdra JSON output")
    importer.add_argument("workbook", type=Path)
    importer.add_argument("source", type=Path)
    for key in ("study-id", "scan-id", "run-id"):
        importer.add_argument(f"--{key}", required=True)
    validator = commands.add_parser("validate", help="Validate a study workbook")
    validator.add_argument("workbook", type=Path)
    validator.add_argument("--blinded-workbook", type=Path)
    validator.add_argument("--report", type=Path, help="Write the JSON validation report")
    freezer = commands.add_parser("freeze", help="Write reproducible analysis exports")
    freezer.add_argument("workbook", type=Path)
    freezer.add_argument("output", type=Path)
    freezer.add_argument("--run", required=True, help="Explicit run selection, e.g. run=RUN-001")
    freezer.add_argument("--revision", required=True, help="Explicit revision selection, e.g. revision=REV-001")
    freezer.add_argument("--reference", required=True, help="Explicit reference selection or reference=none")
    freezer.add_argument("--split", required=True)
    evidence = commands.add_parser("evidence", help="Create an auditable benchmark evidence bundle")
    evidence.add_argument("output", type=Path)
    evidence.add_argument("sources", nargs="+", type=Path)
    evidence.add_argument("--benchmark-id", required=True)
    args = parser.parse_args()
    if args.command == "build":
        build_all()
        result: Any = {"status": "built"}
    elif args.command == "import-json":
        result = import_json(args.workbook, args.source, args.study_id, args.scan_id, args.run_id)
    elif args.command == "validate":
        result = validate_workbook(args.workbook, args.blinded_workbook)
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
    elif args.command == "freeze":
        result = freeze(args.workbook, args.output, args.run, args.revision, args.reference, args.split)
    else:
        result = build_evidence_bundle(
            args.sources,
            args.output,
            benchmark_id=args.benchmark_id,
            command=" ".join(sys.argv),
        )
    print(json.dumps(result, indent=2, default=str))
    if args.command == "validate" and not result["valid"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
