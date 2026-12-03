"""Auditable review state independent of image/mask editing."""

from __future__ import annotations

import hashlib
import json
import math
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Callable, Iterable, Mapping
from uuid import uuid4

from autohijdra.domain import CISTERN_REGIONS, Region, VENTRICLE_REGIONS
from .artifacts import verify_artifact_metadata

EXPECTED_REGIONS = frozenset(region.value for region in Region)


class ReviewStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    OVERRIDDEN = "overridden"
    UNKNOWN = "unknown"
    UNGRADABLE = "ungradable"


@dataclass(frozen=True)
class AuditEvent:
    sequence: int
    timestamp: str
    action: str
    details: Mapping[str, Any]


@dataclass
class RegionReview:
    region_id: str
    proposed_grade: int | None
    reviewed_grade: int | None = None
    status: ReviewStatus = ReviewStatus.PENDING
    note: str | None = None
    reviewed_dependency_fingerprint: str | None = None

    @property
    def effective_grade(self) -> int | None:
        return self.reviewed_grade


@dataclass(frozen=True)
class FinalizedRegionReview:
    region_id: str
    proposed_grade: int | None
    reviewed_grade: int | None
    status: ReviewStatus
    note: str | None
    reviewed_dependency_fingerprint: str


@dataclass(frozen=True)
class FinalizedRevision:
    revision_id: str
    revision_number: int
    finalized_at: str
    dependency_fingerprint: str
    regions: tuple[FinalizedRegionReview, ...]
    audit_length: int
    previous_revision_hash: str | None
    revision_hash: str
    snapshot_schema_version: int = 1
    reviewer_id: str | None = None
    notes: str | None = None
    amendment_reason: str | None = None
    artifact_metadata_json: str = "{}"
    active_review_seconds: float = 0.0

    @property
    def artifact_metadata(self) -> dict[str, Any]:
        """Return a detached copy; the signed snapshot remains immutable."""
        return json.loads(self.artifact_metadata_json)


@dataclass
class _Snapshot:
    regions: dict[str, RegionReview]
    dependency_fingerprint: str
    approval_valid: bool
    reviewer_id: str | None
    notes: str | None
    amendment_reason: str | None
    artifact_metadata_json: str


def fingerprint_dependencies(dependencies: Any) -> str:
    if isinstance(dependencies, str):
        return dependencies
    canonical = json.dumps(dependencies, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class ReviewSession:
    """Mutable working review with immutable finalized snapshots.

    Automated proposals never become reviewed grades implicitly. A reviewer
    must accept, override, mark unknown, or mark ungradable for every region.
    """

    regions: dict[str, RegionReview]
    dependency_fingerprint: str
    case_id: str | None = None
    approval_valid: bool = False
    audit: list[AuditEvent] = field(default_factory=list)
    revisions: tuple[FinalizedRevision, ...] = ()
    reviewer_id: str | None = None
    notes: str | None = None
    amendment_reason: str | None = None
    artifact_metadata_json: str = "{}"
    active_review_seconds: float = 0.0
    _clock: Callable[[], float] = field(default=time.monotonic, repr=False, compare=False)
    _active_started: float | None = field(default=None, repr=False, compare=False)
    _undo: list[_Snapshot] = field(default_factory=list, repr=False)
    _redo: list[_Snapshot] = field(default_factory=list, repr=False)

    @classmethod
    def from_proposals(
        cls,
        proposals: Mapping[Any, int | None] | Any,
        dependencies: Any,
        *,
        case_id: str | None = None,
        reviewer_id: str | None = None,
        artifact_metadata: Mapping[str, Any] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> "ReviewSession":
        proposals = cls._proposal_mapping(proposals)
        proposal_regions = set(proposals)
        if proposal_regions != EXPECTED_REGIONS:
            missing = sorted(EXPECTED_REGIONS - proposal_regions)
            unknown = sorted(proposal_regions - EXPECTED_REGIONS)
            raise ValueError(
                "proposals must contain each of the 14 Hijdra regions exactly once; "
                f"missing={missing}, unknown={unknown}"
            )
        for grade in proposals.values():
            cls._validate_grade(grade, allow_none=True)
        session = cls(
            regions={
                str(region): RegionReview(str(region), grade)
                for region, grade in proposals.items()
            },
            dependency_fingerprint=fingerprint_dependencies(dependencies),
            case_id=case_id,
            reviewer_id=reviewer_id,
        )
        if clock is not None:
            session._clock = clock
        if artifact_metadata is not None:
            session.set_artifact_metadata(artifact_metadata)
        session._record("session_created", {"proposal_count": len(proposals)})
        return session

    @staticmethod
    def _proposal_mapping(proposals: Any) -> dict[str, int | None]:
        """Adapt mappings or domain objects exposing a ``grades`` collection."""
        if isinstance(proposals, Mapping):
            return {str(getattr(key, "value", key)): value for key, value in proposals.items()}
        grades: Iterable[Any] | None = getattr(proposals, "grades", None)
        if grades is None:
            raise TypeError("proposals must be a mapping or expose a grades collection")
        result: dict[str, int | None] = {}
        for item in grades:
            region = getattr(item, "region", None)
            region_id = str(getattr(region, "value", region))
            proposed = getattr(item, "automated_grade", None)
            result[region_id] = proposed
        return result

    @staticmethod
    def _validate_grade(grade: int | None, *, allow_none: bool = False) -> None:
        if grade is None and allow_none:
            return
        if type(grade) is not int or grade not in range(4):
            raise ValueError("grade must be an integer from 0 through 3")

    def _snapshot(self) -> _Snapshot:
        return _Snapshot(
            regions={key: RegionReview(**asdict(value)) for key, value in self.regions.items()},
            dependency_fingerprint=self.dependency_fingerprint,
            approval_valid=self.approval_valid,
            reviewer_id=self.reviewer_id,
            notes=self.notes,
            amendment_reason=self.amendment_reason,
            artifact_metadata_json=self.artifact_metadata_json,
        )

    def _restore(self, snapshot: _Snapshot) -> None:
        self.regions = {
            key: RegionReview(**asdict(value)) for key, value in snapshot.regions.items()
        }
        self.dependency_fingerprint = snapshot.dependency_fingerprint
        self.approval_valid = snapshot.approval_valid
        self.reviewer_id = snapshot.reviewer_id
        self.notes = snapshot.notes
        self.amendment_reason = snapshot.amendment_reason
        self.artifact_metadata_json = snapshot.artifact_metadata_json

    def _record(self, action: str, details: Mapping[str, Any]) -> None:
        self.audit.append(AuditEvent(len(self.audit) + 1, _now(), action, dict(details)))

    def _change(self, action: str, details: Mapping[str, Any], operation: Callable[[], None]) -> None:
        self._undo.append(self._snapshot())
        self._redo.clear()
        operation()
        self.approval_valid = False
        self._record(action, details)

    def _region(self, region_id: str) -> RegionReview:
        try:
            return self.regions[region_id]
        except KeyError as error:
            raise KeyError(f"unknown region: {region_id}") from error

    def accept(self, region_id: str, note: str | None = None) -> None:
        region = self._region(region_id)
        if region.proposed_grade is None:
            raise ValueError("a missing automated proposal cannot be accepted")

        def apply() -> None:
            region.reviewed_grade = region.proposed_grade
            region.status = ReviewStatus.ACCEPTED
            region.note = note
            region.reviewed_dependency_fingerprint = self.dependency_fingerprint

        self._change("accept", {"region_id": region_id}, apply)

    def override(self, region_id: str, grade: int, note: str | None = None) -> None:
        self._validate_grade(grade)
        region = self._region(region_id)

        def apply() -> None:
            region.reviewed_grade = grade
            region.status = ReviewStatus.OVERRIDDEN
            region.note = note
            region.reviewed_dependency_fingerprint = self.dependency_fingerprint

        self._change("override", {"region_id": region_id, "grade": grade}, apply)

    def mark_unknown(self, region_id: str, note: str | None = None) -> None:
        self._mark(region_id, ReviewStatus.UNKNOWN, note)

    def mark_ungradable(self, region_id: str, note: str | None = None) -> None:
        self._mark(region_id, ReviewStatus.UNGRADABLE, note)

    def _mark(self, region_id: str, status: ReviewStatus, note: str | None) -> None:
        region = self._region(region_id)

        def apply() -> None:
            region.reviewed_grade = None
            region.status = status
            region.note = note
            region.reviewed_dependency_fingerprint = self.dependency_fingerprint

        self._change(status.value, {"region_id": region_id}, apply)

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(self._snapshot())
        self._restore(self._undo.pop())
        self.approval_valid = False
        self._record("undo", {})
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self._snapshot())
        self._restore(self._redo.pop())
        self.approval_valid = False
        self._record("redo", {})
        return True

    @property
    def is_complete(self) -> bool:
        return set(self.regions) == EXPECTED_REGIONS and all(
            region.region_id == key
            and (
                (
                    region.status in {ReviewStatus.ACCEPTED, ReviewStatus.OVERRIDDEN}
                    and type(region.reviewed_grade) is int
                    and region.reviewed_grade in range(4)
                    and (
                        region.status is not ReviewStatus.ACCEPTED
                        or region.reviewed_grade == region.proposed_grade
                    )
                )
                or (
                    region.status in {ReviewStatus.UNKNOWN, ReviewStatus.UNGRADABLE}
                    and region.reviewed_grade is None
                )
            )
            and region.reviewed_dependency_fingerprint == self.dependency_fingerprint
            for key, region in self.regions.items()
        )

    @property
    def reviewed_totals(self) -> dict[str, int | None]:
        """No proposal fallback and no stale or partial numeric totals."""
        def subtotal(regions: Iterable[Region]) -> int | None:
            rows = [self.regions.get(region.value) for region in regions]
            if not all(
                row is not None
                and row.status in {ReviewStatus.ACCEPTED, ReviewStatus.OVERRIDDEN}
                and row.reviewed_dependency_fingerprint == self.dependency_fingerprint
                and type(row.reviewed_grade) is int
                and row.reviewed_grade in range(4)
                for row in rows
            ):
                return None
            return sum(row.reviewed_grade for row in rows)  # type: ignore[union-attr,misc]

        return {
            "cistern": subtotal(CISTERN_REGIONS),
            "ventricle": subtotal(VENTRICLE_REGIONS),
            "total": subtotal(Region),
        }

    @property
    def review_clock_running(self) -> bool:
        return self._active_started is not None

    @property
    def review_elapsed_seconds(self) -> float:
        return self.active_review_seconds + (
            max(0.0, self._clock() - self._active_started)
            if self._active_started is not None else 0.0
        )

    def resume_review_clock(self) -> None:
        if self._active_started is None:
            self._active_started = self._clock()
            self._record("review_clock_resumed", {})

    def pause_review_clock(self) -> None:
        if self._active_started is not None:
            self.active_review_seconds = self.review_elapsed_seconds
            self._active_started = None
            self._record("review_clock_paused", {})

    def set_review_metadata(
        self, *, reviewer_id: str | None, notes: str | None = None,
        amendment_reason: str | None = None,
    ) -> None:
        values = (reviewer_id, notes, amendment_reason)
        if any(value is not None and not isinstance(value, str) for value in values):
            raise ValueError("review metadata must be text or null")
        if values == (self.reviewer_id, self.notes, self.amendment_reason):
            return

        def apply() -> None:
            self.reviewer_id, self.notes, self.amendment_reason = values

        self._change("review_metadata_changed", {}, apply)

    @property
    def artifact_metadata(self) -> dict[str, Any]:
        return json.loads(self.artifact_metadata_json)

    def set_artifact_metadata(self, metadata: Mapping[str, Any]) -> bool:
        """Bind evidence before reviewing. Any change stales every decision."""
        canonical = json.dumps(dict(metadata), sort_keys=True, separators=(",", ":"), allow_nan=False)
        if canonical == self.artifact_metadata_json:
            return False

        def apply() -> None:
            self.artifact_metadata_json = canonical
            self.dependency_fingerprint = fingerprint_dependencies({
                "previous_dependency": self.dependency_fingerprint,
                "artifact_metadata": metadata,
            })

        self._change("artifact_metadata_changed", {}, apply)
        # Undo must never restore decisions against replaced external evidence.
        self._undo.clear()
        return True

    def verify_artifacts(self) -> None:
        verify_artifact_metadata(self.artifact_metadata)

    def _matches_revision(self, revision: FinalizedRevision) -> bool:
        return (
            self.dependency_fingerprint == revision.dependency_fingerprint
            and tuple(
                FinalizedRegionReview(**asdict(self.regions[key]))
                for key in sorted(self.regions)
            ) == tuple(sorted(revision.regions, key=lambda region: region.region_id))
            and self.reviewer_id == revision.reviewer_id
            and self.notes == revision.notes
            and self.amendment_reason == revision.amendment_reason
            and self.artifact_metadata_json == revision.artifact_metadata_json
        )

    @property
    def is_approved(self) -> bool:
        return bool(
            self.approval_valid and self.is_complete and self.revisions
            and self._matches_revision(self.revisions[-1])
        )

    def update_dependencies(self, dependencies: Any) -> bool:
        new_fingerprint = fingerprint_dependencies(dependencies)
        if new_fingerprint == self.dependency_fingerprint:
            return False
        old = self.dependency_fingerprint
        self._undo.clear()
        self._redo.clear()
        self.dependency_fingerprint = new_fingerprint
        self.approval_valid = False
        self._record(
            "dependencies_changed",
            {"previous_fingerprint": old, "dependency_fingerprint": new_fingerprint},
        )
        return True

    def finalize(self) -> FinalizedRevision:
        if not self.is_complete:
            incomplete = [
                key for key, value in self.regions.items()
                if value.status is ReviewStatus.PENDING
                or value.reviewed_dependency_fingerprint != self.dependency_fingerprint
            ]
            raise ValueError(
                f"cannot finalize; pending or stale regions: {', '.join(incomplete)}"
            )
        if "artifacts" in self.artifact_metadata:
            self.verify_artifacts()
        if self.revisions and self._matches_revision(self.revisions[-1]):
            self.pause_review_clock()
            self.approval_valid = True
            return self.revisions[-1]
        self.pause_review_clock()
        values = {
            "revision_id": str(uuid4()),
            "revision_number": len(self.revisions) + 1,
            "finalized_at": _now(),
            "dependency_fingerprint": self.dependency_fingerprint,
            "regions": tuple(
                FinalizedRegionReview(**asdict(self.regions[key]))
                for key in sorted(self.regions)
            ),
            "audit_length": len(self.audit) + 1,
            "previous_revision_hash": (
                self.revisions[-1].revision_hash if self.revisions else None
            ),
            "snapshot_schema_version": 2,
            "reviewer_id": self.reviewer_id,
            "notes": self.notes,
            "amendment_reason": self.amendment_reason,
            "artifact_metadata_json": self.artifact_metadata_json,
            "active_review_seconds": self.active_review_seconds,
        }
        revision = FinalizedRevision(
            **values,
            revision_hash=self._revision_hash(values),
        )
        self.revisions = (*self.revisions, revision)
        self.approval_valid = True
        self._record(
            "finalize",
            {"revision_id": revision.revision_id, "revision_number": revision.revision_number},
        )
        return revision

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "1.2",
            "case_id": self.case_id,
            "dependency_fingerprint": self.dependency_fingerprint,
            "approval_valid": self.approval_valid,
            "regions": {key: asdict(value) for key, value in self.regions.items()},
            "audit": [asdict(event) for event in self.audit],
            "revisions": [asdict(revision) for revision in self.revisions],
            "reviewer_id": self.reviewer_id,
            "notes": self.notes,
            "amendment_reason": self.amendment_reason,
            "artifact_metadata_json": self.artifact_metadata_json,
            "active_review_seconds": self.review_elapsed_seconds,
            # Opening a saved case never counts unattended/closed time.
            "review_clock_running": False,
        }

    @staticmethod
    def _revision_hash(values: Mapping[str, Any]) -> str:
        canonical = json.dumps(
            {
                "revision_id": values["revision_id"],
                "revision_number": values["revision_number"],
                "finalized_at": values["finalized_at"],
                "dependency_fingerprint": values["dependency_fingerprint"],
                "regions": [asdict(item) for item in values["regions"]],
                "audit_length": values["audit_length"],
                "previous_revision_hash": values["previous_revision_hash"],
                **({
                    key: values[key] for key in (
                        "snapshot_schema_version", "reviewer_id", "notes",
                        "amendment_reason", "artifact_metadata_json",
                        "active_review_seconds",
                    )
                } if values.get("snapshot_schema_version", 1) >= 2 else {}),
            },
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @classmethod
    def from_dict(
        cls, payload: Mapping[str, Any], *, clock: Callable[[], float] | None = None,
    ) -> "ReviewSession":
        if payload.get("schema_version") not in {"1.0", "1.1", "1.2"}:
            raise ValueError("unsupported review schema_version")
        raw_regions = payload.get("regions", {})
        if not isinstance(raw_regions, Mapping) or set(map(str, raw_regions)) != EXPECTED_REGIONS:
            raise ValueError("review document must contain exactly the 14 Hijdra regions")
        regions: dict[str, RegionReview] = {}
        for key, value in raw_regions.items():
            key = str(key)
            if not isinstance(value, Mapping) or str(value.get("region_id", key)) != key:
                raise ValueError("region key and embedded region_id must match")
            reviewed_fingerprint = value.get("reviewed_dependency_fingerprint")
            if reviewed_fingerprint is None and payload.get("schema_version") == "1.0":
                status = ReviewStatus(value.get("status", "pending"))
                if status is not ReviewStatus.PENDING:
                    reviewed_fingerprint = str(payload["dependency_fingerprint"])
            regions[key] = RegionReview(
                region_id=key,
                proposed_grade=value.get("proposed_grade"),
                reviewed_grade=value.get("reviewed_grade"),
                status=ReviewStatus(value.get("status", "pending")),
                note=value.get("note"),
                reviewed_dependency_fingerprint=reviewed_fingerprint,
            )

        revisions: list[FinalizedRevision] = []
        for index, raw_revision in enumerate(payload.get("revisions", []), start=1):
            raw_items = raw_revision.get("regions", [])
            items: list[FinalizedRegionReview] = []
            for item in raw_items:
                if not isinstance(item, Mapping):
                    raise ValueError("finalized revision region must be a mapping")
                fingerprint = item.get("reviewed_dependency_fingerprint")
                if fingerprint is None and payload.get("schema_version") == "1.0":
                    fingerprint = raw_revision["dependency_fingerprint"]
                items.append(FinalizedRegionReview(
                    region_id=str(item["region_id"]),
                    proposed_grade=item.get("proposed_grade"),
                    reviewed_grade=item.get("reviewed_grade"),
                    status=ReviewStatus(item["status"]),
                    note=item.get("note"),
                    reviewed_dependency_fingerprint=str(fingerprint),
                ))
            if len(items) != 14 or {item.region_id for item in items} != EXPECTED_REGIONS:
                raise ValueError("finalized revision must contain exactly the 14 Hijdra regions")
            if int(raw_revision["revision_number"]) != index:
                raise ValueError("revision numbers must be contiguous")
            previous_hash = revisions[-1].revision_hash if revisions else None
            declared_previous = raw_revision.get("previous_revision_hash", previous_hash)
            if declared_previous != previous_hash:
                raise ValueError("finalized revision hash chain is invalid")
            values = {
                "revision_id": str(raw_revision["revision_id"]),
                "revision_number": index,
                "finalized_at": str(raw_revision["finalized_at"]),
                "dependency_fingerprint": str(raw_revision["dependency_fingerprint"]),
                "regions": tuple(items),
                "audit_length": int(raw_revision["audit_length"]),
                "previous_revision_hash": previous_hash,
                "snapshot_schema_version": int(raw_revision.get("snapshot_schema_version", 1)),
                "reviewer_id": raw_revision.get("reviewer_id"),
                "notes": raw_revision.get("notes"),
                "amendment_reason": raw_revision.get("amendment_reason"),
                "artifact_metadata_json": raw_revision.get("artifact_metadata_json", "{}"),
                "active_review_seconds": raw_revision.get("active_review_seconds", 0.0),
            }
            if values["snapshot_schema_version"] not in {1, 2}:
                raise ValueError("unsupported finalized snapshot schema")
            computed_hash = cls._revision_hash(values)
            if payload.get("schema_version") in {"1.1", "1.2"} and not raw_revision.get("revision_hash"):
                raise ValueError("finalized revision hash is missing")
            declared_hash = raw_revision.get("revision_hash", computed_hash)
            if declared_hash != computed_hash:
                raise ValueError("finalized revision hash is invalid")
            for item in items:
                cls._validate_grade(item.proposed_grade, allow_none=True)
                cls._validate_grade(item.reviewed_grade, allow_none=True)
                if (
                    item.status is ReviewStatus.PENDING
                    or item.reviewed_dependency_fingerprint != values["dependency_fingerprint"]
                    or (
                        item.status in {ReviewStatus.ACCEPTED, ReviewStatus.OVERRIDDEN}
                        and item.reviewed_grade is None
                    )
                    or (
                        item.status is ReviewStatus.ACCEPTED
                        and item.reviewed_grade != item.proposed_grade
                    )
                    or (
                        item.status in {ReviewStatus.UNKNOWN, ReviewStatus.UNGRADABLE}
                        and item.reviewed_grade is not None
                    )
                ):
                    raise ValueError("finalized revision contains invalid or stale grades")
            revisions.append(FinalizedRevision(
                **values,
                revision_hash=computed_hash,
            ))
        revision_ids = [revision.revision_id for revision in revisions]
        if len(revision_ids) != len(set(revision_ids)):
            raise ValueError("revision IDs must be unique")
        session = cls(
            case_id=payload.get("case_id"),
            dependency_fingerprint=str(payload["dependency_fingerprint"]),
            approval_valid=bool(payload.get("approval_valid", False)),
            regions=regions,
            audit=[
                AuditEvent(
                    sequence=int(event["sequence"]),
                    timestamp=str(event["timestamp"]),
                    action=str(event["action"]),
                    details=dict(event.get("details", {})),
                )
                for event in payload.get("audit", [])
            ],
            revisions=tuple(revisions),
            reviewer_id=payload.get("reviewer_id"),
            notes=payload.get("notes"),
            amendment_reason=payload.get("amendment_reason"),
            artifact_metadata_json=payload.get("artifact_metadata_json", "{}"),
            active_review_seconds=payload.get("active_review_seconds", 0.0),
        )
        if clock is not None:
            session._clock = clock
        for record in (session, *session.revisions):
            if (
                type(record.active_review_seconds) not in {int, float}
                or not math.isfinite(record.active_review_seconds)
                or record.active_review_seconds < 0
            ):
                raise ValueError("active review seconds must be finite and nonnegative")
            if not isinstance(json.loads(record.artifact_metadata_json), dict):
                raise ValueError("artifact metadata must be a JSON object")
            if any(
                value is not None and not isinstance(value, str)
                for value in (record.reviewer_id, record.notes, record.amendment_reason)
            ):
                raise ValueError("review metadata must be text or null")
        for region in session.regions.values():
            cls._validate_grade(region.proposed_grade, allow_none=True)
            cls._validate_grade(region.reviewed_grade, allow_none=True)
            if region.status in {ReviewStatus.ACCEPTED, ReviewStatus.OVERRIDDEN}:
                if region.reviewed_grade is None:
                    raise ValueError("completed review status requires reviewed_grade")
                if (
                    region.status is ReviewStatus.ACCEPTED
                    and region.reviewed_grade != region.proposed_grade
                ):
                    raise ValueError("accepted review must match the proposed grade")
            elif region.reviewed_grade is not None:
                raise ValueError("pending/unknown/ungradable region cannot contain reviewed_grade")
            if (
                region.status is ReviewStatus.PENDING
                and region.reviewed_dependency_fingerprint is not None
            ):
                raise ValueError("pending region cannot have a reviewed dependency")
        if any(event.sequence != index for index, event in enumerate(session.audit, start=1)):
            raise ValueError("audit event sequences must be contiguous")
        if any(
            revision.audit_length < 1 or revision.audit_length > len(session.audit)
            for revision in session.revisions
        ):
            raise ValueError("revision audit_length is outside the audit log")
        for revision in session.revisions:
            event = session.audit[revision.audit_length - 1]
            if (
                event.action != "finalize"
                or event.details.get("revision_id") != revision.revision_id
                or event.details.get("revision_number") != revision.revision_number
            ):
                raise ValueError("finalized revision must match its audit event")
        if session.approval_valid and not session.is_complete:
            raise ValueError("approval cannot be valid for an incomplete review")
        if session.approval_valid and (
            not session.revisions
            or not session._matches_revision(session.revisions[-1])
        ):
            raise ValueError("approval must match the latest finalized revision")
        return session
