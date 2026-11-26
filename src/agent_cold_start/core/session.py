"""Session lifecycle management for cold-start evaluation runs."""

from __future__ import annotations

import json
import math
from pathlib import Path
import tempfile
import time
import uuid

from agent_cold_start.exceptions import SessionError
from agent_cold_start.models.contract import EvalContract
from agent_cold_start.models.submission import SessionState


def create_session(
    baseline_path: str | Path,
    session_file: str | Path | None = None,
) -> SessionState:
    """Create a session timer file and paired answers target path."""
    started_at = time.time()
    resolved_baseline = Path(baseline_path).resolve()
    session_data: dict[str, object] = {
        "started_at": started_at,
        "baseline_path": str(resolved_baseline),
    }
    temp_dir = Path(tempfile.gettempdir())

    if session_file is not None:
        resolved_session = Path(session_file).resolve()
        token = uuid.uuid4().hex[:12]
        answers_file = temp_dir / f"acs_answers_{token}.json"
        session_data["answers_file"] = str(answers_file)
        try:
            resolved_session.write_text(json.dumps(session_data, indent=2), encoding="utf-8")
        except OSError as err:
            raise SessionError(f"Failed to write session file '{resolved_session}': {err}") from err
        return SessionState(
            started_at=started_at,
            baseline_path=resolved_baseline,
            answers_file=answers_file,
            session_file=resolved_session,
        )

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
    except OSError as err:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        raise SessionError(f"Failed to write session file: {err}") from err

    return SessionState(
        started_at=started_at,
        baseline_path=resolved_baseline,
        answers_file=answers_file,
        session_file=tmp_path,
    )


def build_start_payload(contract: EvalContract, session: SessionState) -> dict[str, object]:
    """Build the sanitized JSON payload emitted by the start subcommand."""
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
    payload["session_file"] = str(session.session_file)
    payload["answers_file"] = str(session.answers_file) if session.answers_file is not None else None
    payload["questions"] = sanitized_questions
    return payload


def load_session(
    session_file: str | Path,
    expected_baseline_path: str | Path,
) -> SessionState:
    """Load and validate an existing session state file against the evaluation contract."""
    session_path = Path(session_file).resolve()
    if not session_path.is_file():
        raise SessionError(f"Session file not found: {session_file}")

    try:
        session_data = json.loads(session_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as err:
        raise SessionError(f"Cannot read session file '{session_file}': {err}") from err

    if not isinstance(session_data, dict):
        raise SessionError("Session file must contain a JSON object.")

    started_at = session_data.get("started_at")
    if (
        not isinstance(started_at, (int, float))
        or isinstance(started_at, bool)
        or not math.isfinite(started_at)
    ):
        raise SessionError("Session file missing valid finite 'started_at' timestamp.")

    session_baseline = session_data.get("baseline_path")
    expected_baseline = Path(expected_baseline_path).resolve()
    if (
        not isinstance(session_baseline, str)
        or not session_baseline.strip()
        or Path(session_baseline).resolve() != expected_baseline
    ):
        raise SessionError("Session file 'baseline_path' does not match evaluation contract.")

    raw_answers_file = session_data.get("answers_file")
    answers_file: Path | None = None
    if isinstance(raw_answers_file, str) and raw_answers_file.strip():
        answers_file = Path(raw_answers_file)

    return SessionState(
        started_at=float(started_at),
        baseline_path=expected_baseline,
        answers_file=answers_file,
        session_file=session_path,
    )


def compute_session_elapsed(
    session: SessionState,
    answers_path: str | Path,
    now: float | None = None,
) -> tuple[float | None, str | None]:
    """Compute elapsed seconds from session start and enforce stale-answers check.

    Returns:
        Tuple of (elapsed_seconds_or_none, optional_warning_message).
    """
    current_time = time.time() if now is None else now
    delta = current_time - session.started_at
    if delta < 0:
        return (
            None,
            f"Warning: Negative clock delta ({delta:.2f}s) in session file; ignoring session elapsed time.",
        )

    try:
        answers_mtime = Path(answers_path).stat().st_mtime
    except OSError as err:
        raise SessionError(f"Cannot stat answers file '{answers_path}': {err}") from err

    if answers_mtime < session.started_at - 1.0:
        raise SessionError(
            f"Answers file '{answers_path}' predates the session start "
            "(stale file reuse or a sandbox write failure). Write the answers to the "
            "'answers_file' returned by 'start' using the same shell, then run evaluate. "
            "The session file was preserved."
        )

    return delta, None


def resolve_elapsed_seconds(
    explicit_elapsed: float | None,
    has_session_file: bool,
    session_elapsed: float | None,
    submission_elapsed: float | None,
) -> float | None:
    """Resolve authoritative elapsed_seconds using CLI precedence rules."""
    if explicit_elapsed is not None:
        return float(explicit_elapsed)
    if has_session_file:
        return session_elapsed
    if submission_elapsed is not None:
        return submission_elapsed
    return None


def cleanup_session_file(session_file: Path | None) -> None:
    """Remove a temporary session file only if it resides inside the OS temp directory."""
    if session_file is None:
        return
    resolved_session = session_file.resolve()
    temp_dir = Path(tempfile.gettempdir()).resolve()
    try:
        resolved_session.relative_to(temp_dir)
    except ValueError:
        return
    if resolved_session.is_file():
        resolved_session.unlink(missing_ok=True)


__all__ = [
    "build_start_payload",
    "cleanup_session_file",
    "compute_session_elapsed",
    "create_session",
    "load_session",
    "resolve_elapsed_seconds",
]
