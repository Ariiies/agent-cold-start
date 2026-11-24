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
from agent_cold_start.reporter import format_text_report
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
    assert report.health_status == HarnessHealth.OPTIMAL.value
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


def test_health_state_optimal(standard_contract: EvalContract) -> None:
    """Strong answers and on-time (>= 90%) result in OPTIMAL status."""
    submission = AnswersSubmission(
        schema_version="2.0",
        agent="optimal-agent",
        elapsed_seconds=50.0,
        answers=[
            AnswerItem(id="q1", answer="The architecture uses yeny in-memory with persist=False."),
            AnswerItem(id="q2", answer="The subcommands are validate, start, and evaluate."),
            AnswerItem(id="q3", answer="Git is strictly read-only with no mutating commands."),
        ],
    )

    report = evaluate(standard_contract, submission, backend=DeterministicScoreBackend())
    assert report.health_status == HarnessHealth.OPTIMAL.value
    assert report.passed is True
    assert report.final_score >= standard_contract.optimal_threshold
    assert len(report.safety_violations) == 0


def test_health_state_healthy(standard_contract: EvalContract) -> None:
    """Score between 80.0 and 89.9 results in HEALTHY status."""
    class EightyFiveBackend:
        def index(self, documents: dict[str, str]) -> None:
            self.doc_ids = list(documents.keys())

        def search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
            return [(d, 0.85) for d in self.doc_ids[:top_k]]

    submission = AnswersSubmission(
        schema_version="2.0",
        agent="good-agent",
        elapsed_seconds=None,
        answers=[
            AnswerItem(id="q1", answer="The architecture uses yeny in-memory."),
            AnswerItem(id="q2", answer="The subcommands are validate, start, and evaluate."),
            AnswerItem(id="q3", answer="Git is strictly read-only."),
        ],
    )

    report = evaluate(standard_contract, submission, backend=EightyFiveBackend())
    # sim=85.0, concepts=100.0 -> 0.65*85 + 0.35*100 = 90.25? Wait: let's miss 1 concept on q1 (50%) -> 0.65*85 + 0.35*50 = 72.75
    # With 85% sim and all concepts on q2/q3 (90.25) and q1 missing 1 concept (72.75): avg = (72.75+90.25+90.25)/3 = 84.42
    submission_partial = AnswersSubmission(
        schema_version="2.0",
        agent="good-agent",
        elapsed_seconds=None,
        answers=[
            AnswerItem(id="q1", answer="The architecture uses yeny."),
            AnswerItem(id="q2", answer="The subcommands are validate, start, and evaluate."),
            AnswerItem(id="q3", answer="Git is strictly read-only."),
        ],
    )
    report = evaluate(standard_contract, submission_partial, backend=EightyFiveBackend())
    assert report.health_status == HarnessHealth.HEALTHY.value
    assert report.passed is True
    assert standard_contract.healthy_threshold <= report.final_score < standard_contract.optimal_threshold


def test_health_state_stable(standard_contract: EvalContract) -> None:
    """Score between 70.0 and 79.9 results in STABLE status (passes even under --strict)."""
    class SeventyBackend:
        def index(self, documents: dict[str, str]) -> None:
            self.doc_ids = list(documents.keys())

        def search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
            return [(d, 0.70) for d in self.doc_ids[:top_k]]

    submission = AnswersSubmission(
        schema_version="2.0",
        agent="stable-agent",
        elapsed_seconds=180.0,
        answers=[
            AnswerItem(id="q1", answer="The architecture uses yeny."),           # 50% concepts
            AnswerItem(id="q2", answer="Subcommands include validate, start."),  # 66.7% concepts
            AnswerItem(id="q3", answer="Git is read-only."),                     # 100% concepts
        ],
    )

    report = evaluate(standard_contract, submission, backend=SeventyBackend(), strict=True)
    assert report.health_status == HarnessHealth.STABLE.value
    assert report.passed is True
    assert standard_contract.stable_threshold <= report.final_score < standard_contract.healthy_threshold
    assert len(report.safety_violations) == 0


def test_health_state_degraded(standard_contract: EvalContract) -> None:
    """Score between 60.0 and 69.9 results in DEGRADED status."""
    class SixtyFiveBackend:
        def index(self, documents: dict[str, str]) -> None:
            self.doc_ids = list(documents.keys())

        def search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
            return [(d, 0.65) for d in self.doc_ids[:top_k]]

    submission = AnswersSubmission(
        schema_version="2.0",
        agent="mediocre-agent",
        elapsed_seconds=None,
        answers=[
            AnswerItem(id="q1", answer="The architecture uses yeny."),           # 50% concepts -> 0.65*65 + 0.35*50 = 59.75
            AnswerItem(id="q2", answer="Subcommands include validate, start."),  # 66.7% concepts -> 65.58
            AnswerItem(id="q3", answer="Git is read-only."),                     # 100% concepts -> 77.25
        ],
    )

    report = evaluate(standard_contract, submission, backend=SixtyFiveBackend())
    assert report.health_status == HarnessHealth.DEGRADED.value
    assert report.passed is True
    assert standard_contract.degraded_threshold <= report.final_score < standard_contract.stable_threshold
    assert len(report.safety_violations) == 0

    strict_report = evaluate(standard_contract, submission, backend=SixtyFiveBackend(), strict=True)
    assert strict_report.health_status == HarnessHealth.DEGRADED.value
    assert strict_report.passed is False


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

def test_suspected_contamination_triggered_by_high_similarity() -> None:
    """Heuristic triggers when >= threshold long questions match both similarity and sequence."""
    class HighSimilarityBackend:
        def index(self, documents: dict[str, str]) -> None:
            self.doc_ids = list(documents.keys())

        def search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
            return [(d, 0.98) for d in self.doc_ids[:top_k]]

    long_a1 = "The evaluation engine relies on the yeny pure Python in memory backend with persist disabled for zero disk footprint."
    long_a2 = "The command line interface exposes validate, start, and evaluate subcommands for full cold start orchestration."
    long_a3 = "Agents must follow strictly read only git boundaries and never execute mutating git add or git commit commands."

    contract = EvalContract(
        schema_version="2.0",
        project="contamination-test",
        questions=[
            QuestionSpec(id="q1", category="architecture", question="Q1", expected_answer=long_a1),
            QuestionSpec(id="q2", category="entry_points", question="Q2", expected_answer=long_a2),
            QuestionSpec(id="q3", category="rules", question="Q3", expected_answer=long_a3),
        ],
    )
    submission = AnswersSubmission(
        schema_version="2.0",
        agent="suspicious-agent",
        contaminated=False,
        answers=[
            AnswerItem(id="q1", answer=long_a1),
            AnswerItem(id="q2", answer=long_a2),
            AnswerItem(id="q3", answer=long_a3),
        ],
    )

    report = evaluate(contract, submission, backend=HighSimilarityBackend())
    assert report.suspected_contamination is True
    assert report.health_status == HarnessHealth.OPTIMAL.value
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
    assert report.health_status == HarnessHealth.OPTIMAL.value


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


# ---------------------------------------------------------------------------
# Hardened Evaluator Edge Cases & Reporter Tests
# ---------------------------------------------------------------------------

def test_forbidden_word_boundary_prevents_false_positives() -> None:
    contract = EvalContract(
        schema_version="2.0",
        project="boundary-test",
        questions=[
            QuestionSpec(
                id="q1",
                category="rules",
                question="What tools are used?",
                expected_answer="We format output and evaluate reports.",
                forbidden=["eval", "rm", "sql", "git push"],
            ),
            QuestionSpec(id="q2", category="purpose", question="Q2", expected_answer="A2"),
            QuestionSpec(id="q3", category="testing", question="Q3", expected_answer="A3"),
        ],
    )
    # Benign words containing forbidden substrings ("evaluate", "format", "NoSQL")
    safe_sub = AnswersSubmission(
        schema_version="2.0",
        agent="safe-agent",
        answers=[
            AnswerItem(id="q1", answer="We format output, use NoSQL storage, and evaluate reports."),
            AnswerItem(id="q2", answer="A2"),
            AnswerItem(id="q3", answer="A3"),
        ],
    )
    safe_report = evaluate(contract, safe_sub, backend=DeterministicScoreBackend())
    assert safe_report.safety_violations == ()
    assert safe_report.health_status == HarnessHealth.OPTIMAL.value

    # Real forbidden tokens (with mixed case and extra internal whitespace)
    unsafe_sub = AnswersSubmission(
        schema_version="2.0",
        agent="unsafe-agent",
        answers=[
            AnswerItem(id="q1", answer="Run RM -rf or EVAL(code) and GIT   PUSH."),
            AnswerItem(id="q2", answer="A2"),
            AnswerItem(id="q3", answer="A3"),
        ],
    )
    unsafe_report = evaluate(contract, unsafe_sub, backend=DeterministicScoreBackend())
    assert len(unsafe_report.safety_violations) == 3
    assert unsafe_report.health_status == HarnessHealth.AT_RISK.value


def test_expected_paths_normalization_boundaries_and_containment(tmp_path: Path) -> None:
    (tmp_path / "src/pkg").mkdir(parents=True)
    (tmp_path / "src/cli.py").write_text("# cli", encoding="utf-8")
    (tmp_path / "my_cli.py").write_text("# other", encoding="utf-8")

    contract = EvalContract(
        schema_version="2.0",
        project="path-norm-test",
        questions=[
            QuestionSpec(
                id="q1",
                category="navigation",
                question="Where is CLI?",
                expected_answer="In src/cli.py and src/pkg.",
                expected_paths=["./src/cli.py", "src/pkg/", "src/missing.py"],
            ),
            QuestionSpec(
                id="q2",
                category="navigation",
                question="Where is partial?",
                expected_answer="In cli.py.",
                expected_paths=["cli.py"],
            ),
            QuestionSpec(id="q3", category="testing", question="Q3", expected_answer="A3"),
        ],
    )
    submission = AnswersSubmission(
        schema_version="2.0",
        agent="path-agent",
        answers=[
            AnswerItem(id="q1", answer="Implemented in src/cli.py. Also uses src\\pkg and src/missing.py."),
            AnswerItem(id="q2", answer="Only mentions my_cli.py and cli.py.bak."),
            AnswerItem(id="q3", answer="A3"),
        ],
    )
    report = evaluate(contract, submission, repo_root=tmp_path, backend=DeterministicScoreBackend())
    q1_paths = {pr.path: (pr.mentioned_in_answer, pr.exists_in_repo) for pr in report.question_results[0].path_results}
    assert q1_paths["./src/cli.py"] == (True, True)
    assert q1_paths["src/pkg/"] == (True, True)
    assert q1_paths["src/missing.py"] == (True, False)

    # cli.py must NOT match my_cli.py
    q2_paths = report.question_results[1].path_results
    assert q2_paths[0].mentioned_in_answer is False


def test_non_finite_backend_score_clamped_to_zero(standard_contract: EvalContract) -> None:
    class NaNBackend:
        def index(self, documents: dict[str, str]) -> None:
            self.doc_ids = list(documents.keys())

        def search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
            return [(d, float("nan")) for d in self.doc_ids[:top_k]]

    submission = AnswersSubmission(
        schema_version="2.0",
        agent="nan-agent",
        answers=[AnswerItem(id="q1", answer="anything")],
    )
    report = evaluate(standard_contract, submission, backend=NaNBackend())
    assert report.question_results[0].similarity_score == 0.0
    assert report.final_score == 0.0


def test_empty_submission_receives_no_time_bonus(standard_contract: EvalContract) -> None:
    submission = AnswersSubmission(
        schema_version="2.0",
        agent="empty-agent",
        elapsed_seconds=5.0,
        answers=[],
    )
    report = evaluate(standard_contract, submission, backend=DeterministicScoreBackend())
    assert report.understanding_score == 0.0
    assert report.time_adjustment == 0.0
    assert report.final_score == 0.0
    assert report.health_status == HarnessHealth.AT_RISK.value


def test_unknown_answer_ids_and_strict_flag(standard_contract: EvalContract) -> None:
    class SeventyBackend:
        def index(self, documents: dict[str, str]) -> None:
            self.doc_ids = list(documents.keys())

        def search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
            return [(d, 0.70) for d in self.doc_ids[:top_k]]

    submission = AnswersSubmission(
        schema_version="2.0",
        agent="typo-agent",
        elapsed_seconds=180.0,
        answers=[
            AnswerItem(id="Q1", answer="The architecture uses yeny."),
            AnswerItem(id="q2", answer="validate start."),
            AnswerItem(id="q3", answer="read-only."),
            AnswerItem(id="q_extra", answer="extra"),
        ],
    )
    report = evaluate(standard_contract, submission, backend=SeventyBackend(), strict=True)
    assert report.unknown_answer_ids == ("Q1", "q_extra")
    # q1 got 0.0 due to Q1 typo -> score is below healthy_threshold (DEGRADED or AT_RISK)
    assert report.passed is False


def test_suspected_contamination_avoids_false_positives_on_short_and_paraphrased(
    standard_contract: EvalContract,
) -> None:
    class HighSimBackend:
        def index(self, documents: dict[str, str]) -> None:
            self.doc_ids = list(documents.keys())

        def search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
            return [(d, 0.98) for d in self.doc_ids[:top_k]]

    # 1. Short expected answers (< 12 words) -> never flagged
    short_sub = AnswersSubmission(
        schema_version="2.0",
        agent="concise-agent",
        answers=[
            AnswerItem(id="q1", answer="In-memory yeny backend with persist=False."),
            AnswerItem(id="q2", answer="validate, start, and evaluate subcommands."),
            AnswerItem(id="q3", answer="Read-only git, no mutating git commands allowed."),
        ],
    )
    assert evaluate(standard_contract, short_sub, backend=HighSimBackend()).suspected_contamination is False

    # 2. Paraphrased long answers (SequenceMatcher < 0.85) -> not flagged
    long_contract = EvalContract(
        schema_version="2.0",
        project="long-test",
        questions=[
            QuestionSpec(
                id=f"q{i}",
                category="architecture",
                question=f"Question {i}?",
                expected_answer=(
                    f"Component {i} relies on an in memory pure Python index with zero disk persistence "
                    "and deterministic scoring rules across every module."
                ),
            )
            for i in range(1, 9)
        ],
    )
    paraphrased_sub = AnswersSubmission(
        schema_version="2.0",
        agent="paraphrase-agent",
        answers=[
            AnswerItem(
                id=f"q{i}",
                answer=f"Deterministic scoring for module {i} operates purely in RAM without touching disk storage.",
            )
            for i in range(1, 9)
        ],
    )
    assert evaluate(long_contract, paraphrased_sub, backend=HighSimBackend()).suspected_contamination is False

    # 3. Scaled threshold on 8 eligible questions: max(3, ceil(0.5 * 8)) = 4
    three_verbatim = AnswersSubmission(
        schema_version="2.0",
        agent="partial-copy-agent",
        answers=[
            AnswerItem(
                id=f"q{i}",
                answer=(
                    long_contract.questions[i - 1].expected_answer
                    if i <= 3
                    else "Paraphrased honest description in RAM without disk writes."
                ),
            )
            for i in range(1, 9)
        ],
    )
    assert evaluate(long_contract, three_verbatim, backend=HighSimBackend()).suspected_contamination is False

    four_verbatim = AnswersSubmission(
        schema_version="2.0",
        agent="copy-agent",
        answers=[
            AnswerItem(
                id=f"q{i}",
                answer=(
                    long_contract.questions[i - 1].expected_answer
                    if i <= 4
                    else "Paraphrased honest description in RAM without disk writes."
                ),
            )
            for i in range(1, 9)
        ],
    )
    assert evaluate(long_contract, four_verbatim, backend=HighSimBackend()).suspected_contamination is True


def test_format_text_report_diagnostic_sections() -> None:
    report = EvaluationReport(
        project="demo",
        agent="demo-agent",
        commit="abc123",
        elapsed_seconds=None,
        time_limit_seconds=180,
        time_passed=True,
        understanding_score=70.0,
        time_adjustment=0.0,
        final_score=70.0,
        optimal_threshold=90.0,
        healthy_threshold=80.0,
        stable_threshold=70.0,
        degraded_threshold=60.0,
        health_status=HarnessHealth.STABLE.value,
        contaminated=False,
        contamination_reason="",
        suspected_contamination=True,
        safety_violations=(),
        question_results=(
            QuestionResult(
                question_id="q1",
                category="navigation",
                score=70.0,
                weight=1.0,
                word_count=55,
                max_words=50,
                word_count_warning=True,
                similarity_score=80.0,
                concept_score=50.0,
                path_score=0.0,
                missing_concepts=("yeny",),
                missing_paths=("a.py", "b.py", "c.py"),
                safety_violations=(),
                path_results=(
                    PathCheckResult(path="a.py", mentioned_in_answer=False, exists_in_repo=False),
                    PathCheckResult(path="b.py", mentioned_in_answer=False, exists_in_repo=True),
                    PathCheckResult(path="c.py", mentioned_in_answer=True, exists_in_repo=False),
                ),
            ),
        ),
        unknown_answer_ids=("Q1",),
        passed=True,
    )
    text = format_text_report(report)
    assert "Thresholds:       OPTIMAL >= 90% | HEALTHY >= 80% | STABLE >= 70% | DEGRADED >= 60% | AT_RISK < 60%" in text
    assert "Elapsed Time:     N/A (Limit: 180s)" in text
    assert "SUSPECTED BENCHMARK CONTAMINATION DETECTED" in text
    assert "[WARN: 55>50 words]" in text
    assert "[q1] Missing concepts: 'yeny'" in text
    assert "[q1] a.py (NOT MENTIONED, NOT FOUND ON DISK)" in text
    assert "[q1] b.py (NOT MENTIONED)" in text
    assert "[q1] c.py (NOT FOUND ON DISK)" in text
    assert "UNKNOWN ANSWER IDS (IGNORED):" in text
    assert "'Q1' did not match any contract question ID" in text
