"""Collect third-party licence texts for the desktop installers.

The PyInstaller bundle redistributes AutoHijdra's Python dependencies, among
them Qt for Python (PySide6, LGPL-3.0). This module finds every distribution
the bundled application depends on and returns the licence files to ship,
plus the LGPL-3.0 and GPL-3.0 texts that the PySide6 wheels do not contain.

    python packaging/collect_licenses.py --list
    python packaging/collect_licenses.py --output DIR
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUNDLE_DIRECTORY = "licenses"
# Shipped in the repository because the PySide6 and shiboken6 wheels carry no
# licence text. LGPL-3.0 is a set of additional permissions on top of GPL-3.0,
# so both texts are needed.
STATIC_FILES = (
    # (file, folder inside the bundle's licence directory)
    (ROOT / "LICENSE", ""),
    (ROOT / "NOTICE", ""),
    (ROOT / "THIRD_PARTY_NOTICES.md", ""),
    (ROOT / "packaging/licenses/LGPL-3.0.txt", "Qt-PySide6"),
    (ROOT / "packaging/licenses/GPL-3.0.txt", "Qt-PySide6"),
)
_LICENSE_NAME = re.compile(r"(?i)^(licen[cs]e|copying|notice|authors|copyright)")
_REQUIREMENT = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9_.\-]*)")
# The bundle excludes these (see autohijdra.spec), so their notices are not needed.
EXCLUDED = frozenset({"pytest", "openpyxl", "python-docx", "nnunetv2", "torch"})


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _required_name(requirement: str, extras: tuple[str, ...]) -> str | None:
    """Name of a requirement that applies on this platform with these extras."""
    try:
        from packaging.requirements import Requirement
    except ImportError:  # no marker evaluation: keep everything but other extras
        specification, _, marker = requirement.partition(";")
        wanted = re.findall(r"extra\s*==\s*['\"]([^'\"]+)['\"]", marker)
        if wanted and not any(extra in extras for extra in wanted):
            return None
        match = _REQUIREMENT.match(specification)
        return match.group(1) if match else None
    parsed = Requirement(requirement)
    if parsed.marker is not None and not any(
        parsed.marker.evaluate({"extra": extra}) for extra in (*extras, "")
    ):
        return None
    return parsed.name


def bundled_distributions(
    root: str = "autohijdra", extras: tuple[str, ...] = ("desktop",),
) -> dict[str, metadata.Distribution | None]:
    """Installed distributions reachable from ``root`` with the given extras.

    A requirement that is not installed (for example a platform-specific one)
    maps to ``None`` so the caller can report it rather than silently skip it.
    """
    found: dict[str, metadata.Distribution | None] = {}

    def visit(name: str, active: tuple[str, ...]) -> None:
        key = _normalize(name)
        if key in found or key in EXCLUDED:
            return
        try:
            distribution = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            found[key] = None
            return
        found[key] = distribution
        for requirement in distribution.requires or []:
            name = _required_name(requirement, active)
            if name:
                visit(name, ())

    visit(root, extras)
    return found


def license_files(distribution: metadata.Distribution) -> list[Path]:
    """Licence, notice and copyright files inside a distribution's metadata."""
    paths = []
    for entry in distribution.files or []:
        parts = entry.parts
        if not any(part.endswith(".dist-info") for part in parts):
            continue
        in_license_folder = "licenses" in parts or "license_files" in parts
        if in_license_folder or _LICENSE_NAME.match(parts[-1]):
            path = Path(str(distribution.locate_file(entry)))
            if path.is_file():
                paths.append(path)
    return sorted(set(paths))


def license_datas() -> list[tuple[str, str]]:
    """``(source file, destination folder)`` pairs for PyInstaller ``datas``."""
    datas: list[tuple[str, str]] = []
    for source, folder in STATIC_FILES:
        if not source.is_file():
            raise FileNotFoundError(f"required licence file is missing: {source}")
        datas.append((str(source), (Path(BUNDLE_DIRECTORY) / folder).as_posix()))
    for name, distribution in sorted(bundled_distributions().items()):
        if distribution is None or name == "autohijdra":
            continue
        for path in license_files(distribution):
            marker = next(
                index for index, part in enumerate(path.parts) if part.endswith(".dist-info")
            )
            inner_parts = path.parts[marker + 1:-1]
            if inner_parts and inner_parts[0] in {"licenses", "license_files"}:
                inner_parts = inner_parts[1:]
            inner = Path(*inner_parts) if inner_parts else Path()
            datas.append((str(path), (Path(BUNDLE_DIRECTORY) / name / inner).as_posix()))
    return datas


def missing_license_texts() -> list[str]:
    """Bundled distributions for which no licence file would be shipped."""
    covered_elsewhere = {"pyside6-essentials", "shiboken6", "autohijdra"}
    return sorted(
        name for name, distribution in bundled_distributions().items()
        if distribution is not None and name not in covered_elsewhere
        and not license_files(distribution)
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="print what would be collected")
    parser.add_argument("--output", type=Path, help="copy the files into this directory")
    args = parser.parse_args(argv)
    datas = license_datas()
    for name, distribution in sorted(bundled_distributions().items()):
        if distribution is None:
            print(f"note: {name} is not installed here; nothing collected for it", file=sys.stderr)
    for name in missing_license_texts():
        print(f"warning: {name} ships no licence file in its metadata", file=sys.stderr)
    if args.output is not None:
        for source, folder in datas:
            target = args.output / Path(folder).relative_to(BUNDLE_DIRECTORY)
            target.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target / Path(source).name)
    if args.list or args.output is None:
        for source, folder in datas:
            print(f"{folder}/{Path(source).name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
