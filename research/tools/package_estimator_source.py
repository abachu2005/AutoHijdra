"""Freeze minimal estimator replay code, excluding desktop work in progress."""
import hashlib
import json
from pathlib import Path
import zipfile


def main():
    root = Path(__file__).resolve().parents[2]
    destination = root / ".research-cache/estimated-source-20261005.zip"
    files = list((root / "src/autohijdra").rglob("*.py"))
    files = [p for p in files if "/desktop/" not in str(p) and "/application/" not in str(p)]
    # Pipeline/review imports need application utilities, but not desktop estimate actions.
    files += [root / "src/autohijdra/application" / name for name in ("__init__.py", "case_store.py")]
    files += list((root / "src/autohijdra/resources").glob("*.json"))
    files += [root / name for name in ("research/__init__.py", "research/tools/__init__.py",
                                      "research/tools/run_estimated_hijdra.py")]
    inventory = {}
    with zipfile.ZipFile(destination, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(set(files)):
            data = path.read_bytes()
            inventory[str(path.relative_to(root))] = hashlib.sha256(data).hexdigest()
            archive.writestr(str(path.relative_to(root)), data)
        archive.writestr("source_inventory.json", json.dumps(inventory, indent=2))
    digest = hashlib.sha256(destination.read_bytes()).hexdigest()
    with destination.with_suffix(".sha256").open("x") as stream:
        stream.write(digest + "\n")
    print(json.dumps({"path": str(destination), "sha256": digest, "files": len(inventory)}))


if __name__ == "__main__":
    main()
