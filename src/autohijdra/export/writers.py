"""Versioned machine-readable and printable exports."""

from __future__ import annotations

import csv
import hashlib
import html
import json
import platform
import re
import shutil
import sys
import tempfile
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any, Iterable, Mapping

from autohijdra.application import atomic_write_json, to_plain_data
from autohijdra.domain import CISTERN_REGIONS, Region, VENTRICLE_REGIONS
from autohijdra.review import ReviewSession, verify_artifact_metadata

EXPORT_SCHEMA_VERSION = "1.0"
_SENSITIVE_KEYS = {
    "patient_name", "patient_id", "patient_birth_date", "accession_number",
    "medical_record_number", "mrn", "source_path", "source_paths", "dicom_path",
    "note", "notes", "free_text", "amendment_reason", "path",
}


_REDACTED_PATH = "[redacted-path]"
_HOME_SENTINEL = "\x00autohijdra-home\x00"
_PATH_BODY = r"""[^\s"'`<>|,;()\[\]{}]"""
# An absolute path inside longer text. The lookbehind keeps URLs, relative
# paths, dates and "SAH/IVH"-style text intact: a path must not continue a
# word, a number, a URL scheme or an earlier redaction marker.
_EMBEDDED_PATH = re.compile(
    r"(?<![A-Za-z0-9:/\\\].\-_~])(?:"
    + re.escape(_HOME_SENTINEL) + rf"{_PATH_BODY}*"
    + rf"|~?/(?=[A-Za-z_.~]){_PATH_BODY}+(?:/{_PATH_BODY}*)+"
    + rf"|~/{_PATH_BODY}*"
    + rf"|[A-Za-z]:[\\/]{_PATH_BODY}*"
    + rf"|\\\\{_PATH_BODY}+"
    # A directory name with a space splits a path; take the rest with it.
    + r")(?:(?: [^\s/\\\"'<>|,;()]+){1,2}[/\\]" + rf"{_PATH_BODY}*)*"
)
_WHOLE_PATH = re.compile(
    r"(?:" + re.escape(_HOME_SENTINEL) + r"|~?/(?=[A-Za-z_.~])|~[\\/]|~$|[A-Za-z]:[\\/]|\\\\)"
)


def _home_strings() -> tuple[str, ...]:
    """Spellings of the home directory to treat as a path wherever they occur."""
    try:
        home = str(Path.home())
    except (RuntimeError, OSError):
        return ()
    if len(home) < 4:  # "/" or "C:\\" would match almost anything
        return ()
    return tuple(dict.fromkeys((home, home.replace("\\", "/"), home.replace("/", "\\"))))


def redact_paths(text: str) -> str:
    """Remove absolute filesystem paths and the home directory from one string.

    A value that is a path keeps only its final component, so a reader can
    still tell ``template_2mm.nii.gz`` from ``3d_checkpoint_best.pth`` without
    learning the directory layout or account name. A path inside longer text
    is replaced outright. Applying the function twice changes nothing.
    """
    if not text or not any(mark in text for mark in ("/", "\\", "~")):
        return text
    homes = _home_strings()
    account = re.split(r"[\\/]", homes[0])[-1] if homes else ""
    marked = re.sub(r"(?<![A-Za-z0-9])file:/+", "/", text)  # file URLs are local paths
    for home in homes:
        marked = marked.replace(home, _HOME_SENTINEL)
    if "\n" not in marked and _WHOLE_PATH.match(marked):
        if marked.startswith(_HOME_SENTINEL):
            remainder = marked[len(_HOME_SENTINEL):]
            parts = [part for part in re.split(r"[\\/]", remainder) if part]
            keep = bool(parts)
        else:
            parts = [part for part in re.split(r"[\\/]", marked) if part and part != "~"]
            if re.match(r"[A-Za-z]:", marked):
                parts = parts[1:]
            # "/home/name" and "/data" say nothing but where; "~/file" names a file.
            keep = len(parts) > (0 if marked.startswith("~") else 2)
        name = parts[-1] if parts else ""
        if keep and name and name != account and _HOME_SENTINEL not in name:
            return f"{_REDACTED_PATH}/{name}"
        return _REDACTED_PATH
    def embedded(match: re.Match[str]) -> str:
        # A full stop that ends the sentence belongs to the prose, not to the path.
        found = match.group(0)
        return _REDACTED_PATH + found[len(found.rstrip(".")):]

    return _EMBEDDED_PATH.sub(embedded, marked).replace(_HOME_SENTINEL, _REDACTED_PATH)


def _redact(value: Any, *, include_sensitive: bool) -> Any:
    plain = to_plain_data(value)
    if include_sensitive:
        return plain
    if isinstance(plain, Mapping):
        redacted: dict[str, Any] = {}
        for key, item in plain.items():
            if key.lower() in _SENSITIVE_KEYS or key.lower().endswith("_path"):
                continue
            name = "artifact_metadata" if key == "artifact_metadata_json" else redact_paths(key)
            base, suffix = name, 2
            while name in redacted:  # two paths that share a file name stay distinct
                name, suffix = f"{base} ({suffix})", suffix + 1
            redacted[name] = _redact(
                json.loads(item) if key == "artifact_metadata_json" else item,
                include_sensitive=False,
            )
        return redacted
    if isinstance(plain, list):
        return [_redact(item, include_sensitive=False) for item in plain]
    if isinstance(plain, str):
        return redact_paths(plain)
    return plain


def _snapshot_provenance(metadata: Any) -> tuple[dict[str, Any], list[Any]]:
    """Input hashes and model provenance recorded in one evidence snapshot.

    Explicit ``input_hashes`` and ``models`` entries win. Otherwise they are
    read from where the pipeline records them: ``dependencies`` (``*_sha256``
    and the model backend's provenance), ``artifacts`` (per-file SHA-256) and
    ``segmentation``. ``metadata`` must already be redacted so that the
    manifest and the exported review agree exactly.
    """
    if not isinstance(metadata, Mapping):
        return {}, []
    dependencies = metadata.get("dependencies")
    dependencies = dependencies if isinstance(dependencies, Mapping) else {}
    explicit_inputs = metadata.get("input_hashes")
    if isinstance(explicit_inputs, Mapping):
        inputs = dict(explicit_inputs)
    else:
        inputs = {
            key: value for key, value in dependencies.items()
            if key.endswith("_sha256") and isinstance(value, str)
        }
        artifacts = metadata.get("artifacts")
        for name, artifact in (artifacts.items() if isinstance(artifacts, Mapping) else ()):
            if (
                isinstance(artifact, Mapping) and isinstance(artifact.get("sha256"), str)
                # The pipeline already lists unchanged inputs under dependencies.
                and inputs.get(f"{name}_sha256") != artifact["sha256"]
            ):
                inputs[f"{name}_artifact_sha256"] = artifact["sha256"]
        inputs = dict(sorted(inputs.items()))
    explicit_models = metadata.get("models")
    if isinstance(explicit_models, list):
        models = list(explicit_models)
    else:
        segmentation = metadata.get("segmentation")
        models = []
        if isinstance(segmentation, Mapping):
            entry = dict(segmentation)
            if dependencies.get("model") is not None:
                entry["model"] = dependencies["model"]
            models.append(entry)
    return inputs, models


def _export_view(data: Any, revision_id: str | None = None) -> tuple[Any, str]:
    """Resolve finalized output only from a validated immutable revision."""
    plain = data.to_dict() if isinstance(data, ReviewSession) else to_plain_data(data)
    if not isinstance(plain, Mapping) or plain.get("schema_version") not in {"1.0", "1.1", "1.2"}:
        if revision_id is not None:
            raise ValueError("revision selection requires a review session")
        return plain, "draft"
    session = ReviewSession.from_dict(plain)
    revision = None
    if revision_id is not None:
        revision = next((item for item in session.revisions if item.revision_id == revision_id), None)
        if revision is None:
            raise ValueError(f"unknown finalized revision: {revision_id}")
    elif session.is_approved:
        revision = session.revisions[-1]
    if revision is None:
        # Do not attach old finalized revisions or mutable external evidence.
        draft = session.to_dict()
        draft.pop("revisions")
        return draft, "draft"
    snapshot = to_plain_data(revision)
    if "artifacts" in revision.artifact_metadata:
        verify_artifact_metadata(revision.artifact_metadata)
    return {
        "case_id": session.case_id,
        "dependency_fingerprint": revision.dependency_fingerprint,
        "regions": snapshot["regions"],
        "revision": snapshot,
        "reviewer_id": revision.reviewer_id,
        "notes": revision.notes,
        "amendment_reason": revision.amendment_reason,
        "active_review_seconds": revision.active_review_seconds,
        "artifact_metadata": revision.artifact_metadata,
    }, "finalized"


def _payload(
    data: Any, *, include_sensitive: bool = False, revision_id: str | None = None,
) -> dict[str, Any]:
    plain, state = _export_view(data, revision_id)
    return {
        "export_schema_version": EXPORT_SCHEMA_VERSION,
        "exported_at": datetime.now(UTC).isoformat(),
        "review_state": state,
        "data": _redact(plain, include_sensitive=include_sensitive),
        "reviewed_totals": _totals(plain),
    }


def export_json(
    data: Any, path: str | Path, *, include_sensitive: bool = False,
    revision_id: str | None = None,
) -> Path:
    destination = Path(path)
    atomic_write_json(destination, _payload(data, include_sensitive=include_sensitive, revision_id=revision_id))
    return destination


def _regions(data: Any) -> list[dict[str, Any]]:
    plain = to_plain_data(data)
    if isinstance(plain, Mapping) and "regions" in plain:
        plain = plain["regions"]
    if isinstance(plain, Mapping):
        rows = [
            {"region_id": key, **(dict(value) if isinstance(value, Mapping) else {"grade": value})}
            for key, value in plain.items()
        ]
    elif isinstance(plain, list):
        rows = [dict(item) for item in plain if isinstance(item, Mapping)]
    else:
        raise ValueError("export data must contain a region mapping or list")
    identifiers = [str(row.get("region_id")) for row in rows]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("export contains duplicate region IDs")
    return rows


def _current_rows(data: Any) -> list[dict[str, Any]]:
    rows = _regions(data)
    fingerprint = data.get("dependency_fingerprint") if isinstance(data, Mapping) else None
    for row in rows:
        if (
            row.get("status") not in {"accepted", "overridden"}
            or (
                fingerprint is not None
                and row.get("reviewed_dependency_fingerprint") != fingerprint
            )
        ):
            row["reviewed_grade"] = None
    return rows


def _totals(data: Any) -> dict[str, int | None]:
    rows = _current_rows(data)
    return {
        "cistern": _reviewed_subtotal(rows, CISTERN_REGIONS),
        "ventricle": _reviewed_subtotal(rows, VENTRICLE_REGIONS),
        "total": _reviewed_total(rows),
    }


def _reviewed_total(rows: Iterable[Mapping[str, Any]]) -> int | None:
    materialized = list(rows)
    expected = {region.value for region in Region}
    if {str(row.get("region_id")) for row in materialized} != expected:
        return None
    total = 0
    for row in materialized:
        grade = row.get("reviewed_grade")
        if type(grade) is not int or grade not in range(4):
            return None
        total += grade
    return total


def _reviewed_subtotal(
    rows: Iterable[Mapping[str, Any]], regions: Iterable[Region]
) -> int | None:
    wanted = {region.value for region in regions}
    selected = [row for row in rows if str(row.get("region_id")) in wanted]
    if {str(row.get("region_id")) for row in selected} != wanted:
        return None
    grades = [row.get("reviewed_grade") for row in selected]
    return sum(grades) if all(type(grade) is int and grade in range(4) for grade in grades) else None


def _csv_safe(value: Any) -> Any:
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def _estimate_metadata(plain: Any) -> dict[str, Any]:
    """Read estimates only from the selected review snapshot, never live evidence."""
    if not isinstance(plain, Mapping):
        return {}
    metadata_value = plain.get("artifact_metadata", plain.get("artifact_metadata_json", {}))
    if isinstance(metadata_value, str):
        metadata_value = json.loads(metadata_value)
    if not isinstance(metadata_value, Mapping):
        return {}
    estimates = metadata_value.get("estimates", {})
    return dict(estimates) if isinstance(estimates, Mapping) else {}


def export_csv(data: Any, path: str | Path, *, revision_id: str | None = None) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    plain, state = _export_view(data, revision_id)
    rows = _current_rows(_redact(plain, include_sensitive=False))
    columns = ["record_type", "region_id", "proposed_grade", "reviewed_grade", "status", "note", "review_state", "revision_id",
               "proposal_method", "estimate_status"]
    estimates = _estimate_metadata(plain)
    selected_id = plain.get("revision", {}).get("revision_id", "") if isinstance(plain, Mapping) else ""
    total = _reviewed_total(rows)
    with destination.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: _csv_safe(value) for key, value in {
                "record_type": "region", **row, "review_state": state,
                "revision_id": selected_id,
                "proposal_method": estimates.get("regions", {}).get(row["region_id"], {}).get("method", ""),
                "estimate_status": estimates.get("status", ""),
            }.items()})
        summaries = (
            ("CISTERN_TOTAL", _reviewed_subtotal(rows, CISTERN_REGIONS)),
            ("VENTRICLE_TOTAL", _reviewed_subtotal(rows, VENTRICLE_REGIONS)),
            ("TOTAL", total),
        )
        for label, value in summaries:
            writer.writerow({
                "record_type": "summary",
                "region_id": label,
                "reviewed_grade": "" if value is None else value,
                "review_state": state,
                "revision_id": selected_id,
            })
        for label, key in (("ESTIMATED_CISTERN_TOTAL", "cistern"),
                           ("ESTIMATED_VENTRICLE_TOTAL", "ventricle"),
                           ("ESTIMATED_TOTAL", "total")):
            if estimates:
                writer.writerow({
                    "record_type": "unreviewed_estimate", "region_id": label,
                    "proposed_grade": estimates.get("totals", {}).get(key),
                    "reviewed_grade": "", "review_state": state,
                    "revision_id": selected_id, "estimate_status": estimates.get("status", ""),
                })
    return destination


def export_manifest(
    path: str | Path,
    *,
    dependency_fingerprint: str,
    input_hashes: Mapping[str, str] | None = None,
    models: Iterable[Mapping[str, Any]] = (),
    artifacts: Mapping[str, str] | None = None,
    revision: Mapping[str, Any] | None = None,
) -> Path:
    packages: dict[str, str] = {}
    for package in ("autohijdra", "numpy", "pydantic", "nibabel", "pydicom", "scipy"):
        try:
            packages[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            packages[package] = "not-installed"
    manifest = {
        "manifest_schema_version": EXPORT_SCHEMA_VERSION,
        "created_at": datetime.now(UTC).isoformat(),
        "dependency_fingerprint": dependency_fingerprint,
        "input_hashes": _redact(dict(input_hashes or {}), include_sensitive=False),
        "models": _redact([to_plain_data(model) for model in models], include_sensitive=False),
        "artifacts": dict(artifacts or {}),
        "revision": _redact(revision, include_sensitive=False) if revision is not None else None,
        "runtime": {"python": sys.version.split()[0], "platform": platform.platform()},
        "packages": packages,
    }
    destination = Path(path)
    atomic_write_json(destination, manifest)
    return destination


def export_html(
    data: Any, path: str | Path, *, title: str = "AutoHijdra Review",
    revision_id: str | None = None,
) -> Path:
    plain, state = _export_view(data, revision_id)
    rows = _current_rows(_redact(plain, include_sensitive=False))
    total = _reviewed_total(rows)
    cistern = _reviewed_subtotal(rows, CISTERN_REGIONS)
    ventricle = _reviewed_subtotal(rows, VENTRICLE_REGIONS)
    selected_id = plain.get("revision", {}).get("revision_id", "") if isinstance(plain, Mapping) else ""
    reviewer_id = plain.get("reviewer_id") or "" if isinstance(plain, Mapping) else ""
    estimates = _estimate_metadata(plain)
    estimate_note = ""
    if estimates:
        estimate_note = (
            "<p><strong>Research estimates — unreviewed, uncalibrated.</strong> "
            "Proposals may use heuristic morphology rules. They are not confirmed scores. "
            "Estimated cisternal /30, ventricular /12, combined /42: "
            + html.escape(" / ".join(str(estimates.get("totals", {}).get(key))
                                    for key in ("cistern", "ventricle", "total")))
            + ".</p>"
        )
    body = "\n".join(
        "<tr>"
        f"<td>{html.escape(str(row.get('region_id', '')))}</td>"
        f"<td>{html.escape(str(row.get('proposed_grade', '')))}</td>"
        f"<td>{html.escape(str(row.get('reviewed_grade', '')))}</td>"
        f"<td>{html.escape(str(row.get('status', '')))}</td>"
        "</tr>"
        for row in rows
    )
    document = f"""<!doctype html>
<html><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>body{{font:14px sans-serif;max-width:900px;margin:2rem auto}}table{{border-collapse:collapse;width:100%}}th,td{{border:1px solid #999;padding:.4rem;text-align:left}}@media print{{body{{margin:0}}}}</style>
</head><body><h1>{html.escape(title)}</h1>
<p>Review state: {state}. Numeric ranges: cisternal 0–30; ventricular 0–12; total 0–42.</p>
<p>Revision: {html.escape(str(selected_id))}. Reviewer: {html.escape(str(reviewer_id))}.</p>
{estimate_note}
<table><thead><tr><th>Region</th><th>Proposal</th><th>Reviewed</th><th>Status</th></tr></thead>
<tbody>{body}</tbody><tfoot>
<tr><th>Cisternal subtotal</th><th></th><th>{html.escape(str(cistern if cistern is not None else "Incomplete"))}</th><th></th></tr>
<tr><th>Ventricular subtotal</th><th></th><th>{html.escape(str(ventricle if ventricle is not None else "Incomplete"))}</th><th></th></tr>
<tr><th>Total</th><th></th><th>{html.escape(str(total if total is not None else "Incomplete"))}</th><th></th></tr>
</tfoot></table>
</body></html>
"""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(document, encoding="utf-8")
    return destination


def export_bundle(
    data: Any,
    directory: str | Path,
    *,
    dependency_fingerprint: str,
    input_hashes: Mapping[str, str] | None = None,
    models: Iterable[Mapping[str, Any]] = (),
    revision_id: str | None = None,
) -> list[Path]:
    # Freeze caller-owned data once so all formats observe one working state.
    data = json.loads(json.dumps(
        data.to_dict() if isinstance(data, ReviewSession) else to_plain_data(data),
        allow_nan=False,
    ))
    plain, _ = _export_view(data, revision_id)
    declared_dependency = plain.get("dependency_fingerprint") if isinstance(plain, Mapping) else None
    if declared_dependency is not None and declared_dependency != dependency_fingerprint:
        raise ValueError("export dependency must match the selected review snapshot")
    revision = plain.get("revision") if isinstance(plain, Mapping) else None
    requested_models = _redact([to_plain_data(model) for model in models], include_sensitive=False)
    if revision is not None:
        # A finalized export states the provenance frozen in its own snapshot;
        # anything the caller supplies may only confirm it.
        snapshot_inputs, snapshot_models = _snapshot_provenance(_redact(
            json.loads(revision.get("artifact_metadata_json", "{}")), include_sensitive=False,
        ))
        if input_hashes is not None and _redact(
            dict(input_hashes), include_sensitive=False
        ) != snapshot_inputs:
            raise ValueError("input hashes do not match the finalized metadata snapshot")
        if requested_models and requested_models != snapshot_models:
            raise ValueError("models do not match the finalized metadata snapshot")
        input_hashes, models = snapshot_inputs, snapshot_models
    elif isinstance(plain, Mapping) and (input_hashes is None or not requested_models):
        # A draft carries the provenance of its working evidence unless the
        # caller states it.
        draft_metadata = plain.get("artifact_metadata_json", "{}")
        draft_inputs, draft_models = _snapshot_provenance(_redact(
            json.loads(draft_metadata) if isinstance(draft_metadata, str) else draft_metadata,
            include_sensitive=False,
        ))
        if input_hashes is None:
            input_hashes = draft_inputs
        if not requested_models:
            models = draft_models
    target = Path(directory)
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.", dir=target.parent))
    try:
        review_paths = [
            export_json(data, staging / "review.json", revision_id=revision_id),
            export_csv(data, staging / "review.csv", revision_id=revision_id),
            export_html(data, staging / "review.html", revision_id=revision_id),
        ]
        artifact_hashes = {path.name: sha256_file(path) for path in review_paths}
        export_manifest(
            staging / "manifest.json",
            dependency_fingerprint=dependency_fingerprint,
            input_hashes=input_hashes,
            models=models,
            artifacts=artifact_hashes,
            revision=revision,
        )
        verify_bundle(staging)
        backup = target.with_name(f".{target.name}.previous")
        if backup.exists():
            shutil.rmtree(backup)
        if target.exists():
            target.replace(backup)
        staging.replace(target)
        if backup.exists():
            shutil.rmtree(backup)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        backup = target.with_name(f".{target.name}.previous")
        if backup.exists() and not target.exists():
            backup.replace(target)
        raise
    return [target / name for name in ("review.json", "review.csv", "review.html", "manifest.json")]


def verify_bundle(directory: str | Path) -> None:
    target = Path(directory)
    manifest_path = target / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError("export manifest is missing")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, Mapping):
        raise ValueError("export manifest has no artifact hashes")
    if set(artifacts) != {"review.json", "review.csv", "review.html"}:
        raise ValueError("export manifest must contain exactly the required artifacts")
    for name, expected in artifacts.items():
        path = target / name
        if not path.is_file():
            raise ValueError(f"export artifact is missing: {name}")
        if sha256_file(path) != expected:
            raise ValueError(f"export artifact checksum mismatch: {name}")
    review = json.loads((target / "review.json").read_text(encoding="utf-8"))
    review_data = review["data"]
    if review.get("reviewed_totals") != _totals(review_data):
        raise ValueError("export reviewed totals do not match current regional grades")
    snapshot = review_data.get("revision") if isinstance(review_data, Mapping) else None
    if review.get("review_state") == "finalized":
        if not snapshot or snapshot != manifest.get("revision"):
            raise ValueError("manifest revision does not match exported snapshot")
        if snapshot["dependency_fingerprint"] != manifest["dependency_fingerprint"]:
            raise ValueError("manifest dependency does not match exported snapshot")
        snapshot_inputs, snapshot_models = _snapshot_provenance(
            snapshot.get("artifact_metadata", {})
        )
        if (
            manifest.get("input_hashes") != snapshot_inputs
            or manifest.get("models") != snapshot_models
            or review_data.get("regions") != snapshot.get("regions")
        ):
            raise ValueError("export metadata or grades do not match finalized snapshot")
    elif manifest.get("revision") is not None:
        raise ValueError("draft export cannot declare a finalized revision")


def export_review_bundle(
    data: Any, directory: str | Path, *, revision_id: str | None = None,
) -> list[Path]:
    """Export the approved snapshot, explicit historic revision, or labeled draft."""
    plain, _ = _export_view(data, revision_id)
    return export_bundle(
        data, directory,
        dependency_fingerprint=plain["dependency_fingerprint"],
        revision_id=revision_id,
    )


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
