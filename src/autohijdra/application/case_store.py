"""Atomic, schema-tolerant persistence for local cases."""

from __future__ import annotations

import json
import hashlib
import os
import tempfile
from contextlib import contextmanager
from dataclasses import asdict, dataclass, is_dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterator, Mapping


class CaseConflictError(RuntimeError):
    """The persisted case changed since it was loaded."""


@dataclass(frozen=True, slots=True)
class LoadedCase:
    data: dict[str, Any]
    token: str


CREATE_ONLY = "create-only"


@contextmanager
def _case_lock(path: Path) -> Iterator[None]:
    """Cross-process advisory lock shared by all CaseStore writers.

    The sidecar must not be unlinked: waiters must lock the same inode.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a+b") as stream:
        if os.name == "nt":
            import msvcrt

            stream.seek(0, os.SEEK_END)
            if stream.tell() == 0:
                stream.write(b"\0")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _file_token(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def to_plain_data(value: Any) -> Any:
    """Convert Pydantic/dataclass/domain values into JSON-compatible data."""
    if hasattr(value, "model_dump"):
        return to_plain_data(value.model_dump(mode="json"))
    if is_dataclass(value):
        return to_plain_data(asdict(value))
    if isinstance(value, Mapping):
        return {str(key): to_plain_data(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_plain_data(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def atomic_write_json(path: Path, payload: Any) -> None:
    """Write JSON by fsyncing a sibling temporary file before replacement."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(to_plain_data(payload), stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        try:
            directory_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError:
            pass
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


class CaseStore:
    """Directory-based case repository.

    Callers provide plain mappings or Pydantic models. Loading intentionally
    returns dictionaries so a domain package can validate them at its boundary.
    """

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def path_for(self, case_id: str) -> Path:
        if not case_id or Path(case_id).name != case_id or case_id in {".", ".."}:
            raise ValueError("case_id must be a non-empty filename-safe identifier")
        return self.root / f"{case_id}.json"

    def save(self, case_id: str, case: Any) -> Path:
        path = self.path_for(case_id)
        with _case_lock(path):
            atomic_write_json(path, case)
        return path

    def save_checked(
        self, case_id: str, case: Any, *, expected_token: str
    ) -> LoadedCase:
        """Save only when the caller's version still matches disk.

        ``CREATE_ONLY`` creates a new case and conflicts if it already exists.
        Callers editing an existing case must pass the token returned by
        :meth:`load_versioned`.
        """
        path = self.path_for(case_id)
        with _case_lock(path):
            if expected_token == CREATE_ONLY:
                if path.exists():
                    raise CaseConflictError(f"case already exists: {case_id}")
            elif not path.exists() or _file_token(path) != expected_token:
                raise CaseConflictError(f"case changed since it was loaded: {case_id}")
            atomic_write_json(path, case)
            return self.load_versioned(case_id)

    def load(self, case_id: str) -> dict[str, Any]:
        with self.path_for(case_id).open(encoding="utf-8") as stream:
            result = json.load(stream)
        if not isinstance(result, dict):
            raise ValueError("case document must contain a JSON object")
        return result

    def load_versioned(self, case_id: str) -> LoadedCase:
        path = self.path_for(case_id)
        # Read content and token from one inode, even during atomic replacement.
        content = path.read_bytes()
        data = json.loads(content)
        if not isinstance(data, dict):
            raise ValueError("case document must contain a JSON object")
        return LoadedCase(data, hashlib.sha256(content).hexdigest())

    def exists(self, case_id: str) -> bool:
        return self.path_for(case_id).is_file()

    def list_case_ids(self) -> list[str]:
        if not self.root.exists():
            return []
        return sorted(path.stem for path in self.root.glob("*.json") if path.is_file())
