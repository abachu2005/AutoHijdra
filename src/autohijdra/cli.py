"""AutoHijdra command-line interface."""

from __future__ import annotations

import importlib.util
import importlib.resources
import json
import platform
import sys
from importlib import metadata
from pathlib import Path
from typing import Any, Annotated

import typer

from autohijdra.application import CaseStore
from autohijdra.export import export_bundle
from autohijdra.io import load_dicom_series, save_nifti
from autohijdra.pipeline import run_imported_mask_case, run_local_model_case
from autohijdra.review import ReviewSession
from autohijdra.segmentation import NnUNetBackend, NnUNetConfig

app = typer.Typer(no_args_is_help=True, help="Local-first Hijdra review tools.")


def _read_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise typer.BadParameter(f"cannot read JSON: {error}", param_hint="path") from error
    if not isinstance(value, dict):
        raise typer.BadParameter("expected a JSON object", param_hint="path")
    return value


@app.command()
def doctor() -> None:
    """Report runtime and optional desktop readiness."""
    typer.echo(f"Python: {platform.python_version()}")
    typer.echo(f"Platform: {platform.platform()}")
    for package in ("autohijdra", "pydantic", "numpy", "nibabel", "pydicom", "scipy", "typer"):
        try:
            version = metadata.version(package)
        except metadata.PackageNotFoundError:
            version = "not installed"
        typer.echo(f"{package}: {version}")
    desktop = all(importlib.util.find_spec(name) is not None for name in ("PySide6", "pyqtgraph"))
    typer.echo(f"Desktop: {'available' if desktop else 'not installed (optional)'}")


@app.command("inspect")
def inspect_case(path: Annotated[Path, typer.Argument(exists=True, dir_okay=False)]) -> None:
    """Print a concise case/review summary."""
    payload = _read_object(path)
    regions = payload.get("regions", {})
    statuses: dict[str, int] = {}
    if isinstance(regions, dict):
        for region in regions.values():
            status = region.get("status", "unknown") if isinstance(region, dict) else "unknown"
            statuses[str(status)] = statuses.get(str(status), 0) + 1
    typer.echo(f"Case: {payload.get('case_id') or path.stem}")
    typer.echo(f"Regions: {len(regions) if isinstance(regions, (dict, list)) else 0}")
    typer.echo(f"Approval valid: {bool(payload.get('approval_valid', False))}")
    typer.echo(f"Statuses: {json.dumps(statuses, sort_keys=True)}")


@app.command()
def run(
    input_path: Annotated[Path, typer.Argument(exists=True)],
    mask: Annotated[Path | None, typer.Option("--mask", exists=True, dir_okay=False)] = None,
    model_file: Annotated[Path | None, typer.Option("--model-file", exists=True, dir_okay=False)] = None,
    model_sha256: Annotated[str | None, typer.Option("--model-sha256")] = None,
    nnunet_executable: Annotated[str, typer.Option("--nnunet-executable")] = "nnUNetv2_predict",
    nnunet_results: Annotated[Path | None, typer.Option("--nnunet-results", exists=True, file_okay=False)] = None,
    atlas_directory: Annotated[Path | None, typer.Option("--atlas-directory", exists=True, file_okay=False)] = None,
    output: Annotated[Path, typer.Option("--output", "-o")] = Path("cases"),
) -> None:
    """Run the shared pipeline with an imported mask.

    Local nnU-Net execution is configured independently because its runtime and
    weights are intentionally not bundled in the lightweight application.
    """
    identifier = input_path.name.removesuffix(".nii.gz").removesuffix(".nii")
    processing_path = input_path
    if input_path.is_dir():
        processing_path = output / ".artifacts" / identifier / "ct.nii.gz"
        processing_path.parent.mkdir(parents=True, exist_ok=True)
        save_nifti(load_dicom_series(input_path), processing_path)
    if atlas_directory is None:
        typer.echo("Processing requires --atlas-directory with the registered anatomy package.", err=True)
        raise typer.Exit(2)
    if mask is not None:
        session, evidence = run_imported_mask_case(
            processing_path, mask, case_id=identifier, atlas_directory=atlas_directory
        )
    else:
        if model_file is None or not model_sha256 or nnunet_results is None:
            typer.echo(
                "CT-only processing requires --model-file, --model-sha256, and "
                "--nnunet-results for the local research model.",
                err=True,
            )
            raise typer.Exit(2)
        backend = NnUNetBackend(
            NnUNetConfig(
                executable=nnunet_executable,
                dataset="001",
                configuration="3d_fullres",
                fold="0",
                checkpoint_name=model_file.name,
                environment={"nnUNet_results": str(nnunet_results.resolve())},
            ),
            {model_file: model_sha256},
        )
        session, evidence = run_local_model_case(
            processing_path,
            backend,
            case_id=identifier,
            artifact_directory=output / ".artifacts" / identifier,
            atlas_directory=atlas_directory,
        )
    destination = CaseStore(output).save(
        identifier,
        {**session.to_dict(), "evidence": evidence},
    )
    typer.echo(str(destination))


@app.command("imported-mask")
def imported_mask(
    image: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    mask: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    proposals: Annotated[Path | None, typer.Option("--proposals", exists=True)] = None,
    case_id: Annotated[str | None, typer.Option("--case-id")] = None,
    output: Annotated[Path, typer.Option("--output", "-o")] = Path("cases"),
    atlas_directory: Annotated[Path, typer.Option("--atlas-directory", exists=True, file_okay=False)] = ...,
) -> None:
    identifier = case_id or image.stem
    if proposals is not None:
        proposal_data = _read_object(proposals)
        dependencies = {"flow": "explicit-proposals"}
        session = ReviewSession.from_proposals(proposal_data, dependencies, case_id=identifier)
        payload = session.to_dict()
    else:
        session, evidence = run_imported_mask_case(
            image, mask, case_id=identifier, atlas_directory=atlas_directory,
            artifact_directory=output / ".artifacts" / identifier,
        )
        payload = {**session.to_dict(), "evidence": evidence}
    destination = CaseStore(output).save(identifier, payload)
    typer.echo(str(destination))


@app.command()
def batch(
    input_directory: Annotated[Path, typer.Argument(exists=True, file_okay=False)],
    output: Annotated[Path, typer.Option("--output", "-o")] = Path("cases"),
    atlas_directory: Annotated[Path, typer.Option("--atlas-directory", exists=True, file_okay=False)] = ...,
) -> None:
    """Process ``*_ct.nii[.gz]``/``*_seg.nii[.gz]`` imported-mask pairs."""
    images = sorted(
        path for path in input_directory.rglob("*_ct.nii*") if path.is_file()
    )
    failures = 0
    for image in images:
        stem = image.name.replace("_ct.nii.gz", "").replace("_ct.nii", "")
        candidates = (
            image.with_name(f"{stem}_seg.nii.gz"),
            image.with_name(f"{stem}_seg.nii"),
        )
        mask = next((candidate for candidate in candidates if candidate.is_file()), None)
        if mask is None:
            failures += 1
            typer.echo(f"{stem}: missing paired segmentation", err=True)
            continue
        try:
            session, evidence = run_imported_mask_case(
                image, mask, case_id=stem, atlas_directory=atlas_directory,
                artifact_directory=output / ".artifacts" / stem,
            )
            path = CaseStore(output).save(
                stem, {**session.to_dict(), "evidence": evidence}
            )
            typer.echo(str(path))
        except Exception as error:
            failures += 1
            typer.echo(f"{stem}: {error}", err=True)
    if not images or failures:
        raise typer.Exit(2)


@app.command("estimate")
def estimate_case(
    case_path: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    research_unvalidated: Annotated[bool, typer.Option("--research-unvalidated")] = False,
) -> None:
    """Explicitly generate uncalibrated proposals in a saved artifact-backed case."""
    if not research_unvalidated:
        typer.echo("Requires --research-unvalidated: estimates are not validated clinical scores.", err=True)
        raise typer.Exit(2)
    from autohijdra.application.estimates import apply_estimates

    store = CaseStore(case_path.parent)
    loaded = store.load_versioned(case_path.stem)
    document = apply_estimates(loaded.data)
    store.save_checked(case_path.stem, document, expected_token=loaded.token)
    typer.echo("Research estimates saved; reviewed scores were not automatically assigned.")
    typer.echo(json.dumps(document["evidence"]["estimates"]["totals"]))


@app.command("export")
def export_case(
    case_path: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    output: Annotated[Path, typer.Option("--output", "-o")] = Path("export"),
) -> None:
    """Write JSON, CSV, HTML, and reproducibility manifest."""
    payload = _read_object(case_path)
    evidence = payload.get("evidence", {})
    dependencies = evidence.get("dependencies", {}) if isinstance(evidence, dict) else {}
    input_hashes = {
        key: str(value)
        for key, value in dependencies.items()
        if str(key).endswith("_sha256")
    }
    segmentation = evidence.get("segmentation", {}) if isinstance(evidence, dict) else {}
    models = [segmentation] if isinstance(segmentation, dict) and segmentation else []
    written = export_bundle(
        payload,
        output,
        dependency_fingerprint=str(payload.get("dependency_fingerprint", "unknown")),
        input_hashes=input_hashes,
        models=models,
    )
    for path in written:
        typer.echo(str(path))


@app.command("models")
def models_info() -> None:
    """Describe model availability without downloading anything."""
    text = (
        importlib.resources.files("autohijdra.resources")
        .joinpath("models.json")
        .read_text(encoding="utf-8")
    )
    payload = json.loads(text)
    for model in payload["models"]:
        typer.echo(
            f"{model['id']}: {model['configuration']}, {model['license']}, "
            f"bundled={model['redistribution']}"
        )


@app.command()
def desktop(case_path: Annotated[Path | None, typer.Argument(exists=True)] = None) -> None:
    """Launch the optional desktop reviewer."""
    from autohijdra.desktop import launch

    try:
        raise typer.Exit(launch(str(case_path) if case_path else None))
    except RuntimeError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from error


if __name__ == "__main__":
    app()
