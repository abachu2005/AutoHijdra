"""Bounded, atomic local artifact storage."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


class CacheCeilingExceeded(OSError):
    pass


class AtomicLocalStore:
    def __init__(self, root: Path, ceiling_bytes: int) -> None:
        if ceiling_bytes <= 0:
            raise ValueError("ceiling_bytes must be positive")
        self.root = root
        self.ceiling_bytes = ceiling_bytes

    def _usage(self) -> int:
        if not self.root.exists():
            return 0
        return sum(path.stat().st_size for path in self.root.rglob("*") if path.is_file())

    def write_bytes(self, relative_path: str, data: bytes) -> Path:
        destination = (self.root / relative_path).resolve()
        root = self.root.resolve()
        if destination != root and root not in destination.parents:
            raise ValueError("path escapes storage root")
        previous_size = destination.stat().st_size if destination.exists() else 0
        if self._usage() - previous_size + len(data) > self.ceiling_bytes:
            raise CacheCeilingExceeded("write would exceed local cache ceiling")
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary_name = tempfile.mkstemp(dir=destination.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_name, destination)
        except BaseException:
            Path(temporary_name).unlink(missing_ok=True)
            raise
        return destination
