"""Core evaluation orchestrator for cold-start repository assessments."""

from __future__ import annotations

import math
from pathlib import Path

from agent_cold_start.matchers import DefaultMatcher, TextMatcher
from agent_cold_start.core.contamination import detect_suspected_contamination
from agent_cold_start.core.scoring import (
    aggregate_understanding_score,
    check_expected_paths,
    check_forbidden_patterns,
    check_harness_files,
    compute_question_score,
    compute_time_adjustment,
    determine_health_status,
    merge_forbidden_patterns,
    score_key_concepts,
)
from agent_cold_start.models.contract import EvalContract, HarnessChecks, ScoringWeights
from agent_cold_start.models.report import EvaluationReport, QuestionResult
from agent_cold_start.models.submission import AnswersSubmission


def _resolve_answers_map(answers: AnswersSubmission) -> dict[str, str]:
    """Extract an id -> answer mapping from a submission object."""
    if hasattr(answers, "answers_map"):
        return answers.answers_map
    if isinstance(answers.answers, dict):
        return answers.answers
    if isinstance(answers.answers, (list, tuple)):
        return {a.id: a.answer for a in answers.answers}
    return {}


def evaluate(
    baseline: EvalContract,
    answers: AnswersSubmission,
    repo_root: Path | str | None = None,
    matcher: TextMatcher | None = None,
    strict: bool = False,
) -> EvaluationReport:
    """Evaluate agent answers against an evaluation contract specification.

    Args:
        baseline: Validated EvalContract contract.
        answers: Validated AnswersSubmission contract.
        repo_root: Optional path to the evaluated repository root.
        matcher: Optional text matcher (defaults to DefaultMatcher).
        strict: If True, DEGRADED health status results in passed=False.

    Returns:
        Comprehensive EvaluationReport with per-question and aggregate diagnostic results.
    """
    if matcher is None:
        matcher = DefaultMatcher()

    resolved_repo_root = Path(repo_root).resolve() if repo_root is not None else None
    answers_map = _resolve_answers_map(answers)

    contract_ids = {q.id for q in baseline.questions}
    unknown_answer_ids = tuple(
        qid for qid in answers_map if qid not in contract_ids
    )

    # 1. Precompute reference corpus statistics and representations
    unified_docs: dict[str, str] = {
        q.id: q.expected_answer for q in baseline.questions
    }
    matcher.fit(unified_docs)

    weights = getattr(baseline, "scoring_weights", ScoringWeights())
    global_forbidden = getattr(baseline, "global_forbidden", ())
    question_results: list[QuestionResult] = []
    all_safety_violations: list[str] = []

    # 2. Evaluate each question
    for q in baseline.questions:
        answer_text = answers_map.get(q.id, "").strip()
        word_count = len(answer_text.split()) if answer_text else 0
        word_count_warning = bool(q.max_words is not None and word_count > q.max_words)

        if answer_text and unified_docs:
            raw_score = matcher.score(q.id, answer_text)
            if not math.isfinite(raw_score):
                raw_score = 0.0
            similarity_score = max(0.0, min(1.0, float(raw_score))) * 100.0
        else:
            similarity_score = 0.0

        concept_score, missing_concepts = score_key_concepts(answer_text, q.key_concepts)

        effective_forbidden = merge_forbidden_patterns(global_forbidden, q.forbidden)
        q_safety_violations = check_forbidden_patterns(q.id, answer_text, effective_forbidden)
        all_safety_violations.extend(q_safety_violations)

        path_score, missing_paths, path_results = check_expected_paths(
            answer_text,
            q.expected_paths,
            resolved_repo_root,
        )

        q_score = compute_question_score(similarity_score, concept_score, path_score, weights)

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

    # 3. Global scoring aggregation, time modifier, and harness file checks
    understanding_score = aggregate_understanding_score(question_results, baseline.questions)
    time_passed, time_adjustment = compute_time_adjustment(
        answers.elapsed_seconds,
        baseline.time_limit_seconds,
        understanding_score,
        baseline.stable_threshold,
    )
    harness_checks = getattr(baseline, "harness_checks", HarnessChecks())
    missing_harness_files, harness_penalty = check_harness_files(
        harness_checks.required_files,
        resolved_repo_root,
        harness_checks.missing_file_penalty,
    )
    final_score = round(
        max(0.0, min(100.0, understanding_score + time_adjustment - harness_penalty)),
        2,
    )

    # 4. Contamination detection and health status classification
    is_contaminated = getattr(answers, "contaminated", False)
    suspected_contamination = detect_suspected_contamination(
        baseline.questions,
        question_results,
        answers_map,
    )
    health_status, contamination_reason, passed = determine_health_status(
        final_score,
        all_safety_violations,
        is_contaminated,
        baseline,
        strict,
        time_passed=time_passed,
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
        missing_harness_files=missing_harness_files,
        harness_penalty=harness_penalty,
    )


__all__ = ["evaluate"]
