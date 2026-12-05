"""AutoHijdra command-line interface.

Research software: nothing here is a clinical tool, and every command works
on local files only. The two commands that use the network (``models fetch``
and ``atlas build`` without ``--source``) refuse to run without an explicit
licence acknowledgement.
"""

from __future__ import annotations

import functools
import importlib.util
import json
import os
import platform
import sys
from importlib import metadata
from pathlib import Path
from typing import Annotated, Any, Callable

import typer

from autohijdra import __version__
from autohijdra.application import CaseStore, assets
from autohijdra.domain import Region
from autohijdra.export import export_review_bundle
from autohijdra.io import load_dicom_series, save_nifti
from autohijdra.io.nifti import resolve_header_policy
from autohijdra.pipeline import run_imported_mask_case, run_local_model_case
from autohijdra.review import ReviewSession
from autohijdra.segmentation import NnUNetBackend, NnUNetConfig

DEBUG_ENVIRONMENT_VARIABLE = "AUTOHIJDRA_DEBUG"
_STATE = {"debug": False}
_CLICK_EXCEPTION = next(
    base for base in typer.BadParameter.__mro__ if base.__name__ == "ClickException"
)

app = typer.Typer(
    no_args_is_help=True,
    help=(
        "Local-first tools for assisted Hijdra scoring research. Not a medical device; "
        "proposals are unvalidated and every grade needs explicit review."
    ),
)
models_app = typer.Typer(
    invoke_without_command=True,
    help="List, verify or fetch the third-party segmentation model files (never bundled).",
)
atlas_app = typer.Typer(no_args_is_help=True, help="Build or verify the anatomy atlas.")
demo_app = typer.Typer(no_args_is_help=True, help="Synthetic demo that needs no patient data.")
app.add_typer(models_app, name="models")
app.add_typer(atlas_app, name="atlas")
app.add_typer(demo_app, name="demo")


# ------------------------------------------------------------------ plumbing


def _debug_enabled() -> bool:
    value = os.environ.get(DEBUG_ENVIRONMENT_VARIABLE, "").strip().lower()
    return _STATE["debug"] or value not in {"", "0", "false", "no", "off"}


def _error_line(error: BaseException) -> str:
    message = " ".join(str(error).split())
    if isinstance(error, KeyError) and error.args:
        message = " ".join(str(error.args[0]).split())
    if isinstance(error, FileNotFoundError) and error.filename and not message:
        message = f"file not found: {error.filename}"
    # A failed nnU-Net run already names its cause in the message (the
    # backend appends the last stderr line); the full output is under --debug.
    return message or type(error).__name__


def _reports_errors(function: Callable[..., Any]) -> Callable[..., Any]:
    """Turn any failure into one ``Error:`` line and exit status 1.

    The traceback is kept for ``--debug`` or ``AUTOHIJDRA_DEBUG=1``.
    """

    @functools.wraps(function)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return function(*args, **kwargs)
        except (typer.Exit, typer.Abort, _CLICK_EXCEPTION):
            raise
        except BrokenPipeError:
            # The output was piped to a command that stopped reading (`| head`).
            try:
                os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
            except (OSError, ValueError, AttributeError):
                pass
            raise typer.Exit(0) from None
        except Exception as error:  # noqa: BLE001 - the command boundary reports everything
            if _debug_enabled():
                details = getattr(error, "details", None)
                if isinstance(details, dict):
                    for stream in ("stdout", "stderr"):
                        if details.get(stream):
                            typer.echo(f"--- {stream} ---\n{details[stream]}", err=True)
                raise
            typer.echo(f"Error: {_error_line(error)}", err=True)
            raise typer.Exit(1) from error

    return wrapper


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"autohijdra {__version__}")
        raise typer.Exit()


@app.callback()
def _main(
    version: Annotated[
        bool,
        typer.Option("--version", callback=_version_callback, is_eager=True,
                     help="Print the version and exit."),
    ] = False,
    debug: Annotated[
        bool,
        typer.Option("--debug", help=(
            "Show the full traceback when a command fails instead of one error line "
            f"(also enabled by {DEBUG_ENVIRONMENT_VARIABLE}=1)."
        )),
    ] = False,
) -> None:
    _STATE["debug"] = debug


HeaderPolicy = Annotated[
    str | None,
    typer.Option(
        "--header-policy",
        help=(
            "How to resolve a NIfTI whose qform and sform disagree: auto (default; use the "
            "sform when the difference is only the shear a qform cannot store, otherwise "
            "fail), strict (always fail), sform or qform (use that transform). Defaults to "
            "the AUTOHIJDRA_NIFTI_HEADER_POLICY environment variable, then auto."
        ),
    ),
]
AtlasDirectory = Annotated[
    Path | None,
    typer.Option(
        "--atlas-directory",
        help=(
            "Directory holding template_2mm.nii.gz and hijdra_regions_2mm.nii.gz. Defaults to "
            f"the {assets.ATLAS_ENVIRONMENT_VARIABLE} environment variable, then "
            "~/.autohijdra/atlas. Build one with `autohijdra atlas build`."
        ),
    ),
]
BloodLabels = Annotated[
    str | None,
    typer.Option(
        "--blood-labels",
        help=(
            "Comma-separated mask labels that count as blood, for example 1,2. Default: "
            "every nonzero label in the mask."
        ),
    ),
]


VentricleLabels = Annotated[
    str | None,
    typer.Option(
        "--ventricle-labels",
        help=(
            "Comma-separated mask labels that mark a ventricle or blood inside one, for "
            "example 2,3. They refine the ventricular regions. Default: none, so no label "
            "of the mask is read as a ventricle."
        ),
    ),
]


def _header_policy(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        return resolve_header_policy(value)
    except ValueError as error:
        raise typer.BadParameter(str(error), param_hint="--header-policy") from error


def _blood_labels(value: str | None, hint: str = "--blood-labels") -> tuple[int, ...] | None:
    if value is None:
        return None
    try:
        labels = tuple(int(item) for item in value.split(",") if item.strip())
    except ValueError as error:
        raise typer.BadParameter(
            "expected comma-separated positive integers, for example 1,2",
            param_hint=hint,
        ) from error
    if not labels or any(label <= 0 for label in labels) or len(set(labels)) != len(labels):
        raise typer.BadParameter(
            "expected distinct positive integers, for example 1,2", param_hint=hint
        )
    return labels


def _read_object(path: Path, hint: str = "path") -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise typer.BadParameter(f"cannot read JSON in {path}: {error}", param_hint=hint) from error
    if not isinstance(value, dict):
        raise typer.BadParameter(f"expected a JSON object in {path}", param_hint=hint)
    return value


def default_case_id(path: Path) -> str:
    """File or folder name without the NIfTI suffix: ``ct.nii.gz`` gives ``ct``."""
    name = path.name
    for suffix in (".nii.gz", ".nii"):
        if name.lower().endswith(suffix):
            return name[: -len(suffix)]
    return name


def _package_version(package: str) -> str:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return "not installed"


# -------------------------------------------------------------------- doctor


@app.command()
@_reports_errors
def doctor(
    atlas_directory: AtlasDirectory = None,
    nnunet_executable: Annotated[
        str, typer.Option("--nnunet-executable", help="nnU-Net prediction executable to look for.")
    ] = "nnUNetv2_predict",
    nnunet_results: Annotated[
        Path | None,
        typer.Option("--nnunet-results", help=(
            "nnU-Net results directory to check for the registered model files. Defaults to "
            f"{assets.MODELS_ENVIRONMENT_VARIABLE}, then ~/.autohijdra/models."
        )),
    ] = None,
) -> None:
    """Report what is installed and which optional pieces are ready.

    Never fails because something optional is missing; it only reports.
    """
    typer.echo(f"AutoHijdra: {__version__} (research use only; not a medical device)")
    typer.echo(f"Python: {platform.python_version()}")
    typer.echo(f"Platform: {platform.platform()}")
    for package in ("autohijdra", "pydantic", "numpy", "nibabel", "pydicom", "scipy",
                    "SimpleITK", "typer"):
        typer.echo(f"{package}: {_package_version(package)}")
    if importlib.util.find_spec("SimpleITK") is None:
        typer.echo("  SimpleITK is required for atlas registration; reinstall AutoHijdra.")
    desktop = all(importlib.util.find_spec(name) is not None for name in ("PySide6", "pyqtgraph"))
    typer.echo(
        "Desktop: available" if desktop
        else "Desktop: not installed (optional; pip install 'autohijdra[desktop]')"
    )

    atlas = assets.resolve_atlas_directory(atlas_directory)
    if atlas is None:
        typer.echo("Atlas: not configured (needed for imported-mask and CT-only processing)")
        typer.echo(f"  {assets.ATLAS_HELP}")
    else:
        report = assets.inspect_atlas(atlas)
        if report["valid"]:
            kind = ("matches the reference build" if report["reference_build"]
                    else "valid, but not the reference build")
            typer.echo(f"Atlas: {atlas} ({kind})")
        else:
            typer.echo(f"Atlas: {atlas} is NOT usable: {'; '.join(report['problems'])}")
            typer.echo(f"  {assets.ATLAS_HELP}")

    executable = assets.find_nnunet_executable(nnunet_executable)
    if executable is None:
        typer.echo(
            f"nnU-Net: {nnunet_executable} not found on PATH (optional; needed only for "
            "CT-only processing; pip install 'autohijdra[nnunet]' or see "
            "docs/MODEL_AND_ATLAS_SETUP.md)"
        )
    else:
        device, how = assets.detect_device(nnunet_executable)
        typer.echo(f"nnU-Net: {executable}")
        typer.echo(f"  default --device: {device} ({how})")

    results = assets.resolve_models_directory(nnunet_results)
    if results is None:
        typer.echo(
            "Model files: no directory configured (optional; `autohijdra models fetch "
            "--accept-noncommercial-license` or see docs/MODEL_AND_ATLAS_SETUP.md)"
        )
    else:
        typer.echo(f"Model files under {results}:")
        for row in assets.verify_model_files(results):
            typer.echo(f"  {row['status']:9} {row['model']}: {row['path']}")


# ------------------------------------------------------------------- inspect


@app.command("inspect")
@_reports_errors
def inspect_case(
    path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="Saved case JSON.")],
) -> None:
    """Print a case summary: each region's proposal, review status and totals."""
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
    if isinstance(regions, dict):
        for name, region in regions.items():
            if isinstance(region, dict):
                typer.echo(
                    f"  {name}: proposed={_show(region.get('proposed_grade'))} "
                    f"reviewed={_show(region.get('reviewed_grade'))} "
                    f"status={region.get('status', 'unknown')}"
                )
    if payload.get("schema_version") in {"1.0", "1.1", "1.2"}:
        session = ReviewSession.from_dict(payload)
        typer.echo(f"Reviewed totals: {json.dumps(session.reviewed_totals)}")
        typer.echo(f"Reviewer: {session.reviewer_id or '-'}")
        for revision in session.revisions:
            typer.echo(
                f"Revision {revision.revision_number}: {revision.revision_id} "
                f"finalized {revision.finalized_at}"
            )


def _show(value: Any) -> str:
    return "-" if value is None else str(value)


# ----------------------------------------------------------------------- run


@app.command()
@_reports_errors
def run(
    input_path: Annotated[
        Path, typer.Argument(exists=True, help="CT as a NIfTI file or a DICOM series folder.")
    ],
    mask: Annotated[
        Path | None,
        typer.Option("--mask", exists=True, dir_okay=False,
                     help="Existing blood mask on the CT grid; skips the segmentation model."),
    ] = None,
    blood_labels: BloodLabels = None,
    ventricle_labels: VentricleLabels = None,
    case_id: Annotated[
        str | None,
        typer.Option("--case-id", help="Pseudonymous case identifier. Default: the input name."),
    ] = None,
    model_file: Annotated[
        Path | None,
        typer.Option("--model-file", exists=True, dir_okay=False, help=(
            "Checkpoint inside the nnU-Net results tree. Default: the registered checkpoint "
            "of --model-id under --nnunet-results."
        )),
    ] = None,
    model_sha256: Annotated[
        str | None,
        typer.Option("--model-sha256", help=(
            "Expected SHA-256 of the checkpoint. Default: the value pinned in the model "
            "registry for --model-id."
        )),
    ] = None,
    model_id: Annotated[
        str, typer.Option("--model-id", help="Registered model (see `autohijdra models`).")
    ] = assets.DEFAULT_MODEL_ID,
    companion_sha256: Annotated[
        list[str] | None,
        typer.Option("--companion-sha256", help=(
            "NAME=SHA256 for plans.json or dataset.json beside the checkpoint's folder. "
            "Needed only for a checkpoint that is not pinned in the model registry. Repeatable."
        )),
    ] = None,
    nnunet_executable: Annotated[
        str, typer.Option("--nnunet-executable", help="nnU-Net prediction executable.")
    ] = "nnUNetv2_predict",
    nnunet_results: Annotated[
        Path | None,
        typer.Option("--nnunet-results", exists=True, file_okay=False, help=(
            "nnU-Net results directory (the folder that contains Dataset001_SAH). Defaults to "
            f"{assets.MODELS_ENVIRONMENT_VARIABLE}, then ~/.autohijdra/models."
        )),
    ] = None,
    configuration: Annotated[
        str | None,
        typer.Option("--configuration", help="nnU-Net configuration. Default: the registered one."),
    ] = None,
    fold: Annotated[
        str | None, typer.Option("--fold", help="nnU-Net fold. Default: the registered one.")
    ] = None,
    device: Annotated[
        str,
        typer.Option("--device", help=(
            "nnU-Net device: auto, cpu, cuda or mps. auto uses cuda only when PyTorch "
            "reports it, otherwise cpu."
        )),
    ] = "auto",
    nnunet_arg: Annotated[
        list[str] | None,
        typer.Option("--nnunet-arg", help=(
            "Extra argument passed to the nnU-Net executable, for example "
            "--nnunet-arg=--disable_tta. Repeatable; one token each."
        )),
    ] = None,
    atlas_directory: AtlasDirectory = None,
    output: Annotated[
        Path, typer.Option("--output", "-o", help="Directory for the saved case.")
    ] = Path("cases"),
    header_policy: HeaderPolicy = None,
) -> None:
    """Process one CT into a reviewable case.

    With --mask the given blood mask is used. Without it the CT is segmented
    by a local nnU-Net installation and third-party model weights, which are
    not bundled: see `autohijdra models fetch` and docs/MODEL_AND_ATLAS_SETUP.md.
    Proposals are unvalidated; nothing is a score until it is reviewed.
    """
    policy = _header_policy(header_policy)
    labels = _blood_labels(blood_labels)
    ventricles = _blood_labels(ventricle_labels, "--ventricle-labels")
    if labels is not None and mask is None:
        raise typer.BadParameter("only applies together with --mask", param_hint="--blood-labels")
    if ventricles is not None and mask is None:
        raise typer.BadParameter(
            "only applies together with --mask", param_hint="--ventricle-labels")
    if device not in {"auto", "cpu", "cuda", "mps"}:
        raise typer.BadParameter("expected auto, cpu, cuda or mps", param_hint="--device")
    identifier = case_id or default_case_id(input_path)
    atlas = assets.require_atlas_directory(atlas_directory)
    artifact_directory = output / ".artifacts" / identifier
    processing_path = input_path
    if input_path.is_dir():
        processing_path = artifact_directory / "ct.nii.gz"
        processing_path.parent.mkdir(parents=True, exist_ok=True)
        save_nifti(load_dicom_series(input_path), processing_path)
    if mask is not None:
        session, evidence = run_imported_mask_case(
            processing_path, mask, case_id=identifier, atlas_directory=atlas,
            artifact_directory=artifact_directory, blood_labels=labels,
            ventricle_labels=ventricles, header_policy=policy,
        )
    else:
        backend = _nnunet_backend(
            model_file=model_file, model_sha256=model_sha256, model_id=model_id,
            companion_sha256=companion_sha256 or [], nnunet_executable=nnunet_executable,
            nnunet_results=nnunet_results, configuration=configuration, fold=fold,
            device=device, nnunet_arg=nnunet_arg or [],
        )
        session, evidence = run_local_model_case(
            processing_path, backend, case_id=identifier,
            artifact_directory=artifact_directory, atlas_directory=atlas, header_policy=policy,
        )
    destination = CaseStore(output).save(identifier, {**session.to_dict(), "evidence": evidence})
    typer.echo(str(destination))


def _nnunet_backend(
    *, model_file: Path | None, model_sha256: str | None, model_id: str,
    companion_sha256: list[str], nnunet_executable: str, nnunet_results: Path | None,
    configuration: str | None, fold: str | None, device: str, nnunet_arg: list[str],
) -> NnUNetBackend:
    """Build the nnU-Net backend from options, filling gaps from the registry."""
    model = assets.registered_model(model_id)
    results = assets.resolve_models_directory(nnunet_results)
    if results is None or not results.is_dir():
        raise assets.AssetError(
            "CT-only processing needs the third-party model files. Pass --nnunet-results DIR, "
            "or fetch them with `autohijdra models fetch --accept-noncommercial-license` "
            "(see docs/MODEL_AND_ATLAS_SETUP.md). To use an existing blood mask instead, "
            "pass --mask."
        )
    configuration = configuration or str(model["configuration"])
    fold = fold if fold is not None else str(model["fold"])
    if model_file is None:
        base = str(model["results_directory"]).rsplit("__", 1)[0]
        model_file = (
            results / f"{base}__{configuration}" / f"fold_{fold}" / str(model["checkpoint_name"])
        )
        if not model_file.is_file():
            raise assets.AssetError(
                f"Model checkpoint not found: {model_file}. Fetch the registered files with "
                "`autohijdra models fetch --accept-noncommercial-license --destination "
                f"{results}`, or pass --model-file."
            )
    if not model_sha256:
        if model.get("sha256") and model_file.name == model["checkpoint_name"]:
            model_sha256 = str(model["sha256"])
        else:
            raise assets.AssetError(
                f"No SHA-256 is pinned in the model registry for {model_file.name}; pass "
                "--model-sha256 (and --companion-sha256 for plans.json and dataset.json)."
            )
    files: dict[Path, str] = {model_file: model_sha256}
    for item in companion_sha256:
        name, _, digest = item.partition("=")
        if name not in {"plans.json", "dataset.json"} or len(digest) != 64:
            raise typer.BadParameter(
                "expected plans.json=<64 hex digits> or dataset.json=<64 hex digits>",
                param_hint="--companion-sha256",
            )
        files[model_file.parent.parent / name] = digest
    extra = list(nnunet_arg)
    if not any(argument in {"-device", "--device"} for argument in extra):
        chosen = device
        if device == "auto":
            chosen, how = assets.detect_device(nnunet_executable)
            typer.echo(f"nnU-Net device: {chosen} ({how})", err=True)
        extra = ["-device", chosen, *extra]
    return NnUNetBackend(
        NnUNetConfig(
            executable=os.path.expanduser(nnunet_executable),
            dataset=str(model["dataset"]),
            configuration=configuration,
            fold=fold,
            checkpoint_name=model_file.name,
            extra_args=tuple(extra),
            environment={"nnUNet_results": str(results.resolve())},
        ),
        files,
    )


# ------------------------------------------------------------- imported mask


@app.command("imported-mask")
@_reports_errors
def imported_mask(
    image: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="CT as a NIfTI file.")
    ],
    mask: Annotated[
        Path,
        typer.Argument(exists=True, dir_okay=False,
                       help="Blood mask as a NIfTI file on the same voxel grid as the CT."),
    ],
    blood_labels: BloodLabels = None,
    ventricle_labels: VentricleLabels = None,
    proposals: Annotated[
        Path | None,
        typer.Option("--proposals", exists=True, help=(
            "JSON object mapping each region to a proposed grade (0-3 or null). Skips "
            "measurement and localization, so no atlas is needed and the mask is not read."
        )),
    ] = None,
    case_id: Annotated[
        str | None,
        typer.Option("--case-id", help="Pseudonymous case identifier. Default: the CT file name."),
    ] = None,
    output: Annotated[
        Path, typer.Option("--output", "-o", help="Directory for the saved case.")
    ] = Path("cases"),
    atlas_directory: AtlasDirectory = None,
    header_policy: HeaderPolicy = None,
) -> None:
    """Create a reviewable case from a CT and an existing blood mask.

    The mask is used as given and never resampled; it must lie on the CT's
    voxel grid. Every nonzero label counts as blood unless --blood-labels
    names the blood labels. No label is read as a ventricle unless
    --ventricle-labels names it. Proposals are unvalidated and nothing is a
    score until it is reviewed (`autohijdra grade`, `autohijdra finalize` or
    the desktop application).
    """
    policy = _header_policy(header_policy)
    labels = _blood_labels(blood_labels)
    ventricles = _blood_labels(ventricle_labels, "--ventricle-labels")
    identifier = case_id or default_case_id(image)
    if proposals is not None:
        proposal_data = _read_object(proposals, "--proposals")
        dependencies = {"flow": "explicit-proposals"}
        session = ReviewSession.from_proposals(proposal_data, dependencies, case_id=identifier)
        payload = session.to_dict()
    else:
        session, evidence = run_imported_mask_case(
            image, mask, case_id=identifier,
            atlas_directory=assets.require_atlas_directory(atlas_directory),
            artifact_directory=output / ".artifacts" / identifier,
            blood_labels=labels, ventricle_labels=ventricles, header_policy=policy,
        )
        payload = {**session.to_dict(), "evidence": evidence}
    destination = CaseStore(output).save(identifier, payload)
    typer.echo(str(destination))


@app.command()
@_reports_errors
def batch(
    input_directory: Annotated[
        Path, typer.Argument(exists=True, file_okay=False,
                             help="Folder searched recursively for NAME_ct.nii[.gz] files.")
    ],
    output: Annotated[
        Path, typer.Option("--output", "-o", help="Directory for the saved cases.")
    ] = Path("cases"),
    blood_labels: BloodLabels = None,
    ventricle_labels: VentricleLabels = None,
    atlas_directory: AtlasDirectory = None,
    header_policy: HeaderPolicy = None,
) -> None:
    """Process every NAME_ct.nii[.gz] with its NAME_seg.nii[.gz] blood mask.

    One line is printed per case; a case that fails does not stop the others.
    The exit status is 2 when no pair was found or any case failed.
    """
    policy = _header_policy(header_policy)
    labels = _blood_labels(blood_labels)
    ventricles = _blood_labels(ventricle_labels, "--ventricle-labels")
    atlas = assets.require_atlas_directory(atlas_directory)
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
                image, mask, case_id=stem, atlas_directory=atlas,
                artifact_directory=output / ".artifacts" / stem,
                blood_labels=labels, ventricle_labels=ventricles, header_policy=policy,
            )
            path = CaseStore(output).save(
                stem, {**session.to_dict(), "evidence": evidence}
            )
            typer.echo(str(path))
        except Exception as error:  # noqa: BLE001 - one bad case must not stop the batch
            if _debug_enabled():
                raise
            failures += 1
            typer.echo(f"{stem}: {_error_line(error)}", err=True)
    if not images:
        typer.echo(f"Error: no *_ct.nii or *_ct.nii.gz files under {input_directory}", err=True)
    if not images or failures:
        raise typer.Exit(2)


# ------------------------------------------------------------------ estimate


@app.command("estimate")
@_reports_errors
def estimate_case(
    case_path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="Saved case JSON.")],
    research_unvalidated: Annotated[
        bool,
        typer.Option("--research-unvalidated",
                     help="Acknowledge that the estimates are uncalibrated and unvalidated."),
    ] = False,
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


# -------------------------------------------------------- review and finalize


def _load_session(case_path: Path) -> tuple[CaseStore, Any, ReviewSession]:
    store = CaseStore(case_path.parent)
    loaded = store.load_versioned(case_path.stem)
    if loaded.data.get("schema_version") not in {"1.0", "1.1", "1.2"}:
        raise ValueError(f"{case_path} is not a saved AutoHijdra review case")
    return store, loaded, ReviewSession.from_dict(loaded.data)


def _save_session(store: CaseStore, case_path: Path, loaded: Any, session: ReviewSession) -> None:
    document = session.to_dict()
    preserved = {key: value for key, value in loaded.data.items() if key not in document}
    store.save_checked(case_path.stem, {**preserved, **document}, expected_token=loaded.token)


def _region_name(value: str, option: str) -> str:
    name = value.strip()
    if name not in {region.value for region in Region}:
        raise typer.BadParameter(
            f"unknown region {value!r}; regions are: "
            + ", ".join(region.value for region in Region),
            param_hint=option,
        )
    return name


def _assignment(item: str, option: str) -> tuple[str, str]:
    name, separator, value = item.partition("=")
    if not separator:
        raise typer.BadParameter(f"expected REGION=VALUE, got {item!r}", param_hint=option)
    return _region_name(name, option), value


def _grade_value(value: Any, option: str) -> int:
    try:
        grade = int(str(value).strip())
    except ValueError as error:
        raise typer.BadParameter(f"grade must be 0, 1, 2 or 3, got {value!r}",
                                 param_hint=option) from error
    if grade not in range(4):
        raise typer.BadParameter(f"grade must be 0, 1, 2 or 3, got {value!r}", param_hint=option)
    return grade


def _report_review(session: ReviewSession) -> None:
    counts: dict[str, int] = {}
    for region in session.regions.values():
        counts[region.status.value] = counts.get(region.status.value, 0) + 1
    typer.echo(f"Statuses: {json.dumps(counts, sort_keys=True)}")
    typer.echo(f"Reviewed totals: {json.dumps(session.reviewed_totals)}")


@app.command("grade")
@_reports_errors
def grade_case(
    case_path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="Saved case JSON.")],
    set_grade: Annotated[
        list[str] | None,
        typer.Option("--set", help="REGION=GRADE: enter or correct a grade (0-3). Repeatable."),
    ] = None,
    accept: Annotated[
        list[str] | None,
        typer.Option("--accept", help="REGION: accept that region's proposal. Repeatable."),
    ] = None,
    accept_all: Annotated[
        bool,
        typer.Option("--accept-all", help=(
            "Accept the proposal of every region that has one and is still pending. Other "
            "options in the same command are applied afterwards."
        )),
    ] = False,
    unknown: Annotated[
        list[str] | None,
        typer.Option("--unknown", help="REGION: record that the grade is unknown. Repeatable."),
    ] = None,
    ungradable: Annotated[
        list[str] | None,
        typer.Option("--ungradable", help="REGION: record that the region cannot be graded. Repeatable."),
    ] = None,
    note: Annotated[
        list[str] | None,
        typer.Option("--note", help=(
            "REGION=TEXT: note stored with the disposition given for that region in this "
            "command. Repeatable."
        )),
    ] = None,
    grades_file: Annotated[
        Path | None,
        typer.Option("--grades-file", exists=True, dir_okay=False, help=(
            'JSON object mapping regions to 0-3, "accept", "unknown" or "ungradable".'
        )),
    ] = None,
    reviewer: Annotated[
        str | None, typer.Option("--reviewer", help="Pseudonymous reviewer identifier.")
    ] = None,
    notes: Annotated[
        str | None, typer.Option("--notes", help="Case-level note (kept in the case, not exported).")
    ] = None,
    amendment_reason: Annotated[
        str | None,
        typer.Option("--amendment-reason", help="Why an already finalized case is being changed."),
    ] = None,
) -> None:
    """Enter, accept or correct regional grades in a saved case, without a display.

    This is the same review state the desktop application edits. Changing a
    finalized case invalidates its approval until `autohijdra finalize` is
    run again, which records a new revision. A missing grade is never zero.
    """
    store, loaded, session = _load_session(case_path)
    region_notes = dict(_assignment(item, "--note") for item in note or [])
    actions: dict[str, tuple[str, int | None]] = {}

    def plan(region: str, action: str, grade: int | None, option: str) -> None:
        if region in actions and actions[region] != (action, grade):
            raise typer.BadParameter(f"{region} is given two different dispositions",
                                     param_hint=option)
        actions[region] = (action, grade)

    if grades_file is not None:
        for name, value in _read_object(grades_file, "--grades-file").items():
            region = _region_name(str(name), "--grades-file")
            if isinstance(value, str) and value.strip().lower() in {"accept", "unknown", "ungradable"}:
                plan(region, value.strip().lower(), None, "--grades-file")
            elif isinstance(value, bool) or value is None:
                raise typer.BadParameter(
                    f'{region}: expected 0-3, "accept", "unknown" or "ungradable"',
                    param_hint="--grades-file",
                )
            else:
                plan(region, "set", _grade_value(value, "--grades-file"), "--grades-file")
    for item in set_grade or []:
        region, value = _assignment(item, "--set")
        plan(region, "set", _grade_value(value, "--set"), "--set")
    for item in accept or []:
        plan(_region_name(item, "--accept"), "accept", None, "--accept")
    for item in unknown or []:
        plan(_region_name(item, "--unknown"), "unknown", None, "--unknown")
    for item in ungradable or []:
        plan(_region_name(item, "--ungradable"), "ungradable", None, "--ungradable")
    stray = sorted(set(region_notes) - set(actions))
    if stray:
        raise typer.BadParameter(
            f"a note needs a disposition for the same region in this command: {', '.join(stray)}",
            param_hint="--note",
        )
    metadata_given = any(value is not None for value in (reviewer, notes, amendment_reason))
    if not actions and not accept_all and not metadata_given:
        raise typer.BadParameter("nothing to do; give --set, --accept, --accept-all, --unknown, "
                                 "--ungradable, --grades-file or --reviewer")

    if metadata_given:
        session.set_review_metadata(
            reviewer_id=reviewer if reviewer is not None else session.reviewer_id,
            notes=notes if notes is not None else session.notes,
            amendment_reason=(
                amendment_reason if amendment_reason is not None else session.amendment_reason
            ),
        )
    if accept_all:
        for name, region in session.regions.items():
            if (name not in actions and region.proposed_grade is not None
                    and region.status.value == "pending"):
                session.accept(name)
    for region, (action, grade) in actions.items():
        text = region_notes.get(region)
        if action == "set":
            session.override(region, int(grade), note=text)  # type: ignore[arg-type]
        elif action == "accept":
            if session.regions[region].proposed_grade is None:
                raise ValueError(
                    f"{region} has no proposal to accept; enter a grade with --set {region}=GRADE"
                )
            session.accept(region, note=text)
        elif action == "unknown":
            session.mark_unknown(region, note=text)
        else:
            session.mark_ungradable(region, note=text)
    _save_session(store, case_path, loaded, session)
    _report_review(session)
    pending = [name for name, region in session.regions.items() if region.status.value == "pending"]
    if pending:
        typer.echo(f"Pending: {', '.join(pending)}")
    else:
        typer.echo("Every region has a disposition; run `autohijdra finalize` to record a revision.")


@app.command("finalize")
@_reports_errors
def finalize_case(
    case_path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="Saved case JSON.")],
    reviewer: Annotated[
        str | None, typer.Option("--reviewer", help="Pseudonymous reviewer identifier.")
    ] = None,
    amendment_reason: Annotated[
        str | None,
        typer.Option("--amendment-reason", help="Why a previously finalized case was changed."),
    ] = None,
) -> None:
    """Record the reviewed grades as an immutable revision and save the case.

    Fails, without changing the case, while any region is still pending.
    """
    store, loaded, session = _load_session(case_path)
    if reviewer is not None or amendment_reason is not None:
        session.set_review_metadata(
            reviewer_id=reviewer if reviewer is not None else session.reviewer_id,
            notes=session.notes,
            amendment_reason=(
                amendment_reason if amendment_reason is not None else session.amendment_reason
            ),
        )
    revision = session.finalize()
    _save_session(store, case_path, loaded, session)
    typer.echo(f"Finalized revision {revision.revision_number}: {revision.revision_id}")
    _report_review(session)


# -------------------------------------------------------------------- export


@app.command("export")
@_reports_errors
def export_case(
    case_path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="Saved case JSON.")],
    output: Annotated[
        Path, typer.Option("--output", "-o", help="Export directory (replaced if it exists).")
    ] = Path("export"),
    revision: Annotated[
        str | None,
        typer.Option("--revision", help=(
            "Finalized revision to export: a revision id, a revision number, or `latest`. "
            "Default: the approved revision of a finalized case, otherwise a labelled draft."
        )),
    ] = None,
) -> None:
    """Write review.json, review.csv, review.html and manifest.json.

    Absolute file paths, home-directory names and free-text notes are left out
    of every exported file.
    """
    payload = _read_object(case_path)
    revision_id = None
    if revision is not None:
        revisions = ReviewSession.from_dict(payload).revisions
        if not revisions:
            raise ValueError("the case has no finalized revision; run `autohijdra finalize` first")
        if revision == "latest":
            revision_id = revisions[-1].revision_id
        else:
            match = [
                item for item in revisions
                if item.revision_id == revision or str(item.revision_number) == revision
            ]
            if not match:
                known = ", ".join(str(item.revision_number) for item in revisions)
                raise ValueError(f"unknown revision {revision!r}; the case has revisions {known}")
            revision_id = match[0].revision_id
    if payload.get("schema_version") in {"1.0", "1.1", "1.2"}:
        written = export_review_bundle(payload, output, revision_id=revision_id)
    else:
        from autohijdra.export import export_bundle

        written = export_bundle(
            payload, output,
            dependency_fingerprint=str(payload.get("dependency_fingerprint", "unknown")),
        )
    for path in written:
        typer.echo(str(path))


# -------------------------------------------------------------------- models


@models_app.callback()
@_reports_errors
def models_info(ctx: typer.Context) -> None:
    """Describe the registered models. Nothing is bundled with AutoHijdra."""
    if ctx.invoked_subcommand is not None:
        return
    for model in assets.load_model_registry()["models"]:
        pinned = "sha256 pinned" if assets.model_is_pinned(model) else "sha256 NOT pinned"
        typer.echo(
            f"{model['id']}: {model['configuration']}, {model['license']}, "
            f"bundled={model['redistribution']}, {pinned}"
        )
    typer.echo("Subcommands: `autohijdra models verify [DIR]`, `autohijdra models fetch`.")


RegistryOverride = Annotated[
    Path | None,
    typer.Option("--registry", hidden=True, exists=True, dir_okay=False,
                 help="Alternative model registry (testing)."),
]


@models_app.command("verify")
@_reports_errors
def models_verify(
    directory: Annotated[
        Path | None,
        typer.Argument(help=(
            "nnU-Net results directory (the folder that contains Dataset001_SAH). Defaults to "
            f"{assets.MODELS_ENVIRONMENT_VARIABLE}, then ~/.autohijdra/models."
        )),
    ] = None,
    model_id: Annotated[
        str | None,
        typer.Option("--model-id", help="Check only this model. Default: every registered model."),
    ] = None,
    registry: RegistryOverride = None,
) -> None:
    """Check every registered model file's SHA-256 and report what is missing.

    Exit status 0 only when every pinned file of the checked models is present
    and matches. Unpinned files (no SHA-256 in the registry) are reported but
    cannot be vouched for.
    """
    root = assets.resolve_models_directory(directory)
    if root is None or not root.is_dir():
        raise assets.AssetError(
            f"Model directory not found: {directory or assets.default_models_directory()}. "
            "Fetch the files with `autohijdra models fetch --accept-noncommercial-license`."
        )
    document = assets.load_model_registry(registry)
    if model_id is not None:
        document = {**document, "models": [assets.registered_model(model_id, document)]}
    rows = assets.verify_model_files(root, document)
    for row in rows:
        line = f"{row['status']:9} {row['model']}: {row['path']}"
        if row["status"] == "mismatch":
            line += f" (expected {row['expected_sha256']}, found {row['actual_sha256']})"
        elif row["status"] == "unpinned":
            line += f" (no registered SHA-256; file has {row['actual_sha256']})"
        typer.echo(line)
    usable = sorted({
        row["model"] for row in rows
        if all(other["status"] == "verified" for other in rows if other["model"] == row["model"])
    })
    typer.echo(f"Ready to use: {', '.join(usable) if usable else 'none'}")
    pinned = {str(model["id"]) for model in document["models"] if assets.model_is_pinned(model)}
    if model_id is None:
        failed = [row for row in rows if row["model"] in pinned and row["status"] != "verified"]
    else:
        failed = [row for row in rows if row["status"] != "verified"]
    if failed:
        raise typer.Exit(1)


@models_app.command("fetch")
@_reports_errors
def models_fetch(
    accept_noncommercial_license: Annotated[
        bool,
        typer.Option("--accept-noncommercial-license", help=(
            "Confirm that you have read and accept the CC BY-NC 4.0 terms of the model "
            "record (https://zenodo.org/records/12579491). Required."
        )),
    ] = False,
    destination: Annotated[
        Path | None,
        typer.Option("--destination", help=(
            "nnU-Net results directory to create or extend. Default: ~/.autohijdra/models."
        )),
    ] = None,
    model_id: Annotated[
        str, typer.Option("--model-id", help="Registered model to fetch.")
    ] = assets.DEFAULT_MODEL_ID,
    registry: RegistryOverride = None,
) -> None:
    """Download a registered model from its pinned upstream location.

    The 3D checkpoint is about 349 MB. Each file is kept only if its size,
    SHA-256 and upstream MD5 match the registry. The files are third-party,
    noncommercial-licensed and never part of AutoHijdra.
    """
    document = assets.load_model_registry(registry)
    model = assets.registered_model(model_id, document)
    target = (destination or assets.default_models_directory()).expanduser()
    last = {"name": "", "percent": -1}

    def progress(name: str, done: int, total: int | None) -> None:
        percent = int(done * 100 / total) if total else -1
        if name != last["name"] or percent >= last["percent"] + 10:
            last.update(name=name, percent=percent)
            amount = f"{percent}%" if total else f"{done / 1e6:.1f} MB"
            typer.echo(f"  {name}: {amount}", err=True)

    results = assets.fetch_model(
        model, target, accept_noncommercial_license=accept_noncommercial_license,
        progress=progress,
    )
    for result in results:
        typer.echo(f"{result['status']}: {result['path']}")
    typer.echo(f"Model files verified. Use them with: --nnunet-results {target}")


# --------------------------------------------------------------------- atlas


@atlas_app.command("build")
@_reports_errors
def atlas_build(
    accept_noncommercial_license: Annotated[
        bool,
        typer.Option("--accept-noncommercial-license", help=(
            "Confirm that you have read and accept the CC BY-NC-SA 4.0 terms of the CT "
            "template (https://github.com/muschellij2/high_res_ct_template). Required."
        )),
    ] = False,
    destination: Annotated[
        Path | None,
        typer.Option("--destination", help="Atlas directory to create. Default: ~/.autohijdra/atlas."),
    ] = None,
    source: Annotated[
        Path | None,
        typer.Option("--source", exists=True, file_okay=False, help=(
            "Folder that already holds the five template files. Default: download them "
            "(under 1 MB) from the pinned upstream commit."
        )),
    ] = None,
    download_base: Annotated[
        str | None, typer.Option("--download-base", hidden=True, help="Alternative origin (testing).")
    ] = None,
) -> None:
    """Build the fourteen-region atlas from the third-party CT template.

    The template is CC BY-NC-SA 4.0 and the derived atlas carries the same
    terms, so neither is distributed with AutoHijdra. The atlas regions are
    project-derived search compartments that have not been anatomically
    validated.
    """
    import shutil
    import tempfile

    from autohijdra.application import atlas_builder

    if not accept_noncommercial_license:
        # Same refusal whether or not the sources are already on disk.
        atlas_builder.fetch_sources(Path("."), accept_noncommercial_license=False)
    target = (destination or assets.default_atlas_directory()).expanduser()
    if target.exists() and any(target.iterdir()):
        raise assets.AssetError(
            f"{target} already exists and is not empty. Check it with `autohijdra atlas verify "
            f"{target}`, or choose another --destination."
        )
    with tempfile.TemporaryDirectory(prefix="autohijdra-atlas-") as temporary:
        if source is None:
            source = Path(temporary) / "source"
            atlas_builder.fetch_sources(
                source, accept_noncommercial_license=True, download_base=download_base,
            )
        staging = Path(temporary) / "atlas"
        atlas_builder.build(source, staging)
        target.mkdir(parents=True, exist_ok=True)
        for item in sorted(staging.iterdir()):
            shutil.copy2(item, target / item.name)
    report = assets.inspect_atlas(target)
    if not report["valid"]:
        raise assets.AssetError(f"the built atlas failed verification: {'; '.join(report['problems'])}")
    typer.echo(f"Atlas written to {target}")
    typer.echo(
        "Matches the reference build." if report["reference_build"]
        else "Note: the output differs from the reference build recorded in the atlas manifest."
    )
    typer.echo(f"Use it with --atlas-directory {target} or {assets.ATLAS_ENVIRONMENT_VARIABLE}={target}")


@atlas_app.command("verify")
@_reports_errors
def atlas_verify(
    directory: Annotated[
        Path | None,
        typer.Argument(help=(
            f"Atlas directory. Defaults to {assets.ATLAS_ENVIRONMENT_VARIABLE}, then "
            "~/.autohijdra/atlas."
        )),
    ] = None,
) -> None:
    """Check that an atlas directory is complete and structurally valid.

    Also says whether the files are byte-identical to the reference build. A
    different but valid atlas is accepted by the pipeline; it is reported so
    that results can be attributed to the right atlas.
    """
    target = assets.resolve_atlas_directory(directory)
    if target is None:
        raise assets.AssetError(f"No anatomy atlas is configured. {assets.ATLAS_HELP}")
    report = assets.inspect_atlas(target)
    for name, digest in report["files"].items():
        typer.echo(f"{name}: sha256 {digest}")
    if not report["valid"]:
        raise assets.AssetError(
            f"Atlas at {target} is not usable: {'; '.join(report['problems'])}. {assets.ATLAS_HELP}"
        )
    typer.echo(f"Atlas at {target} is valid.")
    typer.echo(
        "It matches the reference build." if report["reference_build"]
        else "It is not the reference build (custom or synthetic atlas)."
    )


# ---------------------------------------------------------------------- demo


@demo_app.command("synthetic")
@_reports_errors
def demo_synthetic(
    output: Annotated[
        Path, typer.Option("--output", "-o", help="Directory to create; must not exist.")
    ],
) -> None:
    """Write a tiny synthetic CT, blood mask and region labels, and check the scoring code.

    No patient data, model, atlas or network is involved. For trying the
    import, review and export commands end to end the folder also gets a
    `stand-in-atlas` directory (the synthetic volumes under the atlas file
    names; not an anatomical atlas) and `example_grades.json`, the grades the
    synthetic fixture was built with, in the format `grade --grades-file` reads.
    """
    import shutil

    from autohijdra.application import demo

    result = demo.synthetic_demo(output)
    stand_in = output / "stand-in-atlas"
    stand_in.mkdir()
    shutil.copyfile(output / "SYNTHETIC_ct.nii.gz", stand_in / assets.ATLAS_FILES[0])
    shutil.copyfile(output / "SYNTHETIC_regions.nii.gz", stand_in / assets.ATLAS_FILES[1])
    grades = {region.value: grade for region, grade in zip(Region, demo.EXPECTED_GRADES)}
    (output / "example_grades.json").write_text(json.dumps(grades, indent=2) + "\n", encoding="utf-8")
    typer.echo(f"Synthetic demo written to {output}")
    typer.echo(f"Totals: {json.dumps(result['totals'])} (expected {json.dumps(result['expected_totals'])})")
    typer.echo(f"Stand-in atlas for the walkthrough: {stand_in}")
    typer.echo(f"Example grades for the walkthrough: {output / 'example_grades.json'}")


@demo_app.command("verify")
@_reports_errors
def demo_verify(
    record: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="synthetic_demo.json from the demo.")
    ],
) -> None:
    """Check a synthetic demo record against the fixed fixture contract."""
    from autohijdra.application import demo

    demo.verify_synthetic_result(_read_object(record))
    typer.echo("Synthetic demo record verified.")


# ------------------------------------------------------------------- desktop


@app.command()
@_reports_errors
def desktop(
    case_path: Annotated[
        Path | None, typer.Argument(exists=True, help="Saved case JSON to open.")
    ] = None,
) -> None:
    """Launch the optional desktop reviewer."""
    from autohijdra.desktop import launch

    try:
        code = launch(str(case_path) if case_path else None)
    except RuntimeError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from error
    raise typer.Exit(code)


def main() -> None:
    """Console entry point."""
    app()


if __name__ == "__main__":
    sys.exit(main())
