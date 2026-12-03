"""Create a deterministic source-only snapshot for research replay."""
from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    files = sorted((root / "src/autohijdra").rglob("*.py"))
    files += sorted((root / "src/autohijdra/resources").rglob("*.json"))
    files += sorted((root / "research/tools").glob("*.py"))
    files += [root / "research/__init__.py", root / "pyproject.toml"]
    inventory = {}
    with zipfile.ZipFile(args.destination, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(set(files)):
            data = path.read_bytes()
            relative = path.relative_to(root).as_posix()
            inventory[relative] = hashlib.sha256(data).hexdigest()
            info = zipfile.ZipInfo(relative, date_time=(2026, 10, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
        archive.writestr(
            zipfile.ZipInfo("source_inventory.json", date_time=(2026, 10, 1, 0, 0, 0)),
            json.dumps(inventory, indent=2) + "\n",
        )
    print(json.dumps({
        "archive": str(args.destination),
        "sha256": hashlib.sha256(args.destination.read_bytes()).hexdigest(),
        "file_count": len(inventory),
        "excludes": "weights, datasets, third-party source, and cached patient artifacts",
    }, indent=2))


if __name__ == "__main__":
    main()
