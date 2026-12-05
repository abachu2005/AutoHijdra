"""Explicit, fail-closed public dataset acquisition and technical cohort auditing.

No inference runs here. ``audit`` takes a human-reviewed case map; it never
guesses archive layouts, patient identities, HU semantics or hemorrhage subtypes.
Outputs separate image-only inference inputs from restricted reference metadata.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tarfile
import tempfile
from typing import Any
import urllib.parse
import urllib.request
import zipfile


def file_hash(path: Path, algorithm: str = "sha256") -> str:
    if algorithm not in {"md5", "sha256"}:
        raise ValueError("only published MD5 or SHA256 digests are supported")
    digest = hashlib.new(algorithm)
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, value: Any) -> None:
    """Exclusive output creation: never overwrite a frozen manifest."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write("\n")


def dataset_from(registry: Path, dataset_id: str) -> dict[str, Any]:
    entries = json.loads(registry.read_text())["datasets"]
    matches = [item for item in entries if item["id"] == dataset_id]
    if len(matches) != 1:
        raise ValueError("dataset must have a unique registered ID")
    return matches[0]


def check_access(dataset: dict[str, Any], noncommercial: bool = False) -> None:
    access = dataset.get("access", {})
    if not access.get("automatic_download"):
        raise ValueError("dataset access/use terms block automatic ingestion")
    if access.get("requires_noncommercial_acknowledgement") and not noncommercial:
        raise ValueError("explicit noncommercial acknowledgement required; not a license grant")


class _HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme != "https":
            raise ValueError("refusing non-HTTPS redirect")
        return super().redirect_request(request, fp, code, msg, headers, newurl)


def download_file(
    dataset: dict[str, Any], spec: dict[str, Any], destination: Path, *,
    noncommercial: bool = False, freeze_observed: bool = False,
    max_bytes: int = 4 * 1024**3,
) -> dict[str, Any]:
    """Stream a registered public URL, verify before publishing, freeze SHA256.

    Missing upstream checksums require an explicit local-observation opt-in.
    Credentials/cookies are never supplied and HTTP authorization errors propagate.
    """
    check_access(dataset, noncommercial)
    if spec not in dataset.get("files", []):
        raise ValueError("file is not registered")
    url = spec["download_url"]
    if urllib.parse.urlsplit(url).scheme != "https":
        raise ValueError("download requires HTTPS")
    expected = spec.get("checksum")
    if expected:
        algorithm = expected.get("algorithm")
        length = {"md5": 32, "sha256": 64}.get(algorithm)
        if (expected.get("provenance") != "upstream" or not expected.get("source")
                or not length or not re.fullmatch(f"[0-9a-f]{{{length}}}", expected.get("value", ""))):
            raise ValueError("expected checksum must be source-linked upstream metadata")
    elif not freeze_observed:
        raise ValueError("missing upstream checksum: explicitly freeze observed SHA256")
    size = spec.get("size_bytes")
    if size is not None and (type(size) is not int or size <= 0 or size > max_bytes):
        raise ValueError("registered size exceeds download budget or is invalid")
    receipt_path = destination.with_name(destination.name + ".receipt.json")
    if destination.exists() or receipt_path.exists():
        raise FileExistsError("download destination or receipt already exists")
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".download-", dir=destination.parent)
    path = Path(temporary)
    try:
        count = 0
        opener = urllib.request.build_opener(_HTTPSRedirect())
        with os.fdopen(fd, "wb") as stream, opener.open(url, timeout=60) as response:
            if urllib.parse.urlsplit(response.url).scheme != "https":
                raise ValueError("refusing non-HTTPS response")
            if "text/html" in response.headers.get("Content-Type", "").lower():
                raise ValueError("received HTML rather than dataset bytes (possible login page)")
            for chunk in iter(lambda: response.read(1024 * 1024), b""):
                count += len(chunk)
                if count > max_bytes or (size is not None and count > size):
                    raise ValueError("download exceeds registered size or budget")
                stream.write(chunk)
        if size is not None and count != size:
            raise ValueError("download size mismatch")
        if expected and file_hash(path, expected["algorithm"]) != expected["value"]:
            raise ValueError("upstream checksum mismatch")
        receipt = {
            "dataset_id": dataset["id"], "download_url": url, "size_bytes": count,
            "upstream_checksum": expected,
            "observed_sha256": file_hash(path),
            "observed_sha256_provenance": "local_observation_not_upstream_authenticity",
            "authenticity": "not independently established",
        }
        # Hardlink provides no-overwrite publication on the same filesystem.
        os.link(path, destination)
        try:
            write_json(receipt_path, receipt)
        except Exception:
            destination.unlink()
            raise
        return receipt
    finally:
        path.unlink(missing_ok=True)


def _safe_member(name: str) -> PurePosixPath:
    if "\\" in name or "\x00" in name or ":" in name:
        raise ValueError("unsafe archive member name")
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise ValueError("unsafe archive member path")
    return path


def safe_extract(
    archive: Path, destination: Path, *,
    max_members: int = 100000, max_bytes: int = 20 * 1024**3,
) -> None:
    """Preflight ZIP/TAR; prohibit links/devices, collisions and archive bombs.

    RAR fails closed: no unchecked external unrar subprocess is invoked. Convert
    in a separately audited sandbox or supply a securely extracted local tree.
    """
    if destination.exists():
        raise FileExistsError("extraction destination must not exist")
    if archive.suffix.lower() == ".rar":
        raise ValueError("RAR extraction unsupported safely; use an audited external sandbox")
    is_zip = zipfile.is_zipfile(archive)
    if not is_zip and not tarfile.is_tarfile(archive):
        raise ValueError("unsupported archive")
    container = zipfile.ZipFile(archive) if is_zip else tarfile.open(archive)
    with container:
        members = container.infolist() if is_zip else container.getmembers()
        if len(members) > max_members:
            raise ValueError("archive member budget exceeded")
        entries = []
        seen: set[str] = set()
        total = 0
        for member in members:
            # ZipInfo.filename normalizes backslashes on Windows and truncates
            # NULs; validate the original archive bytes' decoded name instead.
            name = member.orig_filename if is_zip else member.name
            relative = _safe_member(name)
            key = str(relative).casefold()
            if key in seen:
                raise ValueError("duplicate/case-colliding archive member")
            seen.add(key)
            directory = member.is_dir() if is_zip else member.isdir()
            if is_zip:
                mode = member.external_attr >> 16
                if (stat.S_IFMT(mode) not in {0, stat.S_IFREG, stat.S_IFDIR}
                        or member.flag_bits & 1):
                    raise ValueError("archive links, special files or encryption forbidden")
                length = member.file_size
            else:
                if not (member.isdir() or member.isfile()):
                    raise ValueError("archive links and special files forbidden")
                length = member.size
            total += length
            if length < 0 or total > max_bytes:
                raise ValueError("archive expanded-byte budget exceeded")
            entries.append((member, relative, directory, length))
        # File-as-parent collisions must be detected before materialization.
        files = {str(path).casefold() for _, path, directory, _ in entries if not directory}
        for _, relative, _, _ in entries:
            if any(str(parent).casefold() in files for parent in relative.parents):
                raise ValueError("archive file/directory collision")
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(prefix=".extract-", dir=destination.parent))
        try:
            for member, relative, directory, length in entries:
                target = temporary.joinpath(*relative.parts)
                if directory:
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                source = container.open(member) if is_zip else container.extractfile(member)
                with source, target.open("xb") as output:
                    remaining = length
                    while remaining:
                        chunk = source.read(min(1024 * 1024, remaining))
                        if not chunk:
                            raise ValueError("truncated archive member")
                        output.write(chunk)
                        remaining -= len(chunk)
                    if source.read(1):
                        raise ValueError("archive member size mismatch")
            if destination.exists():
                raise FileExistsError("extraction destination appeared during extraction")
            temporary.rename(destination)
        finally:
            if temporary.exists():
                shutil.rmtree(temporary)


def inventory(root: Path) -> list[dict[str, Any]]:
    if root.is_symlink() or not root.is_dir():
        raise ValueError("inventory root must be a real directory")
    rows = []
    for path in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
        if path.is_symlink() or (not path.is_file() and not path.is_dir()):
            raise ValueError("inventory links/special files forbidden")
        if path.is_file():
            rows.append({"path": path.relative_to(root).as_posix(),
                         "size_bytes": path.stat().st_size, "sha256": file_hash(path)})
    return rows


def _local_file(root: Path, name: str) -> Path:
    """A regular file below ``root`` reached without following any symlink.

    The root is resolved first, so a symlinked parent of the dataset (``/tmp``
    and ``/var`` on macOS, a mounted home directory on a cluster) is accepted;
    a symlink anywhere inside the case tree is still refused.
    """
    relative = _safe_member(name)
    base = root.resolve()
    path = base
    for part in relative.parts:
        path = path / part
        if path.is_symlink():
            raise ValueError(f"case paths must not contain symlinks: {name}")
    if not path.is_file() or not path.resolve().is_relative_to(base):
        raise ValueError(f"case file missing or outside dataset root: {name}")
    return path


def audit_nifti(image: Path, reference: Path | None, semantics: dict[str, Any]) -> dict[str, Any]:
    import nibabel as nib
    import numpy as np

    scan = nib.load(image)
    data = np.asarray(scan.dataobj)
    if data.ndim != 3 or not all(data.shape) or not np.isfinite(data).all():
        raise ValueError("image must be finite nonempty 3D")
    affine = scan.affine
    if (not np.isfinite(affine).all() or abs(np.linalg.det(affine[:3, :3])) < 1e-10
            or not np.allclose(affine[3], [0, 0, 0, 1])):
        raise ValueError("invalid image geometry")
    qform, qcode = scan.get_qform(coded=True)
    sform, scode = scan.get_sform(coded=True)
    if qcode and scode and not np.allclose(qform, sform, atol=1e-4, rtol=0):
        raise ValueError("conflicting qform/sform")
    result = {
        "shape": list(data.shape), "affine": affine.tolist(),
        "spacing_native": nib.affines.voxel_sizes(affine).tolist(),
        "spatial_units": scan.header.get_xyzt_units()[0],
        "spacing_mm": (
            nib.affines.voxel_sizes(affine).tolist()
            if scan.header.get_xyzt_units()[0] == "mm" else None
        ),
        "orientation": list(nib.aff2axcodes(affine)),
        "qform_code": int(qcode), "sform_code": int(scode),
        "intensity_min": float(data.min()), "intensity_max": float(data.max()),
        "intensity_semantics": "not inferred from range; source declaration required",
        "observed_reference_labels": None,
    }
    if reference is not None:
        mask = nib.load(reference)
        labels = np.asarray(mask.dataobj)
        if labels.shape != data.shape or not np.allclose(mask.affine, affine, atol=1e-4, rtol=0):
            raise ValueError("image/reference geometry mismatch; no implicit resampling")
        mq, mqc = mask.get_qform(coded=True)
        ms, msc = mask.get_sform(coded=True)
        if mqc and msc and not np.allclose(mq, ms, atol=1e-4, rtol=0):
            raise ValueError("conflicting reference qform/sform")
        allowed = semantics.get("allowed_labels")
        foreground = semantics.get("foreground_labels")
        if (not isinstance(allowed, list) or not allowed
                or any(type(x) is not int or x < 0 for x in allowed)
                or len(set(allowed)) != len(allowed)
                or not isinstance(foreground, list) or not foreground
                or any(type(x) is not int for x in foreground)
                or 0 in foreground or not set(foreground).issubset(allowed)
                or not semantics.get("source") or not semantics.get("target")):
            raise ValueError("reference label semantics unverified")
        if not np.isfinite(labels).all() or not np.equal(labels, np.floor(labels)).all():
            raise ValueError("nonfinite or noninteger reference labels")
        observed = [int(x) for x in np.unique(labels)]
        if not set(observed).issubset(allowed):
            raise ValueError("undeclared reference label")
        result["observed_reference_labels"] = observed
    return result


def audit_cohort(
    dataset: dict[str, Any], root: Path, case_map: dict[str, Any], *,
    noncommercial: bool = False,
) -> dict[str, Any]:
    """Select on explicit IDs/splits only, not on reference-label presence.

    Same-patient cross-split cases fail even when one split is not selected.
    Unknown patient IDs fail rather than silently substituting scan IDs.
    """
    check_access(dataset, noncommercial)
    # Resolve first: only links inside the dataset tree are a hazard, not a
    # symlinked parent directory or a symlink that names the dataset root.
    root = root.resolve()
    inventory_rows = inventory(root)
    candidates = case_map["cases"]
    if not candidates:
        raise ValueError("empty case map")
    seen: set[str] = set()
    patients: dict[str, str] = {}
    image_paths: set[str] = set()
    reference_paths: set[str] = set()
    for item in candidates:
        for field in ("case_id", "patient_id", "patient_id_source", "split", "split_source"):
            if not isinstance(item.get(field), str) or not item[field].strip():
                raise ValueError(f"explicit {field} required")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", item["case_id"]):
            raise ValueError("unsafe case_id")
        if item["case_id"] in seen:
            raise ValueError("duplicate case_id")
        seen.add(item["case_id"])
        if item["patient_id"] in patients and patients[item["patient_id"]] != item["split"]:
            raise ValueError("patient crosses cohort splits")
        patients[item["patient_id"]] = item["split"]
        image = str(_local_file(root, item["image"]).resolve())
        if image in image_paths:
            raise ValueError("duplicate image in case map")
        image_paths.add(image)
        if item.get("reference"):
            reference_paths.add(str(_local_file(root, item["reference"]).resolve()))
    if image_paths & reference_paths:
        raise ValueError("reference mask appears as inference image")
    image_hashes = {file_hash(Path(path)) for path in image_paths}
    reference_hashes = {file_hash(Path(path)) for path in reference_paths}
    if image_hashes & reference_hashes:
        raise ValueError("reference mask bytes appear as inference image")
    selection = case_map.get("selection", {})
    if set(selection) - {"case_ids", "splits", "limit"}:
        raise ValueError("selection may only use IDs/splits/limit, never reference labels")
    if "case_ids" in selection and not set(selection["case_ids"]).issubset(seen):
        raise ValueError("selection contains unknown case IDs")
    selected = sorted(
        (item for item in candidates
         if ("case_ids" not in selection or item["case_id"] in selection["case_ids"])
         and ("splits" not in selection or item["split"] in selection["splits"])),
        key=lambda item: item["case_id"],
    )
    limit = selection.get("limit")
    if limit is not None:
        if type(limit) is not int or limit <= 0:
            raise ValueError("selection limit must be a positive integer")
        selected = selected[:limit]
    if not selected:
        raise ValueError("selection is empty")
    audits, inputs, references = [], [], []
    for item in selected:
        image = _local_file(root, item["image"])
        reference = _local_file(root, item["reference"]) if item.get("reference") else None
        semantics = dataset["label_semantics"]
        audits.append({"case_id": item["case_id"], **audit_nifti(image, reference, semantics)})
        inputs.append({
            "case_id": item["case_id"], "patient_id": item["patient_id"],
            "patient_id_source": item["patient_id_source"], "cohort": dataset["id"],
            "split": item["split"], "split_source": item["split_source"],
            "image": str(image.resolve()), "image_sha256": file_hash(image),
            "input_domain": dataset["input_domain"],
            "input_domain_source": dataset["input_domain_source"],
        })
        if reference:
            references.append({
                "case_id": item["case_id"], "reference": str(reference.resolve()),
                "reference_sha256": file_hash(reference), "reference_semantics": semantics,
            })
    return {
        "dataset_id": dataset["id"], "inventory": inventory_rows,
        "selection": selection, "selection_policy": "sorted IDs/splits only; no mask-based selection",
        "training_overlap": dataset.get("cohort_metadata", {}).get("training_overlap", "unknown"),
        "inference_manifest": {"cases": inputs},
        "evaluation_references": {"cases": references},
        "case_audits": audits,
        "clinical_hijdra_validation": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=Path("resources/datasets.json"))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    download = sub.add_parser("download")
    download.add_argument("dataset")
    download.add_argument("filename")
    download.add_argument("destination", type=Path)
    download.add_argument("--noncommercial", action="store_true")
    download.add_argument("--freeze-observed", action="store_true")
    download.add_argument("--max-bytes", type=int, default=4 * 1024**3)
    extract = sub.add_parser("extract")
    extract.add_argument("archive", type=Path)
    extract.add_argument("destination", type=Path)
    extract.add_argument("--max-bytes", type=int, default=20 * 1024**3)
    listing = sub.add_parser("inventory")
    listing.add_argument("root", type=Path)
    listing.add_argument("output", type=Path)
    audit = sub.add_parser("audit")
    audit.add_argument("dataset")
    audit.add_argument("root", type=Path)
    audit.add_argument("case_map", type=Path)
    audit.add_argument("output", type=Path)
    audit.add_argument("--noncommercial", action="store_true")
    args = parser.parse_args()
    if args.command == "list":
        print(args.registry.read_text())
    elif args.command == "download":
        dataset = dataset_from(args.registry, args.dataset)
        files = [x for x in dataset["files"] if x["name"] == args.filename]
        if len(files) != 1:
            parser.error("filename must uniquely match registry")
        print(json.dumps(download_file(dataset, files[0], args.destination,
                                      noncommercial=args.noncommercial,
                                      freeze_observed=args.freeze_observed,
                                      max_bytes=args.max_bytes), indent=2))
    elif args.command == "extract":
        safe_extract(args.archive, args.destination, max_bytes=args.max_bytes)
    elif args.command == "inventory":
        write_json(args.output, {"files": inventory(args.root)})
    else:
        result = audit_cohort(dataset_from(args.registry, args.dataset), args.root,
                              json.loads(args.case_map.read_text()),
                              noncommercial=args.noncommercial)
        if args.output.exists():
            raise FileExistsError("audit output directory already exists")
        args.output.mkdir(parents=True)
        for name in ("inference_manifest", "evaluation_references"):
            write_json(args.output / f"{name}.json", result.pop(name))
        write_json(args.output / "audit.json", result)


if __name__ == "__main__":
    import os
    import sys

    try:
        main()
    except (OSError, ValueError, KeyError) as error:
        if os.environ.get("AUTOHIJDRA_DEBUG", "").strip().lower() not in {"", "0", "false", "no"}:
            raise
        print(f"Error: {' '.join(str(error).split())}", file=sys.stderr)
        raise SystemExit(1) from error
