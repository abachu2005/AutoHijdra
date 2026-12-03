"""Typed domain model for the original 14-region Hijdra score."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, ClassVar

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator


class Region(StrEnum):
    INTERHEMISPHERIC_FISSURE = "interhemispheric_fissure"
    LEFT_LATERAL_SYLVIAN_FISSURE = "left_lateral_sylvian_fissure"
    RIGHT_LATERAL_SYLVIAN_FISSURE = "right_lateral_sylvian_fissure"
    LEFT_BASAL_SYLVIAN_FISSURE = "left_basal_sylvian_fissure"
    RIGHT_BASAL_SYLVIAN_FISSURE = "right_basal_sylvian_fissure"
    LEFT_SUPRASELLAR_CISTERN = "left_suprasellar_cistern"
    RIGHT_SUPRASELLAR_CISTERN = "right_suprasellar_cistern"
    LEFT_AMBIENT_CISTERN = "left_ambient_cistern"
    RIGHT_AMBIENT_CISTERN = "right_ambient_cistern"
    QUADRIGEMINAL_CISTERN = "quadrigeminal_cistern"
    LEFT_LATERAL_VENTRICLE = "left_lateral_ventricle"
    RIGHT_LATERAL_VENTRICLE = "right_lateral_ventricle"
    THIRD_VENTRICLE = "third_ventricle"
    FOURTH_VENTRICLE = "fourth_ventricle"


CISTERN_REGIONS: tuple[Region, ...] = tuple(list(Region)[:10])
VENTRICLE_REGIONS: tuple[Region, ...] = tuple(list(Region)[10:])


class GradeStatus(StrEnum):
    MISSING = "missing"
    AUTOMATED = "automated"
    REVIEWED = "reviewed"


GradeValue = Annotated[int, Field(ge=0, le=3)]


class RegionGrade(BaseModel):
    model_config = ConfigDict(frozen=True)

    region: Region
    status: GradeStatus = GradeStatus.MISSING
    automated_grade: GradeValue | None = None
    reviewed_grade: GradeValue | None = None

    @model_validator(mode="after")
    def validate_status(self) -> "RegionGrade":
        if self.status is GradeStatus.MISSING:
            if self.automated_grade is not None or self.reviewed_grade is not None:
                raise ValueError("missing regions cannot contain a grade")
        elif self.status is GradeStatus.AUTOMATED:
            if self.automated_grade is None or self.reviewed_grade is not None:
                raise ValueError("automated status requires only automated_grade")
        elif self.reviewed_grade is None:
            raise ValueError("reviewed status requires reviewed_grade")
        return self

    @property
    def effective_grade(self) -> int | None:
        if self.status is GradeStatus.REVIEWED:
            return self.reviewed_grade
        if self.status is GradeStatus.AUTOMATED:
            return self.automated_grade
        return None


class HijdraScore(BaseModel):
    """A complete 14-slot score; unknown observations remain explicitly missing."""

    model_config = ConfigDict(frozen=True)
    REQUIRED_REGIONS: ClassVar[frozenset[Region]] = frozenset(Region)

    grades: tuple[RegionGrade, ...]

    @model_validator(mode="after")
    def validate_regions(self) -> "HijdraScore":
        regions = [grade.region for grade in self.grades]
        if len(regions) != 14 or set(regions) != self.REQUIRED_REGIONS:
            raise ValueError("grades must contain each of the 14 Hijdra regions exactly once")
        return self

    def _total(self, regions: tuple[Region, ...]) -> int | None:
        values = [
            grade.effective_grade for grade in self.grades if grade.region in regions
        ]
        return sum(values) if all(value is not None for value in values) else None

    @computed_field
    @property
    def cistern_total(self) -> Annotated[int | None, Field(ge=0, le=30)]:
        return self._total(CISTERN_REGIONS)

    @computed_field
    @property
    def ventricle_total(self) -> Annotated[int | None, Field(ge=0, le=12)]:
        return self._total(VENTRICLE_REGIONS)

    @computed_field
    @property
    def total(self) -> Annotated[int | None, Field(ge=0, le=42)]:
        cistern = self.cistern_total
        ventricle = self.ventricle_total
        return cistern + ventricle if cistern is not None and ventricle is not None else None

    @computed_field
    @property
    def complete(self) -> bool:
        return all(grade.effective_grade is not None for grade in self.grades)

    @classmethod
    def empty(cls) -> "HijdraScore":
        return cls(grades=tuple(RegionGrade(region=region) for region in Region))
