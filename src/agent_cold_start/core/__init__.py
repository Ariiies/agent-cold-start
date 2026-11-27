"""Core business logic for loading, session lifecycle, scoring, and evaluation."""

from __future__ import annotations

from agent_cold_start.core.contamination import detect_suspected_contamination
from agent_cold_start.core.evaluator import evaluate
from agent_cold_start.core.loader import (
    load_config,
    load_contract,
    load_submission,
    validate_config_dict,
    validate_contract_dict,
    validate_submission_dict,
)
from agent_cold_start.core.scoring import (
    aggregate_understanding_score,
    check_expected_paths,
    check_forbidden_patterns,
    check_harness_files,
    compile_forbidden_pattern,
    compute_question_score,
    compute_time_adjustment,
    determine_health_status,
    merge_forbidden_patterns,
    normalize_expected_path,
    score_key_concepts,
)
from agent_cold_start.core.session import (
    build_start_payload,
    cleanup_session_file,
    compute_session_elapsed,
    create_session,
    load_session,
    resolve_elapsed_seconds,
)

__all__ = [
    "aggregate_understanding_score",
    "build_start_payload",
    "check_expected_paths",
    "check_forbidden_patterns",
    "check_harness_files",
    "cleanup_session_file",
    "compile_forbidden_pattern",
    "compute_question_score",
    "compute_session_elapsed",
    "compute_time_adjustment",
    "create_session",
    "detect_suspected_contamination",
    "determine_health_status",
    "evaluate",
    "load_config",
    "load_contract",
    "load_session",
    "load_submission",
    "merge_forbidden_patterns",
    "normalize_expected_path",
    "resolve_elapsed_seconds",
    "score_key_concepts",
    "validate_config_dict",
    "validate_contract_dict",
    "validate_submission_dict",
]
