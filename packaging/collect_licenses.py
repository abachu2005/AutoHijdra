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
import hashlib
import json
import platform
import re
import shutil
import sys
import sysconfig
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
    (ROOT / "packaging/licenses/SOURCES.md", ""),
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
        if entry.is_absolute() or ".." in parts:
            continue
        if not any(part.endswith(".dist-info") for part in parts):
            continue
        in_license_folder = "licenses" in parts or "license_files" in parts
        if in_license_folder or _LICENSE_NAME.match(parts[-1]):
            path = Path(str(distribution.locate_file(entry)))
            if path.is_file():
                paths.append(path)
    return sorted(set(paths))


def license_datas(distributions=None) -> list[tuple[str, str]]:
    """``(source file, destination folder)`` pairs for PyInstaller ``datas``."""
    datas: list[tuple[str, str]] = []
    for source, folder in STATIC_FILES:
        if not source.is_file():
            raise FileNotFoundError(f"required licence file is missing: {source}")
        datas.append((str(source), (Path(BUNDLE_DIRECTORY) / folder).as_posix()))
    if distributions is None:
        distributions = bundled_distributions()
    for name, distribution in sorted(distributions.items()):
        if distribution is None or name == "autohijdra":
            continue
        for path in license_files(distribution):
            relative = path.resolve().relative_to(Path(distribution.locate_file("")).resolve())
            # Preserve vendored package folders: several embedded dist-info
            # directories can each contain a different file named LICENSE.
            if relative.parts[0].endswith(".dist-info"):
                inner_parts = relative.parts[1:-1]
            else:
                inner_parts = relative.parts[:-1]
            if inner_parts and inner_parts[0] in {"licenses", "license_files"}:
                inner_parts = inner_parts[1:]
            inner = Path(*inner_parts) if inner_parts else Path()
            datas.append((str(path), (Path(BUNDLE_DIRECTORY) / name / inner).as_posix()))
    return datas


def _source_url(distribution):
    """Only public project URLs, never direct_url.json or editable-install paths."""
    get_all = getattr(distribution.metadata, "get_all", None)
    urls = (get_all("Project-URL") or []) if get_all else []
    return sorted(
        value.split(",", 1)[-1].strip() for value in urls
        if value.split(",", 1)[-1].strip().startswith("https://")
    )


def _python_license() -> Path | None:
    candidates = [
        Path(sysconfig.get_path("stdlib")) / "LICENSE.txt",
        Path(sys.base_prefix) / "LICENSE.txt",
        Path(sys.base_prefix) / "LICENSE",
    ]
    return next((path for path in candidates if path.is_file()), None)


def _safe_name(value: str) -> str:
    # TOC destinations must be relative on every host (including Windows).
    value = value.replace("\\", "/")
    if value.startswith("/") or re.match(r"^[A-Za-z]:", value) or ".." in value.split("/"):
        raise ValueError("unsafe bundle destination")
    return value


def collect_analysis_licenses(analysis, output: Path):
    """Collect attribution from the *actual* Analysis TOCs, after hooks run.

    Returns PyInstaller data TOCs. Source paths are used only while building;
    published JSON contains bundle-relative names, versions and public URLs.
    Missing metadata requirements are irrelevant unless their code was selected.
    """
    records = {}
    packages = metadata.packages_distributions()
    installed = {}
    for distribution in metadata.distributions():
        name = _normalize(distribution.metadata["Name"])
        installed[name] = distribution
        for entry in distribution.files or []:
            if not entry.is_absolute() and ".." not in entry.parts:
                path = Path(distribution.locate_file(entry)).resolve()
                records.setdefault(path, set()).add(name)

    components = {}
    native = []
    hooks = []

    def component(name):
        if name not in components:
            distribution = installed.get(name)
            components[name] = {
                "name": name, "kind": "python-distribution",
                "version": distribution.version if distribution else None,
                "license": distribution.metadata.get("License-Expression") if distribution else None,
                "sources": _source_url(distribution) if distribution else [],
                "files": [], "license_files": [], "exceptions": [],
            }
        return components[name]

    for kind, toc in (
        ("module", analysis.pure), ("native", analysis.binaries),
        ("data", analysis.datas), ("script", analysis.scripts),
    ):
        for destination, source, *_ in toc:
            destination = _safe_name(destination)
            source_path = Path(source).resolve() if source else None
            # Existing attribution files are not evidence of bundled code.
            if destination.startswith("licenses/"):
                continue
            owners = set(records.get(source_path, ()))
            if kind == "module" and not owners:
                owners.update(_normalize(n) for n in packages.get(destination.split(".")[0], []))
            if kind == "script" and destination.startswith("pyi_rth_"):
                hooks.append(destination)
                if not owners:
                    if source_path and "_pyinstaller_hooks_contrib" in source_path.parts:
                        owners.add("pyinstaller-hooks-contrib")
                    elif source_path and "PyInstaller" in source_path.parts:
                        owners.add("pyinstaller")
            for name in sorted(owners):
                component(name)["files"].append(destination)
            if kind == "native":
                native.append({"file": destination, "components": sorted(owners)})

    selected = {name: installed[name] for name in components if name in installed}
    # The bootloader/loader is embedded regardless of whether hooks are selected.
    if "pyinstaller" in installed:
        selected["pyinstaller"] = installed["pyinstaller"]
        component("pyinstaller")["files"].append("embedded bootloader and loader")
    # Analysis already included dependency-graph notices. Replace them with the
    # actual selection, so unused packages do not appear in published inventory.
    analysis.datas[:] = [entry for entry in analysis.datas
                         if not entry[0].replace("\\", "/").startswith("licenses/")]
    datas = license_datas(selected)
    output.mkdir(parents=True, exist_ok=True)

    def add_text(folder, filename, text):
        path = output / folder / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        datas.append((str(path), f"licenses/{folder}"))
        return f"{folder}/{filename}"

    # Own Python attribution; never accidentally rely on typing-extensions.
    python = component("python")
    python.update(kind="runtime", version=platform.python_version(),
                  license="PSF-2.0 AND historical Python licenses",
                  sources=[f"https://github.com/python/cpython/tree/v{platform.python_version()}"])
    python["files"] = ["embedded standard library", *[
        item["file"] for item in native
        if re.search(r"(?i)(libpython|python\d+|Python(?:\.framework)?(?:/|$))", item["file"])
    ]]
    python_license = _python_license()
    if python_license:
        add_text("Python", "LICENSE.txt", python_license.read_text(encoding="utf-8"))
    datas.append((str(ROOT / "packaging/licenses/Python-3.11.15-ACKNOWLEDGEMENTS.rst"),
                  "licenses/Python"))
    # Full stdlib third-party acknowledgements, when provided by the interpreter.
    for filename in ("LICENSE", "LICENSE.txt"):
        path = Path(sysconfig.get_path("stdlib")) / "LICENSES" / filename
        if path.is_file():
            datas.append((str(path), "licenses/Python"))

    qt_names = {"pyside6", "pyside6-essentials", "pyside6-addons", "shiboken6"}
    if qt_names & components.keys():
        from PySide6.QtCore import qVersion
        qt_version = qVersion()
        pyside_version = installed["pyside6-essentials"].version
        qt = component("qt")
        qt.update(kind="native-framework", version=qt_version, sources=[
            f"https://download.qt.io/archive/qt/{'.'.join(qt_version.split('.')[:2])}/{qt_version}/submodules/",
            f"https://code.qt.io/cgit/qt/qtbase.git/tree/?h=v{qt_version}",
        ])
        qt["license"] = "LGPL-3.0-only; embedded third-party components have separate terms"
        qt["files"] = sorted(item["file"] for item in native
                             if "PySide6/" in item["file"] or "Qt" in item["file"])
        add_text("Qt-PySide6", "NOTICE.txt",
                 f"Qt {qt_version}; Qt for Python (PySide6/shiboken6) {pyside_version}.\n"
                 "Copyright (C) The Qt Company Ltd. and other contributors.\n"
                 "Included unmodified as dynamically replaceable libraries.\n"
                 f"Qt source: {qt['sources'][0]}\n"
                 "Source tags: https://code.qt.io/cgit/pyside/pyside-setup.git/tree/"
                 f"?h=v{pyside_version}\n")
        for name in (qt_names & components.keys()) | {"qt"}:
            components[name]["license_files"].extend(
                ["Qt-PySide6/LGPL-3.0.txt", "Qt-PySide6/GPL-3.0.txt", "Qt-PySide6/NOTICE.txt"])

    openssl_files = [item["file"] for item in native
                     if re.search(r"(?i)(libssl|libcrypto|ssleay|libeay)", item["file"])]
    if "_ssl" in sys.builtin_module_names:
        # python-build-standalone may compile _ssl and OpenSSL into libpython.
        openssl_files.extend(path for path in python["files"]
                             if path != "embedded standard library")
    # A statically linked OpenSSL is redistributed too. PyInstaller's dependency
    # inspector can distinguish it from _ssl referring to an external libssl.
    for destination, source, *_ in analysis.binaries:
        if Path(destination).name.startswith(("_ssl.", "_hashlib.")):
            try:
                from PyInstaller.depend.bindepend import get_imports
            except ImportError:
                continue  # standalone collection has no freezer dependency
            imports = get_imports(source)
            if not any(re.search(r"(?i)(libssl|libcrypto|ssleay|libeay)", name)
                       for name, _ in imports):
                openssl_files.append(_safe_name(destination))
    openssl_files = sorted(set(openssl_files))
    openssl_missing = []
    if openssl_files:
        import ssl
        openssl = component("openssl")
        version = ssl.OPENSSL_VERSION.split()[1]
        openssl.update(kind="native-library", version=version,
                       sources=[f"https://github.com/openssl/openssl/tree/openssl-{version}"])
        openssl["license"] = "Apache-2.0" if ssl.OPENSSL_VERSION_INFO[0] >= 3 else "legacy OpenSSL"
        openssl["files"] = openssl_files
        if ssl.OPENSSL_VERSION_INFO[0] >= 3:
            datas.append((str(ROOT / "packaging/licenses/OpenSSL-3-LICENSE.txt"), "licenses/OpenSSL"))
        else:
            # Legacy text is only valid for the release it was sourced from.
            openssl_missing.append(
                f"openssl {version}: supply the license for this exact legacy upstream release")
        add_text("OpenSSL", "NOTICE.txt",
                 f"OpenSSL {version}. Copyright The OpenSSL Project Authors.\n"
                 f"Source: {openssl['sources'][0]}\n"
                 "Version is the build interpreter's ssl.OPENSSL_VERSION; native filenames "
                 "are recorded separately. Other OpenSSL copies may require separate attribution.\n")

    if "pyinstaller" in components:
        pi = components["pyinstaller"]
        pi["kind"] = "freezer-runtime"
        pi["license"] = "GPL-2.0-or-later WITH Bootloader Exception; Apache-2.0 runtime hooks"
        pi["runtime_hooks"] = sorted(hooks)
        add_text("pyinstaller", "RUNTIME-HOOKS-NOTICE.txt",
                 f"PyInstaller {pi['version']} runtime hooks are Apache-2.0.\n"
                 "Copyright (c) PyInstaller Development Team.\n"
                 "Bootloader and loader: GPL-2.0-or-later with the Bootloader Exception.\n"
                 "The exception permits distributing the combined application without "
                 "restrictions arising from these files.\n"
                 f"Source: https://github.com/pyinstaller/pyinstaller/tree/v{pi['version']}\n"
                 + "\n".join(hooks) + "\n")
        datas.append((str(ROOT / "LICENSE"), "licenses/pyinstaller/runtime-hooks"))
    if "pyinstaller-hooks-contrib" in components:
        contrib = components["pyinstaller-hooks-contrib"]
        contrib["kind"] = "runtime-hooks"
        contrib["license"] = "Apache-2.0 (selected runtime hooks)"
        contrib["runtime_hooks"] = sorted(
            destination for destination in hooks if destination in contrib["files"])
        add_text("pyinstaller-hooks-contrib", "RUNTIME-HOOKS-NOTICE.txt",
                 f"PyInstaller contributed hooks {contrib['version']}.\n"
                 "Runtime hooks: Apache-2.0; standard build-time hooks are not "
                 "redistributed merely because they were used during Analysis.\n"
                 "Copyright PyInstaller Development Team and contributors.\n"
                 "Source: https://github.com/pyinstaller/pyinstaller-hooks-contrib/tree/"
                 f"v{contrib['version']}\n")
    # Preserve the selected hooks' own copyright headers rather than substituting
    # a guessed year or contributor list in the convenience notice.
    for destination, source, *_ in analysis.scripts:
        if destination.startswith("pyi_rth_") and source:
            lines = Path(source).read_text(encoding="utf-8").splitlines()
            header = []
            for line in lines:
                if line.startswith("#") or not line.strip():
                    header.append(line)
                else:
                    break
            owner = ("pyinstaller-hooks-contrib" if "_pyinstaller_hooks_contrib"
                     in Path(source).parts else "pyinstaller")
            add_text(owner, f"{destination}-COPYRIGHT.txt", "\n".join(header) + "\n")

    # Destination collisions are errors, not silent last-file-wins copies.
    files = {}
    for source, folder in sorted(set(datas)):
        relative = _safe_name(f"{folder}/{Path(source).name}").removeprefix("licenses/")
        digest = hashlib.sha256(Path(source).read_bytes()).hexdigest()
        if relative in files and files[relative]["sha256"] != digest:
            raise ValueError(f"conflicting license destination: {relative}")
        files[relative] = {"file": relative, "sha256": digest,
                          "provenance": "repository" if Path(source).is_relative_to(ROOT / "packaging/licenses")
                          or Path(source).parent == ROOT else "installed component"}
        prefix = relative.split("/")[0]
        name = "python" if prefix == "Python" else "openssl" if prefix == "OpenSSL" else prefix
        if name in components:
            components[name]["license_files"].append(relative)
    gaps = list(openssl_missing)
    for name, item in sorted(components.items()):
        item["files"] = sorted(set(item["files"]))
        item["license_files"] = sorted(set(item["license_files"]))
        if name == "autohijdra":
            item["license_files"] = ["LICENSE", "NOTICE"]
        if not item["license_files"]:
            gaps.append(f"{name}: no license text collected")
    if "pyinstaller" in components and not any(
        path.startswith("pyinstaller/") and Path(path).name == "COPYING.txt" for path in files
    ):
        gaps.append("pyinstaller: COPYING.txt with bootloader exception missing")
    if "python" in components and "Python/LICENSE.txt" not in files:
        gaps.append("python: full interpreter LICENSE.txt missing")
    if "openssl" in components and not any(
        path.startswith("OpenSSL/") and "LICENSE" in Path(path).name for path in files
    ):
        gaps.append("openssl: required license text missing")
    # Native binaries not owned by a wheel remain visible, not guessed away.
    for item in native:
        if not item["components"]:
            name = item["file"]
            if name in python["files"]:
                item["components"] = ["python"]
            elif name in openssl_files:
                item["components"] = ["openssl"]
    inventory = {
        "schema_version": 1, "platform": sys.platform,
        "python_version": platform.python_version(),
        "components": [components[name] for name in sorted(components)],
        "native_libraries": sorted(native, key=lambda item: item["file"]),
        "runtime_hooks": sorted(hooks),
        "license_files": [files[name] for name in sorted(files)],
        "required_missing": gaps,
        "review_gaps": [
            f"{item['file']}: native library has no distribution owner; review upstream attribution"
            for item in native if not item["components"]
        ] + ([
            "Qt: LGPL/GPL texts cover the framework, not all embedded third-party "
            "code; review the versioned Qt module source attribution metadata "
            "against the selected native libraries."
        ] if "qt" in components else []) + ([
            "OpenSSL: reported version comes from the interpreter; verify any "
            "additional wheel-bundled copies against their own source versions."
        ] if "openssl" in components else []) + ([
            "Python: incorporated-software acknowledgements are sourced from "
            "CPython 3.11.15; compare with the actual interpreter's version "
            "when it differs, and review non-Python native dependency notices."
        ] if platform.python_version() != "3.11.15" else []),
    }
    path = output / "BUNDLED_COMPONENTS.json"
    path.write_text(json.dumps(inventory, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return [(f"{folder}/{Path(source).name}", source, "DATA") for source, folder in datas] + [
        ("licenses/BUNDLED_COMPONENTS.json", str(path), "DATA")]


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
