"""Stage public evaluation archives on an explicitly selected research worker.

Source archives stay outside the repository. Never redistributes BHSD data.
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
        "url": "https://huggingface.co/datasets/WuBiao/BHSD/resolve/main/label_192.zip",
        "sha256": "582bf184af993541a4958a4d209a6a44e3bbe702a5daefaf9fb1733a4e7a6e39",
        "license": "upstream NCND; research analysis only; do not redistribute",
    },
    "seg_cq500": {
        "url": "https://zenodo.org/api/records/8063221/files/Seg-CQ500.zip/content",
        "md5": "e48ec9d89a42a859dcf0719498631ae6",
        "license": "CC-BY-4.0 labels; source CT rights require separate review",
    },
}


def digest(path: Path, algorithm: str):
    result = hashlib.new(algorithm)
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def stage(dataset: str, root: Path):
    spec = SOURCES[dataset]
    destination = root / dataset
    destination.mkdir(parents=True, exist_ok=True)
    archive = destination / "upstream.zip"
    algorithm = "sha256" if "sha256" in spec else "md5"
    if not archive.exists():
        temporary = destination / "upstream.partial"
        request = urllib.request.Request(spec["url"], headers={"User-Agent": "AutoHijdra-research/0.1.1"})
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--dataset", choices=list(SOURCES), action="append", required=True)
    args = parser.parse_args()
    for dataset in args.dataset:
        stage(dataset, args.root)
