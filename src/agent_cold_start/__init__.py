"""agent_cold_start - Harness Health Check diagnostic tool for AI agents (Schema v2.0)."""

from agent_cold_start.backends import SimilarityBackend, YenyBackend
from agent_cold_start.evaluator import (
    CriticalFactResult,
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
    AgentAnswers,
    AnswerItem,
    AnswersSubmission,
    BaselineEvaluation,
    CriticalFact,
    EvalContract,
    QuestionSpec,
    SchemaValidationError,
    VALID_CATEGORIES,
    load_answers,
    load_baseline,
    load_contract,
    load_submission,
    validate_answers_dict,
    validate_baseline_dict,
    validate_contract_dict,
    validate_submission_dict,
)

__version__ = "0.2.0"

__all__ = [
    "AgentAnswers",
    "AnswerItem",
    "AnswersSubmission",
    "BaselineEvaluation",
    "CriticalFact",
    "CriticalFactResult",
    "EvalContract",
    "EvaluationReport",
    "HarnessHealth",
    "PathCheckResult",
    "QuestionResult",
    "QuestionSpec",
    "SchemaValidationError",
    "SimilarityBackend",
    "VALID_CATEGORIES",
    "YenyBackend",
    "__version__",
    "evaluate",
    "format_json_report",
    "format_text_report",
    "load_answers",
    "load_baseline",
    "load_contract",
    "load_submission",
    "validate_answers_dict",
    "validate_baseline_dict",
    "validate_contract_dict",
    "validate_submission_dict",
]
