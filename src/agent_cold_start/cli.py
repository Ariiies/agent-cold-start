"""Thin command-line entrypoint for agent-cold-start (Schema v3.0 / v2.0 / v2.1)."""

from __future__ import annotations

import argparse
import dataclasses
import json
import math
from pathlib import Path
import sys

from agent_cold_start import __version__
from agent_cold_start.core.evaluator import evaluate as run_evaluate
from agent_cold_start.core.loader import load_contract, load_submission
from agent_cold_start.core.session import (
    build_start_payload,
    cleanup_session_file,
    compute_session_elapsed,
    create_session,
    load_session,
    resolve_elapsed_seconds,
)
from agent_cold_start.exceptions import (
    AgentColdStartError,
    MatcherError,
    SchemaValidationError,
    SessionError,
)
from agent_cold_start.formatters import format_json_report, format_text_report
from agent_cold_start.models.submission import SessionState


def _cmd_validate(args: argparse.Namespace) -> int:
    """Validate an eval.json specification file."""
    contract = load_contract(args.baseline_path, config_path=args.config)
    num_q = len(contract.questions)
    print(
        f"Valid contract: {contract.project} "
        f"({num_q} question{'s' if num_q != 1 else ''}, {contract.time_limit_seconds}s limit)"
    )
    return 0


def _cmd_start(args: argparse.Namespace) -> int:
    """Start an evaluation session, writing timer state and outputting sanitized questions."""
    contract = load_contract(args.baseline_path, config_path=args.config)
    session = create_session(args.baseline_path, session_file=args.session_file)
    payload = build_start_payload(contract, session)
    print(json.dumps(payload, indent=2))
    return 0


def _cmd_evaluate(args: argparse.Namespace) -> int:
    """Evaluate agent answers against an evaluation contract."""
    contract = load_contract(args.baseline_path, config_path=args.config)
    submission = load_submission(args.answers_path)

    if args.elapsed is not None:
        if not math.isfinite(args.elapsed) or args.elapsed < 0:
            raise SchemaValidationError(
                f"--elapsed must be a finite number >= 0, got {args.elapsed!r}."
            )

    repo_root: Path | None = None
    if args.repo_root is not None:
        repo_root = Path(args.repo_root)
        if not repo_root.is_dir():
            raise SchemaValidationError(
                f"--repo-root directory not found: {args.repo_root}"
            )

    session_state: SessionState | None = None
    session_elapsed: float | None = None
    has_session_file = args.session_file is not None
    if has_session_file:
        session_state = load_session(args.session_file, args.baseline_path)
        session_elapsed, warning = compute_session_elapsed(session_state, args.answers_path)
        if warning is not None:
            sys.stderr.write(f"{warning}\n")

    resolved_elapsed = resolve_elapsed_seconds(
        explicit_elapsed=args.elapsed,
        has_session_file=has_session_file,
        session_elapsed=session_elapsed,
        submission_elapsed=submission.elapsed_seconds,
    )
    if resolved_elapsed != submission.elapsed_seconds:
        submission = dataclasses.replace(submission, elapsed_seconds=resolved_elapsed)

    report = run_evaluate(contract, submission, repo_root=repo_root, strict=args.strict)

    if args.format == "json":
        print(format_json_report(report))
    else:
        print(format_text_report(report))

    if session_state is not None:
        cleanup_session_file(session_state.session_file)

    if report.health_status in ("AT_RISK", "INVALID"):
        return 1
    if args.strict and report.health_status == "DEGRADED":
        return 1
    return 0


def _handle_domain_error(err: AgentColdStartError) -> int:
    """Write formatted domain error to stderr and return exit code 1."""
    if isinstance(err, (SchemaValidationError, SessionError)):
        sys.stderr.write(f"Validation error: {err}\n")
    elif isinstance(err, MatcherError):
        sys.stderr.write(f"Matcher error: {err}\n")
    else:  # pragma: no cover
        sys.stderr.write(f"Error: {err}\n")
    return 1


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser for agent-cold-start CLI."""
    parser = argparse.ArgumentParser(
        prog="agent-cold-start",
        description="Harness Health Check diagnostic CLI for AI agents (Schema v3.0, backward compatible with v2.0 / v2.1).",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    subparsers = parser.add_subparsers(dest="subcommand", help="Available subcommands")

    # validate
    p_val = subparsers.add_parser("validate", help="Validate an evaluation contract (.json/.yaml/.yml)")
    p_val.add_argument("baseline_path", help="Path to eval contract (.json, .yaml, or .yml)")
    p_val.add_argument(
        "--config",
        default=None,
        help="Optional path to config file (defaults to sibling config.yaml, config.yml, or config.json)",
    )

    # start
    p_start = subparsers.add_parser("start", help="Start evaluation session and get sanitized questions")
    p_start.add_argument("baseline_path", help="Path to eval contract (.json, .yaml, or .yml)")
    p_start.add_argument(
        "--config",
        default=None,
        help="Optional path to config file (defaults to sibling config.yaml, config.yml, or config.json)",
    )
    p_start.add_argument(
        "--session-file",
        default=None,
        help="Optional path to write the session timer state",
    )

    # evaluate
    p_eval = subparsers.add_parser("evaluate", help="Evaluate agent answers against evaluation contract")
    p_eval.add_argument("baseline_path", help="Path to eval contract (.json, .yaml, or .yml)")
    p_eval.add_argument("answers_path", help="Path to answers.json")
    p_eval.add_argument(
        "--config",
        default=None,
        help="Optional path to config file (defaults to sibling config.yaml, config.yml, or config.json)",
    )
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

    try:
        if args.subcommand == "validate":
            return _cmd_validate(args)
        if args.subcommand == "start":
            return _cmd_start(args)
        if args.subcommand == "evaluate":
            return _cmd_evaluate(args)
    except AgentColdStartError as err:
        return _handle_domain_error(err)
    except Exception as err:  # pragma: no cover
        sys.stderr.write(f"Unexpected error: {err}\n")
        return 1

    parser.print_help()
    return 1


__all__ = ["build_parser", "main"]
