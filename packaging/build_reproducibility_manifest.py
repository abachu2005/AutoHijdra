"""Prepare an external hash-linked handoff; never infer a final source commit."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.tools.build_technical_evidence import (
    json_bytes, public_source_manifest, sha256, validate_archive,
)
from research.tools.technical_demo import verify_synthetic_result
from research.tools.verify_assisted_workflow import sources


def build_manifest(*, root: Path, source: Path, synthetic: Path,
                   verification: Path, source_manifest: Path) -> dict:
    """Record real inputs and verification drift without promoting old evidence."""
    for path in (source, synthetic, verification, source_manifest):
        if path.is_symlink() or not path.is_file():
            raise ValueError("manifest inputs must be regular files")
    archive = validate_archive(source)
    if archive["kind"] != "public_source":
        raise ValueError("source input must be a validated public source archive")
    demo = json.loads(synthetic.read_text(encoding="utf-8"))
    verify_synthetic_result(demo)
    verified = json.loads(verification.read_text(encoding="utf-8"))
    if verified.get("status") != "passed" or verified.get("source_unchanged") is not True:
        raise ValueError("referenced verification must have passed with unchanged inputs")
    original_sources = json.loads(source_manifest.read_text(encoding="utf-8"))
    normalized_sources = public_source_manifest(original_sources, root)
    if verified.get("source_manifest_sha256") != sha256(source_manifest):
        raise ValueError("verification/source manifest hash mismatch")
    current = public_source_manifest(sources(root), root)
    changed = sorted(name for name in set(current) | set(normalized_sources)
                     if current.get(name) != normalized_sources.get(name))
    def entry(path):
        return {"name": path.name, "sha256": sha256(path), "size_bytes": path.stat().st_size}
    return {
        "schema_version": "1.0", "release": archive["release"],
        "status": "packaging_prepared", "pixel_free": True,
        "source_archive": entry(source),
        "synthetic_demo": {**entry(synthetic), "totals": demo["totals"],
                           "blood_voxels": demo["blood_voxels"], "clinical_validation": False},
        "verification_reference": {
            **entry(verification), "counts": verified.get("counts", {}),
            "profile": verified.get("profile"), "historical": False,
            "final_source_verification": False,
            "source_manifest": entry(source_manifest),
            "source_differs_from_reference": bool(changed),
            "changed_source_names": changed,
        },
        "current_source_snapshot_sha256": hashlib.sha256(json_bytes(current)).hexdigest(),
        "public_evaluation": {"status": "pending", "final_summary_required": True},
        "evidence_archive": {"status": "not_built"},
        "source_freeze": {"status": "pending_external_attestation"},
        "hash_contract": (
            "Exact input byte hashes; this manifest excludes itself. "
            "Source commit/tag and final verification are external attestations after source freeze."
        ),
        "scope": "Technical software reproducibility only; not clinical validation",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    for name in ("source", "synthetic", "verification", "source-manifest", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args(argv)
    payload = build_manifest(root=args.root, source=args.source, synthetic=args.synthetic,
                             verification=args.verification, source_manifest=args.source_manifest)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("xb") as stream:
        stream.write(json_bytes(payload))
    print(json.dumps({"status": payload["status"], "sha256": sha256(args.output),
                      "source_differs_from_reference":
                      payload["verification_reference"]["source_differs_from_reference"]}))


if __name__ == "__main__":
    main()
