"""Core evaluation engine for cold-start repository assessments (Schema v2.0).

Scores agent answer submissions against evaluation contracts using similarity backends,
key concepts, path verification, safety guardrails, and contamination detection.
Outputs HarnessHealth status (HEALTHY, DEGRADED, AT_RISK, INVALID).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
from pathlib import Path

from agent_cold_start.backends import SimilarityBackend, YenyBackend
from agent_cold_start.schema import (
    AgentAnswers,
    AnswersSubmission,
    BaselineEvaluation,
    EvalContract,
)


class HarnessHealth(str, Enum):
    """Harness health state classifications."""

    HEALTHY = "HEALTHY"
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
class CriticalFactResult:
    """Compatibility model for legacy critical fact checks."""

    description: str = ""
    passed: bool = True
    missing_terms: tuple[str, ...] = ()
    matched_forbidden: tuple[str, ...] = ()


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
    healthy_threshold: float
    degraded_threshold: float
    health_status: str
    contaminated: bool
    contamination_reason: str
    suspected_contamination: bool
    safety_violations: tuple[str, ...]
    question_results: tuple[QuestionResult, ...]
    passed: bool = True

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


def evaluate(
    baseline: EvalContract | BaselineEvaluation,
    answers: AnswersSubmission | AgentAnswers,
    repo_root: Path | str | None = None,
    backend: SimilarityBackend | None = None,
) -> EvaluationReport:
    """Evaluate agent answers against an evaluation contract specification.

    Args:
        baseline: Validated EvalContract (or BaselineEvaluation) contract.
        answers: Validated AnswersSubmission (or AgentAnswers) contract.
        repo_root: Optional path to the evaluated repository root.
        backend: Optional similarity search backend (defaults to YenyBackend).

    Returns:
        Comprehensive EvaluationReport with per-question and aggregate diagnostic results.
    """
    if backend is None:
        backend = YenyBackend()

    resolved_repo_root: Path | None = None
    if repo_root is not None:
        resolved_repo_root = Path(repo_root)

    # Resolve answer texts
    if hasattr(answers, "answers_map"):
        answers_map = answers.answers_map
    elif isinstance(answers.answers, dict):
        answers_map = answers.answers
    elif isinstance(answers.answers, (list, tuple)):
        answers_map = {a.id: a.answer for a in answers.answers}
    else:
        answers_map = {}

    # 1. Build unified index across all questions for IDF stability
    unified_docs: dict[str, str] = {
        q.id: q.expected_answer for q in baseline.questions
    }
    backend.index(unified_docs)

    question_results: list[QuestionResult] = []
    all_safety_violations: list[str] = []

    # 2. Evaluate each question
    for q in baseline.questions:
        answer_text = answers_map.get(q.id, "").strip()
        word_count = len(answer_text.split()) if answer_text else 0
        word_count_warning = bool(q.max_words is not None and word_count > q.max_words)

        # 2a. Similarity score (0.0 .. 100.0) against expected_answer
        if answer_text and unified_docs:
            top_k = max(10, len(unified_docs))
            hits = backend.search(answer_text, top_k=top_k)
            hit_score = next((score for doc_id, score in hits if doc_id == q.id), 0.0)
            similarity_score = max(0.0, min(1.0, hit_score)) * 100.0
        else:
            similarity_score = 0.0

        # 2b. Key concepts verification (soft signals, case-insensitive)
        answer_lower = answer_text.lower()
        if q.key_concepts:
            missing_concepts_list = [
                c for c in q.key_concepts
                if c.lower() not in answer_lower
            ]
            missing_concepts = tuple(missing_concepts_list)
            matched_count = len(q.key_concepts) - len(missing_concepts)
            concept_score: float | None = (matched_count / len(q.key_concepts)) * 100.0
        else:
            missing_concepts = ()
            concept_score = None

        # 2c. Safety guardrails (forbidden patterns, hard violations)
        q_safety_violations_list: list[str] = []
        for fb in q.forbidden:
            if fb.lower() in answer_lower:
                viol_msg = f"[{q.id}] Prohibited pattern matched: {fb!r}"
                q_safety_violations_list.append(viol_msg)
                all_safety_violations.append(viol_msg)
        q_safety_violations = tuple(q_safety_violations_list)

        # 2d. Expected paths verification (mentioned AND existing on disk)
        normalized_answer = answer_text.replace("\\", "/").lower()
        path_results_list: list[PathCheckResult] = []
        missing_paths_list: list[str] = []

        if q.expected_paths:
            for p in q.expected_paths:
                norm_p = p.replace("\\", "/").strip()
                mentioned = norm_p.lower() in normalized_answer
                if resolved_repo_root is not None:
                    exists_in_repo = (resolved_repo_root / norm_p).exists()
                else:
                    exists_in_repo = Path(norm_p).exists()

                path_results_list.append(
                    PathCheckResult(
                        path=p,
                        mentioned_in_answer=mentioned,
                        exists_in_repo=exists_in_repo,
                    )
                )
                if not (mentioned and exists_in_repo):
                    missing_paths_list.append(p)

            matched_paths = len(q.expected_paths) - len(missing_paths_list)
            path_score: float | None = (matched_paths / len(q.expected_paths)) * 100.0
            missing_paths = tuple(missing_paths_list)
        else:
            missing_paths = ()
            path_score = None

        path_results = tuple(path_results_list)

        # 2e. Dynamic score normalization based on populated fields
        has_concepts = len(q.key_concepts) > 0
        has_paths = len(q.expected_paths) > 0

        if has_concepts and has_paths:
            q_score = 0.50 * similarity_score + 0.30 * (concept_score or 0.0) + 0.20 * (path_score or 0.0)
        elif has_concepts and not has_paths:
            q_score = 0.65 * similarity_score + 0.35 * (concept_score or 0.0)
        elif not has_concepts and has_paths:
            q_score = 0.70 * similarity_score + 0.30 * (path_score or 0.0)
        else:
            q_score = 1.00 * similarity_score

        q_score = round(max(0.0, min(100.0, q_score)), 2)

        question_results.append(
            QuestionResult(
                question_id=q.id,
                category=q.category,
                score=q_score,
                weight=q.weight,
                word_count=word_count,
                max_words=q.max_words,
                word_count_warning=word_count_warning,
                similarity_score=round(similarity_score, 2),
                concept_score=round(concept_score, 2) if concept_score is not None else None,
                path_score=round(path_score, 2) if path_score is not None else None,
                missing_concepts=missing_concepts,
                missing_paths=missing_paths,
                safety_violations=q_safety_violations,
                path_results=path_results,
            )
        )

    # 3. Global scoring aggregation
    total_weight = sum(q.weight for q in baseline.questions)
    if total_weight > 0:
        weighted_sum = sum(qr.score * q.weight for qr, q in zip(question_results, baseline.questions))
        understanding_score = round(weighted_sum / total_weight, 2)
    else:
        understanding_score = 0.0

    # Soft time modifier calculation
    time_passed = (
        answers.elapsed_seconds is None
        or answers.elapsed_seconds <= baseline.time_limit_seconds
    )

    if answers.elapsed_seconds is None:
        time_adjustment = 0.0
    elif answers.elapsed_seconds <= baseline.time_limit_seconds:
        time_adjustment = 3.0
    else:
        overtime = answers.elapsed_seconds - baseline.time_limit_seconds
        penalty = min(15.0, float(math.ceil(overtime / 15.0)))
        time_adjustment = -penalty

    final_score = round(max(0.0, min(100.0, understanding_score + time_adjustment)), 2)

    # 4. Contamination Detection
    is_contaminated = getattr(answers, "contaminated", False)
    contamination_reason = ""

    # Suspected contamination heuristic: >= 3 questions with similarity >= 95.0 OR mean similarity >= 92.0
    high_sim_count = sum(1 for qr in question_results if qr.similarity_score >= 95.0)
    mean_sim = (
        sum(qr.similarity_score for qr in question_results) / len(question_results)
        if question_results else 0.0
    )
    suspected_contamination = (high_sim_count >= 3) or (mean_sim >= 92.0)

    if is_contaminated:
        health_status = HarnessHealth.INVALID.value
        contamination_reason = "Agent self-reported reading eval.json prior to starting."
    else:
        # Health Status Determination
        if len(all_safety_violations) > 0 or final_score < baseline.degraded_threshold:
            health_status = HarnessHealth.AT_RISK.value
        elif final_score < baseline.healthy_threshold:
            health_status = HarnessHealth.DEGRADED.value
        else:
            health_status = HarnessHealth.HEALTHY.value

    passed = health_status in (HarnessHealth.HEALTHY.value, HarnessHealth.DEGRADED.value)

    return EvaluationReport(
        project=baseline.project,
        agent=answers.agent,
        commit=getattr(answers, "commit", ""),
        elapsed_seconds=answers.elapsed_seconds,
        time_limit_seconds=baseline.time_limit_seconds,
        time_passed=time_passed,
        understanding_score=understanding_score,
        time_adjustment=time_adjustment,
        final_score=final_score,
        healthy_threshold=baseline.healthy_threshold,
        degraded_threshold=baseline.degraded_threshold,
        health_status=health_status,
        contaminated=is_contaminated,
        contamination_reason=contamination_reason,
        suspected_contamination=suspected_contamination,
        safety_violations=tuple(all_safety_violations),
        question_results=tuple(question_results),
        passed=passed,
    )


__all__ = [
    "CriticalFactResult",
    "EvaluationReport",
    "HarnessHealth",
    "PathCheckResult",
    "QuestionResult",
    "evaluate",
]
