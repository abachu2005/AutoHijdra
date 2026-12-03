"""Shared study schema helpers used by workbook and REDCap generators."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "research" / "schema" / "study_schema.json"


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    kind: str
    required: bool
    provenance: str
    sensitivity: str


def load_schema(path: Path = SCHEMA_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def region_fields(mode: str, regions: list[dict[str, str]]) -> list[Field]:
    result: list[Field] = []
    for region in regions:
        prefix = region["id"]
        if mode == "automated":
            result.extend(
                [
                    Field(f"{prefix}_grade", f"{region['label']} proposed grade", "integer:0:3", False, "derived", "research"),
                    Field(f"{prefix}_status", f"{region['label']} proposal status", "choice:grade_status", True, "derived", "research"),
                    Field(f"{prefix}_blood_ml", f"{region['label']} blood volume (mL)", "decimal:0:1000", False, "derived", "research"),
                    Field(f"{prefix}_territory_fraction", f"{region['label']} territory occupancy", "decimal:0:1", False, "derived", "research"),
                ]
            )
        elif mode == "review":
            result.extend(
                [
                    Field(f"{prefix}_proposed", f"{region['label']} original proposal", "integer:0:3", False, "derived", "research"),
                    Field(f"{prefix}_reviewed", f"{region['label']} reviewed grade", "integer:0:3", False, "observed", "research"),
                    Field(f"{prefix}_status", f"{region['label']} review status", "choice:review_status", True, "observed", "research"),
                    Field(f"{prefix}_reason", f"{region['label']} override/unknown reason code", "text", False, "observed", "restricted"),
                ]
            )
    return result


def fields_for_sheet(sheet: dict[str, Any], schema: dict[str, Any]) -> list[Field]:
    fields = [Field(*item) for item in sheet["fields"]]
    if bundle := sheet.get("region_bundle"):
        before_totals = next((i for i, field in enumerate(fields) if field.name == "cisternal_total"), len(fields))
        fields[before_totals:before_totals] = region_fields(bundle, schema["regions"])
    return fields


def sheet_map(schema: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {sheet["name"]: sheet for sheet in schema["sheets"]}


def validate_schema(schema: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    region_ids = [region["id"] for region in schema["regions"]]
    if len(region_ids) != 14 or len(region_ids) != len(set(region_ids)):
        errors.append("Schema must contain 14 unique Hijdra regions")
    if sum(region["group"] == "cistern" for region in schema["regions"]) != 10:
        errors.append("Schema must contain 10 cisternal regions")
    if sum(region["group"] == "ventricle" for region in schema["regions"]) != 4:
        errors.append("Schema must contain 4 ventricular regions")
    for sheet in schema["sheets"]:
        names = [field.name for field in fields_for_sheet(sheet, schema)]
        if len(names) != len(set(names)):
            errors.append(f"{sheet['name']} contains duplicate fields")
        missing_keys = set(sheet["unique_key"]) - set(names)
        if missing_keys:
            errors.append(f"{sheet['name']} lacks key fields: {sorted(missing_keys)}")
    return errors
