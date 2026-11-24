"""Command-line interface for agent-cold-start (Schema v2.0).

Provides validate, start, and evaluate subcommands for automated
repository cold-start evaluation and harness health check diagnostics.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
from pathlib import Path
import sys
import tempfile
import time
import uuid

from agent_cold_start import __version__
from agent_cold_start.evaluator import evaluate as run_evaluate
from agent_cold_start.reporter import format_json_report, format_text_report
from agent_cold_start.schema import (
    SchemaValidationError,
    load_contract,
    load_submission,
)


def _cmd_validate(args: argparse.Namespace) -> int:
    """Validate an eval.json specification file."""
    try:
        contract = load_contract(args.baseline_path)
    except SchemaValidationError as err:
        sys.stderr.write(f"Validation error: {err}\n")
        return 1
    except Exception as err:  # pragma: no cover
        sys.stderr.write(f"Unexpected error: {err}\n")
        return 1

    num_q = len(contract.questions)
    print(
        f"Valid contract: {contract.project} "
        f"({num_q} question{'s' if num_q != 1 else ''}, {contract.time_limit_seconds}s limit)"
    )
    return 0


def _cmd_start(args: argparse.Namespace) -> int:
    """Start an evaluation session, writing timer state and outputting sanitized questions."""
    try:
        contract = load_contract(args.baseline_path)
    except SchemaValidationError as err:
        sys.stderr.write(f"Validation error: {err}\n")
        return 1

    # Resolve session file location
    if args.session_file:
        session_file = Path(args.session_file).resolve()
    else:
        temp_dir = Path(tempfile.gettempdir())
        session_file = temp_dir / f"acs_session_{uuid.uuid4().hex[:12]}.json"

    session_data = {
        "started_at": time.time(),
        "baseline_path": str(Path(args.baseline_path).resolve()),
    }

    try:
        session_file.write_text(json.dumps(session_data, indent=2), encoding="utf-8")
    except OSError as err:
        sys.stderr.write(f"Failed to write session file '{session_file}': {err}\n")
        return 1

    # Anti-Data-Leakage: Output ONLY sanitized questions without time limit
    sanitized_questions = [
        {
            "id": q.id,
            "category": q.category,
            "question": q.question,
            "max_words": q.max_words,
        }
        for q in contract.questions
    ]

    payload = {
        "project": contract.project,
        "session_file": str(session_file),
        "questions": sanitized_questions,
    }

    print(json.dumps(payload, indent=2))
    return 0


def _cmd_evaluate(args: argparse.Namespace) -> int:
    """Evaluate agent answers against an evaluation contract."""
    try:
        contract = load_contract(args.baseline_path)
    except SchemaValidationError as err:
        sys.stderr.write(f"Baseline error: {err}\n")
        return 1

    try:
        submission = load_submission(args.answers_path)
    except SchemaValidationError as err:
        sys.stderr.write(f"Answers error: {err}\n")
        return 1

    # Read session file if provided (compute wall-clock delta; cleanup deferred until report success)
    session_elapsed: float | None = None
    session_to_unlink: Path | None = None
    if args.session_file:
        session_path = Path(args.session_file).resolve()
        if session_path.is_file():
            try:
                session_data = json.loads(session_path.read_text(encoding="utf-8"))
                started_at = session_data.get("started_at")
                if isinstance(started_at, (int, float)):
                    session_elapsed = max(0.0, time.time() - float(started_at))
            except (json.JSONDecodeError, OSError):
                pass

            # Track session file for cleanup if it resides in OS temp dir
            temp_dir = Path(tempfile.gettempdir()).resolve()
            try:
                session_path.relative_to(temp_dir)
                session_to_unlink = session_path
            except ValueError:
                session_to_unlink = None

    # Resolve elapsed_seconds priority:
    # 1. Explicit --elapsed flag
    # 2. submission.elapsed_seconds (if not None)
    # 3. Wall-clock delta from session file
    # 4. None
    resolved_elapsed: float | None = None
    if args.elapsed is not None:
        resolved_elapsed = max(0.0, float(args.elapsed))
    elif submission.elapsed_seconds is not None:
        resolved_elapsed = submission.elapsed_seconds
    elif session_elapsed is not None:
        resolved_elapsed = session_elapsed

    if resolved_elapsed != submission.elapsed_seconds:
        submission = dataclasses.replace(submission, elapsed_seconds=resolved_elapsed)

    repo_root = Path(args.repo_root) if args.repo_root else None
    report = run_evaluate(contract, submission, repo_root=repo_root)

    if args.format == "json":
        print(format_json_report(report))
    else:
        print(format_text_report(report))

    # Clean up temporary session file ONLY after evaluate() and report formatting complete
    if session_to_unlink is not None and session_to_unlink.is_file():
        session_to_unlink.unlink(missing_ok=True)

    # Health status exit codes:
    # 0 for HEALTHY and DEGRADED (unless --strict is set, which fails on DEGRADED)
    # 1 for AT_RISK or INVALID
    if report.health_status in ("AT_RISK", "INVALID"):
        return 1
    if args.strict and report.health_status == "DEGRADED":
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser for agent-cold-start CLI."""
    parser = argparse.ArgumentParser(
        prog="agent-cold-start",
        description="Harness Health Check diagnostic CLI for AI agents (Schema v2.0).",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    subparsers = parser.add_subparsers(dest="subcommand", help="Available subcommands")

    # validate
    p_val = subparsers.add_parser("validate", help="Validate an evaluation contract JSON")
    p_val.add_argument("baseline_path", help="Path to eval.json")

    # start
    p_start = subparsers.add_parser("start", help="Start evaluation session and get sanitized questions")
    p_start.add_argument("baseline_path", help="Path to eval.json")
    p_start.add_argument(
        "--session-file",
        default=None,
        help="Optional path to write the session timer state",
    )

    # evaluate
    p_eval = subparsers.add_parser("evaluate", help="Evaluate agent answers against evaluation contract")
    p_eval.add_argument("baseline_path", help="Path to eval.json")
    p_eval.add_argument("answers_path", help="Path to answers.json")
    p_eval.add_argument(
        "--repo-root",
        default=None,
        help="Path to repository root for path existence verification",
    )
    p_eval.add_argument(
        "--elapsed",
        type=float,
        default=None,
        help="Explicit elapsed time in seconds override",
    )
    p_eval.add_argument(
        "--session-file",
        default=None,
        help="Path to session timer file to compute elapsed duration",
    )
    p_eval.add_argument(
        "--strict",
        action="store_true",
        default=False,
        help="Strict mode: exit with code 1 if health status is DEGRADED",
    )
    p_eval.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output format: text (default) or json",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.subcommand == "validate":
        return _cmd_validate(args)
    if args.subcommand == "start":
        return _cmd_start(args)
    if args.subcommand == "evaluate":
        return _cmd_evaluate(args)

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
