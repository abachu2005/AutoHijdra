"""Locating, verifying and fetching the third-party model and atlas files.

AutoHijdra never bundles these assets. Everything here either inspects files
the researcher already has, or downloads registered files from their pinned
upstream locations after an explicit licence acknowledgement, verifying every
byte against the registered checksums.
"""

from __future__ import annotations

import hashlib
import importlib.resources
import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, url2pathname

ATLAS_ENVIRONMENT_VARIABLE = "AUTOHIJDRA_ATLAS_DIR"
MODELS_ENVIRONMENT_VARIABLE = "AUTOHIJDRA_MODELS_DIR"
ATLAS_FILES = ("template_2mm.nii.gz", "hijdra_regions_2mm.nii.gz")
DEFAULT_MODEL_ID = "charite-asah-multiclass-3d"
ATLAS_HELP = (
    "Build one with `autohijdra atlas build --accept-noncommercial-license` "
    "(the atlas is derived from a CC BY-NC-SA 4.0 template), then pass "
    f"--atlas-directory or set {ATLAS_ENVIRONMENT_VARIABLE}. "
    "See docs/MODEL_AND_ATLAS_SETUP.md."
)
_DOWNLOAD_CHUNK = 1024 * 1024
_DEFAULT_MAX_BYTES = 2 * 1024**3


class AssetError(ValueError):
    """A third-party asset is missing, unverifiable or was refused."""


def user_data_directory() -> Path:
    """Per-user directory that the CLI and the desktop both look in."""
    return Path.home() / ".autohijdra"


def default_atlas_directory() -> Path:
    return user_data_directory() / "atlas"


def default_models_directory() -> Path:
    return user_data_directory() / "models"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(_DOWNLOAD_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --------------------------------------------------------------------- atlas


def atlas_is_complete(directory: Path | None) -> bool:
    return directory is not None and all((Path(directory) / name).is_file() for name in ATLAS_FILES)


def resolve_atlas_directory(explicit: Path | None = None) -> Path | None:
    """Explicit option, then the environment variable, then the per-user default.

    The per-user default is used only when it actually holds an atlas, so an
    empty home directory never masks the "no atlas configured" message.
    """
    if explicit is not None:
        return Path(explicit).expanduser()
    configured = os.environ.get(ATLAS_ENVIRONMENT_VARIABLE)
    if configured:
        return Path(configured).expanduser()
    default = default_atlas_directory()
    return default if atlas_is_complete(default) else None


def require_atlas_directory(explicit: Path | None = None) -> Path:
    """Return a usable atlas directory or raise one actionable message."""
    directory = resolve_atlas_directory(explicit)
    if directory is None:
        raise AssetError(f"No anatomy atlas is configured. {ATLAS_HELP}")
    if not directory.is_dir():
        raise AssetError(f"Atlas directory does not exist: {directory}. {ATLAS_HELP}")
    missing = [name for name in ATLAS_FILES if not (directory / name).is_file()]
    if missing:
        raise AssetError(
            f"Atlas directory {directory} is incomplete (missing {', '.join(missing)}). {ATLAS_HELP}"
        )
    return directory


def inspect_atlas(directory: Path) -> dict[str, Any]:
    """Structural check of an atlas directory; never modifies it.

    ``valid`` means the two files load, share one grid and the label volume
    holds exactly the fourteen region labels. ``reference_build`` says whether
    the files are byte-identical to the build AutoHijdra documents; a custom or
    synthetic atlas is valid without being the reference build.
    """
    import nibabel as nib
    import numpy as np

    from autohijdra.application.atlas_builder import REFERENCE_OUTPUT_SHA256

    directory = Path(directory)
    report: dict[str, Any] = {
        "directory": str(directory), "valid": False, "problems": [], "files": {},
        "reference_build": False,
    }
    problems: list[str] = report["problems"]
    if not directory.is_dir():
        problems.append("directory does not exist")
        return report
    for name in ATLAS_FILES:
        path = directory / name
        if not path.is_file():
            problems.append(f"missing {name}")
        else:
            report["files"][name] = sha256_file(path)
    if problems:
        return report
    try:
        template = nib.load(str(directory / ATLAS_FILES[0]))
        regions = nib.load(str(directory / ATLAS_FILES[1]))
        labels = np.asarray(regions.dataobj)
    except Exception as error:  # noqa: BLE001 - any unreadable file is one finding
        problems.append(f"cannot read atlas files: {error}")
        return report
    if len(template.shape) != 3 or len(regions.shape) != 3:
        problems.append("template and region volumes must be three-dimensional")
    elif template.shape != regions.shape:
        problems.append(
            f"template shape {tuple(template.shape)} differs from region shape {tuple(regions.shape)}"
        )
    elif not np.allclose(template.affine, regions.affine, atol=1e-4):
        problems.append("template and region volumes have different affines")
    if not np.all(np.isfinite(labels)) or not np.array_equal(labels, np.floor(labels)):
        problems.append("region volume must hold integer labels")
    else:
        present = {int(value) for value in np.unique(labels)}
        unexpected = sorted(present - set(range(15)))
        absent = sorted(set(range(1, 15)) - present)
        if unexpected:
            problems.append(f"unexpected region labels: {unexpected}")
        if absent:
            problems.append(f"region labels absent: {absent}")
    report["valid"] = not problems
    report["reference_build"] = all(
        report["files"].get(name) == REFERENCE_OUTPUT_SHA256[name] for name in ATLAS_FILES
    )
    return report


# -------------------------------------------------------------------- models


def load_model_registry(path: Path | None = None) -> dict[str, Any]:
    """The single model registry: the packaged ``resources/models.json``."""
    if path is not None:
        text = Path(path).read_text(encoding="utf-8")
    else:
        text = (
            importlib.resources.files("autohijdra.resources")
            .joinpath("models.json").read_text(encoding="utf-8")
        )
    registry = json.loads(text)
    if not isinstance(registry, dict) or not isinstance(registry.get("models"), list):
        raise AssetError("model registry is malformed")
    return registry


def registered_model(model_id: str, registry: Mapping[str, Any] | None = None) -> dict[str, Any]:
    registry = registry or load_model_registry()
    for model in registry["models"]:
        if model.get("id") == model_id:
            return dict(model)
    known = ", ".join(str(model.get("id")) for model in registry["models"])
    raise AssetError(f"Unknown model id {model_id!r}; registered models: {known}")


def resolve_models_directory(explicit: Path | None = None) -> Path | None:
    if explicit is not None:
        return Path(explicit).expanduser()
    configured = os.environ.get(MODELS_ENVIRONMENT_VARIABLE)
    if configured:
        return Path(configured).expanduser()
    default = default_models_directory()
    return default if default.is_dir() else None


@dataclass(frozen=True, slots=True)
class ModelFile:
    """One registered file of a model, relative to an nnU-Net results root."""

    model_id: str
    role: str
    relative_path: str
    url: str | None
    sha256: str | None
    md5: str | None = None
    size_bytes: int | None = None


def model_files(model: Mapping[str, Any]) -> tuple[ModelFile, ...]:
    """Checkpoint and pinned companion files of one registry entry."""
    base = str(model.get("results_directory") or "").strip("/")
    if not base:
        raise AssetError(f"model {model.get('id')} has no results_directory in the registry")
    upstream = model.get("upstream_checksum") or {}
    files = [ModelFile(
        model_id=str(model["id"]), role="checkpoint",
        relative_path=f"{base}/fold_{model['fold']}/{model['checkpoint_name']}",
        url=model.get("download_url"), sha256=model.get("sha256"),
        md5=upstream.get("value") if upstream.get("algorithm") == "md5" else None,
        size_bytes=model.get("size_bytes"),
    )]
    companion_base = model.get("companion_download_base")
    for name, digest in (model.get("companion_sha256") or {}).items():
        files.append(ModelFile(
            model_id=str(model["id"]), role="companion", relative_path=f"{base}/{name}",
            url=f"{companion_base.rstrip('/')}/{name}" if companion_base else None,
            sha256=digest,
        ))
    return tuple(files)


def verify_model_files(
    root: Path, registry: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Status of every registered model file under an nnU-Net results root.

    Status is ``verified``, ``missing``, ``mismatch`` or ``unpinned`` (the
    registry has no SHA-256 for that file, so its bytes cannot be vouched for).
    """
    registry = registry or load_model_registry()
    root = Path(root)
    rows: list[dict[str, Any]] = []
    for model in registry["models"]:
        for item in model_files(model):
            path = root / item.relative_path
            row: dict[str, Any] = {
                "model": item.model_id, "role": item.role, "path": item.relative_path,
                "expected_sha256": item.sha256, "actual_sha256": None,
            }
            if not path.is_file():
                row["status"] = "missing"
            else:
                row["actual_sha256"] = sha256_file(path)
                if item.sha256 is None:
                    row["status"] = "unpinned"
                else:
                    row["status"] = "verified" if row["actual_sha256"] == item.sha256 else "mismatch"
            rows.append(row)
    return rows


def model_is_pinned(model: Mapping[str, Any]) -> bool:
    return bool(model.get("sha256")) and all(
        (model.get("companion_sha256") or {}).get(name) for name in ("plans.json", "dataset.json")
    )


# ----------------------------------------------------------------- downloads


def _checked_url(url: str) -> str:
    """HTTPS only; plain HTTP is accepted for loopback and ``file`` for local copies."""
    parsed = urlsplit(url)
    if parsed.username or parsed.password:
        raise AssetError("download URLs must not embed credentials")
    if parsed.scheme == "https" and parsed.hostname:
        return url
    if parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost", "::1"}:
        return url
    if parsed.scheme == "file":
        return url
    raise AssetError(f"refusing to download from a non-HTTPS location: {url}")


class _CheckedRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        original = urlsplit(request.full_url)
        _checked_url(newurl)
        if original.scheme == "https" and urlsplit(newurl).scheme != "https":
            raise AssetError("download was redirected away from HTTPS")
        return super().redirect_request(request, fp, code, msg, headers, newurl)


def download_verified(
    url: str,
    destination: Path,
    *,
    sha256: str,
    md5: str | None = None,
    size_bytes: int | None = None,
    progress: Callable[[int, int | None], None] | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Stream ``url`` to ``destination`` and keep it only if every check passes.

    The file is written beside the destination as ``<name>.part`` and renamed
    only after the size, the SHA-256 and (when registered) the upstream MD5
    all match. An existing destination is verified and left alone.
    """
    if not sha256 or len(sha256) != 64:
        raise AssetError("a registered SHA-256 is required before anything is downloaded")
    destination = Path(destination)
    if destination.exists():
        if sha256_file(destination) == sha256.lower():
            return {"path": str(destination), "status": "already-present", "sha256": sha256.lower()}
        raise AssetError(
            f"{destination} exists but does not have the registered SHA-256; "
            "move it away and run the command again"
        )
    _checked_url(url)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if size_bytes is not None:
        free = shutil.disk_usage(destination.parent).free
        if free < size_bytes + 64 * 1024**2:
            raise AssetError(
                f"not enough free disk space in {destination.parent}: "
                f"{size_bytes / 1e6:.0f} MB needed, {free / 1e6:.0f} MB free"
            )
    limit = size_bytes if size_bytes is not None else _DEFAULT_MAX_BYTES
    partial = destination.with_name(destination.name + ".part")
    sha, md = hashlib.sha256(), hashlib.md5()  # noqa: S324 - upstream publishes MD5 only
    received = 0
    try:
        if urlsplit(url).scheme == "file":
            # url2pathname also handles Windows drive letters (file:///C:/...).
            stream_in = Path(url2pathname(urlsplit(url).path)).open("rb")
        else:
            from autohijdra import __version__

            request = Request(url, headers={"User-Agent": f"AutoHijdra/{__version__}"})  # noqa: S310
            stream_in = build_opener(_CheckedRedirect()).open(request, timeout=timeout)
        with stream_in as response, partial.open("wb") as stream_out:
            while chunk := response.read(_DOWNLOAD_CHUNK):
                received += len(chunk)
                if received > limit:
                    raise AssetError(f"download of {url} exceeds the registered size")
                sha.update(chunk)
                md.update(chunk)
                stream_out.write(chunk)
                if progress is not None:
                    progress(received, size_bytes)
        if size_bytes is not None and received != size_bytes:
            raise AssetError(
                f"download of {url} is {received} bytes; the registry says {size_bytes}"
            )
        if md5 is not None and md.hexdigest() != md5.lower():
            raise AssetError(f"upstream MD5 mismatch for {url}: got {md.hexdigest()}")
        if sha.hexdigest() != sha256.lower():
            raise AssetError(
                f"SHA-256 mismatch for {url}: expected {sha256.lower()}, got {sha.hexdigest()}"
            )
        partial.replace(destination)
    except AssetError:
        partial.unlink(missing_ok=True)
        raise
    except OSError as error:
        partial.unlink(missing_ok=True)
        raise AssetError(f"could not download {url}: {error}") from error
    return {
        "path": str(destination), "status": "downloaded", "sha256": sha.hexdigest(),
        "bytes": received,
    }


def fetch_model(
    model: Mapping[str, Any],
    destination: Path,
    *,
    accept_noncommercial_license: bool,
    progress: Callable[[str, int, int | None], None] | None = None,
) -> list[dict[str, Any]]:
    """Download one registered model into an nnU-Net results tree.

    Nothing is fetched without the licence acknowledgement or for a model whose
    checkpoint and companion checksums are not all pinned in the registry.
    """
    if not accept_noncommercial_license:
        raise AssetError(
            f"The model files are licensed {model.get('license', 'for noncommercial use only')} "
            "and are not part of AutoHijdra. Read the licence at the upstream record, then "
            "repeat the command with --accept-noncommercial-license."
        )
    if not model_is_pinned(model):
        raise AssetError(
            f"Model {model.get('id')} has no pinned SHA-256 for its checkpoint and companion "
            "files, so a download could not be verified. It is not supported by `models fetch`."
        )
    results: list[dict[str, Any]] = []
    for item in model_files(model):
        if not item.url or not item.sha256:
            raise AssetError(f"registry entry for {item.relative_path} has no download location")
        target = Path(destination) / item.relative_path
        result = download_verified(
            item.url, target, sha256=item.sha256, md5=item.md5, size_bytes=item.size_bytes,
            progress=(lambda done, total, name=item.relative_path: progress(name, done, total))
            if progress is not None else None,
        )
        results.append({"file": item.relative_path, **result})
    return results


# ------------------------------------------------------------------- nnU-Net


def find_nnunet_executable(executable: str = "nnUNetv2_predict") -> str | None:
    return shutil.which(os.path.expanduser(executable))


def detect_device(executable: str = "nnUNetv2_predict") -> tuple[str, str]:
    """Pick ``cuda`` only when PyTorch positively reports it; otherwise ``cpu``.

    nnU-Net usually lives in its own environment, so the interpreter beside its
    executable is asked first, then this interpreter. ``mps`` is never chosen
    automatically. Returns ``(device, how it was decided)``.
    """
    probe = "import torch; print('cuda' if torch.cuda.is_available() else 'cpu')"
    resolved = find_nnunet_executable(executable)
    if resolved is not None:
        for name in ("python", "python3", "python.exe"):
            interpreter = Path(resolved).parent / name
            if not interpreter.is_file():
                continue
            try:
                completed = subprocess.run(  # noqa: S603 - fixed argument vector
                    [str(interpreter), "-c", probe], capture_output=True, text=True, timeout=120,
                )
            except (OSError, subprocess.SubprocessError):
                continue
            answer = completed.stdout.strip().splitlines()[-1:] or [""]
            if completed.returncode == 0 and answer[0] in {"cuda", "cpu"}:
                return answer[0], f"PyTorch in the nnU-Net environment ({interpreter})"
    try:
        import torch  # type: ignore[import-not-found]
    except Exception:  # noqa: BLE001 - absent or broken PyTorch means no CUDA here
        return "cpu", "PyTorch could not be queried; defaulting to cpu"
    return ("cuda" if torch.cuda.is_available() else "cpu"), "PyTorch in this environment"
