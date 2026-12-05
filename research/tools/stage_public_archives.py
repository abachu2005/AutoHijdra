"""Download and extract the public evaluation archives into a working directory.

    python -m research.tools.stage_public_archives --root "$ROOT/datasets" \
        --dataset bhsd --dataset seg_cq500 --accept-dataset-terms

The archives are large (BHSD 1.4 GB, Seg-CQ500 2.5 GB) and stay outside the
repository; nothing is redistributed. Each download is pinned to an immutable
upstream location and checked against the upstream checksum before anything
is extracted. Both datasets carry noncommercial terms (see
docs/THIRD_PARTY_ASSETS.md), so a download needs ``--accept-dataset-terms``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import urllib.request
import zipfile


SOURCES = {
    "bhsd": {
        # Pinned to a dataset commit (resources/datasets.json records the same
        # location); "resolve/main" could change under an unchanged name.
        "url": "https://huggingface.co/datasets/Wendy-Fly/BHSD/resolve/"
               "e4751a31843ad7667b4459eaf3fd9698e6793beb/label_192.zip",
        "sha256": "582bf184af993541a4958a4d209a6a44e3bbe702a5daefaf9fb1733a4e7a6e39",
        "license": "upstream NCND; research analysis only; do not redistribute",
    },
    "seg_cq500": {
        # A Zenodo record version is immutable; 8063221 is the version DOI.
        "url": "https://zenodo.org/api/records/8063221/files/Seg-CQ500.zip/content",
        "md5": "e48ec9d89a42a859dcf0719498631ae6",
        "license": "CC-BY-4.0 labels; source CT rights require separate review",
    },
}
TERMS = (
    "Both archives are for noncommercial research only and must not be redistributed: "
    "BHSD's authors state no commercial use and no derived datasets; the CQ500 images under "
    "Seg-CQ500 are CC BY-NC-SA. Read docs/THIRD_PARTY_ASSETS.md, then repeat the command with "
    "--accept-dataset-terms."
)


def digest(path: Path, algorithm: str):
    result = hashlib.new(algorithm)
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def stage(dataset: str, root: Path, *, accept_dataset_terms: bool = False):
    """Verify (downloading first when absent) and extract one archive.

    An archive already placed at ``ROOT/<dataset>/upstream.zip`` is verified and
    used as it is; only a download needs the terms acknowledgement.
    """
    spec = SOURCES[dataset]
    destination = root / dataset
    destination.mkdir(parents=True, exist_ok=True)
    archive = destination / "upstream.zip"
    algorithm = "sha256" if "sha256" in spec else "md5"
    if not archive.exists():
        if not accept_dataset_terms:
            raise ValueError(TERMS)
        temporary = destination / "upstream.partial"
        request = urllib.request.Request(spec["url"], headers={"User-Agent": "AutoHijdra-research"})
        with urllib.request.urlopen(request, timeout=180) as response, temporary.open("wb") as stream:
            while chunk := response.read(1024 * 1024):
                stream.write(chunk)
        if digest(temporary, algorithm) != spec[algorithm]:
            raise ValueError("download failed upstream checksum verification")
        temporary.replace(archive)
    if digest(archive, algorithm) != spec[algorithm]:
        raise ValueError("staged archive checksum mismatch")
    with zipfile.ZipFile(archive) as source:
        inventory = []
        for item in source.infolist():
            original = item.orig_filename
            name = PurePosixPath(original)
            if (
                name.is_absolute() or ".." in name.parts or "\\" in original
                or "\x00" in original or ":" in original
                or ((item.external_attr >> 16) & 0o170000) == 0o120000
            ):
                raise ValueError("unsafe archive entry")
            inventory.append({"name": item.filename, "size": item.file_size, "crc32": item.CRC})
        if sum(item["size"] for item in inventory) > 30 * 1024**3:
            raise ValueError("archive exceeds expected extraction budget")
        # CRC verification happens while zipfile extracts each entry.
        source.extractall(destination / "extracted")
    report = {
        "dataset": dataset, "source": spec,
        "archive_sha256": digest(archive, "sha256"),
        "inventory": inventory, "status": "staged_not_evaluated",
    }
    (destination / "inventory.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"dataset": dataset, "status": report["status"], "files": len(inventory)}), flush=True)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, required=True,
                        help="directory that receives <dataset>/upstream.zip and <dataset>/extracted")
    parser.add_argument("--dataset", choices=list(SOURCES), action="append", required=True)
    parser.add_argument(
        "--accept-dataset-terms", action="store_true",
        help="acknowledge the noncommercial, no-redistribution terms of the datasets",
    )
    args = parser.parse_args()
    if not args.accept_dataset_terms:
        raise ValueError(TERMS)
    for dataset in args.dataset:
        stage(dataset, args.root, accept_dataset_terms=True)


if __name__ == "__main__":
    from research.tools.public_evaluation_config import cli

    cli(main)
