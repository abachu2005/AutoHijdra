"""Independent labels that never expose model suggestions to the reader."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

from autohijdra.domain import Region

Grade = Annotated[int, Field(ge=0, le=3)]


class BlindedAnnotation(BaseModel):
    model_config = ConfigDict(frozen=True)

    case_id: str
    reader_id: str
    region: Region
    grade: Grade | None = None
    gradable: bool = True
    reason: str | None = None
    reading_seconds: float | None = Field(default=None, ge=0)
    submitted_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def validate_grade(self) -> "BlindedAnnotation":
        if self.gradable and self.grade is None:
            raise ValueError("gradable annotations require a grade")
        if not self.gradable and self.grade is not None:
            raise ValueError("ungradable annotations cannot contain a grade")
        return self


class BlindedAnnotationSet(BaseModel):
    model_config = ConfigDict(frozen=True)

    annotations: tuple[BlindedAnnotation, ...]

    @model_validator(mode="after")
    def independent_keys(self) -> "BlindedAnnotationSet":
        keys = [
            (annotation.case_id, annotation.reader_id, annotation.region)
            for annotation in self.annotations
        ]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate case-reader-region annotation")
        return self
