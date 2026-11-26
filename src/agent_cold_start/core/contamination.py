"""Suspected benchmark contamination detection heuristics."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import difflib
import math

from agent_cold_start.models.contract import QuestionSpec
from agent_cold_start.models.report import QuestionResult


def detect_suspected_contamination(
    questions: Sequence[QuestionSpec],
    question_results: Sequence[QuestionResult],
    answers_map: Mapping[str, str],
) -> bool:
    """Detect suspicious verbatim overlap between agent answers and expected answers.

    Excludes concise expected answers (< 12 words) and requires sequence overlap
    alongside similarity score to prevent false positives on short factual answers.
    """
    eligible_pairs = [
        (q, qr)
        for q, qr in zip(questions, question_results)
        if len(q.expected_answer.split()) >= 12
    ]
    eligible_count = len(eligible_pairs)
    if eligible_count == 0:
        return False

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
    mean_sim = sum(qr.similarity_score for _, qr in eligible_pairs) / eligible_count
    mean_seq_ratio = sum(seq_ratios) / eligible_count

    return (
        high_sim_count >= high_sim_threshold
        or (eligible_count >= 3 and mean_sim >= 92.0 and mean_seq_ratio >= 0.80)
    )


__all__ = ["detect_suspected_contamination"]
