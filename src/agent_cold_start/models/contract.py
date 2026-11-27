"""Contract and configuration dataclasses and validation helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import PureWindowsPath
from typing import Any

from agent_cold_start.exceptions import SchemaValidationError
from agent_cold_start.models.constants import (
    CONFIG_SCHEMA_VERSION,
    DEFAULT_MAX_WORDS,
    HARNESS_CHECKS_KEYS,
    SCORING_WEIGHT_KEYS,
    SCORING_WEIGHT_SUM_TOLERANCE,
    SUPPORTED_SCHEMA_VERSIONS,
    THRESHOLD_KEYS,
    VALID_CATEGORIES,
)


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


def _validate_string_list(raw: Any, field_name: str) -> list[str]:
    """Validate that raw is a list/tuple of non-empty strings, returning stripped items."""
    if not isinstance(raw, (list, tuple)):
        raise SchemaValidationError(f"{field_name} must be a list of strings.")
    return [
        _check_non_empty_str(item, f"{field_name}[{idx}]").strip()
        for idx, item in enumerate(raw)
    ]


@dataclass(frozen=True)
class Thresholds:
    """Health-tier threshold percentages for evaluation classification."""

    optimal: float = 90.0
    healthy: float = 80.0
    stable: float = 70.0
    degraded: float = 60.0

    def __post_init__(self) -> None:
        for key in THRESHOLD_KEYS:
            val = getattr(self, key)
            if not _is_number(val):
                raise SchemaValidationError(
                    f"Thresholds.{key} must be numbers (finite int or float), got {val!r}."
                )
            object.__setattr__(self, key, float(val))

        if not (0.0 <= self.degraded < self.stable < self.healthy < self.optimal <= 100.0):
            raise SchemaValidationError(
                "Thresholds must satisfy 0 <= degraded < stable < healthy < optimal <= 100, "
                f"got degraded={self.degraded!r}, stable={self.stable!r}, "
                f"healthy={self.healthy!r}, optimal={self.optimal!r}."
            )


def _validate_thresholds(
    raw: Any,
    field_name: str = "Config.thresholds",
) -> Thresholds:
    """Validate an optional thresholds mapping into a Thresholds instance."""
    if raw is None:
        return Thresholds()
    if isinstance(raw, Thresholds):
        return raw
    if not isinstance(raw, dict):
        raise SchemaValidationError(
            f"{field_name} must be a JSON object (dict), got {type(raw).__name__}."
        )

    extra_keys = sorted(set(raw.keys()) - set(THRESHOLD_KEYS))
    if extra_keys:
        raise SchemaValidationError(
            f"{field_name} contains unsupported keys: {', '.join(extra_keys)}."
        )

    defaults = Thresholds()
    values: dict[str, float] = {}
    for key in THRESHOLD_KEYS:
        val = raw.get(key, getattr(defaults, key))
        if not _is_number(val):
            raise SchemaValidationError(
                f"{field_name}.{key} must be numbers (finite int or float), got {val!r}."
            )
        values[key] = float(val)

    return Thresholds(**values)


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


@dataclass(frozen=True)
class HarnessChecks:
    """Repository harness file verification configuration."""

    required_files: tuple[str, ...] = ()
    missing_file_penalty: float = 5.0

    def __post_init__(self) -> None:
        if not isinstance(self.required_files, (list, tuple)):
            raise SchemaValidationError(
                "HarnessChecks.required_files must be a list of repository-relative paths."
            )
        validated_files = tuple(
            _validate_expected_path(path, f"HarnessChecks.required_files[{idx}]")
            for idx, path in enumerate(self.required_files)
        )
        object.__setattr__(self, "required_files", validated_files)

        if not _is_number(self.missing_file_penalty) or float(self.missing_file_penalty) < 0.0:
            raise SchemaValidationError(
                "HarnessChecks.missing_file_penalty must be a finite number >= 0.0, "
                f"got {self.missing_file_penalty!r}."
            )
        object.__setattr__(self, "missing_file_penalty", float(self.missing_file_penalty))


def _validate_harness_checks(
    raw: Any,
    field_name: str = "Config.harness_checks",
) -> HarnessChecks:
    """Validate an optional harness_checks mapping into a HarnessChecks instance."""
    if raw is None:
        return HarnessChecks()
    if isinstance(raw, HarnessChecks):
        return raw
    if not isinstance(raw, dict):
        raise SchemaValidationError(
            f"{field_name} must be a mapping (dict), got {type(raw).__name__}."
        )

    extra_keys = sorted(set(raw.keys()) - set(HARNESS_CHECKS_KEYS))
    if extra_keys:
        raise SchemaValidationError(
            f"{field_name} contains unsupported keys: {', '.join(extra_keys)}."
        )

    raw_files = raw.get("required_files")
    if raw_files is None:
        required_files: tuple[str, ...] = ()
    elif not isinstance(raw_files, (list, tuple)):
        raise SchemaValidationError(
            f"{field_name}.required_files must be a list of strings."
        )
    else:
        required_files = tuple(
            _validate_expected_path(path, f"{field_name}.required_files[{idx}]")
            for idx, path in enumerate(raw_files)
        )

    penalty = raw.get("missing_file_penalty", 5.0)
    if not _is_number(penalty) or float(penalty) < 0.0:
        raise SchemaValidationError(
            f"{field_name}.missing_file_penalty must be a finite number >= 0.0, got {penalty!r}."
        )

    return HarnessChecks(
        required_files=required_files,
        missing_file_penalty=float(penalty),
    )


@dataclass(frozen=True)
class EvalConfig:
    """Optional configuration contract for Schema v3.0 (config.yaml / config.yml / config.json)."""

    schema_version: str = CONFIG_SCHEMA_VERSION
    project: str = "default"
    language: str | None = None
    time_limit_seconds: int = 180
    default_max_words: int = DEFAULT_MAX_WORDS
    thresholds: Thresholds = field(default_factory=Thresholds)
    scoring_weights: ScoringWeights = field(default_factory=ScoringWeights)
    global_forbidden: tuple[str, ...] = ()
    harness_checks: HarnessChecks = field(default_factory=HarnessChecks)
    enforce_time_cap: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.schema_version, str) or self.schema_version != CONFIG_SCHEMA_VERSION:
            raise SchemaValidationError(
                f"Unsupported config schema_version: {self.schema_version!r}. "
                f"Expected {CONFIG_SCHEMA_VERSION!r}."
            )
        _check_non_empty_str(self.project, "EvalConfig.project")

        if self.language is not None:
            object.__setattr__(
                self,
                "language",
                _check_non_empty_str(self.language, "EvalConfig.language").strip(),
            )

        if not _is_int(self.time_limit_seconds) or self.time_limit_seconds <= 0:
            raise SchemaValidationError(
                f"EvalConfig.time_limit_seconds must be an integer > 0, got {self.time_limit_seconds!r}."
            )

        if not _is_int(self.default_max_words) or self.default_max_words <= 0:
            raise SchemaValidationError(
                f"EvalConfig.default_max_words must be an integer > 0, got {self.default_max_words!r}."
            )

        if not isinstance(self.enforce_time_cap, bool):
            raise SchemaValidationError(
                f"EvalConfig.enforce_time_cap must be a boolean, got {self.enforce_time_cap!r}."
            )

        object.__setattr__(
            self,
            "thresholds",
            _validate_thresholds(self.thresholds, "EvalConfig.thresholds"),
        )
        object.__setattr__(
            self,
            "scoring_weights",
            _validate_scoring_weights(self.scoring_weights, "EvalConfig.scoring_weights"),
        )
        object.__setattr__(
            self,
            "global_forbidden",
            tuple(_validate_string_list(self.global_forbidden, "EvalConfig.global_forbidden")),
        )
        object.__setattr__(
            self,
            "harness_checks",
            _validate_harness_checks(self.harness_checks, "EvalConfig.harness_checks"),
        )


@dataclass
class EvalContract:
    """Resolved evaluation contract supporting Schema v3.0 and legacy v2.0 / v2.1."""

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
    default_max_words: int = DEFAULT_MAX_WORDS
    global_forbidden: list[str] = field(default_factory=list)
    harness_checks: HarnessChecks = field(default_factory=HarnessChecks)
    enforce_time_cap: bool = True

    @property
    def thresholds(self) -> Thresholds:
        """Return thresholds as a Thresholds dataclass."""
        return Thresholds(
            optimal=self.optimal_threshold,
            healthy=self.healthy_threshold,
            stable=self.stable_threshold,
            degraded=self.degraded_threshold,
        )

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

        if not _is_int(self.default_max_words) or self.default_max_words <= 0:
            raise SchemaValidationError(
                f"EvalContract.default_max_words must be an integer > 0, got {self.default_max_words!r}."
            )

        validated_thresholds = Thresholds(
            optimal=self.optimal_threshold,
            healthy=self.healthy_threshold,
            stable=self.stable_threshold,
            degraded=self.degraded_threshold,
        )
        self.optimal_threshold = validated_thresholds.optimal
        self.healthy_threshold = validated_thresholds.healthy
        self.stable_threshold = validated_thresholds.stable
        self.degraded_threshold = validated_thresholds.degraded

        self.global_forbidden = _validate_string_list(
            self.global_forbidden,
            "EvalContract.global_forbidden",
        )

        if not isinstance(self.enforce_time_cap, bool):
            raise SchemaValidationError(
                f"EvalContract.enforce_time_cap must be a boolean, got {self.enforce_time_cap!r}."
            )
        self.harness_checks = _validate_harness_checks(
            self.harness_checks,
            "EvalContract.harness_checks",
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


__all__ = [
    "EvalConfig",
    "EvalContract",
    "HarnessChecks",
    "QuestionSpec",
    "ScoringWeights",
    "Thresholds",
    "_check_non_empty_str",
    "_is_int",
    "_is_number",
    "_validate_expected_path",
    "_validate_harness_checks",
    "_validate_key_concept_item",
    "_validate_scoring_weights",
    "_validate_string_list",
    "_validate_thresholds",
]
