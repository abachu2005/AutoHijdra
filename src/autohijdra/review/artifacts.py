"""Artifact integrity checks usable without the imaging pipeline."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Mapping


class ArtifactIntegrityError(ValueError):
    """A declared evidence artifact is missing, malformed, or changed."""


def verify_artifact_metadata(metadata: Mapping[str, Any]) -> None:
    """Verify an evidence snapshot's ``artifacts`` path/sha256 entries.

    This checks local bytes, not provenance authenticity. An empty artifact
    mapping is allowed for reviews with no file-backed evidence.
    """
    artifacts = metadata.get("artifacts")
    if not isinstance(artifacts, Mapping):
        raise ArtifactIntegrityError("evidence has no structured artifact manifest")
    for name, item in artifacts.items():
        if (
            not isinstance(item, Mapping)
            or not isinstance(item.get("path"), str)
            or not item["path"]
            or not isinstance(item.get("sha256"), str)
            or len(item["sha256"]) != 64
        ):
            raise ArtifactIntegrityError(f"artifact metadata is incomplete: {name}")
        path = Path(item["path"])
        digest = hashlib.sha256()
        try:
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
        except OSError as error:
            raise ArtifactIntegrityError(f"artifact is missing or unreadable: {name}") from error
        if digest.hexdigest() != item["sha256"]:
            raise ArtifactIntegrityError(f"artifact checksum mismatch: {name}")
