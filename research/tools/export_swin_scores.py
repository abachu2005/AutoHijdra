"""Export unreviewed downstream proposals without treating them as clinical truth."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import zipfile

from research.tools.run_swin_downstream import provisional_totals


def export(root: Path) -> Path:
    records = json.loads((root / "records.json").read_text())
    summary = json.loads((root / "summary.json").read_text())
    assert hashlib.sha256((root / "records.json").read_bytes()).hexdigest() == summary["records_sha256"]
    assert len(records) == summary["denominator"]
    case_rows, region_rows = [], []
    for record in records:
        if record["status"] == "completed":
            assert provisional_totals(record["regions"]) == record["provisional_totals"]
            for path, digest in record["artifacts"].items():
                assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == digest
        totals = record["provisional_totals"]
        case_rows.append({
            "case_id": record["case_id"], "status": record["status"],
            "cisternal_provisional_0_30": totals["cistern"],
            "ventricular_provisional_0_12": totals["ventricle"],
            "combined_provisional_0_42": totals["total"],
            "clinician_confirmed": False,
            "available_regions": sum(r["proposal_available"] for r in record["regions"]),
            "failure_detail": record.get("failure_detail", ""),
        })
        for row in record["regions"]:
            region_rows.append({
                "case_id": record["case_id"], "region_id": row["region_id"],
                "proposed_grade": row.get("proposed_grade"),
                "reviewed_grade": None, "status": row["status"],
                "reason": row.get("reason", record.get("failure_detail", "")),
            })
    for name, rows in (("case_scores.csv", case_rows), ("regional_scores.csv", region_rows)):
        with (root / name).open("x", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    report = {
        **summary,
        "numeric_cisternal_subtotals": sum(r["cisternal_provisional_0_30"] is not None for r in case_rows),
        "numeric_ventricular_subtotals": sum(r["ventricular_provisional_0_12"] is not None for r in case_rows),
        "numeric_combined_totals": sum(r["combined_provisional_0_42"] is not None for r in case_rows),
        "available_regional_grades": sum(r["proposed_grade"] is not None for r in region_rows),
        "clinician_confirmed_cases": 0,
        "blank_csv_scores_mean": "unavailable, never zero-imputed",
    }
    (root / "score_summary.json").write_text(json.dumps(report, indent=2) + "\n")
    archive_path = root.parent / "scoring-records.zip"
    with zipfile.ZipFile(archive_path, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(root.rglob("*")):
            if path.suffix in {".json", ".csv"}:
                archive.write(path, path.relative_to(root))
    print(json.dumps({"summary": report, "archive": str(archive_path),
                      "sha256": hashlib.sha256(archive_path.read_bytes()).hexdigest()}))
    return archive_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_directory", type=Path)
    export(parser.parse_args().output_directory)
