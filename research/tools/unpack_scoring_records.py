"""Verify and unpack a research result bundle without overwriting local files."""
import argparse
import hashlib
from pathlib import Path
import zipfile


def unpack(archive: Path, destination: Path, expected: str) -> None:
    if hashlib.sha256(archive.read_bytes()).hexdigest() != expected:
        raise ValueError("result bundle checksum mismatch")
    if destination.exists():
        raise FileExistsError(destination)
    with zipfile.ZipFile(archive) as bundle:
        for item in bundle.infolist():
            target = destination / item.filename
            if not target.resolve().is_relative_to(destination.resolve()):
                raise ValueError("unsafe archive path")
        destination.mkdir(parents=True)
        bundle.extractall(destination)
    print(f"Verified and unpacked {destination}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("sha256")
    args = parser.parse_args()
    unpack(args.archive, args.destination, args.sha256)
