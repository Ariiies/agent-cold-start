"""JSON report formatter for evaluation results."""

from __future__ import annotations

import dataclasses
import json

from agent_cold_start.models.report import EvaluationReport


def format_json_report(report: EvaluationReport) -> str:
    """Format an EvaluationReport as pretty-printed JSON.

    Args:
        report: The EvaluationReport instance to serialize.

    Returns:
        JSON string indented with 2 spaces.
    """
    return json.dumps(dataclasses.asdict(report), indent=2)


__all__ = ["format_json_report"]
