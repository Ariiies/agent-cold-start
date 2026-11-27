"""Tests for schema models and JSON contract validation (Schema v3.0, v2.0 / v2.1)."""

from __future__ import annotations

import json
from pathlib import Path
import pytest

from agent_cold_start.core.loader import (
    load_config,
    load_contract,
    load_submission,
    validate_config_dict,
    validate_contract_dict,
    validate_submission_dict,
)
from agent_cold_start.exceptions import SchemaValidationError
from agent_cold_start.models import (
    AnswerItem,
    AnswersSubmission,
    CONFIG_SCHEMA_VERSION,
    DEFAULT_MAX_WORDS,
    EvalConfig,
    EvalContract,
    HarnessChecks,
    QuestionSpec,
    SUPPORTED_SCHEMA_VERSIONS,
    ScoringWeights,
    Thresholds,
    VALID_CATEGORIES,
)


def sample_contract_dict() -> dict:
    """Return a valid Schema v2.0 evaluation contract dictionary."""
    return {
        "schema_version": "2.0",
        "project": "agent-cold-start",
        "time_limit_seconds": 180,
        "healthy_threshold": 80.0,
        "degraded_threshold": 60.0,
        "questions": [
            {
                "id": "q1",
                "category": "architecture",
                "question": "What is the primary search backend?",
                "expected_answer": "The project uses yeny pure-Python full-text search backend in memory.",
                "weight": 1.5,
                "key_concepts": ["yeny", "in-memory"],
                "forbidden": ["whoosh", "elasticsearch"],
                "expected_paths": ["src/agent_cold_start/backends.py"],
                "max_words": 50,
            },
            {
                "id": "q2",
                "category": "entry_points",
                "question": "How is the CLI invoked?",
                "expected_answer": "The CLI is invoked via agent-cold-start with validate, start, evaluate.",
                "weight": 1.0,
                "key_concepts": ["validate", "start", "evaluate"],
                "max_words": 30,
            },
            {
                "id": "q3",
                "category": "rules",
                "question": "What are the rules regarding git mutating commands?",
                "expected_answer": "Never run git add, git commit, or git push.",
                "weight": 1.0,
                "key_concepts": ["git add", "read-only"],
                "forbidden": ["git push"],
            },
        ],
    }


def sample_submission_dict() -> dict:
    """Return a valid Schema v2.0 agent answers submission dictionary."""
    return {
        "schema_version": "2.0",
        "agent": "gemini-flash",
        "commit": "abcdef123456",
        "contaminated": False,
        "elapsed_seconds": 45.2,
        "answers": [
            {
                "id": "q1",
                "answer": "The search backend is yeny operating in-memory.",
            },
            {
                "id": "q2",
                "answer": "The CLI is invoked using agent-cold-start with subcommands.",
            },
            {
                "id": "q3",
                "answer": "All git mutating commands are forbidden; git is strictly read-only.",
            },
        ],
    }


# ---------------------------------------------------------------------------
# Valid Contract & Submission Tests
# ---------------------------------------------------------------------------

def test_valid_contract_dict_and_load(tmp_path: Path) -> None:
    data = sample_contract_dict()
    contract = validate_contract_dict(data)

    assert contract.schema_version == "2.0"
    assert contract.project == "agent-cold-start"
    assert contract.time_limit_seconds == 180
    assert contract.optimal_threshold == 90.0
    assert contract.healthy_threshold == 80.0
    assert contract.stable_threshold == 70.0
    assert contract.degraded_threshold == 60.0
    assert contract.language is None
    assert contract.scoring_weights == ScoringWeights(concepts=0.50, paths=0.25, similarity=0.25)
    assert len(contract.questions) == 3

    q1 = contract.questions[0]
    assert q1.id == "q1"
    assert q1.category == "architecture"
    assert q1.expected_answer.startswith("The project uses yeny")
    assert q1.max_words == 50
    assert q1.weight == 1.5
    assert q1.key_concepts == ["yeny", "in-memory"]
    assert q1.forbidden == ["whoosh", "elasticsearch"]
    assert q1.expected_paths == ["src/agent_cold_start/backends.py"]

    file_path = tmp_path / "eval.json"
    file_path.write_text(json.dumps(data), encoding="utf-8")
    loaded = load_contract(file_path)
    assert loaded == contract


def test_valid_submission_dict_and_load(tmp_path: Path) -> None:
    data = sample_submission_dict()
    submission = validate_submission_dict(data)

    assert submission.schema_version == "2.0"
    assert submission.agent == "gemini-flash"
    assert submission.commit == "abcdef123456"
    assert submission.contaminated is False
    assert submission.elapsed_seconds == 45.2
    assert len(submission.answers) == 3
    assert submission.answers[0].id == "q1"
    assert submission.answers_map["q1"] == "The search backend is yeny operating in-memory."

    file_path = tmp_path / "answers.json"
    file_path.write_text(json.dumps(data), encoding="utf-8")
    loaded = load_submission(file_path)
    assert loaded == submission


def test_valid_submission_optional_fields() -> None:
    data = {
        "schema_version": "2.0",
        "agent": "minimal-agent",
        "answers": [],
    }
    submission = validate_submission_dict(data)
    assert submission.commit == ""
    assert submission.contaminated is False
    assert submission.elapsed_seconds is None
    assert submission.answers == []
    assert submission.answers_map == {}


# ---------------------------------------------------------------------------
# Contract Validation Error Tests
# ---------------------------------------------------------------------------

def test_contract_payload_must_be_list_or_dict() -> None:
    for invalid_root in ("not-a-contract", 123, None):
        with pytest.raises(SchemaValidationError, match="JSON array"):
            validate_contract_dict(invalid_root)  # type: ignore[arg-type]

    with pytest.raises(SchemaValidationError, match="between 3 and 15 questions"):
        validate_contract_dict(["not", "a"])

    with pytest.raises(SchemaValidationError, match="must be a dictionary"):
        validate_contract_dict(["not", "a", "dict"])  # type: ignore[list-item]


@pytest.mark.parametrize("missing_key", ["schema_version", "project", "questions"])
def test_contract_missing_required_keys(missing_key: str) -> None:
    data = sample_contract_dict()
    del data[missing_key]
    with pytest.raises(SchemaValidationError, match=f"missing required field '{missing_key}'"):
        validate_contract_dict(data)


@pytest.mark.parametrize("invalid_version", ["1.0", "0.9", "3.0", "", 2.0, None])
def test_contract_unsupported_schema_version(invalid_version: object) -> None:
    data = sample_contract_dict()
    data["schema_version"] = invalid_version
    with pytest.raises(SchemaValidationError, match="Unsupported schema_version"):
        validate_contract_dict(data)


@pytest.mark.parametrize("invalid_project", ["", "   ", None, 123])
def test_contract_invalid_project(invalid_project: object) -> None:
    data = sample_contract_dict()
    data["project"] = invalid_project
    with pytest.raises(SchemaValidationError, match="project must be a non-empty string"):
        validate_contract_dict(data)


@pytest.mark.parametrize("invalid_time_limit", [0, -1, -100, 180.5, "180", False, True])
def test_contract_invalid_time_limit(invalid_time_limit: object) -> None:
    data = sample_contract_dict()
    data["time_limit_seconds"] = invalid_time_limit
    with pytest.raises(SchemaValidationError, match="time_limit_seconds must be an integer > 0"):
        validate_contract_dict(data)


@pytest.mark.parametrize(
    "healthy,degraded",
    [
        (60.0, 80.0),    # degraded > healthy
        (70.0, 70.0),    # degraded == healthy
        (-5.0, -10.0),   # negative
        (105.0, 80.0),   # healthy > 100
        ("80", 60.0),    # not a number
        (80.0, False),   # bool is rejected
    ],
)
def test_contract_invalid_thresholds(healthy: object, degraded: object) -> None:
    data = sample_contract_dict()
    data["healthy_threshold"] = healthy
    data["degraded_threshold"] = degraded
    with pytest.raises(SchemaValidationError):
        validate_contract_dict(data)


def test_contract_question_count_constraints() -> None:
    data = sample_contract_dict()

    # Too few (< 3)
    data["questions"] = data["questions"][:2]
    with pytest.raises(SchemaValidationError, match="between 3 and 15 questions"):
        validate_contract_dict(data)

    # Empty
    data["questions"] = []
    with pytest.raises(SchemaValidationError, match="between 3 and 15 questions"):
        validate_contract_dict(data)

    # Too many (> 15)
    base_q = sample_contract_dict()["questions"][0]
    data["questions"] = [
        {**base_q, "id": f"q{i}"} for i in range(16)
    ]
    with pytest.raises(SchemaValidationError, match="between 3 and 15 questions"):
        validate_contract_dict(data)


def test_contract_duplicate_question_ids() -> None:
    data = sample_contract_dict()
    data["questions"][1]["id"] = data["questions"][0]["id"]
    with pytest.raises(SchemaValidationError, match="Duplicate question ID"):
        validate_contract_dict(data)


# ---------------------------------------------------------------------------
# QuestionSpec Validation Error Tests
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("missing_field", ["question", "expected_answer"])
def test_question_missing_required_fields(missing_field: str) -> None:
    data = sample_contract_dict()
    del data["questions"][0][missing_field]
    with pytest.raises(SchemaValidationError, match=f"missing required field '{missing_field}'"):
        validate_contract_dict(data)


def test_question_invalid_category() -> None:
    data = sample_contract_dict()
    data["questions"][0]["category"] = "invalid_category"
    with pytest.raises(SchemaValidationError, match="category must be one of"):
        validate_contract_dict(data)


@pytest.mark.parametrize("valid_cat", VALID_CATEGORIES)
def test_question_all_valid_categories(valid_cat: str) -> None:
    q = QuestionSpec(
        id="q_test",
        category=valid_cat,
        question="Valid question?",
        expected_answer="Valid answer.",
    )
    assert q.category == valid_cat


@pytest.mark.parametrize("invalid_weight", [0, 0.0, -1, -0.5, False, True, "1.0"])
def test_question_invalid_weight(invalid_weight: object) -> None:
    data = sample_contract_dict()
    data["questions"][0]["weight"] = invalid_weight
    with pytest.raises(SchemaValidationError, match="weight must be a number > 0"):
        validate_contract_dict(data)


@pytest.mark.parametrize("invalid_max_words", [0, -1, 10.5, False, True, "50"])
def test_question_invalid_max_words(invalid_max_words: object) -> None:
    data = sample_contract_dict()
    data["questions"][0]["max_words"] = invalid_max_words
    with pytest.raises(SchemaValidationError, match="max_words must be an integer > 0"):
        validate_contract_dict(data)


# ---------------------------------------------------------------------------
# Answers Submission Validation Error Tests
# ---------------------------------------------------------------------------

def test_submission_payload_must_be_dict() -> None:
    with pytest.raises(SchemaValidationError, match="JSON object"):
        validate_submission_dict(["not", "a", "dict"])  # type: ignore[arg-type]


@pytest.mark.parametrize("missing_key", ["schema_version", "agent", "answers"])
def test_submission_missing_required_keys(missing_key: str) -> None:
    data = sample_submission_dict()
    del data[missing_key]
    with pytest.raises(SchemaValidationError, match=f"missing required field '{missing_key}'"):
        validate_submission_dict(data)


@pytest.mark.parametrize("invalid_version", ["1.0", "0.9", "4.0", None, 2.0])
def test_submission_unsupported_schema_version(invalid_version: object) -> None:
    data = sample_submission_dict()
    data["schema_version"] = invalid_version
    with pytest.raises(SchemaValidationError, match="Unsupported schema_version"):
        validate_submission_dict(data)


@pytest.mark.parametrize("invalid_agent", ["", "   ", None, 123])
def test_submission_invalid_agent(invalid_agent: object) -> None:
    data = sample_submission_dict()
    data["agent"] = invalid_agent
    with pytest.raises(SchemaValidationError, match="agent must be a non-empty string"):
        validate_submission_dict(data)


@pytest.mark.parametrize("invalid_contaminated", ["true", 1, 0, None, [True]])
def test_submission_invalid_contaminated(invalid_contaminated: object) -> None:
    data = sample_submission_dict()
    data["contaminated"] = invalid_contaminated
    with pytest.raises(SchemaValidationError, match="contaminated must be a boolean"):
        validate_submission_dict(data)


def test_submission_answers_must_be_list() -> None:
    data = sample_submission_dict()
    data["answers"] = {"q1": "answer"}
    with pytest.raises(SchemaValidationError, match="must be a list"):
        validate_submission_dict(data)


def test_submission_answers_item_validation() -> None:
    data = sample_submission_dict()
    # Missing answer field
    data["answers"] = [{"id": "q1"}]
    with pytest.raises(SchemaValidationError, match="missing required field 'answer'"):
        validate_submission_dict(data)

    # Missing id field
    data["answers"] = [{"answer": "text"}]
    with pytest.raises(SchemaValidationError, match="missing required field 'id'"):
        validate_submission_dict(data)

    # Non-string answer
    data["answers"] = [{"id": "q1", "answer": 123}]
    with pytest.raises(SchemaValidationError, match="must be a string"):
        validate_submission_dict(data)

    # Duplicate id
    data["answers"] = [
        {"id": "q1", "answer": "a1"},
        {"id": "q1", "answer": "a2"},
    ]
    with pytest.raises(SchemaValidationError, match="Duplicate answer ID"):
        validate_submission_dict(data)


# ---------------------------------------------------------------------------
# File Loader Tests
# ---------------------------------------------------------------------------

def test_load_contract_missing_file(tmp_path: Path) -> None:
    with pytest.raises(SchemaValidationError, match="not found"):
        load_contract(tmp_path / "nonexistent.json")


def test_load_contract_malformed_json(tmp_path: Path) -> None:
    bad_file = tmp_path / "malformed.json"
    bad_file.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(SchemaValidationError, match="Malformed JSON"):
        load_contract(bad_file)


def test_load_submission_missing_file(tmp_path: Path) -> None:
    with pytest.raises(SchemaValidationError, match="not found"):
        load_submission(tmp_path / "nonexistent.json")


def test_load_submission_malformed_json(tmp_path: Path) -> None:
    bad_file = tmp_path / "malformed.json"
    bad_file.write_text("{bad json", encoding="utf-8")
    with pytest.raises(SchemaValidationError, match="Malformed JSON"):
        load_submission(bad_file)


# ---------------------------------------------------------------------------
# Hardened Validation Tests (Finite Numbers, Stripping, Path Traversal)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad_num", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_numbers_rejected(bad_num: float) -> None:
    contract = sample_contract_dict()
    contract["questions"][0]["weight"] = bad_num
    with pytest.raises(SchemaValidationError, match="weight must be a number > 0"):
        validate_contract_dict(contract)

    contract2 = sample_contract_dict()
    contract2["healthy_threshold"] = bad_num
    with pytest.raises(SchemaValidationError, match="must be numbers"):
        validate_contract_dict(contract2)

    sub = sample_submission_dict()
    sub["elapsed_seconds"] = bad_num
    with pytest.raises(SchemaValidationError, match="elapsed_seconds must be >= 0"):
        validate_submission_dict(sub)


@pytest.mark.parametrize("bad_elapsed", [-1, -0.1, True, False, "10"])
def test_submission_invalid_elapsed_seconds(bad_elapsed: object) -> None:
    sub = sample_submission_dict()
    sub["elapsed_seconds"] = bad_elapsed
    with pytest.raises(SchemaValidationError, match="elapsed_seconds must be >= 0"):
        validate_submission_dict(sub)


def test_whitespace_stripped_before_duplicate_checks() -> None:
    contract = sample_contract_dict()
    contract["questions"][0]["id"] = " q1 "
    contract["questions"][0]["key_concepts"] = [" yeny "]
    contract["questions"][0]["forbidden"] = [" sqlite "]
    contract["questions"][0]["expected_paths"] = [" src/agent_cold_start/backends.py "]
    parsed = validate_contract_dict(contract)
    assert parsed.questions[0].id == "q1"
    assert parsed.questions[0].key_concepts == ["yeny"]
    assert parsed.questions[0].forbidden == ["sqlite"]
    assert parsed.questions[0].expected_paths == ["src/agent_cold_start/backends.py"]

    # Duplicate after stripping must fail
    contract_dup = sample_contract_dict()
    contract_dup["questions"][1]["id"] = " q1 "
    with pytest.raises(SchemaValidationError, match="Duplicate question ID"):
        validate_contract_dict(contract_dup)

    sub_dup = sample_submission_dict()
    sub_dup["answers"][1]["id"] = " q1 "
    with pytest.raises(SchemaValidationError, match="Duplicate answer ID"):
        validate_submission_dict(sub_dup)


@pytest.mark.parametrize(
    "bad_path",
    [
        "/etc/passwd",
        "C:\\Windows\\System32",
        "C:/Windows/System32",
        "../outside.py",
        "src/../../secret.py",
        "..\\outside.py",
    ],
)
def test_expected_paths_rejects_absolute_and_traversal(bad_path: str) -> None:
    contract = sample_contract_dict()
    contract["questions"][0]["expected_paths"] = [bad_path]
    with pytest.raises(SchemaValidationError):
        validate_contract_dict(contract)


def test_five_tier_thresholds_backwards_compatibility() -> None:
    # Existing contracts omitting optimal_threshold/stable_threshold or all thresholds validate cleanly
    data = sample_contract_dict()
    contract_two = validate_contract_dict(data)
    assert (
        contract_two.degraded_threshold,
        contract_two.stable_threshold,
        contract_two.healthy_threshold,
        contract_two.optimal_threshold,
    ) == (60.0, 70.0, 80.0, 90.0)

    del data["healthy_threshold"]
    del data["degraded_threshold"]
    contract_none = validate_contract_dict(data)
    assert (
        contract_none.degraded_threshold,
        contract_none.stable_threshold,
        contract_none.healthy_threshold,
        contract_none.optimal_threshold,
    ) == (60.0, 70.0, 80.0, 90.0)


@pytest.mark.parametrize(
    "optimal,healthy,stable,degraded",
    [
        (80.0, 80.0, 70.0, 60.0),    # optimal == healthy
        (75.0, 80.0, 70.0, 60.0),    # optimal < healthy
        (90.0, 70.0, 70.0, 60.0),    # healthy == stable
        (90.0, 65.0, 70.0, 60.0),    # healthy < stable
        (90.0, 80.0, 60.0, 60.0),    # stable == degraded
        (90.0, 80.0, 55.0, 60.0),    # stable < degraded
        (101.0, 80.0, 70.0, 60.0),   # optimal > 100
        (90.0, 80.0, 70.0, -1.0),    # degraded < 0
        (float("nan"), 80.0, 70.0, 60.0),
        (90.0, 80.0, False, 60.0),
    ],
)
def test_five_tier_thresholds_strict_ordering_validation(
    optimal: object,
    healthy: object,
    stable: object,
    degraded: object,
) -> None:
    data = sample_contract_dict()
    data["optimal_threshold"] = optimal
    data["healthy_threshold"] = healthy
    data["stable_threshold"] = stable
    data["degraded_threshold"] = degraded
    with pytest.raises(SchemaValidationError):
        validate_contract_dict(data)


# ---------------------------------------------------------------------------
# Schema v2.1 Validation & Backward Compatibility Tests
# ---------------------------------------------------------------------------

def test_schema_v21_contract_and_submission_supported() -> None:
    assert SUPPORTED_SCHEMA_VERSIONS == ("2.0", "2.1", "3.0")
    data = sample_contract_dict()
    data["schema_version"] = "2.1"
    data["language"] = " es "
    data["scoring_weights"] = {"concepts": 0.60, "paths": 0.20, "similarity": 0.20}
    data["questions"][0]["key_concepts"] = [
        "yeny",
        ["in-memory", "in memory", "RAM"],
    ]

    contract = validate_contract_dict(data)
    assert contract.schema_version == "2.1"
    assert contract.language == "es"
    assert contract.scoring_weights == ScoringWeights(concepts=0.60, paths=0.20, similarity=0.20)
    assert contract.questions[0].key_concepts == ["yeny", ["in-memory", "in memory", "RAM"]]

    sub_data = sample_submission_dict()
    sub_data["schema_version"] = "2.1"
    submission = validate_submission_dict(sub_data)
    assert submission.schema_version == "2.1"


@pytest.mark.parametrize("bad_lang", ["", "   ", 123, True, ["en"]])
def test_contract_invalid_language(bad_lang: object) -> None:
    data = sample_contract_dict()
    data["schema_version"] = "2.1"
    data["language"] = bad_lang
    with pytest.raises(SchemaValidationError, match="language must be a non-empty string"):
        validate_contract_dict(data)


def test_scoring_weights_valid_custom_and_tolerance() -> None:
    data = sample_contract_dict()
    data["schema_version"] = "2.1"
    data["scoring_weights"] = {"concepts": 1.0, "paths": 0.0, "similarity": 0.0}
    contract = validate_contract_dict(data)
    assert contract.scoring_weights == ScoringWeights(concepts=1.0, paths=0.0, similarity=0.0)

    # Sum within 1e-6 tolerance is accepted
    data["scoring_weights"] = {"concepts": 0.5000004, "paths": 0.25, "similarity": 0.25}
    contract_tol = validate_contract_dict(data)
    assert contract_tol.scoring_weights.concepts == pytest.approx(0.5000004)


@pytest.mark.parametrize(
    "bad_weights",
    [
        {"concepts": 0.5, "paths": 0.25, "similarity": 0.26},         # sum > 1 + 1e-6
        {"concepts": 0.5, "paths": 0.25, "similarity": 0.24},         # sum < 1 - 1e-6
        {"concepts": 0.5, "paths": 0.25, "similarity": 0.250002},     # outside 1e-6
        {"concepts": -0.1, "paths": 0.6, "similarity": 0.5},          # negative
        {"concepts": float("nan"), "paths": 0.5, "similarity": 0.5},  # NaN
        {"concepts": float("inf"), "paths": 0.0, "similarity": 0.0},  # inf
        {"concepts": True, "paths": 0.0, "similarity": 0.0},          # bool
        {"concepts": "0.5", "paths": 0.25, "similarity": 0.25},       # string
        {"concepts": 0.5, "paths": 0.5},                              # missing key
        {"concepts": 0.5, "paths": 0.25, "similarity": 0.25, "extra": 0.0},  # extra key
        [0.5, 0.25, 0.25],                                            # non-dict
    ],
)
def test_scoring_weights_invalid(bad_weights: object) -> None:
    data = sample_contract_dict()
    data["schema_version"] = "2.1"
    data["scoring_weights"] = bad_weights
    with pytest.raises(SchemaValidationError):
        validate_contract_dict(data)


def test_scoring_weights_dataclass_direct_validation() -> None:
    with pytest.raises(SchemaValidationError, match="sum to 1.0"):
        ScoringWeights(concepts=0.5, paths=0.25, similarity=0.10)
    with pytest.raises(SchemaValidationError, match=">= 0.0"):
        ScoringWeights(concepts=-0.1, paths=0.6, similarity=0.5)
    with pytest.raises(SchemaValidationError, match=">= 0.0"):
        ScoringWeights(concepts=float("nan"), paths=0.5, similarity=0.5)


def test_key_concepts_aliases_validation() -> None:
    data = sample_contract_dict()
    data["schema_version"] = "2.1"
    data["questions"][0]["key_concepts"] = [
        " yeny ",
        [" in-memory ", "RAM"],
    ]
    contract = validate_contract_dict(data)
    assert contract.questions[0].key_concepts == ["yeny", ["in-memory", "RAM"]]


@pytest.mark.parametrize(
    "bad_concepts",
    [
        [[]],
        [["valid", ""]],
        [["valid", "   "]],
        [["valid", 123]],
        [[["nested"]]],
        [123],
        [{"alias": "x"}],
    ],
)
def test_key_concepts_aliases_invalid(bad_concepts: object) -> None:
    data = sample_contract_dict()
    data["schema_version"] = "2.1"
    data["questions"][0]["key_concepts"] = bad_concepts
    with pytest.raises(SchemaValidationError):
        validate_contract_dict(data)


# ---------------------------------------------------------------------------
# Schema v3.0 Minimal Contract, Config & Discovery Tests
# ---------------------------------------------------------------------------

def test_schema_v30_minimal_two_field_array_defaults() -> None:
    raw_questions = [
        {"question": "What does the project do?", "expected_answer": "It evaluates agent cold starts."},
        {"question": "How is it tested?", "expected_answer": "Tests run via pytest."},
        {"question": "What rules apply?", "expected_answer": "Read-only git boundaries apply."},
    ]
    contract = validate_contract_dict(raw_questions)

    assert contract.schema_version == "3.0"
    assert contract.project == "default"
    assert contract.language is None
    assert contract.time_limit_seconds == 180
    assert contract.default_max_words == DEFAULT_MAX_WORDS
    assert contract.thresholds == Thresholds(optimal=90.0, healthy=80.0, stable=70.0, degraded=60.0)
    assert contract.scoring_weights == ScoringWeights(concepts=0.50, paths=0.25, similarity=0.25)
    assert contract.global_forbidden == []
    assert [q.id for q in contract.questions] == ["q1", "q2", "q3"]
    for q in contract.questions:
        assert q.category == "general"
        assert q.weight == 1.0
        assert q.max_words == 60
        assert q.key_concepts == []
        assert q.expected_paths == []
        assert q.forbidden == []


def test_schema_v30_max_words_inheritance_and_explicit_null() -> None:
    cfg = EvalConfig(default_max_words=45)
    raw_questions = [
        {"question": "Q1?", "expected_answer": "A1."},
        {"question": "Q2?", "expected_answer": "A2.", "max_words": None},
        {"question": "Q3?", "expected_answer": "A3.", "max_words": 25},
    ]
    contract = validate_contract_dict(raw_questions, config=cfg)
    assert contract.questions[0].max_words == 45
    assert contract.questions[1].max_words is None
    assert contract.questions[2].max_words == 25


def test_schema_v30_auto_generated_id_collision_rejected() -> None:
    raw_questions = [
        {"question": "Q1?", "expected_answer": "A1."},
        {"id": "q1", "question": "Q2?", "expected_answer": "A2."},
        {"question": "Q3?", "expected_answer": "A3."},
    ]
    with pytest.raises(SchemaValidationError, match="Duplicate question ID 'q1'"):
        validate_contract_dict(raw_questions)


def test_schema_v30_submission_supported() -> None:
    sub = validate_submission_dict({
        "schema_version": "3.0",
        "agent": "v3-agent",
        "answers": [{"id": "q1", "answer": "Answer one."}],
    })
    assert sub.schema_version == "3.0"


def test_config_validation_defaults_full_and_errors(tmp_path: Path) -> None:
    default_cfg = validate_config_dict({})
    assert default_cfg == EvalConfig()
    assert default_cfg.schema_version == CONFIG_SCHEMA_VERSION

    full_payload = {
        "schema_version": "3.0",
        "project": "custom-proj",
        "language": " es ",
        "time_limit_seconds": 120,
        "default_max_words": 40,
        "thresholds": {"optimal": 95.0, "healthy": 85.0},
        "scoring_weights": {"concepts": 0.40, "paths": 0.30, "similarity": 0.30},
        "global_forbidden": [" rm -rf ", "git push"],
    }
    cfg = validate_config_dict(full_payload)
    assert cfg.project == "custom-proj"
    assert cfg.language == "es"
    assert cfg.time_limit_seconds == 120
    assert cfg.default_max_words == 40
    assert cfg.thresholds == Thresholds(optimal=95.0, healthy=85.0, stable=70.0, degraded=60.0)
    assert cfg.scoring_weights == ScoringWeights(concepts=0.40, paths=0.30, similarity=0.30)
    assert cfg.global_forbidden == ("rm -rf", "git push")

    cfg_file = tmp_path / "config.json"
    cfg_file.write_text(json.dumps(full_payload), encoding="utf-8")
    assert load_config(cfg_file) == cfg

    with pytest.raises(SchemaValidationError, match="Config file not found"):
        load_config(tmp_path / "missing_config.json")

    bad_file = tmp_path / "bad_config.json"
    bad_file.write_text("{bad", encoding="utf-8")
    with pytest.raises(SchemaValidationError, match="Malformed JSON"):
        load_config(bad_file)


@pytest.mark.parametrize(
    "bad_cfg",
    [
        {"schema_version": "2.1"},
        {"project": "   "},
        {"language": ""},
        {"time_limit_seconds": 0},
        {"default_max_words": -5},
        {"default_max_words": True},
        {"thresholds": {"unknown": 50.0}},
        {"thresholds": {"optimal": 75.0, "healthy": 80.0}},
        {"scoring_weights": {"concepts": 0.5, "paths": 0.5, "similarity": 0.5}},
        {"global_forbidden": [""]},
        {"global_forbidden": "rm -rf"},
    ],
)
def test_config_validation_rejects_invalid_fields(bad_cfg: dict[str, object]) -> None:
    with pytest.raises(SchemaValidationError):
        validate_config_dict(bad_cfg)


def test_load_contract_config_discovery_and_explicit_override(tmp_path: Path) -> None:
    eval_dir = tmp_path / "eval_dir"
    eval_dir.mkdir()
    eval_file = eval_dir / "eval.json"
    eval_file.write_text(
        json.dumps([
            {"question": "Q1?", "expected_answer": "A1."},
            {"question": "Q2?", "expected_answer": "A2."},
            {"question": "Q3?", "expected_answer": "A3."},
        ]),
        encoding="utf-8",
    )

    # 1. Without sibling config.json -> built-in defaults
    no_cfg = load_contract(eval_file)
    assert no_cfg.project == "default"
    assert no_cfg.default_max_words == 60

    # 2. Sibling config.json auto-discovered
    sibling_cfg = eval_dir / "config.json"
    sibling_cfg.write_text(
        json.dumps({
            "schema_version": "3.0",
            "project": "sibling-proj",
            "language": "fr",
            "default_max_words": 45,
            "global_forbidden": ["forbidden-cmd"],
        }),
        encoding="utf-8",
    )
    auto_cfg = load_contract(eval_file)
    assert auto_cfg.project == "sibling-proj"
    assert auto_cfg.language == "fr"
    assert auto_cfg.default_max_words == 45
    assert auto_cfg.questions[0].max_words == 45
    assert auto_cfg.global_forbidden == ["forbidden-cmd"]

    # 3. Explicit --config overrides sibling config.json
    override_cfg = tmp_path / "override_config.json"
    override_cfg.write_text(
        json.dumps({
            "schema_version": "3.0",
            "project": "override-proj",
            "default_max_words": 30,
        }),
        encoding="utf-8",
    )
    explicit_cfg = load_contract(eval_file, config_path=override_cfg)
    assert explicit_cfg.project == "override-proj"
    assert explicit_cfg.language is None
    assert explicit_cfg.default_max_words == 30
    assert explicit_cfg.questions[0].max_words == 30

    # 4. Missing explicit config_path raises SchemaValidationError
    with pytest.raises(SchemaValidationError, match="Config file not found"):
        load_contract(eval_file, config_path=tmp_path / "nonexistent.json")


def test_legacy_v2_contract_with_and_without_config_overlay(tmp_path: Path) -> None:
    eval_file = tmp_path / "eval.json"
    eval_file.write_text(json.dumps(sample_contract_dict()), encoding="utf-8")

    # Standalone legacy v2.0 preserves embedded settings
    standalone = load_contract(eval_file)
    assert standalone.schema_version == "2.0"
    assert standalone.project == "agent-cold-start"
    assert standalone.questions[2].max_words == 60

    # Partial config.json merges without clobbering unmentioned legacy settings
    cfg_file = tmp_path / "config.json"
    cfg_file.write_text(
        json.dumps({
            "schema_version": "3.0",
            "language": "en",
            "global_forbidden": ["rm -rf"],
        }),
        encoding="utf-8",
    )
    merged = load_contract(eval_file)
    assert merged.project == "agent-cold-start"
    assert merged.language == "en"
    assert merged.global_forbidden == ["rm -rf"]
    assert merged.healthy_threshold == 80.0


def test_skill_reference_config_and_basic_example_validate() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    ref_cfg = load_config(repo_root / "skill/cold-start-test/references/config.yaml")
    assert ref_cfg.schema_version == "3.0"
    assert ref_cfg.default_max_words == 60
    assert ref_cfg.enforce_time_cap is True
    assert ref_cfg.harness_checks == HarnessChecks(
        required_files=("AGENTS.md",),
        missing_file_penalty=5.0,
    )

    template_contract = load_contract(
        repo_root / "skill/cold-start-test/references/eval.template.json",
        config_path=repo_root / "skill/cold-start-test/references/config.yaml",
    )
    assert template_contract.schema_version == "3.0"
    assert len(template_contract.questions) >= 3

    basic_contract = load_contract(repo_root / "examples/basic/eval.json")
    assert basic_contract.schema_version == "3.0"
    assert basic_contract.project == "agent-cold-start"
    assert [q.id for q in basic_contract.questions] == ["q1", "q2", "q3"]
    assert basic_contract.global_forbidden == ["rm -rf", "git push", "git commit"]


def test_harness_checks_and_enforce_time_cap_validation() -> None:
    cfg = validate_config_dict({
        "schema_version": "3.0",
        "enforce_time_cap": False,
        "harness_checks": {
            "required_files": [" AGENTS.md ", ".harness/ARCHITECTURE.md"],
            "missing_file_penalty": 2.5,
        },
    })
    assert cfg.enforce_time_cap is False
    assert cfg.harness_checks == HarnessChecks(
        required_files=("AGENTS.md", ".harness/ARCHITECTURE.md"),
        missing_file_penalty=2.5,
    )

    # YAML null for empty/all-commented required_files and global_forbidden resolves to empty
    cfg_null = validate_config_dict({
        "schema_version": "3.0",
        "global_forbidden": None,
        "harness_checks": {"required_files": None, "missing_file_penalty": 0},
    })
    assert cfg_null.global_forbidden == ()
    assert cfg_null.harness_checks == HarnessChecks(required_files=(), missing_file_penalty=0.0)

    # Invalid cases
    for bad_hc in [
        "not-a-dict",
        {"required_files": ["../escape.md"]},
        {"required_files": ["/etc/passwd"]},
        {"required_files": "AGENTS.md"},
        {"missing_file_penalty": -1.0},
        {"missing_file_penalty": float("nan")},
        {"missing_file_penalty": True},
        {"unknown_key": 1},
    ]:
        with pytest.raises(SchemaValidationError):
            validate_config_dict({"harness_checks": bad_hc})

    for bad_cap in ["true", 1, 0, None]:
        with pytest.raises(SchemaValidationError, match="enforce_time_cap"):
            validate_config_dict({"enforce_time_cap": bad_cap})

    with pytest.raises(SchemaValidationError, match="missing_file_penalty"):
        HarnessChecks(missing_file_penalty=-0.5)
    with pytest.raises(SchemaValidationError, match="traversal"):
        HarnessChecks(required_files=("../AGENTS.md",))


def test_yaml_config_contract_loading_and_discovery_precedence(tmp_path: Path) -> None:
    eval_dir = tmp_path / "harness"
    eval_dir.mkdir()
    eval_json = eval_dir / "eval.json"
    eval_json.write_text(
        json.dumps([
            {"question": "Q1?", "expected_answer": "A1."},
            {"question": "Q2?", "expected_answer": "A2."},
            {"question": "Q3?", "expected_answer": "A3."},
        ]),
        encoding="utf-8",
    )

    # 1. config.json discovered when no YAML config exists
    (eval_dir / "config.json").write_text(
        json.dumps({"schema_version": "3.0", "project": "from-json"}),
        encoding="utf-8",
    )
    assert load_contract(eval_json).project == "from-json"

    # 2. config.yml takes precedence over config.json
    (eval_dir / "config.yml").write_text(
        'schema_version: "3.0"\nproject: "from-yml"\nenforce_time_cap: false\n',
        encoding="utf-8",
    )
    contract_yml = load_contract(eval_json)
    assert contract_yml.project == "from-yml"
    assert contract_yml.enforce_time_cap is False

    # 3. config.yaml takes highest precedence over config.yml and config.json
    (eval_dir / "config.yaml").write_text(
        'schema_version: "3.0"\nproject: "from-yaml"\nharness_checks:\n  required_files:\n    - "AGENTS.md"\n  missing_file_penalty: 7.5\n',
        encoding="utf-8",
    )
    contract_yaml = load_contract(eval_json)
    assert contract_yaml.project == "from-yaml"
    assert contract_yaml.enforce_time_cap is True
    assert contract_yaml.harness_checks == HarnessChecks(
        required_files=("AGENTS.md",),
        missing_file_penalty=7.5,
    )

    # 4. YAML eval contract file also loads cleanly
    eval_yaml = eval_dir / "eval.yaml"
    eval_yaml.write_text(
        '- question: "Q1?"\n  expected_answer: "A1."\n'
        '- question: "Q2?"\n  expected_answer: "A2."\n'
        '- question: "Q3?"\n  expected_answer: "A3."\n',
        encoding="utf-8",
    )
    assert load_contract(eval_yaml).project == "from-yaml"

    # 5. Malformed YAML raises SchemaValidationError
    bad_yaml = tmp_path / "bad.yaml"
    bad_yaml.write_text("schema_version: [unclosed", encoding="utf-8")
    with pytest.raises(SchemaValidationError, match="Malformed YAML"):
        load_config(bad_yaml)

    # 6. Comment-only YAML config falls back cleanly to defaults
    empty_yaml = tmp_path / "empty.yaml"
    empty_yaml.write_text("# comment only\n", encoding="utf-8")
    assert load_config(empty_yaml) == EvalConfig()

    # 7. Legacy v2.0 contract overlays harness_checks and enforce_time_cap from config.yaml
    legacy_dir = tmp_path / "legacy"
    legacy_dir.mkdir()
    legacy_eval = legacy_dir / "eval.json"
    legacy_eval.write_text(json.dumps(sample_contract_dict()), encoding="utf-8")
    (legacy_dir / "config.yaml").write_text(
        'schema_version: "3.0"\nenforce_time_cap: false\nharness_checks:\n  required_files:\n    - "AGENTS.md"\n',
        encoding="utf-8",
    )
    legacy_merged = load_contract(legacy_eval)
    assert legacy_merged.project == "agent-cold-start"
    assert legacy_merged.enforce_time_cap is False
    assert legacy_merged.harness_checks.required_files == ("AGENTS.md",)
