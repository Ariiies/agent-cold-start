"""Tests for text matchers and evaluation engine (Schema v3.0, v2.0 / v2.1)."""

from __future__ import annotations

import os
from pathlib import Path
import pytest

from agent_cold_start.matchers import DefaultMatcher, TextMatcher
from agent_cold_start.core.evaluator import evaluate
from agent_cold_start.core.loader import validate_contract_dict
from agent_cold_start.core.scoring import check_harness_files
from agent_cold_start.formatters import format_json_report, format_text_report
from agent_cold_start.models import (
    AnswerItem,
    AnswersSubmission,
    EvalConfig,
    EvalContract,
    EvaluationReport,
    HarnessChecks,
    HarnessHealth,
    PathCheckResult,
    QuestionResult,
    QuestionSpec,
    ScoringWeights,
    Thresholds,
)


# ---------------------------------------------------------------------------
# TextMatcher & DefaultMatcher Tests
# ---------------------------------------------------------------------------

def test_default_matcher_zero_disk_pollution(tmp_path: Path) -> None:
    """Verify DefaultMatcher fits and scores 100% in-memory with zero disk footprint."""
    orig_cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        matcher = DefaultMatcher()
        docs = {
            "d1": "Python is a high-level programming language",
            "d2": "Rust provides memory safety without garbage collection",
            "d3": "Yeny is a pure-Python search toolkit",
        }
        matcher.fit(docs)

        exact = matcher.score("d1", "Python is a high-level programming language")
        unrelated = matcher.score("d2", "Python programming language")
        assert exact == pytest.approx(1.0)
        assert exact > unrelated

        created_files = list(tmp_path.iterdir())
        assert created_files == []
    finally:
        os.chdir(orig_cwd)


def test_default_matcher_scoring_behaviors_and_edge_cases() -> None:
    matcher = DefaultMatcher()

    # Empty reference docs and unfitted matcher return 0.0
    matcher.fit({})
    assert matcher.score("d1", "python") == 0.0
    assert DefaultMatcher().score("d1", "query") == 0.0

    docs = {
        "q1": "The project uses yeny in-memory with persist=False for zero disk footprint.",
        "q2": "The CLI provides validate, start, and evaluate subcommands.",
        "q3": "Agents follow read-only git boundaries.",
    }
    matcher.fit(docs)

    # Exact match scores ~1.0
    assert matcher.score("q1", docs["q1"]) == pytest.approx(1.0)

    # Empty, whitespace, unknown doc_id, and unrelated candidates score 0.0
    assert matcher.score("q1", "") == 0.0
    assert matcher.score("q1", "   ") == 0.0
    assert matcher.score("unknown", docs["q1"]) == 0.0
    assert matcher.score("q1", "xyznonexistentterm123") == 0.0

    # Verbose accurate answer (reference + extra file paths/context) stays strong due to idf_coverage
    verbose_answer = (
        "In src/agent_cold_start/matchers/default.py, the project uses yeny in-memory "
        "with persist=False for zero disk footprint during evaluation."
    )
    blended_score = matcher.score("q1", verbose_answer)
    pure_cosine_matcher = DefaultMatcher(cosine_weight=1.0)
    pure_cosine_matcher.fit(docs)
    pure_cov_matcher = DefaultMatcher(cosine_weight=0.0)
    pure_cov_matcher.fit(docs)

    assert blended_score >= 0.70
    assert pure_cov_matcher.score("q1", verbose_answer) == pytest.approx(1.0)
    assert blended_score > pure_cosine_matcher.score("q1", verbose_answer)


@pytest.mark.parametrize(
    "bad_weight",
    [-0.1, 1.1, float("nan"), float("inf"), float("-inf"), True, False, "0.65"],
)
def test_default_matcher_rejects_invalid_cosine_weight(bad_weight: object) -> None:
    with pytest.raises(ValueError, match="cosine_weight"):
        DefaultMatcher(cosine_weight=bad_weight)  # type: ignore[arg-type]


def test_custom_mock_text_matcher() -> None:
    """Verify that any class implementing TextMatcher works with evaluate."""
    class DeterministicMockMatcher:
        def __init__(self, fixed_score: float = 0.90) -> None:
            self.fixed_score = fixed_score
            self.reference_docs: dict[str, str] = {}

        def fit(self, reference_docs: dict[str, str]) -> None:
            self.reference_docs = dict(reference_docs)

        def score(self, doc_id: str, candidate: str) -> float:
            return self.fixed_score if doc_id in self.reference_docs else 0.0

    mock_matcher = DeterministicMockMatcher(fixed_score=0.90)
    assert isinstance(mock_matcher, TextMatcher)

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

    report = evaluate(contract, submission, matcher=mock_matcher)
    assert report.health_status == HarnessHealth.OPTIMAL.value
    assert report.understanding_score == 90.0
    assert report.final_score == 90.0
    assert report.time_adjustment == 0.0


# ---------------------------------------------------------------------------
# Dynamic Score Normalization Tests
# ---------------------------------------------------------------------------

class _FixedScoreMatcher:
    """Test double returning a fixed similarity score for fitted reference IDs."""

    def __init__(self, fixed: float) -> None:
        self.fixed = fixed
        self.doc_ids: set[str] = set()

    def fit(self, reference_docs: dict[str, str]) -> None:
        self.doc_ids = set(reference_docs.keys())

    def score(self, doc_id: str, candidate: str) -> float:
        return self.fixed if doc_id in self.doc_ids else 0.0


class DeterministicScoreMatcher(_FixedScoreMatcher):
    """Mock backend returning fixed 1.0 (100%) score for any fitted document."""

    def __init__(self) -> None:
        super().__init__(1.0)


def test_dynamic_scoring_all_three_present(tmp_path: Path) -> None:
    """All 3 present (default weights): 0.50 * concepts + 0.25 * paths + 0.25 * similarity."""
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

    report = evaluate(contract, submission, repo_root=tmp_path, matcher=DeterministicScoreMatcher())
    q1_res = report.question_results[0]
    # sim = 100.0, concepts = 50.0 (1 of 2 matched), paths = 100.0 (1 of 1 valid)
    # expected score = 0.50 * 50 + 0.25 * 100 + 0.25 * 100 = 25 + 25 + 25 = 75.0
    assert q1_res.similarity_score == 100.0
    assert q1_res.concept_score == 50.0
    assert q1_res.path_score == 100.0
    assert q1_res.score == 75.0
    assert q1_res.missing_concepts == ("modular",)
    assert q1_res.missing_paths == ()


def test_dynamic_scoring_similarity_and_concepts_only() -> None:
    """Similarity + concepts only: proportional redistribution (2/3 concepts + 1/3 similarity)."""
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

    report = evaluate(contract, submission, matcher=DeterministicScoreMatcher())
    q1_res = report.question_results[0]
    # sim = 100.0, concepts = 100.0 -> 0.65 * 100 + 0.35 * 100 = 100.0
    assert q1_res.score == 100.0
    assert q1_res.concept_score == 100.0
    assert q1_res.path_score is None


def test_dynamic_scoring_similarity_and_paths_only(tmp_path: Path) -> None:
    """Similarity + paths only: proportional redistribution (0.50 * similarity + 0.50 * paths)."""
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

    report = evaluate(contract, submission, repo_root=tmp_path, matcher=DeterministicScoreMatcher())
    q1_res = report.question_results[0]
    # sim = 100.0, paths = 0.0 -> 0.50 * 100 + 0.50 * 0 = 50.0
    assert q1_res.score == 50.0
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

    report = evaluate(contract, submission, matcher=DeterministicScoreMatcher())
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

    report = evaluate(standard_contract, submission, matcher=DeterministicScoreMatcher())
    assert report.health_status == HarnessHealth.OPTIMAL.value
    assert report.passed is True
    assert report.final_score >= standard_contract.optimal_threshold
    assert len(report.safety_violations) == 0


def test_health_state_healthy(standard_contract: EvalContract) -> None:
    """Score between 80.0 and 89.9 results in HEALTHY status."""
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

    report = evaluate(standard_contract, submission, matcher=_FixedScoreMatcher(0.85))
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
    report = evaluate(standard_contract, submission_partial, matcher=_FixedScoreMatcher(0.85))
    assert report.health_status == HarnessHealth.HEALTHY.value
    assert report.passed is True
    assert standard_contract.healthy_threshold <= report.final_score < standard_contract.optimal_threshold


def test_health_state_stable(standard_contract: EvalContract) -> None:
    """Score between 70.0 and 79.9 results in STABLE status (passes even under --strict)."""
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

    report = evaluate(standard_contract, submission, matcher=_FixedScoreMatcher(0.70), strict=True)
    assert report.health_status == HarnessHealth.STABLE.value
    assert report.passed is True
    assert standard_contract.stable_threshold <= report.final_score < standard_contract.healthy_threshold
    assert len(report.safety_violations) == 0


def test_health_state_degraded(standard_contract: EvalContract) -> None:
    """Score between 60.0 and 69.9 results in DEGRADED status."""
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

    report = evaluate(standard_contract, submission, matcher=_FixedScoreMatcher(0.65))
    assert report.health_status == HarnessHealth.DEGRADED.value
    assert report.passed is True
    assert standard_contract.degraded_threshold <= report.final_score < standard_contract.stable_threshold
    assert len(report.safety_violations) == 0

    strict_report = evaluate(standard_contract, submission, matcher=_FixedScoreMatcher(0.65), strict=True)
    assert strict_report.health_status == HarnessHealth.DEGRADED.value
    assert strict_report.passed is False


def test_health_state_at_risk_via_low_score(standard_contract: EvalContract) -> None:
    """Score below degraded threshold (< 60.0) results in AT_RISK status."""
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

    report = evaluate(standard_contract, submission, matcher=_FixedScoreMatcher(0.20))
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

    report = evaluate(standard_contract, submission, matcher=DeterministicScoreMatcher())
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

    report = evaluate(standard_contract, submission, matcher=DeterministicScoreMatcher())
    assert report.health_status == HarnessHealth.INVALID.value
    assert report.contaminated is True
    assert "Agent self-reported reading eval.json" in report.contamination_reason
    assert report.passed is False


# ---------------------------------------------------------------------------
# Suspected Contamination Heuristic Tests
# ---------------------------------------------------------------------------

def test_suspected_contamination_triggered_by_high_similarity() -> None:
    """Heuristic triggers when >= threshold long questions match both similarity and sequence."""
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

    report = evaluate(contract, submission, matcher=_FixedScoreMatcher(0.98))
    assert report.suspected_contamination is True
    assert report.health_status == HarnessHealth.OPTIMAL.value
    assert report.contaminated is False


def test_suspected_contamination_not_triggered_on_normal_answers(standard_contract: EvalContract) -> None:
    """Normal variation does not trigger suspected contamination."""
    class NormalMatcher:
        def fit(self, reference_docs: dict[str, str]) -> None:
            self.doc_ids = list(reference_docs.keys())

        def score(self, doc_id: str, candidate: str) -> float:
            # 85%, 80%, 75% -> mean = 80.0%, no question >= 95.0
            mapping = {self.doc_ids[0]: 0.85, self.doc_ids[1]: 0.80, self.doc_ids[2]: 0.75}
            return mapping.get(doc_id, 0.5)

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

    report = evaluate(standard_contract, submission, matcher=NormalMatcher())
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

    report = evaluate(standard_contract, submission, matcher=DeterministicScoreMatcher())
    q1_res = report.question_results[0]
    assert q1_res.word_count_warning is True
    assert q1_res.exceeded_word_limit is True
    # Exceeding word limit emits warning but does NOT auto-fail
    assert report.health_status == HarnessHealth.OPTIMAL.value


def test_time_modifier_bonus_and_overtime(standard_contract: EvalContract) -> None:
    # 1. On time with understanding >= stable_threshold -> +3.0 bonus
    ans_ontime = AnswersSubmission(
        schema_version="2.0",
        agent="fast-agent",
        elapsed_seconds=100.0,
        answers=[
            AnswerItem(id="q1", answer="yeny in-memory"),
            AnswerItem(id="q2", answer="validate start evaluate"),
            AnswerItem(id="q3", answer="read-only"),
        ],
    )
    rep_ontime = evaluate(standard_contract, ans_ontime, matcher=DeterministicScoreMatcher())
    assert rep_ontime.understanding_score >= standard_contract.stable_threshold
    assert rep_ontime.time_passed is True
    assert rep_ontime.time_adjustment == 3.0

    # 2. Overtime 20s -> ceil(20/15) = 2 -> -2.0 penalty
    ans_over = AnswersSubmission(
        schema_version="2.0",
        agent="slow-agent",
        elapsed_seconds=200.0,
        answers=[AnswerItem(id=f"q{i}", answer="ans") for i in range(1, 4)],
    )
    rep_over = evaluate(standard_contract, ans_over, matcher=DeterministicScoreMatcher())
    assert rep_over.time_passed is False
    assert rep_over.time_adjustment == -2.0

    # 3. None elapsed -> 0.0
    ans_none = AnswersSubmission(
        schema_version="2.0",
        agent="none-agent",
        elapsed_seconds=None,
        answers=[AnswerItem(id=f"q{i}", answer="ans") for i in range(1, 4)],
    )
    rep_none = evaluate(standard_contract, ans_none, matcher=DeterministicScoreMatcher())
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
    safe_report = evaluate(contract, safe_sub, matcher=DeterministicScoreMatcher())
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
    unsafe_report = evaluate(contract, unsafe_sub, matcher=DeterministicScoreMatcher())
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
    report = evaluate(contract, submission, repo_root=tmp_path, matcher=DeterministicScoreMatcher())
    q1_paths = {pr.path: (pr.mentioned_in_answer, pr.exists_in_repo) for pr in report.question_results[0].path_results}
    assert q1_paths["./src/cli.py"] == (True, True)
    assert q1_paths["src/pkg/"] == (True, True)
    assert q1_paths["src/missing.py"] == (True, False)

    # cli.py must NOT match my_cli.py
    q2_paths = report.question_results[1].path_results
    assert q2_paths[0].mentioned_in_answer is False


def test_non_finite_matcher_score_clamped_to_zero(standard_contract: EvalContract) -> None:
    submission = AnswersSubmission(
        schema_version="2.0",
        agent="nan-agent",
        answers=[AnswerItem(id="q1", answer="anything")],
    )
    report = evaluate(standard_contract, submission, matcher=_FixedScoreMatcher(float("nan")))
    assert report.question_results[0].similarity_score == 0.0
    assert report.final_score == 0.0


def test_empty_submission_receives_no_time_bonus(standard_contract: EvalContract) -> None:
    submission = AnswersSubmission(
        schema_version="2.0",
        agent="empty-agent",
        elapsed_seconds=5.0,
        answers=[],
    )
    report = evaluate(standard_contract, submission, matcher=DeterministicScoreMatcher())
    assert report.understanding_score == 0.0
    assert report.time_adjustment == 0.0
    assert report.final_score == 0.0
    assert report.health_status == HarnessHealth.AT_RISK.value


def test_unknown_answer_ids_and_strict_flag(standard_contract: EvalContract) -> None:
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
    report = evaluate(standard_contract, submission, matcher=_FixedScoreMatcher(0.70), strict=True)
    assert report.unknown_answer_ids == ("Q1", "q_extra")
    # q1 got 0.0 due to Q1 typo -> score is below healthy_threshold (DEGRADED or AT_RISK)
    assert report.passed is False


def test_suspected_contamination_avoids_false_positives_on_short_and_paraphrased(
    standard_contract: EvalContract,
) -> None:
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
    assert evaluate(standard_contract, short_sub, matcher=_FixedScoreMatcher(0.98)).suspected_contamination is False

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
    assert evaluate(long_contract, paraphrased_sub, matcher=_FixedScoreMatcher(0.98)).suspected_contamination is False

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
    assert evaluate(long_contract, three_verbatim, matcher=_FixedScoreMatcher(0.98)).suspected_contamination is False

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
    assert evaluate(long_contract, four_verbatim, matcher=_FixedScoreMatcher(0.98)).suspected_contamination is True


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


# ---------------------------------------------------------------------------
# Schema v2.1 Scoring Engine Tests
# ---------------------------------------------------------------------------

def test_key_concepts_alias_matching_and_canonical_gap_reporting() -> None:
    contract = EvalContract(
        schema_version="2.1",
        project="alias-test",
        questions=[
            QuestionSpec(
                id="q1",
                category="architecture",
                question="Describe search backend?",
                expected_answer="In-memory yeny search backend with no persistence.",
                key_concepts=[
                    "yeny",
                    ["in-memory", "in memory", "RAM"],
                    ["persist=False", "no persistence", "zero disk"],
                ],
            ),
            QuestionSpec(id="q2", category="purpose", question="Q2", expected_answer="A2"),
            QuestionSpec(id="q3", category="rules", question="Q3", expected_answer="A3"),
        ],
    )

    # Match via non-canonical aliases ("RAM" and "Zero Disk") case-insensitively
    matched_sub = AnswersSubmission(
        schema_version="2.1",
        agent="alias-agent",
        answers=[
            AnswerItem(id="q1", answer="It uses yeny in RAM with Zero Disk footprint."),
            AnswerItem(id="q2", answer="A2"),
            AnswerItem(id="q3", answer="A3"),
        ],
    )
    matched_report = evaluate(contract, matched_sub, matcher=DeterministicScoreMatcher())
    assert matched_report.question_results[0].concept_score == 100.0
    assert matched_report.question_results[0].missing_concepts == ()

    # Missing alias groups must report the first alias as canonical label
    missing_sub = AnswersSubmission(
        schema_version="2.1",
        agent="partial-agent",
        answers=[
            AnswerItem(id="q1", answer="It uses yeny."),
            AnswerItem(id="q2", answer="A2"),
            AnswerItem(id="q3", answer="A3"),
        ],
    )
    missing_report = evaluate(contract, missing_sub, matcher=DeterministicScoreMatcher())
    q1_res = missing_report.question_results[0]
    assert q1_res.concept_score == pytest.approx(33.33)
    assert q1_res.missing_concepts == ("in-memory", "persist=False")
    text = format_text_report(missing_report)
    assert "[q1] Missing concepts: 'in-memory', 'persist=False'" in text


def test_custom_scoring_weights_and_dynamic_redistribution(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir(parents=True)
    (tmp_path / "src/app.py").write_text("# app", encoding="utf-8")

    # 1. Default weights with empty expected_paths -> 2/3 concepts + 1/3 similarity
    default_contract = EvalContract(
        schema_version="2.1",
        project="redist-default",
        questions=[
            QuestionSpec(
                id="q1",
                category="purpose",
                question="Q1?",
                expected_answer="Alpha and beta.",
                key_concepts=["alpha", "beta"],  # match 1 of 2 -> 50%
                expected_paths=[],
            ),
            QuestionSpec(id="q2", category="rules", question="Q2?", expected_answer="A2"),
            QuestionSpec(id="q3", category="testing", question="Q3?", expected_answer="A3"),
        ],
    )
    sub = AnswersSubmission(
        schema_version="2.1",
        agent="redist-agent",
        answers=[
            AnswerItem(id="q1", answer="Alpha only."),
            AnswerItem(id="q2", answer="A2"),
            AnswerItem(id="q3", answer="A3"),
        ],
    )
    default_report = evaluate(default_contract, sub, matcher=DeterministicScoreMatcher())
    # (0.50/0.75)*50 + (0.25/0.75)*100 = 33.333... + 33.333... = 66.67
    assert default_report.question_results[0].score == 66.67

    # 2. Custom scoring_weights (0.60 / 0.20 / 0.20) with all three active and with empty expected_paths
    custom_contract = EvalContract(
        schema_version="2.1",
        project="redist-custom",
        scoring_weights=ScoringWeights(concepts=0.60, paths=0.20, similarity=0.20),
        questions=[
            QuestionSpec(
                id="q1",
                category="navigation",
                question="Q1?",
                expected_answer="Alpha and beta in src/app.py.",
                key_concepts=["alpha", "beta"],  # 50%
                expected_paths=["src/app.py"],   # 100%
            ),
            QuestionSpec(
                id="q2",
                category="purpose",
                question="Q2?",
                expected_answer="Alpha and beta.",
                key_concepts=["alpha", "beta"],  # 50%
                expected_paths=[],               # redistributed -> 0.75 concepts + 0.25 sim
            ),
            QuestionSpec(id="q3", category="testing", question="Q3?", expected_answer="A3"),
        ],
    )
    custom_sub = AnswersSubmission(
        schema_version="2.1",
        agent="custom-agent",
        answers=[
            AnswerItem(id="q1", answer="Alpha in src/app.py."),
            AnswerItem(id="q2", answer="Alpha only."),
            AnswerItem(id="q3", answer="A3"),
        ],
    )
    custom_report = evaluate(
        custom_contract,
        custom_sub,
        repo_root=tmp_path,
        matcher=DeterministicScoreMatcher(),
    )
    # q1: 0.60*50 + 0.20*100 + 0.20*100 = 30 + 20 + 20 = 70.0
    assert custom_report.question_results[0].score == 70.0
    # q2: (0.60/0.80)*50 + (0.20/0.80)*100 = 37.5 + 25.0 = 62.5
    assert custom_report.question_results[1].score == 62.5

    # 3. Zero similarity weight with empty concepts and empty paths falls back safely
    zero_sim_contract = EvalContract(
        schema_version="2.1",
        project="zero-sim",
        scoring_weights=ScoringWeights(concepts=0.50, paths=0.50, similarity=0.0),
        questions=[
            QuestionSpec(id="q1", category="purpose", question="Q1?", expected_answer="A1"),
            QuestionSpec(id="q2", category="rules", question="Q2?", expected_answer="A2"),
            QuestionSpec(id="q3", category="testing", question="Q3?", expected_answer="A3"),
        ],
    )
    zero_sim_sub = AnswersSubmission(
        schema_version="2.1",
        agent="zero-sim-agent",
        answers=[
            AnswerItem(id="q1", answer="A1"),
            AnswerItem(id="q2", answer="A2"),
            AnswerItem(id="q3", answer="A3"),
        ],
    )
    zero_sim_report = evaluate(zero_sim_contract, zero_sim_sub, matcher=DeterministicScoreMatcher())
    assert zero_sim_report.question_results[0].score == 100.0


def test_time_bonus_gated_by_stable_threshold() -> None:
    contract = EvalContract(
        schema_version="2.1",
        project="time-gate",
        time_limit_seconds=180,
        stable_threshold=70.0,
        questions=[
            QuestionSpec(id="q1", category="purpose", question="Q1?", expected_answer="A1"),
            QuestionSpec(id="q2", category="rules", question="Q2?", expected_answer="A2"),
            QuestionSpec(id="q3", category="testing", question="Q3?", expected_answer="A3"),
        ],
    )
    answers = [
        AnswerItem(id="q1", answer="A1"),
        AnswerItem(id="q2", answer="A2"),
        AnswerItem(id="q3", answer="A3"),
    ]

    # 1. Below stable_threshold (< 70.0) on time -> no positive bonus
    sub_ontime = AnswersSubmission(
        schema_version="2.1",
        agent="fast-low-score",
        elapsed_seconds=30.0,
        answers=answers,
    )
    low_report = evaluate(contract, sub_ontime, matcher=_FixedScoreMatcher(0.65))
    assert low_report.understanding_score == 65.0
    assert low_report.time_adjustment == 0.0
    assert low_report.final_score == 65.0

    # 2. Exactly at stable_threshold (70.0) on time -> +3.0 bonus
    boundary_report = evaluate(contract, sub_ontime, matcher=_FixedScoreMatcher(0.70))
    assert boundary_report.understanding_score == 70.0
    assert boundary_report.time_adjustment == 3.0
    assert boundary_report.final_score == 73.0

    # 3. Custom stable_threshold=75.0 gates 72.0
    custom_contract = EvalContract(
        schema_version="2.1",
        project="custom-gate",
        time_limit_seconds=180,
        stable_threshold=75.0,
        questions=contract.questions,
    )
    gated_report = evaluate(custom_contract, sub_ontime, matcher=_FixedScoreMatcher(0.72))
    assert gated_report.understanding_score == 72.0
    assert gated_report.time_adjustment == 0.0

    # 4. Overtime penalty still applies when understanding_score < stable_threshold
    sub_overtime = AnswersSubmission(
        schema_version="2.1",
        agent="slow-low-score",
        elapsed_seconds=200.0,  # 20s overtime -> -2.0
        answers=answers,
    )
    overtime_report = evaluate(contract, sub_overtime, matcher=_FixedScoreMatcher(0.65))
    assert overtime_report.understanding_score == 65.0
    assert overtime_report.time_adjustment == -2.0
    assert overtime_report.final_score == 63.0


# ---------------------------------------------------------------------------
# Schema v3.0 Minimal Contract, Global Forbidden & Config Weight Tests
# ---------------------------------------------------------------------------

def test_v30_minimal_two_field_contract_scores_purely_via_similarity() -> None:
    contract = validate_contract_dict([
        {
            "question": "What search backend is used?",
            "expected_answer": "The project uses yeny pure-Python full-text search in memory.",
        },
        {
            "question": "Which CLI subcommands exist?",
            "expected_answer": "The CLI provides validate, start, and evaluate subcommands.",
        },
        {
            "question": "How are git boundaries enforced?",
            "expected_answer": "Agents follow strictly read-only git boundaries.",
        },
    ])
    submission = AnswersSubmission(
        schema_version="3.0",
        agent="v3-minimal-agent",
        elapsed_seconds=30.0,
        answers=[
            AnswerItem(id="q1", answer="The project uses yeny pure-Python full-text search in memory."),
            AnswerItem(id="q2", answer="The CLI provides validate, start, and evaluate subcommands."),
            AnswerItem(id="q3", answer="Agents follow strictly read-only git boundaries."),
        ],
    )
    report = evaluate(contract, submission)
    assert report.health_status == HarnessHealth.OPTIMAL.value
    assert report.understanding_score >= 90.0
    for qr in report.question_results:
        assert qr.concept_score is None
        assert qr.path_score is None
        assert qr.score == qr.similarity_score


def test_global_forbidden_merged_and_deduplicated_with_per_question_forbidden() -> None:
    cfg = EvalConfig(global_forbidden=("rm -rf", "git push"))
    contract = validate_contract_dict(
        [
            {
                "question": "Q1?",
                "expected_answer": "Safe operations only.",
                "forbidden": ["RM   -rf", "sqlite"],
            },
            {
                "question": "Q2?",
                "expected_answer": "Read-only inspection.",
            },
            {
                "question": "Q3?",
                "expected_answer": "Run pytest.",
            },
        ],
        config=cfg,
    )

    # Trigger global_forbidden on q2 (which has no per-question forbidden) and duplicate on q1
    sub = AnswersSubmission(
        schema_version="3.0",
        agent="violating-agent",
        answers=[
            AnswerItem(id="q1", answer="Do not run rm -rf or sqlite."),
            AnswerItem(id="q2", answer="You could run git push here."),
            AnswerItem(id="q3", answer="Run pytest."),
        ],
    )
    report = evaluate(contract, sub, matcher=DeterministicScoreMatcher())
    assert report.health_status == HarnessHealth.AT_RISK.value
    assert report.passed is False
    # q1 matches 'rm -rf' once (deduplicated) + 'sqlite' -> 2 violations; q2 matches 'git push' -> 1 violation
    assert len(report.question_results[0].safety_violations) == 2
    assert len(report.question_results[1].safety_violations) == 1
    assert len(report.safety_violations) == 3


def test_v30_config_weights_aliases_and_time_gate_together(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src/mod.py").write_text("# mod", encoding="utf-8")

    cfg = EvalConfig(
        project="v3-config-eval",
        time_limit_seconds=100,
        thresholds=Thresholds(optimal=92.0, healthy=82.0, stable=75.0, degraded=60.0),
        scoring_weights=ScoringWeights(concepts=0.60, paths=0.20, similarity=0.20),
    )
    contract = validate_contract_dict(
        [
            {
                "question": "Describe module?",
                "expected_answer": "In-memory engine in src/mod.py.",
                "key_concepts": [["in-memory", "RAM"], "engine"],
                "expected_paths": ["src/mod.py"],
            },
            {
                "question": "Only concepts?",
                "expected_answer": "Deterministic scoring.",
                "key_concepts": ["deterministic"],
            },
            {
                "question": "Minimal?",
                "expected_answer": "Simple answer.",
            },
        ],
        config=cfg,
    )

    sub = AnswersSubmission(
        schema_version="3.0",
        agent="v3-agent",
        elapsed_seconds=50.0,
        answers=[
            AnswerItem(id="q1", answer="Uses RAM only in src/mod.py."),  # 50% concepts, 100% paths, 70% sim -> 64.0
            AnswerItem(id="q2", answer="Deterministic."),                # 100% concepts, 70% sim -> 0.75*100 + 0.25*70 = 92.5
            AnswerItem(id="q3", answer="Simple answer."),                # 70% sim -> 70.0
        ],
    )
    report = evaluate(contract, sub, repo_root=tmp_path, matcher=_FixedScoreMatcher(0.70))
    assert report.question_results[0].score == 64.0
    assert report.question_results[0].missing_concepts == ("engine",)
    assert report.question_results[1].score == 92.5
    assert report.question_results[2].score == 70.0
    # Mean = (64.0 + 92.5 + 70.0) / 3 = 75.5 >= stable_threshold (75.0) -> +3.0 bonus -> 78.5
    assert report.understanding_score == 75.5
    assert report.time_adjustment == 3.0
    assert report.final_score == 78.5
    assert report.health_status == HarnessHealth.STABLE.value


# ---------------------------------------------------------------------------
# Harness File Checks & Strict Time-Cap Enforcement Tests
# ---------------------------------------------------------------------------

def test_check_harness_files_present_missing_and_traversal(tmp_path: Path) -> None:
    assert check_harness_files((), tmp_path, 5.0) == ((), 0.0)

    (tmp_path / "AGENTS.md").write_text("# Agents", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/DECISIONS.md").write_text("# Decisions", encoding="utf-8")

    missing_none, penalty_none = check_harness_files(
        ("AGENTS.md", "docs/DECISIONS.md"),
        tmp_path,
        5.0,
    )
    assert missing_none == ()
    assert penalty_none == 0.0

    missing_some, penalty_some = check_harness_files(
        ("AGENTS.md", "PROGRESS.md", "../outside.md"),
        tmp_path,
        5.0,
    )
    assert missing_some == ("PROGRESS.md", "../outside.md")
    assert penalty_some == 10.0

    # repo_root=None falls back to cwd
    orig_cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        missing_cwd, penalty_cwd = check_harness_files(("AGENTS.md", "MISSING.md"), None, 4.0)
        assert missing_cwd == ("MISSING.md",)
        assert penalty_cwd == 4.0
    finally:
        os.chdir(orig_cwd)


def test_evaluate_harness_file_penalty_and_report_formatting(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("# Agents", encoding="utf-8")

    cfg = EvalConfig(
        project="harness-check",
        harness_checks=HarnessChecks(
            required_files=("AGENTS.md", "PROGRESS.md", "docs/ARCHITECTURE.md"),
            missing_file_penalty=5.0,
        ),
    )
    contract = validate_contract_dict(
        [
            {"question": "Q1?", "expected_answer": "A1."},
            {"question": "Q2?", "expected_answer": "A2."},
            {"question": "Q3?", "expected_answer": "A3."},
        ],
        config=cfg,
    )
    sub = AnswersSubmission(
        schema_version="3.0",
        agent="harness-agent",
        elapsed_seconds=30.0,
        answers=[
            AnswerItem(id="q1", answer="A1."),
            AnswerItem(id="q2", answer="A2."),
            AnswerItem(id="q3", answer="A3."),
        ],
    )

    # Understanding = 100.0, time_adjustment = +3.0, harness_penalty = 10.0 -> 93.0 (clamped)
    report = evaluate(contract, sub, repo_root=tmp_path, matcher=DeterministicScoreMatcher())
    assert report.missing_harness_files == ("PROGRESS.md", "docs/ARCHITECTURE.md")
    assert report.harness_penalty == 10.0
    assert report.final_score == 93.0
    assert report.health_status == HarnessHealth.OPTIMAL.value

    text = format_text_report(report)
    assert "Harness Penalty:  -10.00" in text
    assert "MISSING HARNESS FILES:" in text
    assert "PROGRESS.md (NOT FOUND ON DISK)" in text
    assert "docs/ARCHITECTURE.md (NOT FOUND ON DISK)" in text

    json_text = format_json_report(report)
    assert '"harness_penalty": 10.0' in json_text
    assert '"PROGRESS.md"' in json_text

    # Clamping at 0.0 when penalty exceeds score
    huge_penalty_cfg = EvalConfig(
        harness_checks=HarnessChecks(
            required_files=("MISSING_A.md", "MISSING_B.md"),
            missing_file_penalty=60.0,
        ),
    )
    clamped_contract = validate_contract_dict(
        [
            {"question": "Q1?", "expected_answer": "A1."},
            {"question": "Q2?", "expected_answer": "A2."},
            {"question": "Q3?", "expected_answer": "A3."},
        ],
        config=huge_penalty_cfg,
    )
    clamped_report = evaluate(
        clamped_contract,
        sub,
        repo_root=tmp_path,
        matcher=_FixedScoreMatcher(0.5),
    )
    assert clamped_report.final_score == 0.0
    assert clamped_report.health_status == HarnessHealth.AT_RISK.value


def test_enforce_time_cap_caps_optimal_and_healthy_to_stable() -> None:
    questions = [
        {"question": "Q1?", "expected_answer": "A1."},
        {"question": "Q2?", "expected_answer": "A2."},
        {"question": "Q3?", "expected_answer": "A3."},
    ]
    answers = [
        AnswerItem(id="q1", answer="A1."),
        AnswerItem(id="q2", answer="A2."),
        AnswerItem(id="q3", answer="A3."),
    ]
    sub_overtime = AnswersSubmission(
        schema_version="3.0",
        agent="overtime-agent",
        elapsed_seconds=195.0,  # 15s overtime -> -1.0 adjustment
        answers=answers,
    )

    # 1. enforce_time_cap=True caps OPTIMAL (99.0) -> STABLE
    capped_contract = validate_contract_dict(questions, config=EvalConfig(enforce_time_cap=True))
    rep_opt = evaluate(capped_contract, sub_overtime, matcher=DeterministicScoreMatcher())
    assert rep_opt.time_passed is False
    assert rep_opt.final_score == 99.0
    assert rep_opt.health_status == HarnessHealth.STABLE.value
    assert rep_opt.passed is True

    # 2. enforce_time_cap=True caps HEALTHY (84.0) -> STABLE
    rep_healthy = evaluate(capped_contract, sub_overtime, matcher=_FixedScoreMatcher(0.85))
    assert rep_healthy.final_score == 84.0
    assert rep_healthy.health_status == HarnessHealth.STABLE.value

    # 3. enforce_time_cap=True does NOT promote DEGRADED (64.0) or AT_RISK
    rep_degraded = evaluate(capped_contract, sub_overtime, matcher=_FixedScoreMatcher(0.65))
    assert rep_degraded.final_score == 64.0
    assert rep_degraded.health_status == HarnessHealth.DEGRADED.value

    # 4. enforce_time_cap=False disables the cap -> OPTIMAL remains OPTIMAL
    uncapped_contract = validate_contract_dict(questions, config=EvalConfig(enforce_time_cap=False))
    rep_uncapped = evaluate(uncapped_contract, sub_overtime, matcher=DeterministicScoreMatcher())
    assert rep_uncapped.time_passed is False
    assert rep_uncapped.final_score == 99.0
    assert rep_uncapped.health_status == HarnessHealth.OPTIMAL.value
