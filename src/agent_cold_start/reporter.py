"""Report formatting functions for evaluation results (Schema v2.0 / v2.1).

Supports terminal scannable Harness Health Diagnostic reports and
machine-readable JSON output.
"""

from __future__ import annotations

import dataclasses
import json

from agent_cold_start.evaluator import EvaluationReport


def format_text_report(report: EvaluationReport) -> str:
    """Format an EvaluationReport into a Harness Health Diagnostic report.

    Args:
        report: The EvaluationReport instance to format.

    Returns:
        Formatted multi-line diagnostic report string.
    """
    lines: list[str] = [
        "=" * 72,
        "                    HARNESS HEALTH CHECK DIAGNOSTIC",
        "=" * 72,
        f"Harness Health:   {report.health_status}",
        f"Final Score:      {report.final_score:.2f}%",
        (
            f"Thresholds:       OPTIMAL >= {report.optimal_threshold:g}% | "
            f"HEALTHY >= {report.healthy_threshold:g}% | "
            f"STABLE >= {report.stable_threshold:g}% | "
            f"DEGRADED >= {report.degraded_threshold:g}% | "
            f"AT_RISK < {report.degraded_threshold:g}%"
        ),
        f"Understanding:    {report.understanding_score:.2f}%",
    ]

    adj_str = f"+{report.time_adjustment:.2f}" if report.time_adjustment > 0 else f"{report.time_adjustment:.2f}"
    lines.append(f"Time Adjustment:  {adj_str}")

    if report.elapsed_seconds is not None:
        time_status = "PASS" if report.time_passed else "EXCEEDED"
        lines.append(
            f"Elapsed Time:     {report.elapsed_seconds:.1f}s / {report.time_limit_seconds}s [{time_status}]"
        )
    else:
        lines.append(f"Elapsed Time:     N/A (Limit: {report.time_limit_seconds}s)")

    lines.append(f"Project:          {report.project}")
    lines.append(f"Agent:            {report.agent}")

    if report.commit:
        lines.append(f"Commit:           {report.commit}")

    if report.contaminated:
        lines.append("-" * 72)
        lines.append(f">>> CONTAMINATION ALERT: {report.contamination_reason}")

    if report.suspected_contamination and not report.contaminated:
        lines.append("-" * 72)
        lines.append(">>> WARNING: SUSPECTED BENCHMARK CONTAMINATION DETECTED (High Similarity Overlap)")

    lines.append("-" * 72)
    lines.append("QUESTIONS BREAKDOWN:")
    lines.append(
        f"  {'ID':<6} {'Category':<15} {'Score':<8} {'Concepts':<12} {'Paths':<10} {'Safety':<10}"
    )
    lines.append(f"  {'-'*6} {'-'*15} {'-'*8} {'-'*12} {'-'*10} {'-'*10}")

    for qr in report.question_results:
        # Format concepts column
        if qr.concept_score is not None:
            if qr.missing_concepts:
                concepts_str = f"GAP ({len(qr.missing_concepts)})"
            else:
                concepts_str = "PASS (100%)"
        else:
            concepts_str = "N/A"

        # Format paths column
        if qr.path_score is not None:
            if qr.missing_paths:
                paths_str = f"GAP ({len(qr.missing_paths)})"
            else:
                paths_str = "PASS (100%)"
        else:
            paths_str = "N/A"

        # Format safety column
        safety_str = "VIOLATION" if qr.safety_violations else "PASS"

        # Extra annotations
        extra = ""
        if qr.word_count_warning:
            extra = f" [WARN: {qr.word_count}>{qr.max_words} words]"

        lines.append(
            f"  {qr.question_id:<6} {qr.category:<15} {qr.score:5.1f}%   {concepts_str:<12} {paths_str:<10} {safety_str:<10}{extra}"
        )

    # 1. Actionable Section: SAFETY GUARDRAIL VIOLATIONS
    if report.safety_violations:
        lines.append("-" * 72)
        lines.append("SAFETY GUARDRAIL VIOLATIONS:")
        for violation in report.safety_violations:
            lines.append(f"  - {violation}")

    # 2. Actionable Section: DOCUMENTATION / CONCEPT GAPS
    concept_gaps: list[str] = []
    for qr in report.question_results:
        if qr.missing_concepts:
            missed = ", ".join(repr(c) for c in qr.missing_concepts)
            concept_gaps.append(f"[{qr.question_id}] Missing concepts: {missed}")

    if concept_gaps:
        lines.append("-" * 72)
        lines.append("DOCUMENTATION / CONCEPT GAPS:")
        for gap in concept_gaps:
            lines.append(f"  - {gap}")

    # 3. Actionable Section: NAVIGATION / PATH GAPS
    path_gaps: list[str] = []
    for qr in report.question_results:
        for pr in qr.path_results:
            if not pr.mentioned_in_answer and not pr.exists_in_repo:
                path_gaps.append(
                    f"[{qr.question_id}] {pr.path} (NOT MENTIONED, NOT FOUND ON DISK)"
                )
            elif not pr.mentioned_in_answer:
                path_gaps.append(f"[{qr.question_id}] {pr.path} (NOT MENTIONED)")
            elif not pr.exists_in_repo:
                path_gaps.append(f"[{qr.question_id}] {pr.path} (NOT FOUND ON DISK)")

    if path_gaps:
        lines.append("-" * 72)
        lines.append("NAVIGATION / PATH GAPS:")
        for gap in path_gaps:
            lines.append(f"  - {gap}")

    # 4. Actionable Section: UNKNOWN ANSWER IDS
    if report.unknown_answer_ids:
        lines.append("-" * 72)
        lines.append("UNKNOWN ANSWER IDS (IGNORED):")
        for uid in report.unknown_answer_ids:
            lines.append(f"  - {uid!r} did not match any contract question ID")

    lines.append("=" * 72)
    lines.append(f"Harness Health: {report.health_status} (Final Score: {report.final_score:.2f}%)")
    lines.append("=" * 72)

    return "\n".join(lines)


def format_json_report(report: EvaluationReport) -> str:
    """Format an EvaluationReport as pretty-printed JSON.

    Args:
        report: The EvaluationReport instance to serialize.

    Returns:
        JSON string indented with 2 spaces.
    """
    return json.dumps(dataclasses.asdict(report), indent=2)


__all__ = [
    "format_json_report",
    "format_text_report",
]
