"""Command-line interface for agent-cold-start (Schema v2.0 / v2.1).

Provides validate, start, and evaluate subcommands for automated
repository cold-start evaluation and harness health check diagnostics.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import math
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

    session_data: dict[str, object] = {
        "started_at": time.time(),
        "baseline_path": str(Path(args.baseline_path).resolve()),
    }
    temp_dir = Path(tempfile.gettempdir())

    # Resolve session file location and write atomically for temp files
    if args.session_file:
        session_file = Path(args.session_file).resolve()
        token = uuid.uuid4().hex[:12]
        answers_file = temp_dir / f"acs_answers_{token}.json"
        session_data["answers_file"] = str(answers_file)
        try:
            session_file.write_text(json.dumps(session_data, indent=2), encoding="utf-8")
        except OSError as err:
            sys.stderr.write(f"Failed to write session file '{session_file}': {err}\n")
            return 1
    else:
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                prefix="acs_session_",
                suffix=".json",
                delete=False,
            ) as tmp_f:
                tmp_path = Path(tmp_f.name).resolve()
                token = tmp_path.name[len("acs_session_"):-len(".json")]
                answers_file = tmp_path.parent / f"acs_answers_{token}.json"
                session_data["answers_file"] = str(answers_file)
                json.dump(session_data, tmp_f, indent=2)
            session_file = tmp_path
        except OSError as err:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)
            sys.stderr.write(f"Failed to write session file: {err}\n")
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

    payload: dict[str, object] = {
        "project": contract.project,
    }
    if contract.language is not None:
        payload["language"] = contract.language
        instructions = (
            f"Answer in '{contract.language}'. For every answer, explicitly cite the "
            "exact repository-relative file paths consulted (forward slashes, no leading './')."
        )
    else:
        instructions = (
            "For every answer, explicitly cite the exact repository-relative file paths "
            "consulted (forward slashes, no leading './')."
        )

    payload["instructions"] = instructions
    payload["session_file"] = str(session_file)
    payload["answers_file"] = str(answers_file)
    payload["questions"] = sanitized_questions

    print(json.dumps(payload, indent=2))
    return 0


def _cmd_evaluate(args: argparse.Namespace) -> int:
    """Evaluate agent answers against an evaluation contract."""
    try:
        contract = load_contract(args.baseline_path)
    except SchemaValidationError as err:
        sys.stderr.write(f"Validation error: {err}\n")
        return 1

    try:
        submission = load_submission(args.answers_path)
    except SchemaValidationError as err:
        sys.stderr.write(f"Validation error: {err}\n")
        return 1

    if args.elapsed is not None:
        if not math.isfinite(args.elapsed) or args.elapsed < 0:
            sys.stderr.write(
                f"Validation error: --elapsed must be a finite number >= 0, got {args.elapsed!r}.\n"
            )
            return 1

    repo_root: Path | None = None
    if args.repo_root is not None:
        repo_root = Path(args.repo_root)
        if not repo_root.is_dir():
            sys.stderr.write(
                f"Validation error: --repo-root directory not found: {args.repo_root}\n"
            )
            return 1

    # Read and validate session file if provided (cleanup deferred until report success)
    session_elapsed: float | None = None
    session_to_unlink: Path | None = None
    has_session_file = args.session_file is not None
    if has_session_file:
        session_path = Path(args.session_file).resolve()
        if not session_path.is_file():
            sys.stderr.write(
                f"Validation error: Session file not found: {args.session_file}\n"
            )
            return 1

        try:
            session_data = json.loads(session_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as err:
            sys.stderr.write(
                f"Validation error: Cannot read session file '{args.session_file}': {err}\n"
            )
            return 1

        if not isinstance(session_data, dict):
            sys.stderr.write(
                "Validation error: Session file must contain a JSON object.\n"
            )
            return 1

        started_at = session_data.get("started_at")
        if (
            not isinstance(started_at, (int, float))
            or isinstance(started_at, bool)
            or not math.isfinite(started_at)
        ):
            sys.stderr.write(
                "Validation error: Session file missing valid finite 'started_at' timestamp.\n"
            )
            return 1

        session_baseline = session_data.get("baseline_path")
        expected_baseline = Path(args.baseline_path).resolve()
        if (
            not isinstance(session_baseline, str)
            or not session_baseline.strip()
            or Path(session_baseline).resolve() != expected_baseline
        ):
            sys.stderr.write(
                "Validation error: Session file 'baseline_path' does not match evaluation contract.\n"
            )
            return 1

        delta = time.time() - float(started_at)
        if delta < 0:
            sys.stderr.write(
                f"Warning: Negative clock delta ({delta:.2f}s) in session file; ignoring session elapsed time.\n"
            )
            session_elapsed = None
        else:
            session_elapsed = delta
            # Stale-file guard: answers must not predate the session start
            try:
                answers_mtime = Path(args.answers_path).stat().st_mtime
            except OSError as err:
                sys.stderr.write(
                    f"Validation error: Cannot stat answers file '{args.answers_path}': {err}\n"
                )
                return 1
            if answers_mtime < float(started_at) - 1.0:
                sys.stderr.write(
                    f"Validation error: Answers file '{args.answers_path}' predates the session start "
                    "(stale file reuse or a sandbox write failure). Write the answers to the "
                    "'answers_file' returned by 'start' using the same shell, then run evaluate. "
                    "The session file was preserved.\n"
                )
                return 1

        # Track validated session file for cleanup only if it resides in OS temp dir
        temp_dir = Path(tempfile.gettempdir()).resolve()
        try:
            session_path.relative_to(temp_dir)
            session_to_unlink = session_path
        except ValueError:
            session_to_unlink = None

    # Resolve elapsed_seconds priority:
    # 1. Explicit --elapsed flag
    # 2. --session-file wall-clock delta (authoritative over self-reported JSON)
    # 3. submission.elapsed_seconds (if not None)
    # 4. None
    resolved_elapsed: float | None = None
    if args.elapsed is not None:
        resolved_elapsed = float(args.elapsed)
    elif has_session_file:
        resolved_elapsed = session_elapsed
    elif submission.elapsed_seconds is not None:
        resolved_elapsed = submission.elapsed_seconds

    if resolved_elapsed != submission.elapsed_seconds:
        submission = dataclasses.replace(submission, elapsed_seconds=resolved_elapsed)

    report = run_evaluate(contract, submission, repo_root=repo_root, strict=args.strict)

    if args.format == "json":
        print(format_json_report(report))
    else:
        print(format_text_report(report))

    # Clean up temporary session file ONLY after evaluate() and report formatting complete
    if session_to_unlink is not None and session_to_unlink.is_file():
        session_to_unlink.unlink(missing_ok=True)

    # Health status exit codes:
    # 0 for OPTIMAL, HEALTHY, STABLE, and DEGRADED (unless --strict is set, which fails on DEGRADED)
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
        description="Harness Health Check diagnostic CLI for AI agents (Schema v2.0 / v2.1).",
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
