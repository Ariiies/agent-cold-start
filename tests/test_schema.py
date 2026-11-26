"""Tests for schema models and JSON contract validation (Schema v2.0 / v2.1)."""

from __future__ import annotations

import json
from pathlib import Path
import pytest

from agent_cold_start.schema import (
    AnswerItem,
    AnswersSubmission,
    EvalContract,
    QuestionSpec,
    SUPPORTED_SCHEMA_VERSIONS,
    SchemaValidationError,
    ScoringWeights,
    VALID_CATEGORIES,
    load_contract,
    load_submission,
    validate_contract_dict,
    validate_submission_dict,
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

def test_contract_payload_must_be_dict() -> None:
    with pytest.raises(SchemaValidationError, match="JSON object"):
        validate_contract_dict(["not", "a", "dict"])  # type: ignore[arg-type]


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

@pytest.mark.parametrize("missing_field", ["id", "category", "question", "expected_answer"])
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


@pytest.mark.parametrize("invalid_version", ["1.0", "0.9", "3.0", None, 2.0])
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
    assert SUPPORTED_SCHEMA_VERSIONS == ("2.0", "2.1")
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
