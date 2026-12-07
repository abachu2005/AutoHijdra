"""Perform safe structural and launch checks on a PyInstaller onedir build."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath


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


def unindexed_native_artifacts(app: Path, inventory: dict) -> list[str]:
    """Compare exact destinations after the freezer's platform relocation.

    BUNDLE replaces dots in Frameworks parent directories (but not inside
    nested .framework bundles), and cross-links binaries into Resources.
    Resolve those links against the exact relocated Analysis path; a matching
    basename elsewhere in the app is never sufficient evidence.
    """
    app = app.resolve()
    expected = set()
    mac_bundle = (app / "Contents" / "MacOS").is_dir()
    for record in inventory["native_libraries"]:
        name = record["file"].replace("\\", "/")
        destination = PurePosixPath(name)
        if (destination.is_absolute() or ".." in destination.parts
                or ":" in name or not destination.parts):
            raise ValueError(f"unsafe native destination: {name}")
        if mac_bundle:
            parts = list(destination.parts)
            for index, part in enumerate(parts[:-1]):
                if part.endswith(".framework"):
                    break
                parts[index] = part.replace(".", "__dot__")
            locations = [app / "Contents" / "Frameworks" / Path(*parts)]
        else:
            locations = [app / destination, app / "_internal" / destination]
        for location in locations:
            resolved = location.resolve()
            if resolved.is_relative_to(app):
                expected.add(resolved)
    extra = []
    for candidate in app.rglob("*"):
        if candidate.is_file() and (
            candidate.suffix.lower() in {".dll", ".dylib", ".pyd", ".so"}
            or ".so." in candidate.name
        ):
            if candidate.resolve() not in expected:
                extra.append(candidate.relative_to(app).as_posix())
    return sorted(set(extra))


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def verify_review_workflow(command: list[str], root: Path) -> None:
    """Launch the packaged entry for every step of a synthetic review.

    ``command`` is normally just the frozen executable. Tests may supply the
    host interpreter plus the packaging entry, never an in-process CLI runner.
    The fixture/stand-in atlas are synthetic, not anatomical validation.
    """
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen",
           "AUTOHIJDRA_DEBUG": "0", "AUTOHIJDRA_NIFTI_HEADER_POLICY": "auto"}

    def run(*arguments: str, expected: int = 0) -> None:
        completed = subprocess.run(
            [*command, *arguments], env=env, capture_output=True, text=True,
            timeout=600, stdin=subprocess.DEVNULL,
        )
        _require(
            completed.returncode == expected,
            f"command {' '.join(arguments[:2])} exited with {completed.returncode} "
            f"(expected {expected}): {completed.stderr or completed.stdout}",
        )

    def read(path: Path) -> dict:
        result = json.loads(path.read_text(encoding="utf-8"))
        _require(isinstance(result, dict), f"expected JSON object: {path.name}")
        return result

    def digest(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def export(name: str, state: str, revision_number: int | None = None,
               revision: str | None = None) -> dict:
        directory = root / name
        arguments = ["export", str(case), "--output", str(directory)]
        if revision is not None:
            arguments += ["--revision", revision]
        run(*arguments)
        manifest = read(directory / "manifest.json")
        _require(set(manifest["artifacts"]) == {"review.json", "review.csv", "review.html"},
                 "export must contain JSON, CSV and HTML")
        for filename, checksum in manifest["artifacts"].items():
            _require(digest(directory / filename) == checksum,
                     f"export checksum mismatch: {filename}")
        review = read(directory / "review.json")
        _require(review["review_state"] == state, f"expected {state} export")
        if revision_number is None:
            _require(manifest["revision"] is None, "draft claims a finalized revision")
        else:
            _require(manifest["revision"]["revision_number"] == revision_number,
                     "wrong exported revision number")
            _require(review["data"]["revision"] == manifest["revision"],
                     "export and manifest snapshots disagree")
            _require(review["data"]["regions"] == manifest["revision"]["regions"],
                     "export grades differ from immutable revision")
        exported_text = "\n".join((directory / filename).read_text(encoding="utf-8")
                                  for filename in (*manifest["artifacts"], "manifest.json"))
        for private in (str(root), str(Path.home()), "private-smoke-note"):
            _require(private not in exported_text, "private information leaked into export")
        return review

    demo = root / "demo"
    case = root / "cases" / "frozen-review.json"
    run("demo", "synthetic", "--output", str(demo))
    run("demo", "verify", str(demo / "synthetic_demo.json"))
    inputs = [demo / filename for filename in (
        "SYNTHETIC_ct.nii.gz", "SYNTHETIC_blood.nii.gz", "SYNTHETIC_regions.nii.gz")]
    source_hashes = {path: digest(path) for path in inputs}
    # No --proposals bypass: this really reads the NIfTI mask and runs the pipeline.
    run("imported-mask", str(inputs[0]), str(inputs[1]), "--atlas-directory",
        str(demo / "stand-in-atlas"), "--case-id", "frozen-review",
        "--output", str(case.parent))
    imported = read(case)
    _require(len(imported["regions"]) == 14 and not imported["approval_valid"],
             "import must produce an unapproved 14-region case")
    _require(imported["evidence"]["segmentation"]["backend"] == "imported-mask",
             "import bypassed the imported-mask pipeline")
    _require(all(region["reviewed_grade"] is None for region in imported["regions"].values()),
             "import implicitly reviewed a grade")
    artifacts = imported["evidence"]["artifacts"]
    original_artifacts = {Path(item["path"]): item["sha256"] for item in artifacts.values()}
    _require("mask" in artifacts and "image" in artifacts, "import did not retain NIfTI evidence")
    _require(all(digest(path) == checksum for path, checksum in original_artifacts.items()),
             "import evidence checksums disagree")
    run("inspect", str(case))  # A new executable process reopens/validates the saved case.
    before = case.read_bytes()
    run("finalize", str(case), expected=1)
    _require(case.read_bytes() == before, "failed finalization changed the pending case")
    run("grade", str(case), "--grades-file", str(demo / "example_grades.json"),
        "--reviewer", "synthetic-reviewer", "--notes", "private-smoke-note")
    run("finalize", str(case))
    first_document = read(case)
    _require(first_document["approval_valid"] and len(first_document["revisions"]) == 1,
             "review did not save approved revision 1")
    expected_grades = read(demo / "example_grades.json")
    _require({name: region["reviewed_grade"]
              for name, region in first_document["regions"].items()} == expected_grades,
             "saved review grades differ from explicit fixture assignments")
    first_revision = first_document["revisions"][0]
    run("inspect", str(case))
    first_export = export("final-1", "finalized", 1)
    expected_totals = read(demo / "synthetic_demo.json")["expected_totals"]
    _require(first_export["reviewed_totals"] == expected_totals,
             "finalized review totals differ from explicitly entered synthetic grades")

    # The CLI lacks mask editing. The packaging-only hook invokes the desktop's
    # MaskEditor/apply_corrections and persists through the normal checked store.
    run("--verify-review-correction", str(case))
    corrected = read(case)
    _require(not corrected["approval_valid"], "mask correction retained approval")
    _require(corrected["dependency_fingerprint"] != first_document["dependency_fingerprint"],
             "mask correction did not change the evidence dependency")
    _require(corrected["revisions"] == [first_revision],
             "mask correction rewrote a finalized revision")
    _require(corrected["evidence_history"][-1] == imported["evidence"],
             "mask correction did not preserve original evidence")
    corrected_mask = corrected["evidence"]["artifacts"]["mask"]
    _require(corrected_mask["path"] != artifacts["mask"]["path"]
             and corrected_mask["sha256"] != artifacts["mask"]["sha256"],
             "correction did not write a distinct changed mask")
    _require(digest(Path(corrected_mask["path"])) == corrected_mask["sha256"],
             "corrected mask checksum disagrees")
    _require(all(digest(path) == checksum
                 for path, checksum in {**source_hashes, **original_artifacts}.items()),
             "correction overwrote original NIfTI evidence")
    run("inspect", str(case))
    before = case.read_bytes()
    run("finalize", str(case), expected=1)
    _require(case.read_bytes() == before, "failed stale finalization changed the case")
    draft = export("corrected-draft", "draft")
    _require(draft["reviewed_totals"] == {"cistern": None, "ventricle": None, "total": None},
             "stale corrected review exported numeric scores")
    historical = export("historical-1", "finalized", 1, "1")
    _require(historical["data"] == first_export["data"],
             "historical export changed after mask correction")
    run("grade", str(case), "--grades-file", str(demo / "example_grades.json"),
        "--amendment-reason", "synthetic mask correction")
    run("finalize", str(case))
    final_document = read(case)
    _require(final_document["approval_valid"] and len(final_document["revisions"]) == 2,
             "re-review did not save approved revision 2")
    _require(final_document["revisions"][0] == first_revision,
             "re-review modified revision 1")
    second = final_document["revisions"][1]
    _require({name: region["reviewed_grade"]
              for name, region in final_document["regions"].items()} == expected_grades,
             "saved re-review grades differ from explicit fixture assignments")
    _require(second["previous_revision_hash"] == first_revision["revision_hash"]
             and second["revision_id"] != first_revision["revision_id"],
             "amendment revision chain is invalid")
    _require(json.loads(second["artifact_metadata_json"])["artifacts"]["mask"] == corrected_mask,
             "revision 2 did not capture corrected evidence")
    run("inspect", str(case))
    final_export = export("final-2", "finalized", 2)
    _require(final_export["reviewed_totals"] == expected_totals,
             "re-reviewed export totals disagree")
    _require(final_export["data"]["dependency_fingerprint"] == corrected["dependency_fingerprint"],
             "final export uses the old evidence dependency")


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
        help="verify synthetic import, review, mask correction, finalize, export and reopen",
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
        # Added native payloads must be attributed too, not just logged.
        extra_native = unindexed_native_artifacts(args.app, inventory)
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
        try:
            with tempfile.TemporaryDirectory(prefix="autohijdra-frozen-review-") as temporary:
                verify_review_workflow([str(executable)], Path(temporary))
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
            print(f"FAIL: synthetic review workflow: {error}", file=sys.stderr)
            return 1
        print("OK: synthetic imported-mask review, immutable correction, "
              "finalize, export and reopen verified (not clinical validation)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
