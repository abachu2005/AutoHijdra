"""Auditable research rules; thresholds here are not clinical facts."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Mapping, Sequence

import math

from autohijdra.domain import CISTERN_REGIONS, Region


#: Prefix of an abstention caused by one region's own localization.
REGION_UNAVAILABLE_PREFIX = "Region unavailable: "


class ScoreStatus(StrEnum):
    UNVALIDATED = "unvalidated"
    ABSTAINED = "abstained"


@dataclass(frozen=True, slots=True)
class Rule:
    feature: str
    lower_inclusive: float
    upper_exclusive: float | None
    points: int
    rationale: str

    def matches(self, value: float) -> bool:
        return value >= self.lower_inclusive and (
            self.upper_exclusive is None or value < self.upper_exclusive
        )


@dataclass(frozen=True, slots=True)
class RuleScore:
    status: ScoreStatus
    total: int | None
    contributions: Mapping[str, int]
    reasons: tuple[str, ...]
    ruleset_version: str


class RuleScorer:
    """Score only complete, finite features covered by exactly one rule."""

    def __init__(self, rules: Sequence[Rule], *, ruleset_version: str = "research-unvalidated-v0") -> None:
        self.rules = tuple(rules)
        self.ruleset_version = ruleset_version

    def score(self, features: Mapping[str, float | int | None]) -> RuleScore:
        by_feature: dict[str, list[Rule]] = {}
        for rule in self.rules:
            by_feature.setdefault(rule.feature, []).append(rule)
        contributions: dict[str, int] = {}
        reasons: list[str] = []
        for feature, rules in by_feature.items():
            value = features.get(feature)
            if value is None or isinstance(value, bool) or not math.isfinite(float(value)):
                reasons.append(f"Missing or non-finite required feature: {feature}")
                continue
            matches = [rule for rule in rules if rule.matches(float(value))]
            if len(matches) != 1:
                reasons.append(f"Feature {feature} matched {len(matches)} rules; expected exactly one")
                continue
            contributions[feature] = matches[0].points
        if reasons:
            return RuleScore(
                status=ScoreStatus.ABSTAINED,
                total=None,
                contributions=contributions,
                reasons=tuple(reasons),
                ruleset_version=self.ruleset_version,
            )
        return RuleScore(
            status=ScoreStatus.UNVALIDATED,
            total=sum(contributions.values()),
            contributions=contributions,
            reasons=("Research rule output; not clinically validated.",),
            ruleset_version=self.ruleset_version,
        )


@dataclass(frozen=True, slots=True)
class RegionalProposal:
    region: Region
    grade: int | None
    status: ScoreStatus
    reason: str
    ruleset_version: str


class ProvisionalHijdraScorer:
    """Apply only source-supported Hijdra decisions.

    Cistern grades 1/2/3 are qualitative and therefore require an explicit
    category supplied by a validated classifier or reviewer. Ventricular grade
    1 uses the published posterior-sedimentation morphology and <25% filling.
    """

    version = "source-linked-hijdra-v2"

    def propose(
        self,
        region: Region,
        *,
        territory_fraction: float | None,
        localization_valid: bool,
        measurement_valid: bool = True,
        qualitative_category: int | None = None,
        posterior_fraction: float | None = None,
        unavailable_reason: str | None = None,
    ) -> RegionalProposal:
        """``unavailable_reason`` names why this one region's localization is
        invalid (for example outside the field of view); the abstention then
        states it instead of the generic sentence. The rules are unchanged."""
        if not localization_valid and unavailable_reason:
            return RegionalProposal(
                region, None, ScoreStatus.ABSTAINED,
                f"{REGION_UNAVAILABLE_PREFIX}{unavailable_reason}", self.version
            )
        if not localization_valid or not measurement_valid:
            return RegionalProposal(
                region, None, ScoreStatus.ABSTAINED,
                "Localization or measurement QC did not pass.", self.version
            )
        if territory_fraction is None or not math.isfinite(territory_fraction):
            return RegionalProposal(
                region, None, ScoreStatus.ABSTAINED,
                "Territory burden is missing or non-finite.", self.version
            )
        if not 0 <= territory_fraction <= 1:
            return RegionalProposal(
                region, None, ScoreStatus.ABSTAINED,
                "Territory burden is outside the valid range.", self.version
            )
        if territory_fraction == 0:
            grade = 0
            reason = "No target blood was detected in a valid compartment."
        elif region in CISTERN_REGIONS:
            if qualitative_category not in (1, 2, 3):
                return RegionalProposal(
                    region, None, ScoreStatus.ABSTAINED,
                    "Positive cisternal blood requires an explicit small, moderate, or complete qualitative category.",
                    self.version,
                )
            grade = qualitative_category
            reason = "Source rubric category supplied explicitly; occupancy thirds are not used."
        elif territory_fraction < 0.25 and posterior_fraction is not None and posterior_fraction >= 0.5:
            grade = 1
            reason = "Posterior ventricular sedimentation with less than 25% filling."
        elif qualitative_category in (2, 3):
            grade = qualitative_category
            reason = "Source rubric ventricular category supplied explicitly."
        else:
            return RegionalProposal(
                region, None, ScoreStatus.ABSTAINED,
                "Positive ventricular blood is not classifiable as sedimentation; partly versus completely filled requires an explicit category.",
                self.version,
            )
        return RegionalProposal(
            region,
            grade,
            ScoreStatus.UNVALIDATED,
            reason,
            self.version,
        )
