"""Validate or publish explicitly selected software assets.

Never stores credentials; a missing token leaves publication pending.
Use --validate-only for token-free local checks, --resume for receipt recovery.
An ambiguous creation requires a manually resolved --deposition-id.
Run without --publish to create an editable draft, not a published record.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid


ROOT = "https://zenodo.org/api/deposit/depositions"
STAGES = {
    "create_pending", "draft_created", "upload_pending", "uploads_complete",
    "metadata_pending", "metadata_complete", "publish_pending", "draft", "published",
}


def allowed_url(url, method):
    """Allow only the public production API operations this publisher needs."""
    if not isinstance(url, str):
        raise ValueError("invalid Zenodo endpoint")
    patterns = {
        "GET": r"https://zenodo[.]org/api/deposit/depositions/[1-9][0-9]*",
        "POST": (r"https://zenodo[.]org/api/deposit/depositions"
                 r"(?:/[1-9][0-9]*/actions/publish)?"),
        "PUT": (r"https://zenodo[.]org/api/(?:deposit/depositions/[1-9][0-9]*"
                r"|files/[A-Za-z0-9_-]+/(?:[A-Za-z0-9_.~-]|%[0-9A-F]{2})+)"),
    }
    if method not in patterns or not re.fullmatch(patterns[method], url):
        raise ValueError("invalid Zenodo endpoint")
    return url


def bucket_url(deposition):
    bucket = deposition.get("links", {}).get("bucket")
    if not isinstance(bucket, str) or not re.fullmatch(
            r"https://zenodo[.]org/api/files/[A-Za-z0-9_-]+", bucket):
        raise ValueError("invalid Zenodo bucket endpoint")
    return bucket


def deposition_id(value):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError("invalid deposition identity")
    return value


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward the Authorization header to a redirect target.
        raise RuntimeError("Zenodo redirects are not permitted")


def validate_metadata(metadata):
    """Validate the unwrapped software metadata before creating a remote draft."""
    if not isinstance(metadata, dict) or "metadata" in metadata:
        raise ValueError("provide an unwrapped Zenodo metadata object")
    for key in ("title", "description", "version", "license"):
        if not isinstance(metadata.get(key), str) or not metadata[key].strip():
            raise ValueError(f"missing software metadata: {key}")
    if metadata.get("upload_type") != "software":
        raise ValueError("upload_type must be software")
    if not re.fullmatch(r"\d+\.\d+\.\d+", metadata["version"]):
        raise ValueError("version must be MAJOR.MINOR.PATCH")
    creators = metadata.get("creators")
    if (not isinstance(creators, list) or not creators
            or any(not isinstance(row, dict) or not isinstance(row.get("name"), str)
                   or not row["name"].strip() for row in creators)):
        raise ValueError("at least one named software creator is required")
    return metadata


def request(url: str, token: str, *, data=None, method="GET", content_type="application/json"):
    allowed_url(url, method)
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9._~-]+", token):
        raise ValueError("invalid local Zenodo token")
    headers = {"Authorization": f"Bearer {token}"}
    if data is not None:
        headers["Content-Type"] = content_type
    try:
        with urllib.request.build_opener(NoRedirect()).open(
            urllib.request.Request(url, data=data, headers=headers, method=method),
            timeout=180,
        ) as response:
            payload = response.read()
            return json.loads(payload) if payload else {}
    except urllib.error.HTTPError as error:
        # Do not print request headers or potentially credential-bearing URLs.
        raise RuntimeError(f"Zenodo request failed: HTTP {error.code}; do not retry writes blindly") from None
    except (urllib.error.URLError, OSError, ValueError):
        raise RuntimeError("Zenodo response unavailable; reconcile the receipt before retrying") from None


def save_receipt(path, receipt, *, initial=False):
    """Persist intent before each write, replacing completed stages atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(receipt, indent=2) + "\n"
    if initial:
        with path.open("x", encoding="utf-8") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
    else:
        temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
        try:
            with temporary.open("x", encoding="utf-8") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def fingerprint(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def prepare_assets(paths):
    if len({path.name for path in paths}) != len(paths):
        raise ValueError("duplicate asset names")
    manifest, contents = {}, {}
    for path in paths:
        if (not path.is_file() or path.suffix not in {".zip", ".json", ".csv", ".md", ".cff", ".txt"}
                or path.name in {".", ".."} or any(ord(c) < 32 for c in path.name)):
            raise ValueError("only prepared software/evidence assets can be uploaded")
        content = path.read_bytes()
        contents[path.name] = content
        manifest[path.name] = {
            "size": len(content), "sha256": hashlib.sha256(content).hexdigest(),
            "md5": hashlib.md5(content, usedforsecurity=False).hexdigest(),
        }
    return manifest, contents


def reconcile_files(deposition, manifest):
    """Treat server checksums, not successful client responses, as evidence."""
    files = deposition.get("files", [])
    if not isinstance(files, list):
        raise ValueError("invalid remote file inventory")
    matched = set()
    for item in files:
        if not isinstance(item, dict):
            raise ValueError("invalid remote file inventory")
        name = item.get("filename")
        if name not in manifest or name in matched:
            raise ValueError("remote asset inventory differs; manual inspection required")
        digest = item.get("checksum", "")
        local = manifest[name]
        if digest not in {local["md5"], "md5:" + local["md5"],
                          "sha256:" + local["sha256"]}:
            raise ValueError("remote asset checksum differs; manual inspection required")
        if item.get("filesize", local["size"]) != local["size"]:
            raise ValueError("remote asset size differs; manual inspection required")
        matched.add(name)
    return matched


def finish_receipt(path, receipt, deposition, manifest):
    doi = deposition.get("doi")
    record_url = deposition.get("links", {}).get("record_html")
    if doi is not None and (not isinstance(doi, str) or not re.fullmatch(
            r"10[.][0-9]{4,9}/[A-Za-z0-9._;()/:-]+", doi)):
        raise ValueError("invalid remote DOI")
    if record_url is not None and (not isinstance(record_url, str) or not re.fullmatch(
            r"https://zenodo[.]org/records?/[1-9][0-9]*", record_url)):
        raise ValueError("invalid remote record endpoint")
    receipt.update(status="published" if deposition.get("submitted") else "draft",
                   doi=doi, record_url=record_url, assets=list(manifest))
    receipt.pop("pending_asset", None)
    save_receipt(path, receipt)
    print(json.dumps(receipt, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--asset", type=Path, action="append", required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--validate-only", action="store_true",
                        help="validate metadata and asset digests without credentials or writes")
    parser.add_argument("--resume", action="store_true",
                        help="reconcile an existing receipt with the known remote deposition")
    parser.add_argument("--deposition-id", type=int,
                        help="manually resolved identity for an ambiguous initial POST; requires --resume")
    args = parser.parse_args()
    if args.validate_only and (args.resume or args.publish or args.deposition_id is not None):
        parser.error("--validate-only cannot publish or resume")
    if args.deposition_id is not None and not args.resume:
        parser.error("--deposition-id requires --resume")
    if not args.validate_only and args.receipt.exists() and not args.resume:
        parser.error("receipt exists; inspect the prior deposition before any retry; use --resume")
    try:
        metadata = validate_metadata(json.loads(args.metadata.read_text(encoding="utf-8")))
        manifest, contents = prepare_assets(args.asset)
    except (ValueError, OSError):
        parser.error("invalid local metadata or prepared assets")
    if args.validate_only:
        print(json.dumps({"status": "validated", "version": metadata["version"],
                          "asset_digests": manifest}, indent=2))
        return
    token = os.environ.get("ZENODO_ACCESS_TOKEN") or os.environ.get("ZENODO_TOKEN")
    if not token:
        parser.error("Zenodo publication pending: supply ZENODO_ACCESS_TOKEN locally; never put it in chat")
    if not re.fullmatch(r"[A-Za-z0-9._~-]+", token):
        parser.error("invalid local Zenodo token")
    metadata_digest = fingerprint(metadata)
    receipt = {
        "schema_version": 1, "operation_id": uuid.uuid4().hex, "status": "create_pending",
        "asset_digests": manifest, "metadata_sha256": metadata_digest,
    }
    try:
        if args.resume:
            prior = json.loads(args.receipt.read_text(encoding="utf-8"))
            if not isinstance(prior, dict) or prior.get("status") not in STAGES:
                raise ValueError("invalid recovery receipt")
            # Old draft receipts are supported, but every remote asset must match.
            if prior.get("asset_digests", manifest) != manifest:
                raise ValueError("local assets changed since the receipt")
            if prior.get("metadata_sha256", metadata_digest) != metadata_digest:
                raise ValueError("local metadata changed since the receipt")
            if prior.get("assets", list(manifest)) != list(manifest):
                raise ValueError("local asset selection changed since the receipt")
            identity = prior.get("deposition_id")
            if identity is None:
                if args.deposition_id is None:
                    raise ValueError("initial creation is ambiguous; manually resolve the deposition "
                                     "identity and use --resume --deposition-id; never repeat POST")
                identity = args.deposition_id
            elif args.deposition_id is not None and args.deposition_id != identity:
                raise ValueError("resolved identity conflicts with receipt")
            identity = deposition_id(identity)
            # Copy only known fields: never echo arbitrary receipt or server text.
            receipt.update(deposition_id=identity, status=prior["status"])
            deposition = request(f"{ROOT}/{identity}", token)
            if deposition_id(deposition["id"]) != identity:
                raise ValueError("remote deposition identity differs")
            if deposition.get("links", {}).get("bucket") is not None:
                bucket_url(deposition)
            uploaded = reconcile_files(deposition, manifest)
            if deposition.get("submitted"):
                if uploaded != set(manifest) or any(
                        deposition.get("metadata", {}).get(key) != value
                        for key, value in metadata.items()):
                    raise ValueError("published deposition differs from local release")
                finish_receipt(args.receipt, receipt, deposition, manifest)
                return
            if prior["status"] in {"publish_pending", "published"}:
                raise ValueError("publication is ambiguous; remote draft is not proof of failure; "
                                 "manually inspect before any publication retry")
            save_receipt(args.receipt, receipt)
        else:
            save_receipt(args.receipt, receipt, initial=True)
            deposition = request(ROOT, token, data=b"{}", method="POST")
            receipt.update(deposition_id=deposition_id(deposition["id"]), status="draft_created")
            save_receipt(args.receipt, receipt)
            uploaded = set()
        identity = receipt["deposition_id"]
        bucket = bucket_url(deposition)
        for name, content in contents.items():
            if name in uploaded:
                continue
            receipt.update(status="upload_pending", pending_asset=name)
            save_receipt(args.receipt, receipt)
            request(bucket + "/" + urllib.parse.quote(name, safe=""), token,
                    data=content, method="PUT", content_type="application/octet-stream")
            receipt.update(status="draft_created")
            receipt.pop("pending_asset", None)
            save_receipt(args.receipt, receipt)
        receipt.update(status="uploads_complete")
        save_receipt(args.receipt, receipt)
        # Re-read even on the first run: a response alone is not upload evidence.
        deposition = request(f"{ROOT}/{identity}", token)
        if deposition_id(deposition["id"]) != identity:
            raise ValueError("remote deposition identity differs")
        if reconcile_files(deposition, manifest) != set(manifest):
            raise ValueError("remote uploads incomplete; resume to reconcile before retrying")
        if deposition.get("submitted"):
            raise ValueError("deposition was published during upload; resume to reconcile")
        if any(deposition.get("metadata", {}).get(key) != value for key, value in metadata.items()):
            receipt.update(status="metadata_pending")
            save_receipt(args.receipt, receipt)
            request(f"{ROOT}/{identity}", token,
                    data=json.dumps({"metadata": metadata}).encode(), method="PUT")
            deposition = request(f"{ROOT}/{identity}", token)
            if deposition_id(deposition["id"]) != identity or any(
                    deposition.get("metadata", {}).get(key) != value
                    for key, value in metadata.items()):
                raise ValueError("remote metadata not confirmed; resume to reconcile")
        if reconcile_files(deposition, manifest) != set(manifest):
            raise ValueError("remote assets changed during metadata update")
        if deposition.get("submitted"):
            finish_receipt(args.receipt, receipt, deposition, manifest)
            return
        receipt.update(status="metadata_complete")
        save_receipt(args.receipt, receipt)
        if args.publish:
            receipt.update(status="publish_pending")
            save_receipt(args.receipt, receipt)
            request(f"{ROOT}/{identity}/actions/publish", token, data=b"", method="POST")
            deposition = request(f"{ROOT}/{identity}", token)
            if deposition_id(deposition["id"]) != identity or not deposition.get("submitted"):
                raise ValueError("publication is ambiguous; resume to reconcile, never repeat POST")
        finish_receipt(args.receipt, receipt, deposition, manifest)
    except (ValueError, OSError, KeyError, TypeError, AttributeError):
        # Errors may contain local paths, tokens, or malicious remote payloads.
        parser.error("Zenodo validation/recovery failed; inspect receipt and release inputs locally. "
                     "An identity-free receipt requires manual resolution with --resume --deposition-id. "
                     "An ambiguous publication must not be repeated.")


if __name__ == "__main__":
    main()
