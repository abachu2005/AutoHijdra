"""Perform safe structural and launch checks on a PyInstaller onedir build."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def verify_attribution(folder: Path) -> list[str]:
    """Validate component requirements, not merely matching notice basenames."""
    errors = []
    path = folder / "BUNDLED_COMPONENTS.json"
    if not path.is_file():
        return ["BUNDLED_COMPONENTS.json missing: actual component inventory required"]
    try:
        inventory = json.loads(path.read_text(encoding="utf-8"))
        if inventory["schema_version"] != 1:
            return ["unsupported attribution inventory schema"]
        errors.extend(inventory["required_missing"])
        errors.extend(f"unclosed attribution: {gap}" for gap in inventory.get("review_gaps", []))
        indexed = {}
        for record in inventory["license_files"]:
            name = record["file"]
            target = (folder / name).resolve()
            if not target.is_relative_to(folder.resolve()):
                errors.append(f"unsafe license destination: {name}")
                continue
            indexed[name] = record
            if not target.is_file():
                errors.append(f"missing license file: {name}")
            elif hashlib.sha256(target.read_bytes()).hexdigest() != record["sha256"]:
                errors.append(f"changed license file: {name}")
        for component in inventory["components"]:
            name = component["name"]
            required = component["license_files"]
            if not required:
                errors.append(f"{name}: no required attribution specified")
            for filename in required:
                if filename not in indexed:
                    errors.append(f"{name}: attribution not indexed: {filename}")
            if name == "python":
                if component["version"] != inventory["python_version"]:
                    errors.append("python: runtime version mismatch")
                if "Python/ACKNOWLEDGEMENTS.rst" not in required:
                    errors.append("python: incorporated-software acknowledgements missing")
                else:
                    expected = ("https://raw.githubusercontent.com/python/cpython/"
                                f"v{component['version']}/Doc/license.rst")
                    if indexed.get("Python/ACKNOWLEDGEMENTS.rst", {}).get("source_url") != expected:
                        errors.append("python: acknowledgements source version mismatch")
            if name == "qt" and not any(
                item["name"].startswith("qt-embedded-")
                and item["kind"] == "embedded-source-attribution"
                for item in inventory["components"]
            ):
                errors.append("qt: embedded third-party attribution missing")
            if name == "pyinstaller" and not any(
                filename.startswith("pyinstaller/") and Path(filename).name == "COPYING.txt"
                for filename in required
            ):
                errors.append("pyinstaller: bootloader exception text missing")
        names = {item["name"] for item in inventory["components"]}
        for native in inventory["native_libraries"]:
            if not native["components"]:
                errors.append(f"{native['file']}: native attribution missing")
            for owner in native["components"]:
                if owner not in names:
                    errors.append(f"{native['file']}: unknown attribution owner: {owner}")
    except (ValueError, KeyError, TypeError) as exc:
        errors.append(f"invalid attribution inventory: {exc}")
    return sorted(set(errors))


def find_executable(app: Path) -> Path:
    candidates = [
        app / "Contents" / "MacOS" / "AutoHijdra",
        app / ("AutoHijdra.exe" if os.name == "nt" else "AutoHijdra"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"no AutoHijdra executable found under {app}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", required=True, type=Path)
    parser.add_argument(
        "--launch",
        action="store_true",
        help="start the GUI briefly with Qt offscreen, then terminate it",
    )
    parser.add_argument(
        "--command-line",
        action="store_true",
        help="run the synthetic demo through the application's command line and verify it",
    )
    args = parser.parse_args(argv)

    executable = find_executable(args.app.resolve())
    if executable.stat().st_size == 0:
        print(f"FAIL: empty executable: {executable}", file=sys.stderr)
        return 1
    print(f"OK: executable exists: {executable}")

    bundle_root = executable.parent
    model_registry = list(args.app.rglob("models.json"))
    if not model_registry:
        print(f"FAIL: models.json missing under {bundle_root}", file=sys.stderr)
        return 1
    print(f"OK: model registry included: {model_registry[0]}")

    forbidden = ("*.pth", "*.pt", "*.ckpt", "*.onnx")
    weights = [path for pattern in forbidden for path in args.app.rglob(pattern)]
    if weights:
        print("FAIL: model-weight-like files were bundled:", file=sys.stderr)
        for path in weights:
            print(f"  {path}", file=sys.stderr)
        return 1
    print("OK: no model weight files detected")

    # The bundle redistributes Qt for Python (LGPL-3.0) and other packages;
    # their licence texts must travel with it (packaging/collect_licenses.py).
    required_notices = (
        "LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md", "LGPL-3.0.txt", "GPL-3.0.txt",
    )
    licence_folders = [path for path in args.app.rglob("licenses") if path.is_dir()]
    found = {path.name for folder in licence_folders for path in folder.rglob("*") if path.is_file()}
    absent = [name for name in required_notices if name not in found]
    if absent:
        print(f"FAIL: licence notices missing from the bundle: {', '.join(absent)}", file=sys.stderr)
        return 1
    print(f"OK: licence notices included ({len(found)} files)")
    inventories = [folder for folder in licence_folders
                   if (folder / "BUNDLED_COMPONENTS.json").is_file()]
    if not inventories:
        print("FAIL: BUNDLED_COMPONENTS.json missing from bundle", file=sys.stderr)
        return 1
    for folder in inventories:
        errors = verify_attribution(folder)
        if errors:
            print("FAIL: required component attribution:", file=sys.stderr)
            for error in errors:
                print(f"  {error}", file=sys.stderr)
            return 1
        inventory = json.loads((folder / "BUNDLED_COMPONENTS.json").read_text(encoding="utf-8"))
        known_native = {record["file"] for record in inventory["native_libraries"]}
        # Added native payloads must be attributed too, not just logged.
        extra_native = []
        for candidate in args.app.rglob("*"):
            if candidate.is_file() and (
                candidate.suffix.lower() in {".dll", ".dylib", ".pyd", ".so"}
                or ".so." in candidate.name
            ):
                if not any(candidate.as_posix().endswith("/" + name) for name in known_native):
                    extra_native.append(candidate.name)
        if extra_native:
            print("FAIL: native artifacts not in Analysis inventory: "
                  + ", ".join(sorted(set(extra_native))), file=sys.stderr)
            return 1
    print("OK: component inventory and attribution digests verified")

    if args.launch:
        env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
        process = subprocess.Popen(
            [str(executable)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait(timeout=10)
            print("OK: GUI remained alive for offscreen smoke interval")
        else:
            stdout, stderr = process.communicate()
            print(stderr or stdout, file=sys.stderr)
            print(f"FAIL: GUI exited early with {process.returncode}", file=sys.stderr)
            return 1

    if args.command_line:
        # Started with arguments, the application is the ``autohijdra`` command
        # line (packaging/autohijdra_app.py). The synthetic demo needs no model,
        # atlas download, patient data or network access.
        env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "demo"
            record = output / "synthetic_demo.json"
            for arguments in (
                ["demo", "synthetic", "--output", str(output)],
                ["demo", "verify", str(record)],
            ):
                completed = subprocess.run(
                    [str(executable), *arguments], env=env, capture_output=True,
                    text=True, timeout=600, stdin=subprocess.DEVNULL,
                )
                if completed.returncode != 0:
                    print(completed.stderr or completed.stdout, file=sys.stderr)
                    print(
                        f"FAIL: command line exited with {completed.returncode}: "
                        f"{' '.join(arguments[:2])}", file=sys.stderr)
                    return 1
                if not record.is_file() or record.stat().st_size == 0:
                    print("FAIL: the synthetic demo wrote no record", file=sys.stderr)
                    return 1
        print("OK: command line ran and verified the synthetic demo")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
