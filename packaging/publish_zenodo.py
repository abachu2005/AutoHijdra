"""Publish explicitly selected software assets using a locally supplied token.

Never stores credentials; a missing token leaves publication pending.
Run without --publish to create an editable draft, not a published record.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import urllib.error
import urllib.parse
import urllib.request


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
    headers = {"Authorization": f"Bearer {token}"}
    if data is not None:
        headers["Content-Type"] = content_type
    try:
        with urllib.request.urlopen(
            urllib.request.Request(url, data=data, headers=headers, method=method),
            timeout=180,
        ) as response:
            payload = response.read()
            return json.loads(payload) if payload else {}
    except urllib.error.HTTPError as error:
        # Do not print request headers or potentially credential-bearing URLs.
        raise RuntimeError(f"Zenodo request failed: HTTP {error.code}; do not retry writes blindly") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--asset", type=Path, action="append", required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    token = os.environ.get("ZENODO_ACCESS_TOKEN") or os.environ.get("ZENODO_TOKEN")
    if not token:
        parser.error("Zenodo publication pending: supply ZENODO_ACCESS_TOKEN locally; never put it in chat")
    if args.receipt.exists():
        parser.error("receipt exists; inspect the prior deposition before any retry")
    try:
        metadata = validate_metadata(json.loads(args.metadata.read_text(encoding="utf-8")))
    except (ValueError, OSError) as error:
        parser.error(str(error))
    assets = args.asset
    if len({path.name for path in assets}) != len(assets):
        parser.error("duplicate asset names")
    for path in assets:
        if not path.is_file() or path.suffix not in {".zip", ".json", ".csv", ".md", ".cff", ".txt"}:
            parser.error("only prepared software/evidence assets can be uploaded")
    root = "https://zenodo.org/api/deposit/depositions"
    deposition = request(root, token, data=b"{}", method="POST")
    receipt = {"deposition_id": deposition["id"], "status": "draft_created"}
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(receipt, indent=2) + "\n")
    bucket = deposition["links"]["bucket"]
    for asset in assets:
        request(
            bucket + "/" + urllib.parse.quote(asset.name, safe=""), token,
            data=asset.read_bytes(), method="PUT", content_type="application/octet-stream",
        )
    deposition = request(
        f"{root}/{deposition['id']}", token,
        data=json.dumps({"metadata": metadata}).encode(), method="PUT",
    )
    if args.publish:
        deposition = request(
            f"{root}/{deposition['id']}/actions/publish", token, data=b"", method="POST",
        )
    receipt.update(
        status="published" if deposition.get("submitted") else "draft",
        doi=deposition.get("doi"),
        record_url=deposition.get("links", {}).get("record_html"),
        assets=[path.name for path in assets],
    )
    args.receipt.write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
