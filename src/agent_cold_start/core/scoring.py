"""Per-question and aggregate scoring helpers."""

from __future__ import annotations

from collections.abc import Sequence
import math
from pathlib import Path
import posixpath
import re

from agent_cold_start.models.contract import EvalContract, QuestionSpec, ScoringWeights
from agent_cold_start.models.report import HarnessHealth, PathCheckResult, QuestionResult


def compile_forbidden_pattern(pattern_text: str) -> re.Pattern[str]:
    """Compile a case-insensitive boundary-aware regex for a forbidden pattern."""
    cleaned = pattern_text.strip()
    parts = cleaned.split()
    body = r"\s+".join(re.escape(part) for part in parts)
    prefix = r"(?<!\w)" if cleaned[0].isalnum() else ""
    suffix = r"(?!\w)" if cleaned[-1].isalnum() else ""
    return re.compile(f"{prefix}{body}{suffix}", re.IGNORECASE)


def normalize_expected_path(raw_path: str) -> str:
    """Normalize an expected repository path to clean POSIX relative form."""
    cleaned = raw_path.replace("\\", "/").strip().rstrip("/")
    return posixpath.normpath(cleaned).lstrip("/")


def merge_forbidden_patterns(
    global_forbidden: Sequence[str],
    question_forbidden: Sequence[str],
) -> list[str]:
    """Return deduplicated union of global and per-question forbidden patterns."""
    effective: list[str] = []
    seen: set[str] = set()
    for fb in (*global_forbidden, *question_forbidden):
        norm_key = " ".join(fb.strip().lower().split())
        if norm_key not in seen:
            seen.add(norm_key)
            effective.append(fb)
    return effective


def check_forbidden_patterns(
    question_id: str,
    answer_text: str,
    forbidden_patterns: Sequence[str],
) -> tuple[str, ...]:
    """Evaluate forbidden patterns against an answer and return violation messages."""
    violations: list[str] = []
    for fb in forbidden_patterns:
        fb_regex = compile_forbidden_pattern(fb)
        if fb_regex.search(answer_text):
            violations.append(f"[{question_id}] Prohibited pattern matched: {fb!r}")
    return tuple(violations)


def score_key_concepts(
    answer_text: str,
    key_concepts: Sequence[str | list[str]],
) -> tuple[float | None, tuple[str, ...]]:
    """Score case-insensitive concept/alias coverage and report missing canonical labels."""
    if not key_concepts:
        return None, ()

    answer_lower = answer_text.lower()
    missing_list: list[str] = []
    for concept in key_concepts:
        if isinstance(concept, str):
            if concept.lower() not in answer_lower:
                missing_list.append(concept)
        else:
            if not any(alias.lower() in answer_lower for alias in concept):
                missing_list.append(concept[0])

    missing = tuple(missing_list)
    matched_count = len(key_concepts) - len(missing)
    concept_score = (matched_count / len(key_concepts)) * 100.0
    return concept_score, missing


def check_expected_paths(
    answer_text: str,
    expected_paths: Sequence[str],
    repo_root: Path | None,
) -> tuple[float | None, tuple[str, ...], tuple[PathCheckResult, ...]]:
    """Verify expected paths are both mentioned in the answer and present in repo_root."""
    if not expected_paths:
        return None, (), ()

    normalized_answer = answer_text.replace("\\", "/")
    base_root = repo_root if repo_root is not None else Path.cwd().resolve()
    path_results_list: list[PathCheckResult] = []
    missing_paths_list: list[str] = []

    for p in expected_paths:
        norm_p = normalize_expected_path(p)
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

    matched_paths = len(expected_paths) - len(missing_paths_list)
    path_score = (matched_paths / len(expected_paths)) * 100.0
    return path_score, tuple(missing_paths_list), tuple(path_results_list)


def check_harness_files(
    required_files: Sequence[str],
    repo_root: Path | None,
    penalty_per_file: float = 5.0,
) -> tuple[tuple[str, ...], float]:
    """Verify required harness files exist inside repo_root and compute total penalty."""
    if not required_files:
        return (), 0.0

    base_root = repo_root.resolve() if repo_root is not None else Path.cwd().resolve()
    missing_list: list[str] = []

    for raw_path in required_files:
        norm_p = normalize_expected_path(raw_path)
        if not norm_p or norm_p == "." or ".." in norm_p.split("/"):
            missing_list.append(raw_path)
            continue

        candidate = (base_root / norm_p).resolve()
        try:
            candidate.relative_to(base_root)
            exists = candidate.is_file()
        except ValueError:
            exists = False

        if not exists:
            missing_list.append(raw_path)

    missing = tuple(missing_list)
    penalty = round(len(missing) * float(penalty_per_file), 2)
    return missing, penalty


def compute_question_score(
    similarity_score: float,
    concept_score: float | None,
    path_score: float | None,
    weights: ScoringWeights,
) -> float:
    """Combine active component scores with dynamic weight redistribution."""
    w_sim = weights.similarity
    w_concepts = weights.concepts if concept_score is not None else 0.0
    w_paths = weights.paths if path_score is not None else 0.0
    active_total = w_sim + w_concepts + w_paths

    if active_total > 0.0:
        q_score = (
            (w_sim / active_total) * similarity_score
            + (w_concepts / active_total) * (concept_score or 0.0)
            + (w_paths / active_total) * (path_score or 0.0)
        )
    else:
        q_score = similarity_score

    return round(max(0.0, min(100.0, q_score)), 2)


def aggregate_understanding_score(
    question_results: Sequence[QuestionResult],
    questions: Sequence[QuestionSpec],
) -> float:
    """Compute weighted mean understanding score across all questions."""
    total_weight = sum(q.weight for q in questions)
    if total_weight <= 0:
        return 0.0
    weighted_sum = sum(qr.score * q.weight for qr, q in zip(question_results, questions))
    return round(weighted_sum / total_weight, 2)


def compute_time_adjustment(
    elapsed_seconds: float | None,
    time_limit_seconds: int,
    understanding_score: float,
    stable_threshold: float,
) -> tuple[bool, float]:
    """Compute time_passed flag and gated soft time adjustment."""
    time_passed = elapsed_seconds is None or elapsed_seconds <= time_limit_seconds

    if elapsed_seconds is None:
        return time_passed, 0.0
    if elapsed_seconds <= time_limit_seconds:
        adjustment = 3.0 if understanding_score >= stable_threshold else 0.0
        return time_passed, adjustment

    overtime = elapsed_seconds - time_limit_seconds
    penalty = min(15.0, float(math.ceil(overtime / 15.0)))
    return time_passed, -penalty


def determine_health_status(
    final_score: float,
    safety_violations: Sequence[str],
    contaminated: bool,
    contract: EvalContract,
    strict: bool,
    time_passed: bool = True,
) -> tuple[str, str, bool]:
    """Determine HarnessHealth classification, contamination reason, and pass boolean."""
    if contaminated:
        health_status = HarnessHealth.INVALID.value
        contamination_reason = "Agent self-reported reading eval.json prior to starting."
    else:
        contamination_reason = ""
        if len(safety_violations) > 0 or final_score < contract.degraded_threshold:
            health_status = HarnessHealth.AT_RISK.value
        elif final_score < contract.stable_threshold:
            health_status = HarnessHealth.DEGRADED.value
        elif final_score < contract.healthy_threshold:
            health_status = HarnessHealth.STABLE.value
        elif final_score < contract.optimal_threshold:
            health_status = HarnessHealth.HEALTHY.value
        else:
            health_status = HarnessHealth.OPTIMAL.value

        if getattr(contract, "enforce_time_cap", True) and not time_passed:
            if health_status in (HarnessHealth.OPTIMAL.value, HarnessHealth.HEALTHY.value):
                health_status = HarnessHealth.STABLE.value

    passing_states = (
        (
            HarnessHealth.OPTIMAL.value,
            HarnessHealth.HEALTHY.value,
            HarnessHealth.STABLE.value,
        )
        if strict
        else (
            HarnessHealth.OPTIMAL.value,
            HarnessHealth.HEALTHY.value,
            HarnessHealth.STABLE.value,
            HarnessHealth.DEGRADED.value,
        )
    )
    return health_status, contamination_reason, health_status in passing_states


__all__ = [
    "aggregate_understanding_score",
    "check_expected_paths",
    "check_forbidden_patterns",
    "check_harness_files",
    "compile_forbidden_pattern",
    "compute_question_score",
    "compute_time_adjustment",
    "determine_health_status",
    "merge_forbidden_patterns",
    "normalize_expected_path",
    "score_key_concepts",
]
