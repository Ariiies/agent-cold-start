"""Contract, configuration, and submission JSON/YAML loaders and validators."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None  # type: ignore[assignment]

from agent_cold_start.exceptions import SchemaValidationError
from agent_cold_start.models.constants import (
    CONFIG_FILENAMES,
    CONFIG_SCHEMA_VERSION,
    DEFAULT_MAX_WORDS,
    LEGACY_CONTRACT_SCHEMA_VERSIONS,
    SUPPORTED_SCHEMA_VERSIONS,
    THRESHOLD_KEYS,
    VALID_CATEGORIES,
)
from agent_cold_start.models.contract import (
    EvalConfig,
    EvalContract,
    HarnessChecks,
    QuestionSpec,
    ScoringWeights,
    Thresholds,
    _check_non_empty_str,
    _is_int,
    _is_number,
    _validate_expected_path,
    _validate_harness_checks,
    _validate_key_concept_item,
    _validate_scoring_weights,
    _validate_string_list,
    _validate_thresholds,
)
from agent_cold_start.models.submission import AnswerItem, AnswersSubmission


def _validate_question_dict(
    raw: Any,
    index: int,
    default_max_words: int = DEFAULT_MAX_WORDS,
) -> QuestionSpec:
    """Validate a raw dictionary into a QuestionSpec."""
    if not isinstance(raw, dict):
        raise SchemaValidationError(
            f"questions[{index}] must be a dictionary, got {type(raw).__name__}."
        )

    for req in ("question", "expected_answer"):
        if req not in raw:
            raise SchemaValidationError(
                f"questions[{index}] missing required field '{req}'."
            )

    if "id" in raw:
        qid = _check_non_empty_str(raw["id"], f"questions[{index}].id").strip()
    else:
        qid = f"q{index + 1}"

    if "category" in raw:
        category = _check_non_empty_str(raw["category"], f"questions[{index}].category")
        if category not in VALID_CATEGORIES:
            raise SchemaValidationError(
                f"questions[{index}].category must be one of {VALID_CATEGORIES}, got {category!r}."
            )
    else:
        category = "general"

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

    if "max_words" in raw:
        max_words = raw["max_words"]
        if max_words is not None:
            if not _is_int(max_words) or max_words <= 0:
                raise SchemaValidationError(
                    f"questions[{index}].max_words must be an integer > 0, got {max_words!r}."
                )
            max_words = int(max_words)
    else:
        max_words = default_max_words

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


def _validate_question_list(
    raw_questions: Any,
    default_max_words: int = DEFAULT_MAX_WORDS,
    field_name: str = "Contract.questions",
) -> list[QuestionSpec]:
    """Validate a list of question dicts and enforce count and unique-ID constraints."""
    if not isinstance(raw_questions, (list, tuple)):
        raise SchemaValidationError(
            f"{field_name} must be a list containing between 3 and 15 questions."
        )

    if not (3 <= len(raw_questions) <= 15):
        raise SchemaValidationError(
            f"{field_name} must contain between 3 and 15 questions, got {len(raw_questions)}."
        )

    questions = [
        _validate_question_dict(q, i, default_max_words=default_max_words)
        for i, q in enumerate(raw_questions)
    ]

    seen_ids: set[str] = set()
    for q in questions:
        if q.id in seen_ids:
            raise SchemaValidationError(
                f"Duplicate question ID '{q.id}' found in evaluation contract."
            )
        seen_ids.add(q.id)

    return questions


def validate_config_dict(data: dict[str, Any]) -> EvalConfig:
    """Validate a dictionary representing an optional Schema v3.0 config payload."""
    if not isinstance(data, dict):
        raise SchemaValidationError(
            f"Configuration payload must be a mapping (dict), got {type(data).__name__}."
        )

    schema_version = data.get("schema_version", CONFIG_SCHEMA_VERSION)
    if not isinstance(schema_version, str) or schema_version != CONFIG_SCHEMA_VERSION:
        raise SchemaValidationError(
            f"Unsupported config schema_version: {schema_version!r}. "
            f"Expected {CONFIG_SCHEMA_VERSION!r}."
        )

    if "project" in data:
        project = _check_non_empty_str(data["project"], "Config.project")
    else:
        project = "default"

    raw_language = data.get("language")
    language: str | None = None
    if raw_language is not None:
        language = _check_non_empty_str(raw_language, "Config.language").strip()

    time_limit = data.get("time_limit_seconds", 180)
    if not _is_int(time_limit) or time_limit <= 0:
        raise SchemaValidationError(
            f"Config.time_limit_seconds must be an integer > 0, got {time_limit!r}."
        )

    default_max_words = data.get("default_max_words", DEFAULT_MAX_WORDS)
    if not _is_int(default_max_words) or default_max_words <= 0:
        raise SchemaValidationError(
            f"Config.default_max_words must be an integer > 0, got {default_max_words!r}."
        )

    enforce_time_cap = data.get("enforce_time_cap", True)
    if not isinstance(enforce_time_cap, bool):
        raise SchemaValidationError(
            f"Config.enforce_time_cap must be a boolean, got {enforce_time_cap!r}."
        )

    thresholds = _validate_thresholds(data.get("thresholds"), "Config.thresholds")
    scoring_weights = _validate_scoring_weights(
        data.get("scoring_weights"),
        "Config.scoring_weights",
    )
    raw_global_forbidden = data.get("global_forbidden", [])
    if raw_global_forbidden is None:
        raw_global_forbidden = []
    global_forbidden = tuple(
        _validate_string_list(raw_global_forbidden, "Config.global_forbidden")
    )
    harness_checks = _validate_harness_checks(
        data.get("harness_checks"),
        "Config.harness_checks",
    )

    return EvalConfig(
        schema_version=schema_version,
        project=project,
        language=language,
        time_limit_seconds=int(time_limit),
        default_max_words=int(default_max_words),
        thresholds=thresholds,
        scoring_weights=scoring_weights,
        global_forbidden=global_forbidden,
        harness_checks=harness_checks,
        enforce_time_cap=enforce_time_cap,
    )


def _validate_legacy_contract_dict(
    data: dict[str, Any],
    config: EvalConfig | None = None,
    raw_config: dict[str, Any] | None = None,
) -> EvalContract:
    """Validate a legacy Schema v2.0 / v2.1 object contract with optional config overlay."""
    for req in ("schema_version", "project", "questions"):
        if req not in data:
            raise SchemaValidationError(f"Contract payload missing required field '{req}'.")

    schema_version = data["schema_version"]
    if not isinstance(schema_version, str) or schema_version not in LEGACY_CONTRACT_SCHEMA_VERSIONS:
        raise SchemaValidationError(
            f"Unsupported schema_version: {schema_version!r}. "
            f"Expected one of {LEGACY_CONTRACT_SCHEMA_VERSIONS} for object contracts "
            "(or use a top-level JSON array for Schema 3.0)."
        )

    legacy_project = _check_non_empty_str(data["project"], "Contract.project")
    if config is not None and raw_config is not None and "project" in raw_config:
        project = config.project
    else:
        project = legacy_project

    if config is not None and raw_config is not None and "language" in raw_config:
        language = config.language
    elif "language" in data:
        raw_language = data["language"]
        language = (
            _check_non_empty_str(raw_language, "Contract.language").strip()
            if raw_language is not None
            else None
        )
    elif config is not None:
        language = config.language
    else:
        language = None

    if config is not None and raw_config is not None and "scoring_weights" in raw_config:
        scoring_weights = config.scoring_weights
    elif "scoring_weights" in data and data["scoring_weights"] is not None:
        scoring_weights = _validate_scoring_weights(
            data["scoring_weights"],
            "Contract.scoring_weights",
        )
    elif config is not None:
        scoring_weights = config.scoring_weights
    else:
        scoring_weights = ScoringWeights()

    if config is not None and raw_config is not None and "time_limit_seconds" in raw_config:
        time_limit = config.time_limit_seconds
    elif "time_limit_seconds" in data:
        time_limit = data["time_limit_seconds"]
    elif config is not None:
        time_limit = config.time_limit_seconds
    else:
        time_limit = 180

    if not _is_int(time_limit) or time_limit <= 0:
        raise SchemaValidationError(
            f"Contract.time_limit_seconds must be an integer > 0, got {time_limit!r}."
        )

    raw_cfg_thresholds = raw_config.get("thresholds") if isinstance(raw_config, dict) else None
    threshold_values: dict[str, float] = {}
    defaults = Thresholds()
    for key in THRESHOLD_KEYS:
        legacy_key = f"{key}_threshold"
        if isinstance(raw_cfg_thresholds, dict) and key in raw_cfg_thresholds and config is not None:
            threshold_values[key] = getattr(config.thresholds, key)
        elif legacy_key in data:
            val = data[legacy_key]
            if not _is_number(val):
                raise SchemaValidationError(
                    "optimal_threshold, healthy_threshold, stable_threshold, and degraded_threshold must be numbers."
                )
            threshold_values[key] = float(val)
        elif config is not None:
            threshold_values[key] = getattr(config.thresholds, key)
        else:
            threshold_values[key] = getattr(defaults, key)

    thresholds = Thresholds(**threshold_values)

    default_max_words = config.default_max_words if config is not None else DEFAULT_MAX_WORDS
    global_forbidden = list(config.global_forbidden) if config is not None else []

    if config is not None and raw_config is not None and "harness_checks" in raw_config:
        harness_checks = config.harness_checks
    elif "harness_checks" in data and data["harness_checks"] is not None:
        harness_checks = _validate_harness_checks(
            data["harness_checks"],
            "Contract.harness_checks",
        )
    elif config is not None:
        harness_checks = config.harness_checks
    else:
        harness_checks = HarnessChecks()

    if config is not None and raw_config is not None and "enforce_time_cap" in raw_config:
        enforce_time_cap = config.enforce_time_cap
    elif "enforce_time_cap" in data:
        enforce_time_cap = data["enforce_time_cap"]
    elif config is not None:
        enforce_time_cap = config.enforce_time_cap
    else:
        enforce_time_cap = True

    if not isinstance(enforce_time_cap, bool):
        raise SchemaValidationError(
            f"Contract.enforce_time_cap must be a boolean, got {enforce_time_cap!r}."
        )

    questions = _validate_question_list(
        data["questions"],
        default_max_words=default_max_words,
        field_name="Contract.questions",
    )

    return EvalContract(
        schema_version=schema_version,
        project=project,
        time_limit_seconds=int(time_limit),
        optimal_threshold=thresholds.optimal,
        healthy_threshold=thresholds.healthy,
        stable_threshold=thresholds.stable,
        degraded_threshold=thresholds.degraded,
        questions=questions,
        language=language,
        scoring_weights=scoring_weights,
        default_max_words=default_max_words,
        global_forbidden=global_forbidden,
        harness_checks=harness_checks,
        enforce_time_cap=enforce_time_cap,
    )


def validate_contract_dict(
    data: dict[str, Any] | list[Any],
    config: EvalConfig | None = None,
) -> EvalContract:
    """Validate a Schema v3.0 array or legacy Schema v2.0 / v2.1 object payload.

    Args:
        data: Parsed payload from eval contract (list for v3.0, dict for v2.0/v2.1).
        config: Optional validated EvalConfig from config.yaml/yml/json.

    Returns:
        Validated EvalContract dataclass.

    Raises:
        SchemaValidationError: If validation constraints are violated.
    """
    if isinstance(data, list):
        cfg = config if config is not None else EvalConfig()
        questions = _validate_question_list(
            data,
            default_max_words=cfg.default_max_words,
            field_name="Contract",
        )
        return EvalContract(
            schema_version=cfg.schema_version,
            project=cfg.project,
            time_limit_seconds=cfg.time_limit_seconds,
            optimal_threshold=cfg.thresholds.optimal,
            healthy_threshold=cfg.thresholds.healthy,
            stable_threshold=cfg.thresholds.stable,
            degraded_threshold=cfg.thresholds.degraded,
            questions=questions,
            language=cfg.language,
            scoring_weights=cfg.scoring_weights,
            default_max_words=cfg.default_max_words,
            global_forbidden=list(cfg.global_forbidden),
            harness_checks=cfg.harness_checks,
            enforce_time_cap=cfg.enforce_time_cap,
        )

    if isinstance(data, dict):
        return _validate_legacy_contract_dict(data, config=config)

    raise SchemaValidationError(
        "Evaluation contract payload must be a JSON array (list) or legacy JSON object (dict), "
        f"got {type(data).__name__}."
    )


def _read_json_file(path: str | Path, not_found_label: str, error_label: str) -> Any:
    """Read and parse a JSON file, raising SchemaValidationError on I/O or syntax errors."""
    path_obj = Path(path)
    if not path_obj.is_file():
        raise SchemaValidationError(f"{not_found_label} not found: {path}")

    try:
        with path_obj.open("r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as err:
        raise SchemaValidationError(
            f"Malformed JSON in {error_label} '{path}': {err}"
        ) from err
    except OSError as err:
        raise SchemaValidationError(
            f"Cannot read {error_label} '{path}': {err}"
        ) from err


def _read_structured_file(path: str | Path, not_found_label: str, error_label: str) -> Any:
    """Read and parse a YAML (.yaml/.yml) or JSON file."""
    path_obj = Path(path)
    if not path_obj.is_file():
        raise SchemaValidationError(f"{not_found_label} not found: {path}")

    if path_obj.suffix.lower() in (".yaml", ".yml"):
        if yaml is None:
            raise SchemaValidationError(
                f"PyYAML is required to load YAML {error_label} '{path}'. Install pyyaml>=6.0."
            )
        try:
            with path_obj.open("r", encoding="utf-8") as f:
                return yaml.safe_load(f)
        except yaml.YAMLError as err:
            raise SchemaValidationError(
                f"Malformed YAML in {error_label} '{path}': {err}"
            ) from err
        except OSError as err:
            raise SchemaValidationError(
                f"Cannot read {error_label} '{path}': {err}"
            ) from err

    return _read_json_file(path_obj, not_found_label, error_label)


def _load_config_raw(path: str | Path) -> tuple[dict[str, Any], EvalConfig]:
    """Load and validate a config file (.yaml/.yml/.json), returning raw dict and EvalConfig."""
    path_obj = Path(path)
    data = _read_structured_file(path_obj, "Config file", "config file")
    if data is None and path_obj.suffix.lower() in (".yaml", ".yml"):
        data = {}
    config = validate_config_dict(data)
    return data, config


def load_config(path: str | Path) -> EvalConfig:
    """Load and validate an optional Schema v3.0 config file (.yaml/.yml/.json)."""
    _, config = _load_config_raw(path)
    return config


def load_contract(
    path: str | Path,
    config_path: str | Path | None = None,
) -> EvalContract:
    """Load and validate an evaluation contract file (.json/.yaml/.yml) with config discovery.

    Args:
        path: Path to eval contract file.
        config_path: Optional explicit path to config file. If omitted, checks sibling
            config.yaml, config.yml, and config.json next to the eval file before
            falling back to built-in defaults.

    Returns:
        Validated EvalContract instance.

    Raises:
        SchemaValidationError: If file does not exist, syntax is malformed,
            or schema constraints are violated.
    """
    path_obj = Path(path)
    data = _read_structured_file(path_obj, "Evaluation contract file", "contract file")

    raw_config: dict[str, Any] | None = None
    config: EvalConfig | None = None
    if config_path is not None:
        raw_config, config = _load_config_raw(config_path)
    else:
        for cfg_name in CONFIG_FILENAMES:
            sibling_config = path_obj.parent / cfg_name
            if sibling_config.is_file():
                raw_config, config = _load_config_raw(sibling_config)
                break

    if isinstance(data, list):
        return validate_contract_dict(data, config=config)
    if isinstance(data, dict):
        return _validate_legacy_contract_dict(data, config=config, raw_config=raw_config)

    raise SchemaValidationError(
        "Evaluation contract payload must be a JSON array (list) or legacy JSON object (dict), "
        f"got {type(data).__name__}."
    )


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
    data = _read_json_file(path, "Answers file", "answers file")
    return validate_submission_dict(data)


__all__ = [
    "load_config",
    "load_contract",
    "load_submission",
    "validate_config_dict",
    "validate_contract_dict",
    "validate_submission_dict",
]
