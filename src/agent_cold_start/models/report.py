"""Evaluation report models and harness health classifications."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class HarnessHealth(str, Enum):
    """Harness health state classifications."""

    OPTIMAL = "OPTIMAL"
    HEALTHY = "HEALTHY"
    STABLE = "STABLE"
    DEGRADED = "DEGRADED"
    AT_RISK = "AT_RISK"
    INVALID = "INVALID"


@dataclass(frozen=True)
class PathCheckResult:
    """Evaluation result for an expected repository path."""

    path: str
    mentioned_in_answer: bool
    exists_in_repo: bool


@dataclass(frozen=True)
class QuestionResult:
    """Comprehensive evaluation result for a single question."""

    question_id: str
    category: str
    score: float
    weight: float
    word_count: int
    max_words: int | None
    word_count_warning: bool
    similarity_score: float
    concept_score: float | None
    path_score: float | None
    missing_concepts: tuple[str, ...]
    missing_paths: tuple[str, ...]
    safety_violations: tuple[str, ...]
    path_results: tuple[PathCheckResult, ...] = ()

    @property
    def exceeded_word_limit(self) -> bool:
        """Alias for word_count_warning."""
        return self.word_count_warning


@dataclass(frozen=True)
class EvaluationReport:
    """Overall evaluation report for a cold-start assessment."""

    project: str
    agent: str
    commit: str
    elapsed_seconds: float | None
    time_limit_seconds: int
    time_passed: bool
    understanding_score: float
    time_adjustment: float
    final_score: float
    optimal_threshold: float
    healthy_threshold: float
    stable_threshold: float
    degraded_threshold: float
    health_status: str
    contaminated: bool
    contamination_reason: str
    suspected_contamination: bool
    safety_violations: tuple[str, ...]
    question_results: tuple[QuestionResult, ...]
    unknown_answer_ids: tuple[str, ...] = ()
    passed: bool = True
    missing_harness_files: tuple[str, ...] = ()
    harness_penalty: float = 0.0

    @property
    def passing_threshold(self) -> float:
        """Alias returning healthy_threshold for backwards compatibility."""
        return self.healthy_threshold

    @property
    def critical_failures(self) -> tuple[str, ...]:
        """Alias returning safety_violations for backwards compatibility."""
        return self.safety_violations

    @property
    def navigation_passed(self) -> bool:
        """Return True if all questions with expected paths had zero missing paths."""
        return all(len(qr.missing_paths) == 0 for qr in self.question_results)


__all__ = [
    "EvaluationReport",
    "HarnessHealth",
    "PathCheckResult",
    "QuestionResult",
]
