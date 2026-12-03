"""Generate REDCap dictionaries from the shared AutoHijdra study schema."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

try:
    from .schema import Field, fields_for_sheet, load_schema
except ImportError:
    from schema import Field, fields_for_sheet, load_schema

ROOT = Path(__file__).resolve().parents[2]
REDCAP = ROOT / "research" / "redcap"
DICTIONARY_COLUMNS = [
    "Variable / Field Name", "Form Name", "Section Header", "Field Type", "Field Label",
    "Choices, Calculations, OR Slider Labels", "Field Note", "Text Validation Type OR Show Slider Number",
    "Text Validation Min", "Text Validation Max", "Identifier?", "Branching Logic (Show field only if...)",
    "Required Field?", "Custom Alignment", "Question Number (surveys only)", "Matrix Group Name",
    "Matrix Ranking?", "Field Annotation",
]


def _redcap_name(name: str, used: set[str]) -> str:
    candidate = name[:26]
    if candidate not in used:
        used.add(candidate)
        return candidate
    number = 2
    while f"{candidate[:23]}_{number}" in used:
        number += 1
    result = f"{candidate[:23]}_{number}"
    used.add(result)
    return result


def _choices(values: list[str]) -> str:
    return " | ".join(f"{index}, {value}" for index, value in enumerate(values, 1))


def _field_row(field: Field, form: str, schema: dict[str, Any], used: set[str]) -> dict[str, str]:
    kind = field.kind
    row = {column: "" for column in DICTIONARY_COLUMNS}
    row["Variable / Field Name"] = _redcap_name(field.name, used)
    row["Form Name"] = form.lower()
    row["Field Label"] = field.label
    row["Field Type"] = "text"
    row["Required Field?"] = "y" if field.required else ""
    row["Field Note"] = f"Provenance: {field.provenance}; sensitivity: {field.sensitivity}"
    if kind.startswith("choice:"):
        key = kind.split(":", 1)[1]
        values = [region["id"] for region in schema["regions"]] if key == "regions" else schema["choices"][key]
        row["Field Type"] = "dropdown"
        row["Choices, Calculations, OR Slider Labels"] = _choices(values)
    elif kind.startswith(("integer:", "decimal:")):
        scalar, minimum, maximum = kind.split(":")
        row["Text Validation Type OR Show Slider Number"] = "integer" if scalar == "integer" else "number"
        row["Text Validation Min"] = minimum
        row["Text Validation Max"] = maximum
    elif kind == "date":
        row["Text Validation Type OR Show Slider Number"] = "date_ymd"
    elif kind == "datetime":
        row["Text Validation Type OR Show Slider Number"] = "datetime_ymd"
    elif kind == "formula":
        row["Field Type"] = "calc"
        row["Field Annotation"] = "@READONLY"
    elif kind == "sha256":
        row["Field Note"] += "; 64-character SHA-256"
    if field.sensitivity in {"limited", "restricted"}:
        row["Identifier?"] = "y"
    return row


def _calculation(field_name: str, mapped: dict[str, str], schema: dict[str, Any], suffix: str) -> str:
    def complete_sum(regions: list[dict[str, str]]) -> str:
        variables = [mapped[f"{region['id']}{suffix}"] for region in regions]
        complete = " and ".join(f"[{name}]<>''" for name in variables)
        total = "+".join(f"[{name}]" for name in variables)
        return f"if({complete},{total},'')"

    if field_name == "cisternal_total":
        return complete_sum([region for region in schema["regions"] if region["group"] == "cistern"])
    if field_name == "ventricular_total":
        return complete_sum([region for region in schema["regions"] if region["group"] == "ventricle"])
    if field_name == "hijdra_total":
        return f"if([{mapped['cisternal_total']}]<>'' and [{mapped['ventricular_total']}]<>'',[{mapped['cisternal_total']}]+[{mapped['ventricular_total']}],'')"
    if field_name == "override_count":
        return "+".join(
            f"if([{mapped[region['id'] + '_proposed']}]<>'' and [{mapped[region['id'] + '_reviewed']}]<>'' and "
            f"[{mapped[region['id'] + '_proposed']}]<>[{mapped[region['id'] + '_reviewed']}],1,0)"
            for region in schema["regions"]
        )
    return ""


def build_dictionary(path: Path, *, blinded: bool = False) -> None:
    schema = load_schema()
    rows: list[dict[str, str]] = []
    used: set[str] = set()
    if blinded:
        sheets = [{
            "name": "BLINDED_REFERENCE",
            "region_bundle": "reference",
            "fields": [
                ["study_id", "Coded study identifier", "text", True, "coded", "research"],
                ["scan_id", "Coded scan identifier", "text", True, "coded", "research"],
                ["reader_id", "Coded independent reader", "text", True, "coded", "restricted"],
                ["label_source", "Independent label source", "choice:label_source", True, "observed", "research"],
                ["reference_status", "Reference completion status", "choice:reference_status", True, "derived", "research"],
            ],
        }]
    else:
        sheets = schema["sheets"]

    for sheet in sheets:
        form = sheet["name"].lower()
        if blinded:
            fields = [Field(*item) for item in sheet["fields"]]
            fields += [
                Field(f"{region['id']}_grade", f"{region['label']} grade", "integer:0:3", False, "observed", "research")
                for region in schema["regions"]
            ]
            fields += [
                Field("cisternal_total", "Reference cisternal total", "formula", False, "calculated", "research"),
                Field("ventricular_total", "Reference ventricular total", "formula", False, "calculated", "research"),
                Field("hijdra_total", "Reference total", "formula", False, "calculated", "research"),
            ]
        else:
            fields = fields_for_sheet(sheet, schema)
        mapped: dict[str, str] = {}
        start = len(rows)
        for field in fields:
            row = _field_row(field, form, schema, used)
            mapped[field.name] = row["Variable / Field Name"]
            rows.append(row)
        suffix = "_grade" if sheet.get("region_bundle") in {"automated", "reference"} else "_reviewed"
        for row, field in zip(rows[start:], fields):
            if field.kind == "formula":
                row["Choices, Calculations, OR Slider Labels"] = _calculation(field.name, mapped, schema, suffix)
        if rows[start:]:
            rows[start]["Section Header"] = sheet["name"].replace("_", " ").title()

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=DICTIONARY_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def build_repeat_mapping(path: Path) -> None:
    rows = [
        ("instrument", "repeating", "repeat_key", "relationship"),
        ("screening_log", "no", "study_id", "one per candidate"),
        ("case_data", "no", "study_id", "one per included patient"),
        ("imaging_inventory", "yes", "scan_id", "many scans per study_id"),
        ("processing_qc", "yes", "run_id", "many runs per scan; include scan_id"),
        ("autohijdra_output", "yes", "run_id", "one output per explicit run_id"),
        ("assisted_review", "yes", "revision_id", "many reader revisions per run"),
        ("adjudication", "yes", "region_id", "optional case-region adjudication"),
        ("outcomes", "no", "study_id", "one per included patient"),
        ("change_log", "yes", "change_id", "documented manual changes"),
    ]
    with path.open("w", encoding="utf-8", newline="") as stream:
        csv.writer(stream).writerows(rows)


def build_import_example(path: Path) -> None:
    rows = [
        ["study_id", "redcap_event_name", "redcap_repeat_instrument", "redcap_repeat_instance",
         "scan_id", "run_id", "reader_id", "revision_id"],
        ["SYNTH-001", "baseline_arm_1", "", "", "", "", "", ""],
        ["SYNTH-001", "baseline_arm_1", "imaging_inventory", "1", "SCAN-001", "", "", ""],
        ["SYNTH-001", "baseline_arm_1", "processing_qc", "1", "SCAN-001", "RUN-001", "", ""],
        ["SYNTH-001", "baseline_arm_1", "assisted_review", "1", "SCAN-001", "RUN-001", "READER-A", "REV-001"],
    ]
    with path.open("w", encoding="utf-8", newline="") as stream:
        csv.writer(stream).writerows(rows)


def main() -> None:
    REDCAP.mkdir(parents=True, exist_ok=True)
    build_dictionary(REDCAP / "AutoHijdra_Data_Dictionary.csv")
    build_dictionary(REDCAP / "AutoHijdra_Blinded_Reference_Data_Dictionary.csv", blinded=True)
    build_repeat_mapping(REDCAP / "repeating_instruments.csv")
    build_import_example(REDCAP / "synthetic_repeat_import.csv")
    print("Generated REDCap dictionaries and mappings")


if __name__ == "__main__":
    main()
