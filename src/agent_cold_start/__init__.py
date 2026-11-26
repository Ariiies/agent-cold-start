"""agent_cold_start - Harness Health Check diagnostic tool for AI agents (Schema v2.0 / v2.1)."""

from agent_cold_start.backends import SimilarityBackend, YenyBackend
from agent_cold_start.evaluator import (
    EvaluationReport,
    HarnessHealth,
    PathCheckResult,
    QuestionResult,
    evaluate,
)
from agent_cold_start.reporter import (
    format_json_report,
    format_text_report,
)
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

__version__ = "0.2.0"

__all__ = [
    "AnswerItem",
    "AnswersSubmission",
    "EvalContract",
    "EvaluationReport",
    "HarnessHealth",
    "PathCheckResult",
    "QuestionResult",
    "QuestionSpec",
    "SUPPORTED_SCHEMA_VERSIONS",
    "SchemaValidationError",
    "ScoringWeights",
    "SimilarityBackend",
    "VALID_CATEGORIES",
    "YenyBackend",
    "__version__",
    "evaluate",
    "format_json_report",
    "format_text_report",
    "load_contract",
    "load_submission",
    "validate_contract_dict",
    "validate_submission_dict",
]
