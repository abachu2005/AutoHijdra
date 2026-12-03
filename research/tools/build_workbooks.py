"""Generate production and synthetic AutoHijdra research workbooks."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.styles import Protection
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table, TableStyleInfo

try:
    from .schema import Field, fields_for_sheet, load_schema
except ImportError:  # Support direct script execution.
    from schema import Field, fields_for_sheet, load_schema

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / "research" / "templates"

NAVY = "1F4E78"
BLUE = "D9EAF7"
INPUT = "FFF2CC"
CALCULATED = "E2F0D9"
RESTRICTED = "F4CCCC"
WARNING = "FCE4D6"
WHITE = "FFFFFF"


def _safe_table(name: str) -> str:
    return "tbl_" + "".join(character for character in name if character.isalnum() or character == "_")


def _choice_formula(kind: str, schema: dict[str, Any]) -> str | None:
    if kind == "choice:regions":
        return '"' + ",".join(region["id"] for region in schema["regions"]) + '"'
    if kind.startswith("choice:"):
        key = kind.split(":", 1)[1]
        return '"' + ",".join(schema["choices"][key]) + '"'
    return None


def _apply_validation(ws: Any, column: int, field: Field, schema: dict[str, Any], rows: int) -> None:
    formula = _choice_formula(field.kind, schema)
    if formula:
        validation = DataValidation(type="list", formula1=formula, allow_blank=not field.required)
        validation.error = "Select a permitted value."
        validation.errorTitle = "Invalid value"
        validation.prompt = field.label
        validation.promptTitle = field.name
        validation.showErrorMessage = True
        validation.showInputMessage = True
        ws.add_data_validation(validation)
        validation.add(f"{get_column_letter(column)}2:{get_column_letter(column)}{rows}")
    elif field.kind.startswith(("integer:", "decimal:")):
        _, minimum, maximum = field.kind.split(":")
        validation = DataValidation(
            type="whole" if field.kind.startswith("integer") else "decimal",
            operator="between",
            formula1=minimum,
            formula2=maximum,
            allow_blank=not field.required,
        )
        validation.error = f"Enter a value from {minimum} through {maximum}."
        validation.showErrorMessage = True
        ws.add_data_validation(validation)
        validation.add(f"{get_column_letter(column)}2:{get_column_letter(column)}{rows}")
    elif field.kind == "sha256":
        letter = get_column_letter(column)
        validation = DataValidation(
            type="custom",
            formula1=f'=OR({letter}2="",LEN({letter}2)=64)',
            allow_blank=True,
        )
        validation.error = "SHA-256 values must contain 64 characters."
        validation.showErrorMessage = True
        ws.add_data_validation(validation)
        validation.add(f"{letter}2:{letter}{rows}")


def _formula_for(field: str, headers: list[str], row: int, regions: list[dict[str, str]], mode: str) -> str | None:
    col = {name: get_column_letter(index + 1) for index, name in enumerate(headers)}
    suffix = "_grade" if mode == "automated" else "_reviewed"
    cistern = [col[f"{region['id']}{suffix}"] for region in regions if region["group"] == "cistern"]
    ventricles = [col[f"{region['id']}{suffix}"] for region in regions if region["group"] == "ventricle"]
    if field == "cisternal_total":
        cells = [f"{letter}{row}" for letter in cistern]
        return f'=IF(COUNT({",".join(cells)})=10,SUM({",".join(cells)}),"")'
    if field == "ventricular_total":
        cells = [f"{letter}{row}" for letter in ventricles]
        return f'=IF(COUNT({",".join(cells)})=4,SUM({",".join(cells)}),"")'
    if field == "hijdra_total":
        c = f"{col['cisternal_total']}{row}"
        v = f"{col['ventricular_total']}{row}"
        return f'=IF(AND(ISNUMBER({c}),ISNUMBER({v})),{c}+{v},"")'
    if field == "override_count" and mode == "review":
        terms = []
        for region in regions:
            p = f"{col[region['id'] + '_proposed']}{row}"
            reviewed = f"{col[region['id'] + '_reviewed']}{row}"
            terms.append(f'--(AND(ISNUMBER({p}),ISNUMBER({reviewed}),{p}<>{reviewed}))')
        return "=" + "+".join(terms)
    return None


def _style_sheet(ws: Any, fields: list[Field], rows: int = 501) -> None:
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(fields))}{rows}"
    ws.sheet_view.showGridLines = False
    ws.row_dimensions[1].height = 34
    for cell in ws[1]:
        cell.fill = PatternFill("solid", fgColor=NAVY)
        cell.font = Font(color=WHITE, bold=True)
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    for index, field in enumerate(fields, 1):
        width = min(max(len(field.name) + 2, 14), 30)
        ws.column_dimensions[get_column_letter(index)].width = width
        fill = CALCULATED if field.provenance == "calculated" else RESTRICTED if field.sensitivity == "restricted" else INPUT
        for row in range(2, rows + 1):
            ws.cell(row, index).fill = PatternFill("solid", fgColor=fill)
            if field.provenance == "calculated":
                ws.cell(row, index).protection = Protection(locked=True)
    ws.conditional_formatting.add(
        f"A2:{get_column_letter(len(fields))}{rows}",
        FormulaRule(formula=['COUNTIF($A2:$ZZ2,"failed")>0'], fill=PatternFill("solid", fgColor=WARNING)),
    )
    ws.protection.sheet = True
    ws.protection.autoFilter = True
    ws.protection.sort = True
    ws.protection.selectUnlockedCells = True
    for row in ws.iter_rows(min_row=2, max_row=rows):
        for cell in row:
            if cell.fill.fgColor.rgb and cell.fill.fgColor.rgb.endswith(INPUT):
                cell.protection = Protection(locked=False)
    ws.print_title_rows = "1:1"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True


def _add_data_sheet(wb: Workbook, sheet: dict[str, Any], schema: dict[str, Any], synthetic: bool) -> None:
    ws = wb.create_sheet(sheet["name"])
    fields = fields_for_sheet(sheet, schema)
    headers = [field.name for field in fields]
    ws.append(headers)
    for column, field in enumerate(fields, 1):
        ws.cell(1, column).comment = __import__("openpyxl").comments.Comment(
            f"{field.label}\nType: {field.kind}\nProvenance: {field.provenance}\nSensitivity: {field.sensitivity}",
            "AutoHijdra",
        )
        _apply_validation(ws, column, field, schema, 501)
    mode = sheet.get("region_bundle", "")
    if mode:
        for row in range(2, 502):
            for field_name in ("cisternal_total", "ventricular_total", "hijdra_total", "override_count"):
                if field_name in headers:
                    ws.cell(row, headers.index(field_name) + 1).value = _formula_for(
                        field_name, headers, row, schema["regions"], mode
                    )
    _style_sheet(ws, fields)
    table = Table(displayName=_safe_table(sheet["name"]), ref=f"A1:{get_column_letter(len(fields))}501")
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    ws.add_table(table)

    if synthetic:
        _populate_synthetic(ws, headers, sheet["name"], schema)


def _populate_synthetic(ws: Any, headers: list[str], name: str, schema: dict[str, Any]) -> None:
    values: dict[str, Any] = {"study_id": "SYNTH-001", "scan_id": "SCAN-001", "run_id": "RUN-001"}
    if name == "SCREENING_LOG":
        values.update(screening_status="eligible", adult_18_plus="yes", sah_on_ncct="yes",
                      aneurysmal_source_confirmed="yes", pretreatment_ncct_available="yes",
                      adequate_image_quality="yes")
    elif name == "CASE_DATA":
        values.update(analysis_split="development", age_years=55, sex="female",
                      case_missing_status="observed", hunt_hess_grade=2, modified_fisher_grade=4)
    elif name == "IMAGING_INVENTORY":
        values.update(scan_status="selected", pretreatment="yes", rows=193, columns=229, slices=193,
                      spacing_x_mm=1, spacing_y_mm=1, spacing_z_mm=1,
                      complete_cranial_coverage="yes", artifact_status="passed")
    elif name == "PROCESSING_QC":
        values.update(ingest_status="passed", segmentation_status="passed", localization_status="warning",
                      measurement_status="passed", scoring_status="warning", requires_manual_review="yes",
                      software_version="0.1.0", model_id="synthetic", ruleset_version="synthetic",
                      dependency_fingerprint="0" * 64)
    elif name == "AUTOHIJDRA_OUTPUT":
        values.update(created_at="2026-09-29 12:00:00", overall_status="warning")
        for index, region in enumerate(schema["regions"]):
            values[f"{region['id']}_grade"] = index % 4
            values[f"{region['id']}_status"] = "proposed"
            values[f"{region['id']}_blood_ml"] = round(index * 0.1, 2)
            values[f"{region['id']}_territory_fraction"] = round((index % 4) / 4, 2)
    elif name == "ASSISTED_REVIEW":
        values.update(reader_id="READER-A", revision_id="REV-001", approval_valid="yes",
                      dependency_fingerprint="0" * 64)
        for index, region in enumerate(schema["regions"]):
            values[f"{region['id']}_proposed"] = index % 4
            values[f"{region['id']}_reviewed"] = index % 4
            values[f"{region['id']}_status"] = "accepted"
    elif name == "ADJUDICATION":
        values.update(region_id="interhemispheric_fissure", reader_1_id="READER-B",
                      reader_1_grade=1, reader_2_id="READER-C", reader_2_grade=2,
                      adjudicator_id="READER-D", final_grade=2, adjudication_status="complete",
                      rationale_code="consensus_image_review")
    elif name == "OUTCOMES":
        values.update(dci="no", dci_status="observed", acute_hydrocephalus="yes",
                      evd_placed="yes", in_hospital_mortality="no")
    elif name == "CHANGE_LOG":
        values.update(change_id="CHANGE-001", changed_at="2026-09-29 13:00:00",
                      changed_by="STAFF-A", sheet_name="CASE_DATA",
                      record_key="SYNTH-001", field_name="hunt_hess_grade",
                      old_value="unknown", new_value="2", reason_code="source_verified")
    for field, value in values.items():
        if field in headers:
            ws.cell(2, headers.index(field) + 1).value = value


def _add_readme(wb: Workbook, title: str, blinded: bool = False, restricted: bool = False) -> None:
    ws = wb.active
    ws.title = "README"
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 105
    rows = [
        ("Package", title),
        ("Schema version", "1.0.0"),
        ("Purpose", "Research data capture and processing coordination. This workbook is not a clinical system."),
        ("Critical rule", "Grade 0 means no blood. Unknown, unavailable, abstained, and ungradable values remain blank with an explicit status."),
        ("Identifiers", "Use coded study IDs in the main workbook. Keep direct identifiers only in the separate restricted linkage file."),
        ("Blinding", "Independent references must be entered only in the blinded workbook." if not blinded else "This file intentionally contains no AutoHijdra proposals or assisted-review fields."),
        ("Protection", "Worksheet protection prevents accidental formula edits; it is not encryption, access control, or a tamper-proof audit trail."),
        ("Authorization", "Clinical-record access and clinician research participation require applicable institutional approval."),
        ("Restricted file", "Store only on an institution-approved restricted system." if restricted else "Do not add MRNs, names, accessions, paths, or free-text PHI."),
    ]
    for key, value in rows:
        ws.append([key, value])
    for cell in ws[1]:
        cell.fill = PatternFill("solid", fgColor=NAVY)
        cell.font = Font(color=WHITE, bold=True)
    for row in ws.iter_rows():
        row[0].font = Font(bold=True)
        row[1].alignment = Alignment(wrap_text=True, vertical="top")


def _dictionary_sheet(wb: Workbook, schema: dict[str, Any]) -> None:
    ws = wb.create_sheet("DATA_DICTIONARY")
    headers = ["sheet", "grain", "field_name", "label", "type", "required", "provenance", "sensitivity"]
    ws.append(headers)
    for sheet in schema["sheets"]:
        for field in fields_for_sheet(sheet, schema):
            ws.append([sheet["name"], sheet["grain"], field.name, field.label, field.kind,
                       "yes" if field.required else "no", field.provenance, field.sensitivity])
    _style_sheet(ws, [Field(header, header, "text", False, "observed", "research") for header in headers], ws.max_row)
    ws.protection.sheet = False
    ws.auto_filter.ref = ws.dimensions


def _dashboard(wb: Workbook) -> None:
    ws = wb.create_sheet("DASHBOARD", 1)
    ws.sheet_view.showGridLines = False
    ws.append(["AutoHijdra study dashboard", "Value"])
    metrics = [
        ("Candidate records", '=COUNTIF(SCREENING_LOG!A2:A501,"?*")'),
        ("Eligible patients", '=COUNTIF(SCREENING_LOG!B2:B501,"eligible")'),
        ("Selected scans", '=COUNTIF(IMAGING_INVENTORY!C2:C501,"selected")'),
        ("Processing runs", '=COUNTIF(PROCESSING_QC!C2:C501,"?*")'),
        ("Failed runs", '=COUNTIF(PROCESSING_QC!D2:Q501,"failed")'),
        ("Automated complete", '=COUNT(AUTOHIJDRA_OUTPUT!BL2:BL501)'),
        ("Reviewed complete", '=COUNT(ASSISTED_REVIEW!BQ2:BQ501)'),
    ]
    for label, formula in metrics:
        ws.append([label, formula])
    ws.column_dimensions["A"].width = 35
    ws.column_dimensions["B"].width = 18
    for cell in ws[1]:
        cell.fill = PatternFill("solid", fgColor=NAVY)
        cell.font = Font(color=WHITE, bold=True)


def build_main(schema: dict[str, Any], path: Path, *, synthetic: bool = False) -> None:
    wb = Workbook()
    _add_readme(wb, "AutoHijdra Study Workbook" + (" — SYNTHETIC DEMONSTRATION" if synthetic else ""))
    for sheet in schema["sheets"]:
        _add_data_sheet(wb, sheet, schema, synthetic)
    _dictionary_sheet(wb, schema)
    _dashboard(wb)
    wb.save(path)


def build_blinded(schema: dict[str, Any], path: Path, *, synthetic: bool = False) -> None:
    wb = Workbook()
    _add_readme(wb, "AutoHijdra Blinded Independent Reference Workbook", blinded=True)
    ws = wb.create_sheet("BLINDED_REFERENCE")
    base = [
        Field("study_id", "Coded study identifier", "text", True, "coded", "research"),
        Field("scan_id", "Coded scan identifier", "text", True, "coded", "research"),
        Field("reader_id", "Coded independent reader", "text", True, "coded", "restricted"),
        Field("label_source", "Independent label source", "choice:label_source", True, "observed", "research"),
        Field("reference_status", "Reference completion status", "choice:reference_status", True, "derived", "research"),
    ]
    grades = [
        Field(f"{region['id']}_grade", f"{region['label']} grade", "integer:0:3", False, "observed", "research")
        for region in schema["regions"]
    ]
    fields = base + grades + [
        Field("cisternal_total", "Reference cisternal total", "formula", False, "calculated", "research"),
        Field("ventricular_total", "Reference ventricular total", "formula", False, "calculated", "research"),
        Field("hijdra_total", "Reference total", "formula", False, "calculated", "research"),
        Field("review_seconds", "Independent review duration", "decimal:0:100000", False, "observed", "research"),
        Field("completed_at", "Completion timestamp", "datetime", False, "observed", "limited"),
    ]
    headers = [field.name for field in fields]
    ws.append(headers)
    for index, field in enumerate(fields, 1):
        _apply_validation(ws, index, field, schema, 501)
    for row in range(2, 502):
        mode_regions = [{"id": region["id"], "group": region["group"]} for region in schema["regions"]]
        temp_headers = [name.replace("_grade", "_reviewed") if name.endswith("_grade") else name for name in headers]
        for total in ("cisternal_total", "ventricular_total", "hijdra_total"):
            ws.cell(row, headers.index(total) + 1).value = _formula_for(total, temp_headers, row, mode_regions, "review")
    _style_sheet(ws, fields)
    if synthetic:
        values = {"study_id": "SYNTH-001", "scan_id": "SCAN-001", "reader_id": "READER-B",
                  "label_source": "independent_retrospective_review", "reference_status": "complete"}
        for index, region in enumerate(schema["regions"]):
            values[f"{region['id']}_grade"] = index % 4
        for key, value in values.items():
            ws.cell(2, headers.index(key) + 1).value = value
    wb.save(path)


def build_linkage(path: Path) -> None:
    wb = Workbook()
    _add_readme(wb, "AutoHijdra Restricted Linkage Template", restricted=True)
    ws = wb.create_sheet("LINKAGE")
    headers = ["study_id", "medical_record_number", "patient_name", "date_of_birth",
               "qualifying_encounter_date", "created_by", "created_at", "linkage_status"]
    ws.append(headers)
    fields = [Field(name, name.replace("_", " ").title(), "text", True, "observed", "restricted") for name in headers]
    _style_sheet(ws, fields)
    wb.save(path)


def main() -> None:
    schema = load_schema()
    TEMPLATES.mkdir(parents=True, exist_ok=True)
    build_main(schema, TEMPLATES / "AutoHijdra_Study_Workbook.xlsx")
    build_main(schema, TEMPLATES / "AutoHijdra_Study_Workbook_SYNTHETIC.xlsx", synthetic=True)
    build_blinded(schema, TEMPLATES / "AutoHijdra_Blinded_Reference_Template.xlsx")
    build_blinded(schema, TEMPLATES / "AutoHijdra_Blinded_Reference_SYNTHETIC.xlsx", synthetic=True)
    build_linkage(TEMPLATES / "AutoHijdra_Restricted_Linkage_Template.xlsx")
    print(json.dumps({"created": sorted(path.name for path in TEMPLATES.glob("*.xlsx"))}, indent=2))


if __name__ == "__main__":
    main()
