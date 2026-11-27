"""agent_cold_start - Harness Health Check diagnostic tool for AI agents (Schema v3.0, backward compatible with v2.0 / v2.1)."""

from __future__ import annotations

from agent_cold_start.matchers import DefaultMatcher, TextMatcher
from agent_cold_start.core import (
    evaluate,
    load_config,
    load_contract,
    load_submission,
    validate_config_dict,
    validate_contract_dict,
    validate_submission_dict,
)
from agent_cold_start.exceptions import (
    AgentColdStartError,
    MatcherError,
    SchemaValidationError,
    SessionError,
)
from agent_cold_start.formatters import format_json_report, format_text_report
from agent_cold_start.models import (
    AnswerItem,
    AnswersSubmission,
    CONFIG_FILENAMES,
    CONFIG_SCHEMA_VERSION,
    DEFAULT_MAX_WORDS,
    EvalConfig,
    EvalContract,
    EvaluationReport,
    HARNESS_CHECKS_KEYS,
    HarnessChecks,
    HarnessHealth,
    LEGACY_CONTRACT_SCHEMA_VERSIONS,
    PathCheckResult,
    QuestionResult,
    QuestionSpec,
    SUPPORTED_SCHEMA_VERSIONS,
    ScoringWeights,
    SessionState,
    Thresholds,
    VALID_CATEGORIES,
)

__version__ = "0.2.0"

__all__ = [
    "AgentColdStartError",
    "AnswerItem",
    "AnswersSubmission",
    "CONFIG_FILENAMES",
    "CONFIG_SCHEMA_VERSION",
    "DEFAULT_MAX_WORDS",
    "DefaultMatcher",
    "EvalConfig",
    "EvalContract",
    "EvaluationReport",
    "HARNESS_CHECKS_KEYS",
    "HarnessChecks",
    "HarnessHealth",
    "LEGACY_CONTRACT_SCHEMA_VERSIONS",
    "MatcherError",
    "PathCheckResult",
    "QuestionResult",
    "QuestionSpec",
    "SUPPORTED_SCHEMA_VERSIONS",
    "SchemaValidationError",
    "ScoringWeights",
    "SessionError",
    "SessionState",
    "TextMatcher",
    "Thresholds",
    "VALID_CATEGORIES",
    "__version__",
    "evaluate",
    "format_json_report",
    "format_text_report",
    "load_config",
    "load_contract",
    "load_submission",
    "validate_config_dict",
    "validate_contract_dict",
    "validate_submission_dict",
]
