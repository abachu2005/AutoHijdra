"""Check the release copies of AutoHijdra's source version."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INIT = ROOT / "src" / "autohijdra" / "__init__.py"
PYPROJECT = ROOT / "pyproject.toml"
ISS = ROOT / "packaging" / "windows" / "installer.iss"
VERSION_JSON = ROOT / "packaging" / "download" / "version.json"
CITATION = ROOT / "CITATION.cff"

VERSION_RE = re.compile(r'^\s*__version__\s*=\s*["\']([^"\']+)["\']', re.MULTILINE)
PROJECT_RE = re.compile(
    r'(?ms)^\[project\]\s*.*?^version\s*=\s*["\']([^"\']+)["\']'
)
ISS_RE = re.compile(r'^(#define\s+AppVersion\s+")([^"]*)(")', re.MULTILINE)
CITATION_RE = re.compile(r'^version:[ \t]*["\']?([0-9A-Za-z.+-]+)["\']?[ \t]*$', re.MULTILINE)
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
ARTIFACTS = {
    "macos": "AutoHijdra-macos.dmg",
    "windows": "AutoHijdra-windows-setup.exe",
    "linux": "AutoHijdra-linux-x86_64.AppImage",
}


def _match(
    path: Path, pattern: re.Pattern[str], label: str, group: int = 1
) -> str:
    match = pattern.search(path.read_text(encoding="utf-8"))
    if not match:
        raise RuntimeError(f"no {label} found in {path}")
    return match.group(group)


def read_version(root: str | Path = ROOT) -> str:
    root = Path(root)
    return _match(root / "src" / "autohijdra" / "__init__.py", VERSION_RE, "__version__")


def _replace(path: Path, pattern: re.Pattern[str], replacement: str) -> None:
    text = path.read_text(encoding="utf-8")
    count = len(pattern.findall(text))
    if count != 1:
        raise RuntimeError(f"expected one version field in {path}, found {count}")
    updated = pattern.sub(replacement, text, count=1)
    path.write_text(updated, encoding="utf-8")


def _expected_download(version: str) -> dict[str, object]:
    return {
        "version": version,
        "status": "unpublished",
        "files": {os_name: f"v{version}/{name}" for os_name, name in ARTIFACTS.items()},
    }


def _current() -> dict[str, object]:
    return {
        "package": read_version(),
        "pyproject": _match(PYPROJECT, PROJECT_RE, "project version"),
        "citation": _match(CITATION, CITATION_RE, "citation version"),
        "inno": _match(ISS, ISS_RE, "AppVersion", group=2),
        "download": json.loads(VERSION_JSON.read_text(encoding="utf-8")),
    }


def _sync_packaging(version: str) -> None:
    # A source bump does not establish publication or a DOI/release date.
    _replace(CITATION, CITATION_RE, f"version: {version}")
    _replace(ISS, ISS_RE, rf"\g<1>{version}\g<3>")
    VERSION_JSON.write_text(
        json.dumps(_expected_download(version), indent=2) + "\n", encoding="utf-8"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="report drift without changing files"
    )
    parser.add_argument("--expect", metavar="X.Y.Z")
    args = parser.parse_args(argv)

    source = read_version()
    if not SEMVER_RE.fullmatch(source):
        parser.error("version must be semantic version text such as 0.1.0")
    if not args.check:
        _sync_packaging(source)

    values = _current()
    expected_download = _expected_download(source)
    download = values["download"]
    download_consistent = (
        isinstance(download, dict)
        and download.get("version") == source
        and download.get("files") == expected_download["files"]
        and download.get("status") in {"unpublished", "published"}
    )
    if download_consistent and download["status"] == "published":
        downloads = download.get("downloads", {})
        release_assets = download.get("release_assets", {})
        release_url = download.get("release_url", "")
        def valid_entries(entries):
            return isinstance(entries, dict) and all(
                isinstance(item, dict)
                and re.fullmatch(r"[0-9a-f]{64}", str(item.get("sha256", "")))
                and isinstance(item.get("url"), str)
                and item["url"].startswith(release_url.replace("/tag/", "/download/") + "/")
                and type(item.get("size_bytes")) is int and item["size_bytes"] > 0
                for item in entries.values()
            )
        download_consistent = (
            isinstance(release_url, str)
            and re.fullmatch(rf"https://github\.com/[^/?#]+/[^/?#]+/releases/tag/v{re.escape(source)}", release_url)
            and valid_entries(downloads)
            and (set(downloads) == set(ARTIFACTS)
                 or (not downloads and set(release_assets) == {"source", "evidence"}))
            and (not release_assets or (set(release_assets) == {"source", "evidence"}
                                       and valid_entries(release_assets)))
        )
    drift = [
        f"{name}: {value!r}"
        for name, value in values.items()
        if (name != "download" and value != source)
        or (name == "download" and not download_consistent)
    ]
    if args.expect and args.expect != source:
        drift.append(f"release tag expects {args.expect!r}")
    if drift:
        print(f"version drift from {source!r}:", file=sys.stderr)
        for item in drift:
            print(f"  {item}", file=sys.stderr)
        return 1
    print(f"version {source} is consistent across release files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
