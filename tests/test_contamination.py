"""Unit tests for core.contamination detection heuristics."""

from __future__ import annotations

from agent_cold_start.core.contamination import detect_suspected_contamination
from agent_cold_start.models import QuestionResult, QuestionSpec


def _make_qr(qid: str, similarity_score: float) -> QuestionResult:
    return QuestionResult(
        question_id=qid,
        category="general",
        score=similarity_score,
        weight=1.0,
        word_count=15,
        max_words=60,
        word_count_warning=False,
        similarity_score=similarity_score,
        concept_score=None,
        path_score=None,
        missing_concepts=(),
        missing_paths=(),
        safety_violations=(),
    )


def test_contamination_ignores_short_expected_answers() -> None:
    questions = [
        QuestionSpec(id=f"q{i}", category="general", question=f"Q{i}?", expected_answer="Short factual answer.")
        for i in range(1, 4)
    ]
    results = [_make_qr(f"q{i}", 100.0) for i in range(1, 4)]
    answers_map = {q.id: q.expected_answer for q in questions}
    assert detect_suspected_contamination(questions, results, answers_map) is False


def test_contamination_flags_verbatim_long_answers_only() -> None:
    questions = [
        QuestionSpec(
            id=f"q{i}",
            category="architecture",
            question=f"Q{i}?",
            expected_answer=(
                f"Module {i} implements deterministic in-memory evaluation using yeny without "
                "writing transient files to disk."
            ),
        )
        for i in range(1, 5)
    ]

    # Paraphrased answers -> not flagged
    paraphrased_results = [_make_qr(f"q{i}", 96.0) for i in range(1, 5)]
    paraphrased_map = {
        f"q{i}": f"In RAM, component {i} scores submissions cleanly via pure-Python search."
        for i in range(1, 5)
    }
    assert detect_suspected_contamination(questions, paraphrased_results, paraphrased_map) is False

    # 3 verbatim out of 4 (>= max(3, ceil(0.5 * 4)) = 3) -> flagged
    verbatim_results = [_make_qr(f"q{i}", 98.0) for i in range(1, 5)]
    verbatim_map = {
        q.id: (q.expected_answer if idx < 3 else "Honest paraphrased summary.")
        for idx, q in enumerate(questions)
    }
    assert detect_suspected_contamination(questions, verbatim_results, verbatim_map) is True
