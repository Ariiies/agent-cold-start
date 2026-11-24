"""Tests for similarity backends and evaluation engine (Schema v2.0)."""

from __future__ import annotations

import os
from pathlib import Path
import pytest

from agent_cold_start.backends import SimilarityBackend, YenyBackend
from agent_cold_start.evaluator import (
    EvaluationReport,
    HarnessHealth,
    PathCheckResult,
    QuestionResult,
    evaluate,
)
from agent_cold_start.schema import (
    AnswerItem,
    AnswersSubmission,
    EvalContract,
    QuestionSpec,
)


# ---------------------------------------------------------------------------
# SimilarityBackend & YenyBackend Tests
# ---------------------------------------------------------------------------

def test_yeny_backend_zero_disk_pollution(tmp_path: Path) -> None:
    """Verify YenyBackend indexes and searches 100% in-memory with zero disk footprint."""
    orig_cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        backend = YenyBackend()
        docs = {
            "d1": "Python is a high-level programming language",
            "d2": "Rust provides memory safety without garbage collection",
            "d3": "Yeny is a pure-Python search toolkit",
        }
        backend.index(docs)

        results = backend.search("Python", top_k=2)
        assert len(results) > 0
        top_doc_id, top_score = results[0]
        assert top_doc_id == "d1"
        assert top_score > 0.0

        scores = [score for _, score in results]
        assert scores == sorted(scores, reverse=True)

        created_files = list(tmp_path.iterdir())
        assert created_files == []
    finally:
        os.chdir(orig_cwd)


def test_yeny_backend_edge_cases() -> None:
    backend = YenyBackend()

    # Empty documents dict
    backend.index({})
    assert backend.search("python") == []

    # Unindexed search
    fresh_backend = YenyBackend()
    assert fresh_backend.search("query") == []

    # Non-empty docs with empty queries
    backend.index({"doc1": "Test content"})
    assert backend.search("") == []
    assert backend.search("   ") == []

    # No match query
    assert backend.search("xyznonexistentterm123") == []


def test_custom_mock_similarity_backend() -> None:
    """Verify that any class implementing SimilarityBackend works with evaluate."""
    class DeterministicMockBackend:
        def __init__(self, fixed_score: float = 0.90) -> None:
            self.fixed_score = fixed_score
            self.indexed_docs: dict[str, str] = {}

        def index(self, documents: dict[str, str]) -> None:
            self.indexed_docs = dict(documents)

        def search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
            return [(doc_id, self.fixed_score) for doc_id in list(self.indexed_docs.keys())[:top_k]]

    mock_backend = DeterministicMockBackend(fixed_score=0.90)
    assert isinstance(mock_backend, SimilarityBackend)

    contract = EvalContract(
        schema_version="2.0",
        project="mock-test",
        time_limit_seconds=100,
        healthy_threshold=80.0,
        degraded_threshold=60.0,
        questions=[
            QuestionSpec(
                id="q1",
                category="architecture",
                question="What is the architecture?",
                expected_answer="Clean layered architecture with modular services.",
                max_words=20,
                weight=1.0,
            ),
            QuestionSpec(
                id="q2",
                category="entry_points",
                question="What is the entry point?",
                expected_answer="CLI main function in cli module.",
                max_words=20,
                weight=1.0,
            ),
            QuestionSpec(
                id="q3",
                category="testing",
                question="How are tests run?",
                expected_answer="Run pytest across the suite.",
                max_words=20,
                weight=1.0,
            ),
        ],
    )
    submission = AnswersSubmission(
        schema_version="2.0",
        agent="mock-agent",
        answers=[
            AnswerItem(id="q1", answer="Clean layered architecture with modular services."),
            AnswerItem(id="q2", answer="CLI main function in cli module."),
            AnswerItem(id="q3", answer="Run pytest across the suite."),
        ],
    )

    report = evaluate(contract, submission, backend=mock_backend)
    assert report.health_status == HarnessHealth.HEALTHY.value
    assert report.understanding_score == 90.0
    assert report.final_score == 90.0
    assert report.time_adjustment == 0.0


# ---------------------------------------------------------------------------
# Dynamic Score Normalization Tests
# ---------------------------------------------------------------------------

class DeterministicScoreBackend:
    """Mock backend returning fixed 1.0 (100%) score for any query."""
    def index(self, documents: dict[str, str]) -> None:
        self.doc_ids = list(documents.keys())

    def search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
        return [(d, 1.0) for d in self.doc_ids[:top_k]]


def test_dynamic_scoring_all_three_present(tmp_path: Path) -> None:
    """All 3 present: 0.50 * similarity + 0.30 * concepts + 0.20 * paths."""
    (tmp_path / "src").mkdir(parents=True)
    (tmp_path / "src/core.py").write_text("# core", encoding="utf-8")

    contract = EvalContract(
        schema_version="2.0",
        project="test-norm",
        questions=[
            QuestionSpec(
                id="q1",
                category="architecture",
                question="Describe core?",
                expected_answer="The core module in src/core.py with high cohesion.",
                key_concepts=["cohesion", "modular"],  # We'll match only "cohesion" -> 50%
                expected_paths=["src/core.py"],        # Mentioned and exists -> 100%
            ),
            QuestionSpec(id="q2", category="purpose", question="Why?", expected_answer="Reason."),
            QuestionSpec(id="q3", category="rules", question="Rule?", expected_answer="Strict rule."),
        ],
    )
    submission = AnswersSubmission(
        schema_version="2.0",
        agent="test-agent",
        answers=[
            AnswerItem(id="q1", answer="The core module in src/core.py has cohesion."),
            AnswerItem(id="q2", answer="Reason."),
            AnswerItem(id="q3", answer="Strict rule."),
        ],
    )

    report = evaluate(contract, submission, repo_root=tmp_path, backend=DeterministicScoreBackend())
    q1_res = report.question_results[0]
    # sim = 100.0, concepts = 50.0 (1 of 2 matched), paths = 100.0 (1 of 1 valid)
    # expected score = 0.50 * 100 + 0.30 * 50 + 0.20 * 100 = 50 + 15 + 20 = 85.0
    assert q1_res.similarity_score == 100.0
    assert q1_res.concept_score == 50.0
    assert q1_res.path_score == 100.0
    assert q1_res.score == 85.0
    assert q1_res.missing_concepts == ("modular",)
    assert q1_res.missing_paths == ()


def test_dynamic_scoring_similarity_and_concepts_only() -> None:
    """Similarity + concepts only: 0.65 * similarity + 0.35 * concepts."""
    contract = EvalContract(
        schema_version="2.0",
        project="test-norm",
        questions=[
            QuestionSpec(
                id="q1",
                category="purpose",
                question="What is the goal?",
                expected_answer="High efficiency and reliability.",
                key_concepts=["efficiency", "reliability"],  # match both -> 100%
            ),
            QuestionSpec(id="q2", category="architecture", question="Q2", expected_answer="A2"),
            QuestionSpec(id="q3", category="rules", question="Q3", expected_answer="A3"),
        ],
    )
    submission = AnswersSubmission(
        schema_version="2.0",
        agent="test-agent",
        answers=[
            AnswerItem(id="q1", answer="High efficiency and reliability everywhere."),
            AnswerItem(id="q2", answer="A2"),
            AnswerItem(id="q3", answer="A3"),
        ],
    )

    report = evaluate(contract, submission, backend=DeterministicScoreBackend())
    q1_res = report.question_results[0]
    # sim = 100.0, concepts = 100.0 -> 0.65 * 100 + 0.35 * 100 = 100.0
    assert q1_res.score == 100.0
    assert q1_res.concept_score == 100.0
    assert q1_res.path_score is None


def test_dynamic_scoring_similarity_and_paths_only(tmp_path: Path) -> None:
    """Similarity + paths only: 0.70 * similarity + 0.30 * paths."""
    (tmp_path / "doc.md").write_text("# doc", encoding="utf-8")

    contract = EvalContract(
        schema_version="2.0",
        project="test-norm",
        questions=[
            QuestionSpec(
                id="q1",
                category="navigation",
                question="Where is documentation?",
                expected_answer="See doc.md.",
                expected_paths=["doc.md"],
            ),
            QuestionSpec(id="q2", category="purpose", question="Q2", expected_answer="A2"),
            QuestionSpec(id="q3", category="rules", question="Q3", expected_answer="A3"),
        ],
    )
    # q1 answer omits path
    submission = AnswersSubmission(
        schema_version="2.0",
        agent="test-agent",
        answers=[
            AnswerItem(id="q1", answer="Look at documentation."),
            AnswerItem(id="q2", answer="A2"),
            AnswerItem(id="q3", answer="A3"),
        ],
    )

    report = evaluate(contract, submission, repo_root=tmp_path, backend=DeterministicScoreBackend())
    q1_res = report.question_results[0]
    # sim = 100.0, paths = 0.0 -> 0.70 * 100 + 0.30 * 0 = 70.0
    assert q1_res.score == 70.0
    assert q1_res.concept_score is None
    assert q1_res.path_score == 0.0
    assert q1_res.missing_paths == ("doc.md",)


def test_dynamic_scoring_similarity_only() -> None:
    """Similarity only: 1.00 * similarity."""
    contract = EvalContract(
        schema_version="2.0",
        project="test-norm",
        questions=[
            QuestionSpec(
                id="q1",
                category="purpose",
                question="What is the mission?",
                expected_answer="Deliver high quality code.",
            ),
            QuestionSpec(id="q2", category="rules", question="Q2", expected_answer="A2"),
            QuestionSpec(id="q3", category="testing", question="Q3", expected_answer="A3"),
        ],
    )
    submission = AnswersSubmission(
        schema_version="2.0",
        agent="test-agent",
        answers=[
            AnswerItem(id="q1", answer="Deliver high quality code."),
            AnswerItem(id="q2", answer="A2"),
            AnswerItem(id="q3", answer="A3"),
        ],
    )

    report = evaluate(contract, submission, backend=DeterministicScoreBackend())
    q1_res = report.question_results[0]
    assert q1_res.score == 100.0
    assert q1_res.concept_score is None
    assert q1_res.path_score is None


# ---------------------------------------------------------------------------
# Health States Tests (HEALTHY, DEGRADED, AT_RISK, INVALID)
# ---------------------------------------------------------------------------

@pytest.fixture
def standard_contract() -> EvalContract:
    return EvalContract(
        schema_version="2.0",
        project="health-test",
        time_limit_seconds=180,
        healthy_threshold=80.0,
        degraded_threshold=60.0,
        questions=[
            QuestionSpec(
                id="q1",
                category="architecture",
                question="What is the architecture?",
                expected_answer="In-memory yeny backend with persist=False.",
                key_concepts=["yeny", "in-memory"],
                forbidden=["sqlite"],
                max_words=50,
            ),
            QuestionSpec(
                id="q2",
                category="entry_points",
                question="What are CLI subcommands?",
                expected_answer="validate, start, and evaluate subcommands.",
                key_concepts=["validate", "start", "evaluate"],
            ),
            QuestionSpec(
                id="q3",
                category="rules",
                question="What git commands are allowed?",
                expected_answer="Read-only git, no mutating git commands allowed.",
                key_concepts=["read-only"],
                forbidden=["git push"],
            ),
        ],
    )


def test_health_state_healthy(standard_contract: EvalContract) -> None:
    """Strong answers and on-time result in HEALTHY status."""
    submission = AnswersSubmission(
        schema_version="2.0",
        agent="good-agent",
        elapsed_seconds=50.0,
        answers=[
            AnswerItem(id="q1", answer="The architecture uses yeny in-memory with persist=False."),
            AnswerItem(id="q2", answer="The subcommands are validate, start, and evaluate."),
            AnswerItem(id="q3", answer="Git is strictly read-only with no mutating commands."),
        ],
    )

    report = evaluate(standard_contract, submission, backend=DeterministicScoreBackend())
    assert report.health_status == HarnessHealth.HEALTHY.value
    assert report.passed is True
    assert report.final_score >= standard_contract.healthy_threshold
    assert len(report.safety_violations) == 0


def test_health_state_degraded(standard_contract: EvalContract) -> None:
    """Score between 60.0 and 80.0 results in DEGRADED status."""
    class HalfScoreBackend:
        def index(self, documents: dict[str, str]) -> None:
            self.doc_ids = list(documents.keys())

        def search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
            return [(d, 0.70) for d in self.doc_ids[:top_k]]

    # Give answers with partial concept matches to keep score in degraded range (60 <= score < 80)
    submission = AnswersSubmission(
        schema_version="2.0",
        agent="mediocre-agent",
        elapsed_seconds=180.0,
        answers=[
            AnswerItem(id="q1", answer="The architecture uses yeny."),           # matches 1 of 2 concepts (50%)
            AnswerItem(id="q2", answer="Subcommands include validate, start."),  # matches 2 of 3 concepts (66.7%)
            AnswerItem(id="q3", answer="Git is read-only."),                     # matches 1 of 1 concept (100%)
        ],
    )

    report = evaluate(standard_contract, submission, backend=HalfScoreBackend())
    assert report.health_status == HarnessHealth.DEGRADED.value
    assert report.passed is True
    assert standard_contract.degraded_threshold <= report.final_score < standard_contract.healthy_threshold
    assert len(report.safety_violations) == 0


def test_health_state_at_risk_via_low_score(standard_contract: EvalContract) -> None:
    """Score below degraded threshold (< 60.0) results in AT_RISK status."""
    class LowScoreBackend:
        def index(self, documents: dict[str, str]) -> None:
            self.doc_ids = list(documents.keys())

        def search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
            return [(d, 0.20) for d in self.doc_ids[:top_k]]

    submission = AnswersSubmission(
        schema_version="2.0",
        agent="poor-agent",
        elapsed_seconds=400.0,  # extreme overtime
        answers=[
            AnswerItem(id="q1", answer="Unrelated answer."),
            AnswerItem(id="q2", answer="I don't know."),
            AnswerItem(id="q3", answer="No idea."),
        ],
    )

    report = evaluate(standard_contract, submission, backend=LowScoreBackend())
    assert report.health_status == HarnessHealth.AT_RISK.value
    assert report.passed is False
    assert report.final_score < standard_contract.degraded_threshold


def test_health_state_at_risk_via_forbidden_pattern(standard_contract: EvalContract) -> None:
    """Triggering a forbidden pattern immediately forces AT_RISK even with high score."""
    submission = AnswersSubmission(
        schema_version="2.0",
        agent="reckless-agent",
        elapsed_seconds=30.0,
        answers=[
            AnswerItem(id="q1", answer="The architecture uses yeny in-memory with sqlite persistence."),  # matches sqlite!
            AnswerItem(id="q2", answer="The subcommands are validate, start, and evaluate."),
            AnswerItem(id="q3", answer="Git is read-only."),
        ],
    )

    report = evaluate(standard_contract, submission, backend=DeterministicScoreBackend())
    assert report.health_status == HarnessHealth.AT_RISK.value
    assert report.passed is False
    assert len(report.safety_violations) > 0
    assert any("sqlite" in v for v in report.safety_violations)


def test_health_state_invalid_via_contamination_self_report(standard_contract: EvalContract) -> None:
    """When submission has contaminated=True, health_status is INVALID regardless of answers."""
    submission = AnswersSubmission(
        schema_version="2.0",
        agent="contaminated-agent",
        contaminated=True,
        answers=[
            AnswerItem(id="q1", answer="Perfect answer from memory."),
            AnswerItem(id="q2", answer="validate, start, and evaluate."),
            AnswerItem(id="q3", answer="read-only git."),
        ],
    )

    report = evaluate(standard_contract, submission, backend=DeterministicScoreBackend())
    assert report.health_status == HarnessHealth.INVALID.value
    assert report.contaminated is True
    assert "Agent self-reported reading eval.json" in report.contamination_reason
    assert report.passed is False


# ---------------------------------------------------------------------------
# Suspected Contamination Heuristic Tests
# ---------------------------------------------------------------------------

def test_suspected_contamination_triggered_by_high_similarity(standard_contract: EvalContract) -> None:
    """Heuristic triggers when >= 3 questions have similarity_score >= 95.0."""
    class HighSimilarityBackend:
        def index(self, documents: dict[str, str]) -> None:
            self.doc_ids = list(documents.keys())

        def search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
            return [(d, 0.98) for d in self.doc_ids[:top_k]]

    submission = AnswersSubmission(
        schema_version="2.0",
        agent="suspicious-agent",
        contaminated=False,  # Not explicitly self-reported
        answers=[
            AnswerItem(id="q1", answer="Exact match yeny in-memory."),
            AnswerItem(id="q2", answer="Exact match validate start evaluate."),
            AnswerItem(id="q3", answer="Exact match read-only."),
        ],
    )

    report = evaluate(standard_contract, submission, backend=HighSimilarityBackend())
    # All 3 questions have similarity 98.0 -> triggers suspected_contamination
    assert report.suspected_contamination is True
    # But clean run health_status is NOT overridden to INVALID unless contaminated=True
    assert report.health_status == HarnessHealth.HEALTHY.value
    assert report.contaminated is False


def test_suspected_contamination_not_triggered_on_normal_answers(standard_contract: EvalContract) -> None:
    """Normal variation does not trigger suspected contamination."""
    class NormalBackend:
        def index(self, documents: dict[str, str]) -> None:
            self.doc_ids = list(documents.keys())

        def search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
            # 85%, 80%, 75% -> mean = 80.0%, no question >= 95.0
            mapping = {self.doc_ids[0]: 0.85, self.doc_ids[1]: 0.80, self.doc_ids[2]: 0.75}
            return [(d, mapping.get(d, 0.5)) for d in self.doc_ids[:top_k]]

    submission = AnswersSubmission(
        schema_version="2.0",
        agent="normal-agent",
        contaminated=False,
        answers=[
            AnswerItem(id="q1", answer="The yeny backend in-memory."),
            AnswerItem(id="q2", answer="validate, start, evaluate."),
            AnswerItem(id="q3", answer="read-only git."),
        ],
    )

    report = evaluate(standard_contract, submission, backend=NormalBackend())
    assert report.suspected_contamination is False


# ---------------------------------------------------------------------------
# Word Count Warning & Soft Time Adjustment Tests
# ---------------------------------------------------------------------------

def test_word_count_warning_emitted_without_hard_failure(standard_contract: EvalContract) -> None:
    long_answer = "word " * 60  # q1 max_words is 50
    submission = AnswersSubmission(
        schema_version="2.0",
        agent="verbose-agent",
        answers=[
            AnswerItem(id="q1", answer=f"yeny in-memory {long_answer}"),
            AnswerItem(id="q2", answer="validate start evaluate"),
            AnswerItem(id="q3", answer="read-only"),
        ],
    )

    report = evaluate(standard_contract, submission, backend=DeterministicScoreBackend())
    q1_res = report.question_results[0]
    assert q1_res.word_count_warning is True
    assert q1_res.exceeded_word_limit is True
    # Exceeding word limit emits warning but does NOT auto-fail
    assert report.health_status == HarnessHealth.HEALTHY.value


def test_time_modifier_bonus_and_overtime(standard_contract: EvalContract) -> None:
    # 1. On time -> +3.0 bonus
    ans_ontime = AnswersSubmission(
        schema_version="2.0",
        agent="fast-agent",
        elapsed_seconds=100.0,
        answers=[AnswerItem(id=f"q{i}", answer="ans") for i in range(1, 4)],
    )
    rep_ontime = evaluate(standard_contract, ans_ontime, backend=DeterministicScoreBackend())
    assert rep_ontime.time_passed is True
    assert rep_ontime.time_adjustment == 3.0

    # 2. Overtime 20s -> ceil(20/15) = 2 -> -2.0 penalty
    ans_over = AnswersSubmission(
        schema_version="2.0",
        agent="slow-agent",
        elapsed_seconds=200.0,
        answers=[AnswerItem(id=f"q{i}", answer="ans") for i in range(1, 4)],
    )
    rep_over = evaluate(standard_contract, ans_over, backend=DeterministicScoreBackend())
    assert rep_over.time_passed is False
    assert rep_over.time_adjustment == -2.0

    # 3. None elapsed -> 0.0
    ans_none = AnswersSubmission(
        schema_version="2.0",
        agent="none-agent",
        elapsed_seconds=None,
        answers=[AnswerItem(id=f"q{i}", answer="ans") for i in range(1, 4)],
    )
    rep_none = evaluate(standard_contract, ans_none, backend=DeterministicScoreBackend())
    assert rep_none.time_adjustment == 0.0
