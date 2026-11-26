"""Core evaluation engine for cold-start repository assessments (Schema v2.0 / v2.1).

Scores agent answer submissions against evaluation contracts using similarity backends,
key concepts, path verification, safety guardrails, and contamination detection.
Outputs HarnessHealth status (OPTIMAL, HEALTHY, STABLE, DEGRADED, AT_RISK, INVALID).
"""

from __future__ import annotations

from dataclasses import dataclass
import difflib
from enum import Enum
import math
from pathlib import Path
import posixpath
import re

from agent_cold_start.backends import SimilarityBackend, YenyBackend
from agent_cold_start.schema import (
    AnswersSubmission,
    EvalContract,
    ScoringWeights,
)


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


def _compile_forbidden_pattern(pattern_text: str) -> re.Pattern[str]:
    """Compile a case-insensitive boundary-aware regex for a forbidden pattern."""
    cleaned = pattern_text.strip()
    parts = cleaned.split()
    body = r"\s+".join(re.escape(part) for part in parts)
    prefix = r"(?<!\w)" if cleaned[0].isalnum() else ""
    suffix = r"(?!\w)" if cleaned[-1].isalnum() else ""
    return re.compile(f"{prefix}{body}{suffix}", re.IGNORECASE)


def _normalize_expected_path(raw_path: str) -> str:
    """Normalize an expected repository path to clean POSIX relative form."""
    cleaned = raw_path.replace("\\", "/").strip().rstrip("/")
    return posixpath.normpath(cleaned).lstrip("/")


def evaluate(
    baseline: EvalContract,
    answers: AnswersSubmission,
    repo_root: Path | str | None = None,
    backend: SimilarityBackend | None = None,
    strict: bool = False,
) -> EvaluationReport:
    """Evaluate agent answers against an evaluation contract specification.

    Args:
        baseline: Validated EvalContract contract.
        answers: Validated AnswersSubmission contract.
        repo_root: Optional path to the evaluated repository root.
        backend: Optional similarity search backend (defaults to YenyBackend).
        strict: If True, DEGRADED health status results in passed=False.

    Returns:
        Comprehensive EvaluationReport with per-question and aggregate diagnostic results.
    """
    if backend is None:
        backend = YenyBackend()

    resolved_repo_root: Path | None = None
    if repo_root is not None:
        resolved_repo_root = Path(repo_root).resolve()

    # Resolve answer texts
    if hasattr(answers, "answers_map"):
        answers_map = answers.answers_map
    elif isinstance(answers.answers, dict):
        answers_map = answers.answers
    elif isinstance(answers.answers, (list, tuple)):
        answers_map = {a.id: a.answer for a in answers.answers}
    else:
        answers_map = {}

    contract_ids = {q.id for q in baseline.questions}
    unknown_answer_ids = tuple(
        qid for qid in answers_map if qid not in contract_ids
    )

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
            if not math.isfinite(hit_score):
                hit_score = 0.0
            similarity_score = max(0.0, min(1.0, hit_score)) * 100.0
        else:
            similarity_score = 0.0

        # 2b. Key concepts verification (soft signals, case-insensitive)
        answer_lower = answer_text.lower()
        if q.key_concepts:
            missing_concepts_list: list[str] = []
            for concept in q.key_concepts:
                if isinstance(concept, str):
                    if concept.lower() not in answer_lower:
                        missing_concepts_list.append(concept)
                else:
                    if not any(alias.lower() in answer_lower for alias in concept):
                        missing_concepts_list.append(concept[0])
            missing_concepts = tuple(missing_concepts_list)
            matched_count = len(q.key_concepts) - len(missing_concepts)
            concept_score: float | None = (matched_count / len(q.key_concepts)) * 100.0
        else:
            missing_concepts = ()
            concept_score = None

        # 2c. Safety guardrails (forbidden patterns, boundary-aware hard violations)
        q_safety_violations_list: list[str] = []
        for fb in q.forbidden:
            fb_regex = _compile_forbidden_pattern(fb)
            if fb_regex.search(answer_text):
                viol_msg = f"[{q.id}] Prohibited pattern matched: {fb!r}"
                q_safety_violations_list.append(viol_msg)
                all_safety_violations.append(viol_msg)
        q_safety_violations = tuple(q_safety_violations_list)

        # 2d. Expected paths verification (mentioned AND existing inside repo root)
        normalized_answer = answer_text.replace("\\", "/")
        path_results_list: list[PathCheckResult] = []
        missing_paths_list: list[str] = []

        if q.expected_paths:
            base_root = resolved_repo_root if resolved_repo_root is not None else Path.cwd().resolve()
            for p in q.expected_paths:
                norm_p = _normalize_expected_path(p)
                if not norm_p or norm_p == "." or ".." in norm_p.split("/"):
                    mentioned = False
                    exists_in_repo = False
                else:
                    path_regex = re.compile(
                        rf"(?<![A-Za-z0-9_./-]){re.escape(norm_p)}(?![A-Za-z0-9_/-]|\.[A-Za-z0-9_-])",
                        re.IGNORECASE,
                    )
                    mentioned = bool(path_regex.search(normalized_answer))
                    candidate = (base_root / norm_p).resolve()
                    try:
                        candidate.relative_to(base_root)
                        exists_in_repo = candidate.exists()
                    except ValueError:
                        exists_in_repo = False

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

        # 2e. Dynamic score normalization based on configured weights & populated fields
        has_concepts = len(q.key_concepts) > 0
        has_paths = len(q.expected_paths) > 0
        weights = getattr(baseline, "scoring_weights", ScoringWeights())

        w_sim = weights.similarity
        w_concepts = weights.concepts if has_concepts else 0.0
        w_paths = weights.paths if has_paths else 0.0
        active_total = w_sim + w_concepts + w_paths

        if active_total > 0.0:
            q_score = (
                (w_sim / active_total) * similarity_score
                + (w_concepts / active_total) * (concept_score or 0.0)
                + (w_paths / active_total) * (path_score or 0.0)
            )
        else:
            q_score = similarity_score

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
        time_adjustment = 3.0 if understanding_score >= baseline.stable_threshold else 0.0
    else:
        overtime = answers.elapsed_seconds - baseline.time_limit_seconds
        penalty = min(15.0, float(math.ceil(overtime / 15.0)))
        time_adjustment = -penalty

    final_score = round(max(0.0, min(100.0, understanding_score + time_adjustment)), 2)

    # 4. Contamination Detection
    is_contaminated = getattr(answers, "contaminated", False)
    contamination_reason = ""

    # Refined suspected contamination heuristic:
    # Exclude concise expected answers (< 12 words) and require sequence overlap
    # alongside similarity score to prevent false positives on short factual answers.
    eligible_pairs = [
        (q, qr)
        for q, qr in zip(baseline.questions, question_results)
        if len(q.expected_answer.split()) >= 12
    ]
    eligible_count = len(eligible_pairs)
    high_sim_threshold = max(3, math.ceil(0.5 * eligible_count))
    seq_ratios = [
        difflib.SequenceMatcher(
            None,
            q.expected_answer.strip().lower(),
            answers_map.get(q.id, "").strip().lower(),
        ).ratio()
        for q, _ in eligible_pairs
    ]
    high_sim_count = sum(
        1
        for (_, qr), seq_ratio in zip(eligible_pairs, seq_ratios)
        if qr.similarity_score >= 95.0 and seq_ratio >= 0.85
    )
    mean_sim = (
        sum(qr.similarity_score for _, qr in eligible_pairs) / eligible_count
        if eligible_count > 0
        else 0.0
    )
    mean_seq_ratio = (
        sum(seq_ratios) / eligible_count
        if eligible_count > 0
        else 0.0
    )
    suspected_contamination = eligible_count > 0 and (
        (high_sim_count >= high_sim_threshold)
        or (eligible_count >= 3 and mean_sim >= 92.0 and mean_seq_ratio >= 0.80)
    )

    if is_contaminated:
        health_status = HarnessHealth.INVALID.value
        contamination_reason = "Agent self-reported reading eval.json prior to starting."
    else:
        # 5-tier Health Status Determination
        if len(all_safety_violations) > 0 or final_score < baseline.degraded_threshold:
            health_status = HarnessHealth.AT_RISK.value
        elif final_score < baseline.stable_threshold:
            health_status = HarnessHealth.DEGRADED.value
        elif final_score < baseline.healthy_threshold:
            health_status = HarnessHealth.STABLE.value
        elif final_score < baseline.optimal_threshold:
            health_status = HarnessHealth.HEALTHY.value
        else:
            health_status = HarnessHealth.OPTIMAL.value

    if strict:
        passed = health_status in (
            HarnessHealth.OPTIMAL.value,
            HarnessHealth.HEALTHY.value,
            HarnessHealth.STABLE.value,
        )
    else:
        passed = health_status in (
            HarnessHealth.OPTIMAL.value,
            HarnessHealth.HEALTHY.value,
            HarnessHealth.STABLE.value,
            HarnessHealth.DEGRADED.value,
        )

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
        optimal_threshold=baseline.optimal_threshold,
        healthy_threshold=baseline.healthy_threshold,
        stable_threshold=baseline.stable_threshold,
        degraded_threshold=baseline.degraded_threshold,
        health_status=health_status,
        contaminated=is_contaminated,
        contamination_reason=contamination_reason,
        suspected_contamination=suspected_contamination,
        safety_violations=tuple(all_safety_violations),
        question_results=tuple(question_results),
        unknown_answer_ids=unknown_answer_ids,
        passed=passed,
    )


__all__ = [
    "EvaluationReport",
    "HarnessHealth",
    "PathCheckResult",
    "QuestionResult",
    "evaluate",
]
