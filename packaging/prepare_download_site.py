"""Prepare Pages only from hash-verified, published GitHub release assets.

The checked-in download/version.json is a template, never deployment metadata.
Requires gh authentication with read access; does not publish or mutate a release.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


KINDS = {
    "downloads": {
        "macos": "AutoHijdra-macos.dmg",
        "windows": "AutoHijdra-windows-setup.exe",
        "linux": "AutoHijdra-linux-x86_64.AppImage",
    },
    "release_assets": {
        "source": "AutoHijdra-source.zip",
        "evidence": "AutoHijdra-technical-evidence.zip",
    },
}
HEX = re.compile(r"[0-9a-f]{64}")
TAG = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")
REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_release(*, repository: str, tag: str, release: dict,
                     source_commit: str, assets: Path) -> tuple[dict, dict]:
    """Validate local downloads against the API, checksums and attestation."""
    if not REPO.fullmatch(repository) or not TAG.fullmatch(tag):
        raise ValueError("repository and tag must be canonical GitHub identifiers")
    if not re.fullmatch(r"[0-9a-f]{40}", source_commit):
        raise ValueError("source commit must be a resolved Git commit")
    release_url = f"https://github.com/{repository}/releases/tag/{tag}"
    asset_base = f"https://github.com/{repository}/releases/download/{tag}/"
    if (release.get("draft") is not False or release.get("prerelease") is not False
            or not release.get("published_at") or release.get("tag_name") != tag
            or release.get("html_url") != release_url):
        raise ValueError("release must be published, non-draft and non-prerelease")
    remote = {}
    for item in release.get("assets", []):
        name = item.get("name", "")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or name in {".", ".."} or name in remote:
            raise ValueError("unsafe or duplicate release asset")
        path = assets / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size <= 0:
            raise ValueError(f"missing regular release asset: {name}")
        if (item.get("state") != "uploaded"
                or item.get("browser_download_url") != asset_base + name
                or type(item.get("size")) is not int
                or item["size"] != path.stat().st_size
                or item.get("digest") != "sha256:" + sha256(path)):
            raise ValueError(f"remote hash, size or URL mismatch: {name}")
        remote[name] = item
    required = {"version.json", "publication-attestation.json", "SHA256SUMS.txt"}
    if not required <= remote.keys():
        raise ValueError("release lacks publication manifest, attestation or checksums")
    sums = {}
    for line in (assets / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9_.-]+)", line)
        if not match or match[2] in sums:
            raise ValueError("malformed or duplicate checksum entry")
        sums[match[2]] = match[1]
    if set(sums) != set(remote) - {"SHA256SUMS.txt"}:
        raise ValueError("checksum list does not cover exactly the published assets")
    for name, digest in sums.items():
        if sha256(assets / name) != digest:
            raise ValueError(f"checksum mismatch: {name}")
    manifest = json.loads((assets / "version.json").read_text(encoding="utf-8"))
    attestation = json.loads((assets / "publication-attestation.json").read_text(encoding="utf-8"))
    if (manifest.get("version") != tag[1:] or manifest.get("status") != "published"
            or manifest.get("release_url") != release_url):
        raise ValueError("manifest is not published for the requested release")
    if (attestation.get("release") != tag or attestation.get("release_url") != release_url
            or attestation.get("source_commit") != source_commit):
        raise ValueError("publication attestation does not match release source commit")
    attested = attestation.get("assets", {})
    if set(attested) != set(remote) - {"SHA256SUMS.txt", "publication-attestation.json"}:
        raise ValueError("attestation asset coverage mismatch")
    for name, entry in attested.items():
        if (entry.get("sha256") != sums[name]
                or type(entry.get("size_bytes")) is not int
                or entry["size_bytes"] != remote[name]["size"]):
            raise ValueError(f"attested hash or size mismatch: {name}")
    count = 0
    for group, kinds in KINDS.items():
        entries = manifest.get(group, {})
        if not isinstance(entries, dict) or set(entries) - kinds.keys():
            raise ValueError("manifest contains unknown asset roles")
        for kind, entry in entries.items():
            name = kinds[kind]
            if (name not in remote or entry.get("url") != asset_base + name
                    or entry.get("sha256") != sums[name]
                    or type(entry.get("size_bytes")) is not int
                    or entry["size_bytes"] != remote[name]["size"]):
                raise ValueError(f"manifest asset is not verified: {kind}")
            count += 1
    if not count:
        raise ValueError("manifest has no verified downloads")
    trust = {
        "repository": repository, "tag": tag, "source_commit": source_commit,
        "manifest_sha256": sums["version.json"],
        "checksums_sha256": sha256(assets / "SHA256SUMS.txt"),
        "attestation_sha256": sums["publication-attestation.json"],
    }
    return manifest, trust


def gh_json(*args: str):
    return json.loads(subprocess.check_output(["gh", *args], text=True))


def prepare(*, repository: str, tag: str, output: Path) -> dict:
    if not REPO.fullmatch(repository) or not TAG.fullmatch(tag):
        raise ValueError("use OWNER/REPO and vMAJOR.MINOR.PATCH")
    if output.exists():
        raise ValueError("output must not exist; use a fresh staging directory")
    release = gh_json("api", f"repos/{repository}/releases/tags/{tag}")
    # Reject drafts before attempting downloads; validation repeats this check.
    if release.get("draft") is not False or not release.get("published_at"):
        raise ValueError("cannot prepare a draft or unpublished release")
    source_commit = gh_json("api", f"repos/{repository}/commits/{tag}")["sha"]
    with tempfile.TemporaryDirectory(prefix="autohijdra-pages-") as temporary:
        assets = Path(temporary) / "assets"
        assets.mkdir()
        subprocess.run(["gh", "release", "download", tag, "--repo", repository,
                        "--dir", str(assets)], check=True)
        _, trust = validate_release(repository=repository, tag=tag, release=release,
                                    source_commit=source_commit, assets=assets)
        html = (Path(__file__).parent / "download/index.html").read_text(encoding="utf-8")
        marker = "const SITE = null;"
        if html.count(marker) != 1:
            raise ValueError("download page trust marker missing or duplicated")
        html = html.replace(marker, "const SITE = " + json.dumps(trust, sort_keys=True) + ";")
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".pages-", dir=output.parent) as staging:
            stage = Path(staging) / "site"
            stage.mkdir()
            (stage / "index.html").write_text(html, encoding="utf-8")
            for name in ("version.json", "SHA256SUMS.txt", "publication-attestation.json"):
                shutil.copyfile(assets / name, stage / name)
            (stage / ".nojekyll").touch()
            stage.rename(output)
    return trust


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--tag", required=True, help="version (0.2.1) or tag (v0.2.1)")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    tag = args.tag if args.tag.startswith("v") else "v" + args.tag
    try:
        trust = prepare(repository=args.repository, tag=tag, output=args.output)
    except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print(f"Prepared {trust['tag']} from source commit {trust['source_commit']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
