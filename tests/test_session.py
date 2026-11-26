"""Unit tests for core.session lifecycle management."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import time
import pytest

from agent_cold_start.core.loader import validate_contract_dict
from agent_cold_start.core.session import (
    build_start_payload,
    cleanup_session_file,
    compute_session_elapsed,
    create_session,
    load_session,
    resolve_elapsed_seconds,
)
from agent_cold_start.exceptions import SessionError
from agent_cold_start.models import EvalConfig, SessionState


def test_create_session_atomic_temp_and_explicit_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    isolated_tmp = tmp_path / "sys_tmp"
    isolated_tmp.mkdir()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(isolated_tmp))

    eval_path = tmp_path / "eval.json"
    eval_path.write_text("[]", encoding="utf-8")

    # 1. Atomic temp file creation
    temp_session = create_session(eval_path)
    try:
        assert temp_session.session_file.is_file()
        assert temp_session.baseline_path == eval_path.resolve()
        assert temp_session.answers_file is not None
        assert temp_session.answers_file.name.startswith("acs_answers_")
        assert temp_session.answers_file.parent == isolated_tmp.resolve()
        stored = json.loads(temp_session.session_file.read_text(encoding="utf-8"))
        assert stored["baseline_path"] == str(eval_path.resolve())
        assert stored["answers_file"] == str(temp_session.answers_file)
    finally:
        cleanup_session_file(temp_session.session_file)
        assert not temp_session.session_file.exists()

    # 2. Explicit custom session path outside temp dir is NOT unlinked by cleanup_session_file
    custom_path = tmp_path / "custom_session.json"
    custom_session = create_session(eval_path, session_file=custom_path)
    assert custom_session.session_file == custom_path.resolve()
    assert custom_path.is_file()
    cleanup_session_file(custom_session.session_file)
    assert custom_path.is_file()

    # 3. Unwritable parent path raises SessionError
    bad_path = tmp_path / "nonexistent_dir" / "session.json"
    with pytest.raises(SessionError, match="Failed to write session file"):
        create_session(eval_path, session_file=bad_path)


def test_build_start_payload_language_and_sanitization(tmp_path: Path) -> None:
    session = SessionState(
        started_at=100.0,
        baseline_path=tmp_path / "eval.json",
        answers_file=tmp_path / "answers.json",
        session_file=tmp_path / "session.json",
    )
    questions = [
        {"question": "Q1?", "expected_answer": "Secret answer 1.", "forbidden": ["ban1"]},
        {"question": "Q2?", "expected_answer": "Secret answer 2."},
        {"question": "Q3?", "expected_answer": "Secret answer 3."},
    ]

    # Without language
    c_no_lang = validate_contract_dict(questions, config=EvalConfig(project="proj-a"))
    payload_no_lang = build_start_payload(c_no_lang, session)
    assert "language" not in payload_no_lang
    assert "file paths" in str(payload_no_lang["instructions"]).lower()
    assert "Secret answer" not in json.dumps(payload_no_lang)
    assert "ban1" not in json.dumps(payload_no_lang)

    # With language
    c_es = validate_contract_dict(questions, config=EvalConfig(project="proj-es", language="es"))
    payload_es = build_start_payload(c_es, session)
    assert payload_es["language"] == "es"
    assert "'es'" in str(payload_es["instructions"])


def test_load_session_and_elapsed_checks(tmp_path: Path) -> None:
    baseline = tmp_path / "eval.json"
    baseline.write_text("[]", encoding="utf-8")
    answers = tmp_path / "answers.json"
    answers.write_text("{}", encoding="utf-8")

    started_at = time.time() - 12.0
    session_file = tmp_path / "session.json"
    session_file.write_text(
        json.dumps({
            "started_at": started_at,
            "baseline_path": str(baseline.resolve()),
            "answers_file": str(answers),
        }),
        encoding="utf-8",
    )

    loaded = load_session(session_file, baseline)
    assert loaded.started_at == started_at
    assert loaded.baseline_path == baseline.resolve()
    assert loaded.answers_file == answers

    elapsed, warning = compute_session_elapsed(loaded, answers, now=started_at + 15.0)
    assert warning is None
    assert elapsed == pytest.approx(15.0)

    # Negative clock delta returns (None, warning)
    neg_elapsed, neg_warning = compute_session_elapsed(loaded, answers, now=started_at - 5.0)
    assert neg_elapsed is None
    assert neg_warning is not None
    assert "Negative clock delta" in neg_warning

    # Stale answers file raises SessionError
    stale_mtime = started_at - 30.0
    os.utime(answers, (stale_mtime, stale_mtime))
    with pytest.raises(SessionError, match="predates the session start"):
        compute_session_elapsed(loaded, answers, now=started_at + 10.0)

    # Missing answers file raises SessionError
    with pytest.raises(SessionError, match="Cannot stat answers file"):
        compute_session_elapsed(loaded, tmp_path / "missing_answers.json", now=started_at + 10.0)


@pytest.mark.parametrize(
    "payload,expected_msg",
    [
        ("not json", "Cannot read session file"),
        ("[]", "JSON object"),
        (json.dumps({"baseline_path": "PLACEHOLDER"}), "started_at"),
        (json.dumps({"started_at": True, "baseline_path": "PLACEHOLDER"}), "started_at"),
        (json.dumps({"started_at": 100.0, "baseline_path": "/other/eval.json"}), "does not match"),
    ],
)
def test_load_session_error_cases(
    tmp_path: Path,
    payload: str,
    expected_msg: str,
) -> None:
    baseline = tmp_path / "eval.json"
    baseline.write_text("[]", encoding="utf-8")

    with pytest.raises(SessionError, match="Session file not found"):
        load_session(tmp_path / "missing.json", baseline)

    bad_session = tmp_path / "bad_session.json"
    bad_session.write_text(
        payload.replace("PLACEHOLDER", str(baseline.resolve())),
        encoding="utf-8",
    )
    with pytest.raises(SessionError, match=expected_msg):
        load_session(bad_session, baseline)


def test_resolve_elapsed_seconds_precedence() -> None:
    assert resolve_elapsed_seconds(10.0, True, 20.0, 30.0) == 10.0
    assert resolve_elapsed_seconds(None, True, 20.0, 30.0) == 20.0
    assert resolve_elapsed_seconds(None, True, None, 30.0) is None
    assert resolve_elapsed_seconds(None, False, 20.0, 30.0) == 30.0
    assert resolve_elapsed_seconds(None, False, None, None) is None
