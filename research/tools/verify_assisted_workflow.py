"""Freeze source hashes and execute the assisted-workflow regression suite.

This produces software-test evidence, never clinical or reader-study evidence.
Use a fresh output directory; a changed source tree invalidates the run.
"""

from __future__ import annotations

import argparse
import hashlib
from importlib import metadata, util
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import time
import venv
import xml.etree.ElementTree as ET


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalize_distribution_name(name: str) -> str:
    """Canonicalize distribution names using the PEP 503 equivalence rules."""
    return re.sub(r"[-_.]+", "-", name).lower()


def distribution_versions(names, distributions=None) -> dict[str, str]:
    """Report installed versions under requested display names, or explicit absence."""
    if distributions is None:
        distributions = metadata.distributions()
    versions = {
        normalize_distribution_name(distribution.metadata["Name"]): distribution.version
        for distribution in distributions
    }
    return {
        name: versions.get(normalize_distribution_name(name), "not-installed")
        for name in names
    }


def runtime_metadata() -> dict:
    """Collect metadata in the interpreter that actually executed the tests."""
    names = ["autohijdra", "PySide6-Essentials", "pyqtgraph", "numpy",
             "nibabel", "pytest", "SimpleITK", "openpyxl", "python-docx", "torch"]
    return {"python": sys.version, "platform": platform.platform(),
            "packages": distribution_versions(names)}


def runtime_command(python: Path) -> list[str]:
    """Execute the same tested metadata helper in the package interpreter."""
    return [
        str(python), "-c",
        "import json, runpy; "
        f"runner=runpy.run_path({str(Path(__file__).resolve())!r}); "
        "print(json.dumps(runner['runtime_metadata']()))",
    ]


SOURCE_FILES = ("pyproject.toml", "CITATION.cff", "README.md", "uv.lock")


def source_version(root: Path | None = None) -> str:
    """Version declared by the source tree; an installed wheel must report it."""
    text = ((root or Path(__file__).resolve().parents[2]) / "pyproject.toml").read_text(
        encoding="utf-8")
    match = re.search(r'(?m)^version\s*=\s*"([^"]+)"\s*$', text)
    if not match:
        raise RuntimeError("pyproject.toml declares no version")
    return match.group(1)

SOURCE_DIRS = ("src", "tests", "packaging", ".github/workflows", "docs",
               "resources", "research/tools", "research/tests", "research/templates",
               "research/schema", "research/redcap", "research/aans/evidence")
SOURCE_SUFFIXES = {".py", ".toml", ".json", ".yaml", ".yml", ".md", ".cff", ".lock",
                   ".csv", ".xlsx", ".iss", ".spec", ".sh", ".ps1"}
EXCLUDED_PARTS = {"__pycache__", ".pytest_cache", "archive", "archives",
                  "epilepsy_prognosis", ".DS_Store"}
EXCLUDED_PREFIXES = ("packaging/build/", "packaging/dist/")
# Minimum executed coverage, not a historical exact total. New tests may increase
# counts; optional Torch and platform-specific spreadsheet coverage may differ.
REQUIRED_SUITES = {
    "test_domain": 1, "test_io": 1, "test_review_backend": 1,
    "test_mask_corrections": 1, "test_estimate_review": 1,
    "test_desktop_gui": 1, "test_assisted_acceptance": 1,
    "test_research_package": 1, "test_release_verification_contract": 1,
}
PUBLIC_REQUIRED_SUITES = {
    "test_domain": 1, "test_io": 1, "test_review_backend": 1,
    "test_mask_corrections": 1, "test_estimate_review": 1,
    "test_desktop_gui": 1, "test_assisted_acceptance": 1,
    "test_release_verification_contract": 1, "test_golden_verification": 1,
    "test_technical_evidence": 1, "test_public_ct_evaluation": 1,
    "test_public_dataset_ingest": 1, "test_public_archive_staging": 1,
    "test_benchmark_contracts": 1,
}
PROFILE_REQUIRED_SUITES = {"full": REQUIRED_SUITES, "public": PUBLIC_REQUIRED_SUITES}
DESKTOP_SUITES = {"test_desktop_gui", "test_assisted_acceptance", "test_estimate_review"}
SPREADSHEET_TEST = "test_external_spreadsheet_recalculation_if_available"


def required_suites(profile: str = "full") -> dict[str, int]:
    """Return the fixed coverage contract; callers cannot choose weaker minima."""
    if profile not in PROFILE_REQUIRED_SUITES:
        raise ValueError(f"unknown verification profile: {profile}")
    return PROFILE_REQUIRED_SUITES[profile].copy()


def test_command(python: Path, junit: Path, profile: str = "full") -> list[str]:
    required_suites(profile)
    command = [str(python), "-m", "pytest", "-p", "research.tools.verify_assisted_workflow",
               "tests", "research/tests", "-ra", f"--junitxml={junit}"]
    if profile == "public":
        if __package__:
            from .build_technical_evidence import SOURCE_EXCLUDED
        else:
            from build_technical_evidence import SOURCE_EXCLUDED

        command.extend(f"--ignore={name}" for name in sorted(SOURCE_EXCLUDED)
                       if name.endswith(".py"))
    return command


def sources(root: Path) -> dict[str, str]:
    """Hash the bounded release inputs, including untracked files and resources."""
    paths = {root / name for name in SOURCE_FILES}
    paths.update((root / "research").glob("*"))
    for name in SOURCE_DIRS:
        paths.update((root / name).rglob("*"))
    # Current abstract generators are inputs, historical archives are not.
    paths.update((root / "research/aans").glob("*.py"))
    return {
        p.relative_to(root).as_posix(): digest(p)
        for p in sorted(paths)
        if p.is_file() and p.suffix in SOURCE_SUFFIXES
        and not EXCLUDED_PARTS.intersection(p.relative_to(root).parts)
        and not p.relative_to(root).as_posix().startswith(EXCLUDED_PREFIXES)
    }


def libreoffice_unavailable_reason() -> str | None:
    """Recognize absence only; a runnable but failing application is not skipped."""
    launcher = shutil.which("soffice") or shutil.which("libreoffice")
    if launcher is None:
        return "LibreOffice executable is not installed"
    if sys.platform == "darwin":
        path = Path(launcher)
        # Homebrew's shell wrapper can exist after its target app is removed.
        if path.stat().st_size < 8192:
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeError, OSError):
                return None
            target = re.search(r'^exec\s+"([^"]+/LibreOffice\.app/[^"]+)"', text, re.M)
            if target and not Path(target.group(1)).is_file():
                return f"LibreOffice launcher target is unavailable: {target.group(1)}"
    return None


def pytest_collection_modifyitems(items):
    """Runner plugin: report missing spreadsheet environment as an explicit skip."""
    import pytest

    reason = libreoffice_unavailable_reason()
    if reason:
        for item in items:
            if (item.path.name == "test_research_package.py"
                    and item.name == SPREADSHEET_TEST):
                item.add_marker(pytest.mark.skip(reason=reason))


def pytest_sessionstart(session):
    """Ensure tests import the installed wheel, even if pytest configuration changes."""
    expected = os.environ.get("AUTOHIJDRA_VERIFICATION_PACKAGE_ENV")
    if expected:
        import autohijdra
        import pytest

        if not Path(autohijdra.__file__).resolve().is_relative_to(Path(expected).resolve()):
            raise pytest.UsageError("clean-package tests imported source instead of the installed wheel")


def test_environment(root: Path, package_environment: Path | None = None) -> dict[str, str]:
    environment = {key: value for key, value in os.environ.items()
                   if key not in {"PYTHONHOME", "PYTHONPATH", "PYTEST_ADDOPTS",
                                  "AUTOHIJDRA_VERIFICATION_PACKAGE_ENV"}}
    environment.update(PYTHONPATH=str(root), PYTEST_ADDOPTS="", QT_QPA_PLATFORM="offscreen")
    if package_environment:
        environment["AUTOHIJDRA_VERIFICATION_PACKAGE_ENV"] = str(package_environment)
    return environment


def junit_evidence(path: Path, profile: str = "full") -> dict:
    minimums = required_suites(profile)
    counts = dict.fromkeys(("tests", "passed", "failures", "errors", "skipped"), 0)
    skipped = []
    suite_passed: dict[str, int] = {}
    desktop_skipped = []
    if path.exists():
        for case in ET.parse(path).getroot().iter("testcase"):
            counts["tests"] += 1
            identity = f"{case.get('classname', '')}.{case.get('name', '')}"
            module = case.get("classname", "").split(".")[-1]
            outcome = next((key for key, tag in (("failures", "failure"),
                           ("errors", "error"), ("skipped", "skipped"))
                           if case.find(tag) is not None), "passed")
            counts[outcome] += 1
            if outcome == "passed":
                suite_passed[module] = suite_passed.get(module, 0) + 1
            if outcome == "skipped":
                skipped.append({"test": identity, "reason": case.find("skipped").get("message")})
                if module in DESKTOP_SUITES:
                    desktop_skipped.append(identity)
    missing = {name: {"minimum_passed": minimum, "actual_passed": suite_passed.get(name, 0)}
               for name, minimum in minimums.items()
               if suite_passed.get(name, 0) < minimum}
    return {"counts": counts, "skipped": skipped, "suite_passed": suite_passed,
            "required_suite_deficits": missing, "desktop_acceptance_skipped": desktop_skipped}


def prepare_package_environment(root: Path, output: Path) -> tuple[Path, dict]:
    """Build and install the wheel with extras into a fresh, non-editable venv."""
    environment = output / "package-env"
    venv.EnvBuilder(with_pip=True, symlinks=os.name != "nt").create(environment)
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    wheels = output / "wheels"
    wheels.mkdir()
    commands = [
        [str(python), "-m", "pip", "--disable-pip-version-check", "--no-cache-dir",
         "wheel", "--no-deps", "--wheel-dir", str(wheels), str(root)],
    ]
    with (output / "package.log").open("w", encoding="utf-8") as log:
        subprocess.run(commands[0], check=True, stdout=log, stderr=subprocess.STDOUT)
        wheel, = wheels.glob("autohijdra-*.whl")
        install = [str(python), "-m", "pip", "--disable-pip-version-check", "--no-cache-dir",
                   "install", f"{wheel}[test,desktop,research]"]
        commands.append(install)
        subprocess.run(install, check=True, stdout=log, stderr=subprocess.STDOUT)
        probe = subprocess.run(
            [str(python), "-I", "-c",
             "import json, autohijdra; from importlib.resources import files; "
             "print(json.dumps({'version': autohijdra.__version__, "
             "'origin': autohijdra.__file__, "
             "'models_resource': files('autohijdra').joinpath('resources/models.json').is_file()}))"],
            check=True, capture_output=True, text=True, cwd=output)
    package = json.loads(probe.stdout)
    if (not Path(package["origin"]).is_relative_to(environment)
            or package["version"] != source_version() or not package["models_resource"]):
        raise RuntimeError(f"Invalid installed wheel contract: {package}")
    return python, {"commands": commands, "wheel_sha256": digest(wheel), **package}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--profile", choices=tuple(PROFILE_REQUIRED_SUITES), default="full",
                        help="public excludes unpublished private-input tests; full requires them")
    parser.add_argument("--clean-package", action="store_true",
                        help="build a wheel and test its fresh installation, not editable source")
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[2]
    if not args.clean_package:
        for package in ("PySide6", "pyqtgraph"):
            if util.find_spec(package) is None:
                raise SystemExit(f"Required desktop dependency missing: {package}")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    before = sources(root)
    (output / "source_manifest.json").write_text(json.dumps(before, indent=2) + "\n")
    python = Path(sys.executable)
    package_verification = None
    if args.clean_package:
        try:
            python, package_verification = prepare_package_environment(root, output)
        except (OSError, subprocess.SubprocessError, RuntimeError, ValueError) as exc:
            record = {
                "benchmark_id": output.name,
                "evidence_type": "automated_software_verification",
                "profile": args.profile,
                "required_suite_minimums": required_suites(args.profile),
                "status": "failed", "stage": "package_environment",
                "error": str(exc), "clinical_validation": False,
                "counts": dict.fromkeys(("tests", "passed", "failures", "errors", "skipped"), 0),
                "source_unchanged": before == sources(root),
                "source_manifest_sha256": digest(output / "source_manifest.json"),
                "artifacts": {p.name: digest(p) for p in output.iterdir() if p.is_file()},
            }
            (output / "verification.json").write_text(json.dumps(record, indent=2) + "\n")
            print(json.dumps(record, indent=2))
            return 1
    junit = output / "pytest.xml"
    command = test_command(python, junit, args.profile)
    started = time.time()
    with (output / "pytest.log").open("w") as log:
        process = subprocess.run(command, cwd=root, stdout=log, stderr=subprocess.STDOUT,
                                 env=test_environment(
                                     root, output / "package-env" if args.clean_package else None))
    after = sources(root)
    junit_error = None
    try:
        evidence = junit_evidence(junit, args.profile)
    except (ET.ParseError, OSError, ValueError) as exc:
        junit_error = str(exc)
        evidence = junit_evidence(output / "missing-junit.xml", args.profile)
    git = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True)
    # Record metadata from the test interpreter, not the bootstrap interpreter.
    runtime = subprocess.run(
        runtime_command(python),
        capture_output=True, text=True)
    runtime_record = (json.loads(runtime.stdout) if runtime.returncode == 0 else
                      {"error": runtime.stderr, "exit_code": runtime.returncode})
    passed = (process.returncode == 0 and before == after and evidence["counts"]["tests"] > 0
              and runtime.returncode == 0 and junit_error is None
              and evidence["counts"]["failures"] == evidence["counts"]["errors"] == 0
              and not evidence["required_suite_deficits"]
              and not evidence["desktop_acceptance_skipped"])
    record = {
        "benchmark_id": output.name, "evidence_type": "automated_software_verification",
        "status": "passed" if passed else "failed",
        "clinical_validation": False, "physician_usability_study": False,
        "time_savings_established": False,
        "command": command, "started_unix": started, "duration_seconds": time.time() - started,
        "exit_code": process.returncode, **evidence,
        "junit_error": junit_error,
        "profile": args.profile,
        "required_suite_minimums": required_suites(args.profile),
        "package_verification": package_verification,
        "source_snapshot_scope": {"files": SOURCE_FILES, "directories": SOURCE_DIRS,
                                  "excluded_parts": sorted(EXCLUDED_PARTS),
                                  "excluded_prefixes": EXCLUDED_PREFIXES},
        "source_unchanged": before == after, "git_head": git.stdout.strip(),
        "source_changed_files": sorted(name for name in before.keys() | after.keys()
                                       if before.get(name) != after.get(name)),
        "source_manifest_sha256": digest(output / "source_manifest.json"),
        "runtime": runtime_record,
        "artifacts": {p.name: digest(p) for p in output.iterdir() if p.is_file()},
    }
    (output / "verification.json").write_text(json.dumps(record, indent=2) + "\n")
    print(json.dumps(record, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
