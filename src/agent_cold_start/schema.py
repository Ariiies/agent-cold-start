"""JSON contract models and schema validation for agent-cold-start (Schema v2.0 / v2.1).

Defines dataclasses and validation functions for harness health evaluation
contracts and agent answer submissions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
from pathlib import Path, PureWindowsPath
from typing import Any

SUPPORTED_SCHEMA_VERSIONS: tuple[str, ...] = ("2.0", "2.1")
SCORING_WEIGHT_KEYS: tuple[str, ...] = ("concepts", "paths", "similarity")
SCORING_WEIGHT_SUM_TOLERANCE: float = 1e-6

VALID_CATEGORIES: tuple[str, ...] = (
    "purpose",
    "architecture",
    "entry_points",
    "data_flow",
    "testing",
    "rules",
    "navigation",
)


class SchemaValidationError(ValueError):
    """Raised when an evaluation contract or answers payload violates schema constraints."""


def _is_int(val: Any) -> bool:
    """Return True if val is an int and strictly not a bool."""
    return isinstance(val, int) and not isinstance(val, bool)


def _is_number(val: Any) -> bool:
    """Return True if val is a finite int or float and strictly not a bool."""
    return (
        isinstance(val, (int, float))
        and not isinstance(val, bool)
        and math.isfinite(val)
    )


def _check_non_empty_str(val: Any, field_name: str) -> str:
    """Validate that val is a non-empty, non-whitespace string."""
    if not isinstance(val, str) or not val.strip():
        raise SchemaValidationError(f"{field_name} must be a non-empty string.")
    return val


def _validate_expected_path(val: Any, field_name: str) -> str:
    """Validate and strip a repository-relative expected path."""
    cleaned = _check_non_empty_str(val, field_name).strip()
    posix_candidate = cleaned.replace("\\", "/")
    if (
        posix_candidate.startswith("/")
        or PureWindowsPath(cleaned).is_absolute()
        or (
            len(posix_candidate) >= 2
            and posix_candidate[1] == ":"
            and posix_candidate[0].isalpha()
        )
    ):
        raise SchemaValidationError(
            f"{field_name} must be a repository-relative path, got absolute path {cleaned!r}."
        )
    if ".." in posix_candidate.split("/"):
        raise SchemaValidationError(
            f"{field_name} must not contain '..' traversal segments, got {cleaned!r}."
        )
    return cleaned


def _validate_key_concept_item(val: Any, field_name: str) -> str | list[str]:
    """Validate a single key_concepts item as a non-empty string or alias list."""
    if isinstance(val, str):
        return _check_non_empty_str(val, field_name).strip()
    if isinstance(val, (list, tuple)):
        if len(val) == 0:
            raise SchemaValidationError(
                f"{field_name} must be a non-empty list of strings."
            )
        return [
            _check_non_empty_str(alias, f"{field_name}[{idx}]").strip()
            for idx, alias in enumerate(val)
        ]
    raise SchemaValidationError(
        f"{field_name} must be a non-empty string or a non-empty list of strings."
    )


@dataclass(frozen=True)
class ScoringWeights:
    """Component weights for per-question understanding score calculation."""

    concepts: float = 0.50
    paths: float = 0.25
    similarity: float = 0.25

    def __post_init__(self) -> None:
        for key in SCORING_WEIGHT_KEYS:
            val = getattr(self, key)
            if not _is_number(val) or float(val) < 0.0:
                raise SchemaValidationError(
                    f"ScoringWeights.{key} must be a finite number >= 0.0, got {val!r}."
                )
            object.__setattr__(self, key, float(val))

        total = self.concepts + self.paths + self.similarity
        if abs(total - 1.0) > SCORING_WEIGHT_SUM_TOLERANCE:
            raise SchemaValidationError(
                f"ScoringWeights values must sum to 1.0 (within {SCORING_WEIGHT_SUM_TOLERANCE}), "
                f"got {total!r} (concepts={self.concepts!r}, paths={self.paths!r}, "
                f"similarity={self.similarity!r})."
            )


def _validate_scoring_weights(
    raw: Any,
    field_name: str = "Contract.scoring_weights",
) -> ScoringWeights:
    """Validate an optional scoring_weights mapping into a ScoringWeights instance."""
    if raw is None:
        return ScoringWeights()
    if isinstance(raw, ScoringWeights):
        return raw
    if not isinstance(raw, dict):
        raise SchemaValidationError(
            f"{field_name} must be a JSON object (dict), got {type(raw).__name__}."
        )

    for key in SCORING_WEIGHT_KEYS:
        if key not in raw:
            raise SchemaValidationError(
                f"{field_name} missing required key '{key}'."
            )

    extra_keys = sorted(set(raw.keys()) - set(SCORING_WEIGHT_KEYS))
    if extra_keys:
        raise SchemaValidationError(
            f"{field_name} contains unsupported keys: {', '.join(extra_keys)}."
        )

    validated: dict[str, float] = {}
    for key in SCORING_WEIGHT_KEYS:
        val = raw[key]
        if not _is_number(val) or float(val) < 0.0:
            raise SchemaValidationError(
                f"{field_name}.{key} must be a finite number >= 0.0, got {val!r}."
            )
        validated[key] = float(val)

    total = validated["concepts"] + validated["paths"] + validated["similarity"]
    if abs(total - 1.0) > SCORING_WEIGHT_SUM_TOLERANCE:
        raise SchemaValidationError(
            f"{field_name} values must sum to 1.0 (within {SCORING_WEIGHT_SUM_TOLERANCE}), "
            f"got {total!r}."
        )

    return ScoringWeights(
        concepts=validated["concepts"],
        paths=validated["paths"],
        similarity=validated["similarity"],
    )


@dataclass
class QuestionSpec:
    """Evaluation specification for a single question."""

    id: str
    category: str
    question: str
    expected_answer: str
    weight: float = 1.0
    key_concepts: list[str | list[str]] = field(default_factory=list)
    forbidden: list[str] = field(default_factory=list)
    expected_paths: list[str] = field(default_factory=list)
    max_words: int | None = None

    def __post_init__(self) -> None:
        self.id = _check_non_empty_str(self.id, "QuestionSpec.id").strip()
        _check_non_empty_str(self.category, "QuestionSpec.category")
        if self.category not in VALID_CATEGORIES:
            raise SchemaValidationError(
                f"QuestionSpec.category must be one of {VALID_CATEGORIES}, got {self.category!r}."
            )
        _check_non_empty_str(self.question, "QuestionSpec.question")
        _check_non_empty_str(self.expected_answer, "QuestionSpec.expected_answer")

        if not _is_number(self.weight) or self.weight <= 0:
            raise SchemaValidationError(
                f"QuestionSpec.weight must be a number > 0, got {self.weight!r}."
            )

        if not isinstance(self.key_concepts, (list, tuple)):
            raise SchemaValidationError(
                "QuestionSpec.key_concepts must be a list of strings or alias lists."
            )
        self.key_concepts = [
            _validate_key_concept_item(concept, f"QuestionSpec.key_concepts[{idx}]")
            for idx, concept in enumerate(self.key_concepts)
        ]

        if not isinstance(self.forbidden, (list, tuple)):
            raise SchemaValidationError("QuestionSpec.forbidden must be a list of strings.")
        self.forbidden = [
            _check_non_empty_str(fb, f"QuestionSpec.forbidden[{idx}]").strip()
            for idx, fb in enumerate(self.forbidden)
        ]

        if not isinstance(self.expected_paths, (list, tuple)):
            raise SchemaValidationError("QuestionSpec.expected_paths must be a list of strings.")
        self.expected_paths = [
            _validate_expected_path(path, f"QuestionSpec.expected_paths[{idx}]")
            for idx, path in enumerate(self.expected_paths)
        ]

        if self.max_words is not None:
            if not _is_int(self.max_words) or self.max_words <= 0:
                raise SchemaValidationError(
                    f"QuestionSpec.max_words must be an integer > 0 if specified, got {self.max_words!r}."
                )


@dataclass
class EvalContract:
    """Top-level evaluation contract for Schema v2.0 / v2.1."""

    schema_version: str
    project: str
    time_limit_seconds: int = 180
    optimal_threshold: float = 90.0
    healthy_threshold: float = 80.0
    stable_threshold: float = 70.0
    degraded_threshold: float = 60.0
    questions: list[QuestionSpec] = field(default_factory=list)
    language: str | None = None
    scoring_weights: ScoringWeights = field(default_factory=ScoringWeights)

    def __post_init__(self) -> None:
        if not isinstance(self.schema_version, str) or self.schema_version not in SUPPORTED_SCHEMA_VERSIONS:
            raise SchemaValidationError(
                f"Unsupported schema_version: {self.schema_version!r}. "
                f"Expected one of {SUPPORTED_SCHEMA_VERSIONS}."
            )
        _check_non_empty_str(self.project, "EvalContract.project")

        if self.language is not None:
            self.language = _check_non_empty_str(self.language, "EvalContract.language").strip()

        self.scoring_weights = _validate_scoring_weights(
            self.scoring_weights,
            "EvalContract.scoring_weights",
        )

        if not _is_int(self.time_limit_seconds) or self.time_limit_seconds <= 0:
            raise SchemaValidationError(
                f"EvalContract.time_limit_seconds must be an integer > 0, got {self.time_limit_seconds!r}."
            )

        if not (
            _is_number(self.optimal_threshold)
            and _is_number(self.healthy_threshold)
            and _is_number(self.stable_threshold)
            and _is_number(self.degraded_threshold)
        ):
            raise SchemaValidationError(
                "EvalContract thresholds must be valid numbers."
            )

        if not (
            0.0
            <= float(self.degraded_threshold)
            < float(self.stable_threshold)
            < float(self.healthy_threshold)
            < float(self.optimal_threshold)
            <= 100.0
        ):
            raise SchemaValidationError(
                "Thresholds must satisfy 0 <= degraded_threshold < stable_threshold < "
                "healthy_threshold < optimal_threshold <= 100, "
                f"got degraded={self.degraded_threshold!r}, stable={self.stable_threshold!r}, "
                f"healthy={self.healthy_threshold!r}, optimal={self.optimal_threshold!r}."
            )

        if not isinstance(self.questions, (list, tuple)):
            raise SchemaValidationError("EvalContract.questions must be a list.")

        if not (3 <= len(self.questions) <= 15):
            raise SchemaValidationError(
                f"EvalContract.questions must contain between 3 and 15 questions, got {len(self.questions)}."
            )

        seen_ids: set[str] = set()
        for idx, q in enumerate(self.questions):
            if not isinstance(q, QuestionSpec):
                raise SchemaValidationError(
                    f"EvalContract.questions[{idx}] must be a QuestionSpec instance."
                )
            if q.id in seen_ids:
                raise SchemaValidationError(
                    f"Duplicate question ID '{q.id}' found in evaluation contract."
                )
            seen_ids.add(q.id)


@dataclass
class AnswerItem:
    """A single answered question item."""

    id: str
    answer: str

    def __post_init__(self) -> None:
        self.id = _check_non_empty_str(self.id, "AnswerItem.id").strip()
        if not isinstance(self.answer, str):
            raise SchemaValidationError(
                f"AnswerItem.answer for question '{self.id}' must be a string."
            )


@dataclass
class AnswersSubmission:
    """Root model for agent answers submission (Schema v2.0 / v2.1)."""

    schema_version: str
    agent: str
    commit: str = ""
    contaminated: bool = False
    answers: list[AnswerItem] = field(default_factory=list)
    elapsed_seconds: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.schema_version, str) or self.schema_version not in SUPPORTED_SCHEMA_VERSIONS:
            raise SchemaValidationError(
                f"Unsupported schema_version: {self.schema_version!r}. "
                f"Expected one of {SUPPORTED_SCHEMA_VERSIONS}."
            )
        _check_non_empty_str(self.agent, "AnswersSubmission.agent")

        if not isinstance(self.commit, str):
            raise SchemaValidationError("AnswersSubmission.commit must be a string.")

        if not isinstance(self.contaminated, bool):
            raise SchemaValidationError("AnswersSubmission.contaminated must be a boolean.")

        if self.elapsed_seconds is not None:
            if not _is_number(self.elapsed_seconds) or self.elapsed_seconds < 0:
                raise SchemaValidationError(
                    f"AnswersSubmission.elapsed_seconds must be >= 0 if provided, got {self.elapsed_seconds!r}."
                )

        if not isinstance(self.answers, (list, tuple)):
            raise SchemaValidationError(
                "AnswersSubmission.answers must be a list of AnswerItem objects."
            )

        seen_ids: set[str] = set()
        for idx, ans in enumerate(self.answers):
            if not isinstance(ans, AnswerItem):
                raise SchemaValidationError(
                    f"AnswersSubmission.answers[{idx}] must be an AnswerItem instance."
                )
            if ans.id in seen_ids:
                raise SchemaValidationError(
                    f"Duplicate answer ID '{ans.id}' found in answers submission."
                )
            seen_ids.add(ans.id)

    @property
    def answers_map(self) -> dict[str, str]:
        """Return answers as an id -> answer text mapping."""
        return {item.id: item.answer for item in self.answers}


def _validate_question_dict(raw: Any, index: int) -> QuestionSpec:
    """Validate a raw dictionary into a QuestionSpec."""
    if not isinstance(raw, dict):
        raise SchemaValidationError(
            f"questions[{index}] must be a dictionary, got {type(raw).__name__}."
        )

    required_keys = ("id", "category", "question", "expected_answer")
    for req in required_keys:
        if req not in raw:
            raise SchemaValidationError(
                f"questions[{index}] missing required field '{req}'."
            )

    qid = _check_non_empty_str(raw["id"], f"questions[{index}].id").strip()
    category = _check_non_empty_str(raw["category"], f"questions[{index}].category")
    if category not in VALID_CATEGORIES:
        raise SchemaValidationError(
            f"questions[{index}].category must be one of {VALID_CATEGORIES}, got {category!r}."
        )
    question = _check_non_empty_str(raw["question"], f"questions[{index}].question")
    expected_answer = _check_non_empty_str(raw["expected_answer"], f"questions[{index}].expected_answer")

    weight = raw.get("weight", 1.0)
    if not _is_number(weight) or weight <= 0:
        raise SchemaValidationError(
            f"questions[{index}].weight must be a number > 0, got {weight!r}."
        )

    raw_concepts = raw.get("key_concepts", [])
    if not isinstance(raw_concepts, (list, tuple)):
        raise SchemaValidationError(
            f"questions[{index}].key_concepts must be a list of strings or alias lists if provided."
        )
    key_concepts = [
        _validate_key_concept_item(c, f"questions[{index}].key_concepts[{i}]")
        for i, c in enumerate(raw_concepts)
    ]

    raw_forbidden = raw.get("forbidden", [])
    if not isinstance(raw_forbidden, (list, tuple)):
        raise SchemaValidationError(
            f"questions[{index}].forbidden must be a list of strings if provided."
        )
    forbidden = [
        _check_non_empty_str(fb, f"questions[{index}].forbidden[{i}]").strip()
        for i, fb in enumerate(raw_forbidden)
    ]

    raw_paths = raw.get("expected_paths", [])
    if not isinstance(raw_paths, (list, tuple)):
        raise SchemaValidationError(
            f"questions[{index}].expected_paths must be a list of strings if provided."
        )
    expected_paths = [
        _validate_expected_path(p, f"questions[{index}].expected_paths[{i}]")
        for i, p in enumerate(raw_paths)
    ]

    max_words = raw.get("max_words")
    if max_words is not None:
        if not _is_int(max_words) or max_words <= 0:
            raise SchemaValidationError(
                f"questions[{index}].max_words must be an integer > 0, got {max_words!r}."
            )
        max_words = int(max_words)

    return QuestionSpec(
        id=qid,
        category=category,
        question=question,
        expected_answer=expected_answer,
        weight=float(weight),
        key_concepts=key_concepts,
        forbidden=forbidden,
        expected_paths=expected_paths,
        max_words=max_words,
    )


def validate_contract_dict(data: dict[str, Any]) -> EvalContract:
    """Validate a dictionary representing an evaluation contract payload.

    Args:
        data: Parsed dictionary from eval.json.

    Returns:
        Validated EvalContract dataclass.

    Raises:
        SchemaValidationError: If validation constraints are violated.
    """
    if not isinstance(data, dict):
        raise SchemaValidationError(
            f"Evaluation contract payload must be a JSON object (dict), got {type(data).__name__}."
        )

    for req in ("schema_version", "project", "questions"):
        if req not in data:
            raise SchemaValidationError(f"Contract payload missing required field '{req}'.")

    schema_version = data["schema_version"]
    if not isinstance(schema_version, str) or schema_version not in SUPPORTED_SCHEMA_VERSIONS:
        raise SchemaValidationError(
            f"Unsupported schema_version: {schema_version!r}. "
            f"Expected one of {SUPPORTED_SCHEMA_VERSIONS}."
        )

    project = _check_non_empty_str(data["project"], "Contract.project")

    raw_language = data.get("language")
    language: str | None = None
    if raw_language is not None:
        language = _check_non_empty_str(raw_language, "Contract.language").strip()

    scoring_weights = _validate_scoring_weights(
        data.get("scoring_weights"),
        "Contract.scoring_weights",
    )

    time_limit = data.get("time_limit_seconds", 180)
    if not _is_int(time_limit) or time_limit <= 0:
        raise SchemaValidationError(
            f"Contract.time_limit_seconds must be an integer > 0, got {time_limit!r}."
        )

    optimal_threshold = data.get("optimal_threshold", 90.0)
    healthy_threshold = data.get("healthy_threshold", 80.0)
    stable_threshold = data.get("stable_threshold", 70.0)
    degraded_threshold = data.get("degraded_threshold", 60.0)

    if not (
        _is_number(optimal_threshold)
        and _is_number(healthy_threshold)
        and _is_number(stable_threshold)
        and _is_number(degraded_threshold)
    ):
        raise SchemaValidationError(
            "optimal_threshold, healthy_threshold, stable_threshold, and degraded_threshold must be numbers."
        )

    optimal_val = float(optimal_threshold)
    healthy_val = float(healthy_threshold)
    stable_val = float(stable_threshold)
    degraded_val = float(degraded_threshold)
    if not (0.0 <= degraded_val < stable_val < healthy_val < optimal_val <= 100.0):
        raise SchemaValidationError(
            "Thresholds must satisfy 0 <= degraded_threshold < stable_threshold < "
            "healthy_threshold < optimal_threshold <= 100, "
            f"got degraded={degraded_threshold!r}, stable={stable_threshold!r}, "
            f"healthy={healthy_threshold!r}, optimal={optimal_threshold!r}."
        )

    raw_questions = data["questions"]
    if not isinstance(raw_questions, (list, tuple)):
        raise SchemaValidationError(
            "Contract.questions must be a list containing between 3 and 15 questions."
        )

    if not (3 <= len(raw_questions) <= 15):
        raise SchemaValidationError(
            f"Contract.questions must contain between 3 and 15 questions, got {len(raw_questions)}."
        )

    questions = [
        _validate_question_dict(q, i) for i, q in enumerate(raw_questions)
    ]

    seen_ids: set[str] = set()
    for q in questions:
        if q.id in seen_ids:
            raise SchemaValidationError(
                f"Duplicate question ID '{q.id}' found in evaluation contract."
            )
        seen_ids.add(q.id)

    return EvalContract(
        schema_version=schema_version,
        project=project,
        time_limit_seconds=int(time_limit),
        optimal_threshold=optimal_val,
        healthy_threshold=healthy_val,
        stable_threshold=stable_val,
        degraded_threshold=degraded_val,
        questions=questions,
        language=language,
        scoring_weights=scoring_weights,
    )


def load_contract(path: str | Path) -> EvalContract:
    """Load and validate an evaluation contract JSON file.

    Args:
        path: Path to eval.json.

    Returns:
        Validated EvalContract instance.

    Raises:
        SchemaValidationError: If file does not exist, JSON is malformed,
            or schema constraints are violated.
    """
    path_obj = Path(path)
    if not path_obj.is_file():
        raise SchemaValidationError(f"Evaluation contract file not found: {path}")

    try:
        with path_obj.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as err:
        raise SchemaValidationError(
            f"Malformed JSON in contract file '{path}': {err}"
        ) from err
    except OSError as err:
        raise SchemaValidationError(
            f"Cannot read contract file '{path}': {err}"
        ) from err

    return validate_contract_dict(data)


def validate_submission_dict(data: dict[str, Any]) -> AnswersSubmission:
    """Validate a dictionary representing an agent answers submission payload.

    Args:
        data: Parsed dictionary from answers.json.

    Returns:
        Validated AnswersSubmission dataclass.

    Raises:
        SchemaValidationError: If validation constraints are violated.
    """
    if not isinstance(data, dict):
        raise SchemaValidationError(
            f"Submission payload must be a JSON object (dict), got {type(data).__name__}."
        )

    for req in ("schema_version", "agent", "answers"):
        if req not in data:
            raise SchemaValidationError(f"Submission payload missing required field '{req}'.")

    schema_version = data["schema_version"]
    if not isinstance(schema_version, str) or schema_version not in SUPPORTED_SCHEMA_VERSIONS:
        raise SchemaValidationError(
            f"Unsupported schema_version: {schema_version!r}. "
            f"Expected one of {SUPPORTED_SCHEMA_VERSIONS}."
        )

    agent = _check_non_empty_str(data["agent"], "Submission.agent")
    commit = data.get("commit", "")
    if not isinstance(commit, str):
        raise SchemaValidationError("Submission.commit must be a string.")

    contaminated = data.get("contaminated", False)
    if not isinstance(contaminated, bool):
        raise SchemaValidationError("Submission.contaminated must be a boolean.")

    elapsed_raw = data.get("elapsed_seconds")
    elapsed_seconds: float | None = None
    if elapsed_raw is not None:
        if not _is_number(elapsed_raw) or elapsed_raw < 0:
            raise SchemaValidationError(
                f"Submission.elapsed_seconds must be >= 0 if provided, got {elapsed_raw!r}."
            )
        elapsed_seconds = float(elapsed_raw)

    raw_answers = data["answers"]
    if not isinstance(raw_answers, (list, tuple)):
        raise SchemaValidationError(
            f"Submission.answers must be a list of AnswerItem objects, got {type(raw_answers).__name__}."
        )

    validated_items: list[AnswerItem] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw_answers):
        if not isinstance(item, dict):
            raise SchemaValidationError(
                f"answers[{idx}] must be a JSON object with 'id' and 'answer', got {type(item).__name__}."
            )
        if "id" not in item:
            raise SchemaValidationError(f"answers[{idx}] missing required field 'id'.")
        if "answer" not in item:
            raise SchemaValidationError(f"answers[{idx}] missing required field 'answer'.")

        qid = _check_non_empty_str(item["id"], f"answers[{idx}].id").strip()
        ans_text = item["answer"]
        if not isinstance(ans_text, str):
            raise SchemaValidationError(
                f"answers[{idx}].answer for question '{qid}' must be a string, got {type(ans_text).__name__}."
            )
        if qid in seen_ids:
            raise SchemaValidationError(
                f"Duplicate answer ID '{qid}' found in submission answers list."
            )
        seen_ids.add(qid)
        validated_items.append(AnswerItem(id=qid, answer=ans_text))

    return AnswersSubmission(
        schema_version=schema_version,
        agent=agent,
        commit=commit,
        contaminated=contaminated,
        answers=validated_items,
        elapsed_seconds=elapsed_seconds,
    )


def load_submission(path: str | Path) -> AnswersSubmission:
    """Load and validate an agent answers submission JSON file.

    Args:
        path: Path to answers.json.

    Returns:
        Validated AnswersSubmission instance.

    Raises:
        SchemaValidationError: If file does not exist, JSON is malformed,
            or schema constraints are violated.
    """
    path_obj = Path(path)
    if not path_obj.is_file():
        raise SchemaValidationError(f"Answers file not found: {path}")

    try:
        with path_obj.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as err:
        raise SchemaValidationError(
            f"Malformed JSON in answers file '{path}': {err}"
        ) from err
    except OSError as err:
        raise SchemaValidationError(
            f"Cannot read answers file '{path}': {err}"
        ) from err

    return validate_submission_dict(data)


__all__ = [
    "AnswerItem",
    "AnswersSubmission",
    "EvalContract",
    "QuestionSpec",
    "SUPPORTED_SCHEMA_VERSIONS",
    "SchemaValidationError",
    "ScoringWeights",
    "VALID_CATEGORIES",
    "load_contract",
    "load_submission",
    "validate_contract_dict",
    "validate_submission_dict",
]
