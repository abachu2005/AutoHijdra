"""Set publication metadata only from verified local release assets."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import urllib.parse
import zipfile


INSTALLERS = {
    "macos": "AutoHijdra-macos.dmg", "windows": "AutoHijdra-windows-setup.exe",
    "linux": "AutoHijdra-linux-x86_64.AppImage",
}
RELEASE_ASSETS = {
    "source": ("AutoHijdra-source.zip", "public_source"),
    "evidence": ("AutoHijdra-technical-evidence.zip", "technical_evidence"),
}


def asset_entry(path: Path, release_url: str) -> dict:
    if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"required verified asset absent or invalid: {path.name}")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {
        "url": release_url.replace("/tag/", "/download/") + "/" + path.name,
        "sha256": digest.hexdigest(),
        "size_bytes": path.stat().st_size,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-url", required=True)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, default=Path(__file__).parent / "download/version.json")
    parser.add_argument("--source-evidence", action="store_true",
                        help="publish validated source/evidence availability without installer links")
    args = parser.parse_args(argv)
    url = urllib.parse.urlsplit(args.release_url)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    parts = url.path.split("/")
    if (url.scheme != "https" or url.netloc != "github.com" or url.query or url.fragment
            or len(parts) != 6 or any(not part for part in parts[1:])
            or parts[3:5] != ["releases", "tag"] or parts[5] != "v" + manifest["version"]):
        parser.error("release URL must match the current version on GitHub")
    entries = {}
    try:
        if args.source_evidence:
            # Allow direct execution from packaging/ without an editable install.
            sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
            from research.tools.build_technical_evidence import validate_archive
            release_assets = {}
            for role, (name, kind) in RELEASE_ASSETS.items():
                path = args.assets / name
                entry = asset_entry(path, args.release_url)
                archive = validate_archive(path)
                if archive["kind"] != kind or archive["release"] != "v" + manifest["version"]:
                    raise ValueError(f"wrong release asset contract: {name}")
                if kind == "technical_evidence" and archive["completion"] != "complete":
                    raise ValueError("partial evidence cannot establish complete release availability")
                release_assets[role] = entry
            manifest["release_assets"] = release_assets
        else:
            for platform, name in INSTALLERS.items():
                entries[platform] = asset_entry(args.assets / name, args.release_url)
            if manifest.get("release_url") != args.release_url:
                manifest.pop("release_assets", None)
    except (ValueError, OSError, KeyError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))
    manifest.update(status="published", release_url=args.release_url, downloads=entries)
    args.manifest.write_text(json.dumps(manifest, indent=2) + "\n")
    print("Download manifest references verified local assets; publish matching bytes at the supplied release URL.")


if __name__ == "__main__":
    main()
