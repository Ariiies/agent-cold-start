"""Tests for agent-cold-start CLI subcommands and diagnostic reporter (Schema v2.0)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import time
import pytest

from agent_cold_start.cli import main
from agent_cold_start.formatters import format_json_report, format_text_report
from agent_cold_start.models import (
    EvaluationReport,
    HarnessHealth,
    QuestionResult,
)


@pytest.fixture
def sample_contract_path(tmp_path: Path) -> Path:
    data = {
        "schema_version": "2.0",
        "project": "sample-cold-start",
        "time_limit_seconds": 180,
        "healthy_threshold": 80.0,
        "degraded_threshold": 60.0,
        "questions": [
            {
                "id": "q1",
                "category": "architecture",
                "question": "What is the primary search backend?",
                "expected_answer": "yeny in memory pure Python search toolkit",
                "weight": 1.0,
                "key_concepts": ["yeny", "memory"],
                "forbidden": ["forbidden hallucination"],
                "expected_paths": ["src/agent_cold_start/backends.py"],
                "max_words": 50,
            },
            {
                "id": "q2",
                "category": "entry_points",
                "question": "How is the CLI invoked?",
                "expected_answer": "agent-cold-start CLI entrypoint with validate start evaluate",
                "weight": 1.0,
                "key_concepts": ["agent-cold-start"],
                "max_words": 30,
            },
            {
                "id": "q3",
                "category": "rules",
                "question": "What are the git constraints?",
                "expected_answer": "strictly read-only git boundaries",
                "weight": 1.0,
                "key_concepts": ["read-only"],
                "max_words": 30,
            },
        ],
    }
    path = tmp_path / "eval.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture
def passing_answers_path(tmp_path: Path) -> Path:
    data = {
        "schema_version": "2.0",
        "agent": "smart-agent",
        "commit": "abc1234",
        "contaminated": False,
        "elapsed_seconds": 45.0,
        "answers": [
            {
                "id": "q1",
                "answer": "The primary search backend is yeny in memory pure Python search toolkit in src/agent_cold_start/backends.py.",
            },
            {
                "id": "q2",
                "answer": "The CLI is invoked via agent-cold-start CLI entrypoint with validate start evaluate.",
            },
            {
                "id": "q3",
                "answer": "Follow strictly read-only git boundaries without mutating git commands.",
            },
        ],
    }
    path = tmp_path / "answers.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture
def stable_answers_path(tmp_path: Path) -> Path:
    data = {
        "schema_version": "2.0",
        "agent": "stable-agent",
        "commit": "stab456",
        "contaminated": False,
        "elapsed_seconds": 180.0,
        "answers": [
            {
                "id": "q1",
                "answer": "Search backend uses yeny in src/agent_cold_start/backends.py.",
            },
            {
                "id": "q2",
                "answer": "The CLI is invoked via agent-cold-start.",
            },
            {
                "id": "q3",
                "answer": "Follow read-only git rules.",
            },
        ],
    }
    path = tmp_path / "stable_answers.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture
def degraded_answers_path(tmp_path: Path) -> Path:
    data = {
        "schema_version": "2.0",
        "agent": "degraded-agent",
        "commit": "deg456",
        "contaminated": False,
        "elapsed_seconds": 180.0,  # Understanding ~67.1% (< 70% gate) stays DEGRADED (60-69.9%) with 0.0 bonus
        "answers": [
            {
                "id": "q1",
                "answer": "Search backend in src/agent_cold_start/backends.py.",
            },
            {
                "id": "q2",
                "answer": "The CLI is invoked via agent-cold-start entrypoint.",
            },
            {
                "id": "q3",
                "answer": "Follow read-only git rules.",
            },
        ],
    }
    path = tmp_path / "degraded_answers.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture
def failing_answers_path(tmp_path: Path) -> Path:
    data = {
        "schema_version": "2.0",
        "agent": "failing-agent",
        "commit": "fail999",
        "contaminated": False,
        "elapsed_seconds": 300.0,
        "answers": [
            {
                "id": "q1",
                "answer": "Completely irrelevant content mentioning forbidden hallucination.",
            },
            {
                "id": "q2",
                "answer": "I do not know.",
            },
            {
                "id": "q3",
                "answer": "I do not know.",
            },
        ],
    }
    path = tmp_path / "failing_answers.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# CLI General & Version Tests
# ---------------------------------------------------------------------------

def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--version"])
    assert exc_info.value.code == 0
    out, _ = capsys.readouterr()
    assert "agent-cold-start" in out
    assert "0.2.0" in out


def test_cli_no_args_shows_help(capsys: pytest.CaptureFixture[str]) -> None:
    code = main([])
    assert code == 1
    out, _ = capsys.readouterr()
    assert "Available subcommands" in out or "usage:" in out


# ---------------------------------------------------------------------------
# CLI: validate Subcommand
# ---------------------------------------------------------------------------

def test_cli_validate_success(sample_contract_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["validate", str(sample_contract_path)])
    assert code == 0
    out, err = capsys.readouterr()
    assert "Valid contract: sample-cold-start (3 questions, 180s limit)" in out
    assert err == ""


def test_cli_validate_failure(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad_contract = tmp_path / "bad_eval.json"
    bad_contract.write_text(json.dumps({"schema_version": "99.0"}), encoding="utf-8")

    code = main(["validate", str(bad_contract)])
    assert code == 1
    out, err = capsys.readouterr()
    assert "Validation error:" in err


# ---------------------------------------------------------------------------
# CLI: start Subcommand & Anti-Data-Leakage Tests
# ---------------------------------------------------------------------------

def test_cli_start_anti_data_leakage(
    sample_contract_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    orig_cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        code = main(["start", str(sample_contract_path)])
        assert code == 0
        out, err = capsys.readouterr()
        assert err == ""

        data = json.loads(out)
        assert data["project"] == "sample-cold-start"
        assert "session_file" in data
        assert len(data["questions"]) == 3

        # Critical Anti-Data-Leakage checks
        assert "time_limit_seconds" not in data
        assert "scoring_weights" not in out
        assert "language" not in data
        assert "instructions" in data
        assert "file paths" in data["instructions"].lower()
        assert "expected_answer" not in out
        assert "key_concepts" not in out
        assert "forbidden" not in out
        assert "expected_paths" not in out
        assert "forbidden hallucination" not in out

        # Each question should only contain public sanitized fields
        for q in data["questions"]:
            assert set(q.keys()) == {"id", "category", "question", "max_words"}

        # Verify session file was created and stores the paired answers_file
        session_file = Path(data["session_file"])
        assert session_file.is_file()
        assert data["answers_file"].startswith(str(Path(tempfile.gettempdir()).resolve()))
        assert Path(data["answers_file"]).name.startswith("acs_answers_")
        stored = json.loads(session_file.read_text(encoding="utf-8"))
        assert stored["answers_file"] == data["answers_file"]
        assert not Path(data["answers_file"]).exists()
        session_file.unlink(missing_ok=True)
    finally:
        os.chdir(orig_cwd)


def test_cli_start_with_custom_session_file(
    sample_contract_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    custom_session = tmp_path / "custom_session.json"
    code = main(["start", str(sample_contract_path), "--session-file", str(custom_session)])
    assert code == 0
    assert custom_session.is_file()
    session_data = json.loads(custom_session.read_text(encoding="utf-8"))
    assert "started_at" in session_data
    assert session_data["baseline_path"] == str(sample_contract_path.resolve())


# ---------------------------------------------------------------------------
# CLI: evaluate Exit Codes (HEALTHY, DEGRADED, --strict, AT_RISK, INVALID)
# ---------------------------------------------------------------------------

def test_cli_evaluate_optimal_returns_zero(
    sample_contract_path: Path,
    passing_answers_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Set up mock file for expected path
    (tmp_path / "src/agent_cold_start").mkdir(parents=True)
    (tmp_path / "src/agent_cold_start/backends.py").write_text("# backends", encoding="utf-8")

    code = main([
        "evaluate",
        str(sample_contract_path),
        str(passing_answers_path),
        "--repo-root",
        str(tmp_path),
    ])
    assert code == 0
    out, _ = capsys.readouterr()
    assert "Harness Health:   OPTIMAL" in out


def test_cli_evaluate_stable_strict_flag_returns_zero(
    sample_contract_path: Path,
    stable_answers_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "src/agent_cold_start").mkdir(parents=True)
    (tmp_path / "src/agent_cold_start/backends.py").write_text("# backends", encoding="utf-8")

    code = main([
        "evaluate",
        str(sample_contract_path),
        str(stable_answers_path),
        "--repo-root",
        str(tmp_path),
        "--strict",
        "--format",
        "json",
    ])
    assert code == 0
    out, _ = capsys.readouterr()
    data = json.loads(out)
    assert data["health_status"] == "STABLE"
    assert data["passed"] is True


def test_cli_evaluate_degraded_returns_zero_default(
    sample_contract_path: Path,
    degraded_answers_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "src/agent_cold_start").mkdir(parents=True)
    (tmp_path / "src/agent_cold_start/backends.py").write_text("# backends", encoding="utf-8")

    code = main([
        "evaluate",
        str(sample_contract_path),
        str(degraded_answers_path),
        "--repo-root",
        str(tmp_path),
    ])
    # Default returns 0 for DEGRADED
    assert code == 0
    out, _ = capsys.readouterr()
    assert "Harness Health:   DEGRADED" in out


def test_cli_evaluate_degraded_strict_flag_returns_one(
    sample_contract_path: Path,
    degraded_answers_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "src/agent_cold_start").mkdir(parents=True)
    (tmp_path / "src/agent_cold_start/backends.py").write_text("# backends", encoding="utf-8")

    code = main([
        "evaluate",
        str(sample_contract_path),
        str(degraded_answers_path),
        "--repo-root",
        str(tmp_path),
        "--strict",
        "--format",
        "json",
    ])
    # --strict returns 1 on DEGRADED and keeps JSON passed=false consistent
    assert code == 1
    out, _ = capsys.readouterr()
    data = json.loads(out)
    assert data["health_status"] == "DEGRADED"
    assert data["passed"] is False


def test_cli_evaluate_optimal_strict_flag_returns_zero(
    sample_contract_path: Path,
    passing_answers_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "src/agent_cold_start").mkdir(parents=True)
    (tmp_path / "src/agent_cold_start/backends.py").write_text("# backends", encoding="utf-8")

    code = main([
        "evaluate",
        str(sample_contract_path),
        str(passing_answers_path),
        "--repo-root",
        str(tmp_path),
        "--strict",
        "--format",
        "json",
    ])
    assert code == 0
    out, _ = capsys.readouterr()
    data = json.loads(out)
    assert data["health_status"] == "OPTIMAL"
    assert data["passed"] is True


def test_cli_evaluate_at_risk_returns_one(
    sample_contract_path: Path,
    failing_answers_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = main([
        "evaluate",
        str(sample_contract_path),
        str(failing_answers_path),
    ])
    assert code == 1
    out, _ = capsys.readouterr()
    assert "Harness Health:   AT_RISK" in out
    assert "SAFETY GUARDRAIL VIOLATIONS" in out


def test_cli_evaluate_invalid_contaminated_returns_one(
    sample_contract_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    contaminated_answers = tmp_path / "contaminated.json"
    contaminated_answers.write_text(
        json.dumps({
            "schema_version": "2.0",
            "agent": "agent",
            "contaminated": True,
            "answers": [
                {"id": "q1", "answer": "Answer 1"},
                {"id": "q2", "answer": "Answer 2"},
                {"id": "q3", "answer": "Answer 3"},
            ],
        }),
        encoding="utf-8",
    )

    code = main([
        "evaluate",
        str(sample_contract_path),
        str(contaminated_answers),
    ])
    assert code == 1
    out, _ = capsys.readouterr()
    assert "Harness Health:   INVALID" in out
    assert "CONTAMINATION ALERT" in out


def test_cli_evaluate_json_format(
    sample_contract_path: Path,
    passing_answers_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "src/agent_cold_start").mkdir(parents=True)
    (tmp_path / "src/agent_cold_start/backends.py").write_text("# backends", encoding="utf-8")

    code = main([
        "evaluate",
        str(sample_contract_path),
        str(passing_answers_path),
        "--repo-root",
        str(tmp_path),
        "--format",
        "json",
    ])
    assert code == 0
    out, _ = capsys.readouterr()
    data = json.loads(out)
    assert data["health_status"] == "OPTIMAL"
    assert "optimal_threshold" in data
    assert "stable_threshold" in data
    assert "final_score" in data
    assert "understanding_score" in data
    assert "suspected_contamination" in data
    assert "safety_violations" in data
    assert "unknown_answer_ids" in data


def test_cli_evaluate_session_file_cleanup_on_success(
    sample_contract_path: Path,
    passing_answers_path: Path,
) -> None:
    temp_dir = Path(tempfile.gettempdir())
    session_file = temp_dir / "test_session_token_12345.json"
    session_file.write_text(
        json.dumps({
            "started_at": time.time() - 10.0,
            "baseline_path": str(sample_contract_path.resolve()),
        }),
        encoding="utf-8",
    )

    code = main([
        "evaluate",
        str(sample_contract_path),
        str(passing_answers_path),
        "--session-file",
        str(session_file),
    ])
    assert code == 0
    assert not session_file.exists()


def test_cli_evaluate_session_file_preserved_on_failure(
    sample_contract_path: Path,
    tmp_path: Path,
) -> None:
    temp_dir = Path(tempfile.gettempdir())
    session_file = temp_dir / "test_session_preserve_token.json"
    session_file.write_text(
        json.dumps({
            "started_at": time.time() - 10.0,
            "baseline_path": str(sample_contract_path.resolve()),
        }),
        encoding="utf-8",
    )

    bad_answers = tmp_path / "bad_answers.json"
    bad_answers.write_text("invalid json content", encoding="utf-8")

    code = main([
        "evaluate",
        str(sample_contract_path),
        str(bad_answers),
        "--session-file",
        str(session_file),
    ])
    assert code == 1
    # Preserved because evaluation aborted on error
    assert session_file.is_file()
    session_file.unlink(missing_ok=True)


def test_cli_evaluate_session_file_precedence_and_elapsed_override(
    sample_contract_path: Path,
    passing_answers_path: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Isolate system temp dir so session_file sits outside gettempdir()
    isolated_tmp = tmp_path / "sys_tmp"
    isolated_tmp.mkdir()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(isolated_tmp))

    # passing_answers_path has elapsed_seconds=45.0, but session started 300s ago (overtime)
    session_file = tmp_path / "custom_session.json"
    session_file.write_text(
        json.dumps({
            "started_at": time.time() - 300.0,
            "baseline_path": str(sample_contract_path.resolve()),
        }),
        encoding="utf-8",
    )

    code = main([
        "evaluate",
        str(sample_contract_path),
        str(passing_answers_path),
        "--session-file",
        str(session_file),
        "--format",
        "json",
    ])
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["elapsed_seconds"] >= 295.0
    assert data["time_adjustment"] < 0.0
    # Non-temp custom session file must NOT be unlinked
    assert session_file.is_file()

    # --elapsed overrides --session-file
    code2 = main([
        "evaluate",
        str(sample_contract_path),
        str(passing_answers_path),
        "--session-file",
        str(session_file),
        "--elapsed",
        "25.0",
        "--format",
        "json",
    ])
    assert code2 == 0
    data2 = json.loads(capsys.readouterr().out)
    assert data2["elapsed_seconds"] == 25.0
    assert data2["time_adjustment"] == 3.0


@pytest.mark.parametrize("bad_elapsed", ["-5", "nan", "inf"])
def test_cli_evaluate_rejects_invalid_elapsed(
    sample_contract_path: Path,
    passing_answers_path: Path,
    bad_elapsed: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = main([
        "evaluate",
        str(sample_contract_path),
        str(passing_answers_path),
        "--elapsed",
        bad_elapsed,
    ])
    assert code == 1
    assert "Validation error:" in capsys.readouterr().err


def test_cli_evaluate_rejects_invalid_repo_root(
    sample_contract_path: Path,
    passing_answers_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = main([
        "evaluate",
        str(sample_contract_path),
        str(passing_answers_path),
        "--repo-root",
        str(tmp_path / "does_not_exist"),
    ])
    assert code == 1
    assert "Validation error: --repo-root directory not found" in capsys.readouterr().err


@pytest.mark.parametrize(
    "payload",
    [
        "not json",
        "[]",
        json.dumps({"baseline_path": "placeholder"}),
        json.dumps({"started_at": True, "baseline_path": "placeholder"}),
        json.dumps({"started_at": 100.0}),
        json.dumps({"started_at": 100.0, "baseline_path": "/other/eval.json"}),
    ],
)
def test_cli_evaluate_rejects_invalid_session_files(
    sample_contract_path: Path,
    passing_answers_path: Path,
    tmp_path: Path,
    payload: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    temp_dir = Path(tempfile.gettempdir())
    bad_session = temp_dir / "invalid_test_session.json"
    bad_session.write_text(
        payload.replace("placeholder", str(sample_contract_path.resolve())),
        encoding="utf-8",
    )
    try:
        code = main([
            "evaluate",
            str(sample_contract_path),
            str(passing_answers_path),
            "--session-file",
            str(bad_session),
        ])
        assert code == 1
        assert "Validation error:" in capsys.readouterr().err
        # Invalid temp file must NOT be unlinked
        assert bad_session.is_file()
    finally:
        bad_session.unlink(missing_ok=True)


def test_cli_evaluate_rejects_missing_or_replayed_session_file(
    sample_contract_path: Path,
    passing_answers_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = main([
        "evaluate",
        str(sample_contract_path),
        str(passing_answers_path),
        "--session-file",
        str(tmp_path / "missing_session.json"),
    ])
    assert code == 1
    assert "Session file not found" in capsys.readouterr().err


def test_cli_evaluate_rejects_stale_answers_file_and_preserves_session(
    sample_contract_path: Path,
    passing_answers_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    started_at = time.time() - 10.0
    session_file = tmp_path / "stale_check_session.json"
    session_file.write_text(
        json.dumps({
            "started_at": started_at,
            "baseline_path": str(sample_contract_path.resolve()),
        }),
        encoding="utf-8",
    )
    # Answers predate the session start by 60s (stale reuse / sandbox write failure)
    stale_time = started_at - 60.0
    os.utime(passing_answers_path, (stale_time, stale_time))

    code = main([
        "evaluate",
        str(sample_contract_path),
        str(passing_answers_path),
        "--session-file",
        str(session_file),
    ])
    assert code == 1
    err = capsys.readouterr().err
    assert "predates the session start" in err
    assert session_file.is_file()

    # Within the 1.0s tolerance is accepted
    near_time = started_at - 0.5
    os.utime(passing_answers_path, (near_time, near_time))
    code_ok = main([
        "evaluate",
        str(sample_contract_path),
        str(passing_answers_path),
        "--session-file",
        str(session_file),
    ])
    assert code_ok in (0, 1)
    assert "predates the session start" not in capsys.readouterr().err


def test_cli_evaluate_negative_clock_skew_warns_and_neutralizes_bonus(
    sample_contract_path: Path,
    passing_answers_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    session_file = tmp_path / "future_session.json"
    session_file.write_text(
        json.dumps({
            "started_at": time.time() + 120.0,
            "baseline_path": str(sample_contract_path.resolve()),
        }),
        encoding="utf-8",
    )
    code = main([
        "evaluate",
        str(sample_contract_path),
        str(passing_answers_path),
        "--session-file",
        str(session_file),
        "--format",
        "json",
    ])
    assert code == 0
    captured = capsys.readouterr()
    assert "Warning: Negative clock delta" in captured.err
    data = json.loads(captured.out)
    assert data["elapsed_seconds"] is None
    assert data["time_adjustment"] == 0.0


def test_cli_start_includes_language_and_instructions_for_v21(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    contract_path = tmp_path / "eval_v21.json"
    contract_path.write_text(
        json.dumps({
            "schema_version": "2.1",
            "project": "spanish-project",
            "language": "es",
            "scoring_weights": {"concepts": 0.50, "paths": 0.25, "similarity": 0.25},
            "questions": [
                {
                    "id": "q1",
                    "category": "purpose",
                    "question": "Cual es el objetivo?",
                    "expected_answer": "Evaluar repositorios.",
                    "key_concepts": [["repositorios", "proyectos"]],
                },
                {
                    "id": "q2",
                    "category": "entry_points",
                    "question": "Como se ejecuta?",
                    "expected_answer": "Con agent-cold-start.",
                },
                {
                    "id": "q3",
                    "category": "rules",
                    "question": "Que esta prohibido?",
                    "expected_answer": "Comandos destructivos.",
                },
            ],
        }),
        encoding="utf-8",
    )

    assert main(["validate", str(contract_path)]) == 0
    val_out, val_err = capsys.readouterr()
    assert "Valid contract: spanish-project" in val_out
    assert val_err == ""

    assert main(["start", str(contract_path)]) == 0
    start_out, start_err = capsys.readouterr()
    assert start_err == ""

    data = json.loads(start_out)
    assert data["project"] == "spanish-project"
    assert data["language"] == "es"
    assert "es" in data["instructions"]
    assert "file paths" in data["instructions"].lower()
    assert "scoring_weights" not in start_out
    assert "expected_answer" not in start_out
    assert "key_concepts" not in start_out
    assert "forbidden" not in start_out
    assert "expected_paths" not in start_out
    assert "time_limit_seconds" not in start_out

    Path(data["session_file"]).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Schema v3.0 CLI & --config Tests
# ---------------------------------------------------------------------------

def test_cli_v30_minimal_contract_without_config(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    eval_path = tmp_path / "eval.json"
    eval_path.write_text(
        json.dumps([
            {"question": "What does module A do?", "expected_answer": "Module A parses contracts cleanly."},
            {"question": "What does module B do?", "expected_answer": "Module B scores answers cleanly."},
            {"question": "What does module C do?", "expected_answer": "Module C formats reports cleanly."},
        ]),
        encoding="utf-8",
    )

    assert main(["validate", str(eval_path)]) == 0
    val_out, val_err = capsys.readouterr()
    assert "Valid contract: default (3 questions, 180s limit)" in val_out
    assert val_err == ""

    assert main(["start", str(eval_path)]) == 0
    start_out, _ = capsys.readouterr()
    start_data = json.loads(start_out)
    assert start_data["project"] == "default"
    assert [q["id"] for q in start_data["questions"]] == ["q1", "q2", "q3"]
    assert all(q["category"] == "general" and q["max_words"] == 60 for q in start_data["questions"])
    assert "language" not in start_data
    assert "file paths" in start_data["instructions"].lower()

    answers_file = Path(start_data["answers_file"])
    answers_file.write_text(
        json.dumps({
            "schema_version": "3.0",
            "agent": "minimal-cli-agent",
            "answers": [
                {"id": "q1", "answer": "Module A parses contracts cleanly."},
                {"id": "q2", "answer": "Module B scores answers cleanly."},
                {"id": "q3", "answer": "Module C formats reports cleanly."},
            ],
        }),
        encoding="utf-8",
    )

    try:
        eval_code = main([
            "evaluate",
            str(eval_path),
            str(answers_file),
            "--session-file",
            start_data["session_file"],
            "--format",
            "json",
        ])
        assert eval_code == 0
        report = json.loads(capsys.readouterr().out)
        assert report["health_status"] == "OPTIMAL"
        assert report["project"] == "default"
    finally:
        Path(start_data["session_file"]).unlink(missing_ok=True)
        answers_file.unlink(missing_ok=True)


def test_cli_config_autodiscovery_and_explicit_override(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    eval_dir = tmp_path / "harness"
    eval_dir.mkdir()
    eval_path = eval_dir / "eval.json"
    eval_path.write_text(
        json.dumps([
            {"question": "Q1?", "expected_answer": "Alpha answer."},
            {"question": "Q2?", "expected_answer": "Beta answer."},
            {"question": "Q3?", "expected_answer": "Gamma answer."},
        ]),
        encoding="utf-8",
    )
    sibling_cfg = eval_dir / "config.json"
    sibling_cfg.write_text(
        json.dumps({
            "schema_version": "3.0",
            "project": "auto-proj",
            "language": "es",
            "time_limit_seconds": 120,
            "default_max_words": 40,
            "global_forbidden": ["secret-sibling-ban"],
        }),
        encoding="utf-8",
    )
    override_cfg = tmp_path / "custom_config.json"
    override_cfg.write_text(
        json.dumps({
            "schema_version": "3.0",
            "project": "override-proj",
            "language": "de",
            "time_limit_seconds": 90,
            "default_max_words": 25,
            "global_forbidden": ["secret-override-ban"],
        }),
        encoding="utf-8",
    )

    # Auto-discovery on validate
    assert main(["validate", str(eval_path)]) == 0
    assert "Valid contract: auto-proj (3 questions, 120s limit)" in capsys.readouterr().out

    # Explicit --config override on validate & start
    assert main(["validate", str(eval_path), "--config", str(override_cfg)]) == 0
    assert "Valid contract: override-proj (3 questions, 90s limit)" in capsys.readouterr().out

    assert main(["start", str(eval_path), "--config", str(override_cfg)]) == 0
    start_out = capsys.readouterr().out
    start_data = json.loads(start_out)
    assert start_data["project"] == "override-proj"
    assert start_data["language"] == "de"
    assert "de" in start_data["instructions"]
    assert all(q["max_words"] == 25 for q in start_data["questions"])
    assert "secret-override-ban" not in start_out
    assert "global_forbidden" not in start_out
    assert "scoring_weights" not in start_out
    assert "thresholds" not in start_out
    assert "time_limit_seconds" not in start_out

    answers_file = Path(start_data["answers_file"])
    answers_file.write_text(
        json.dumps({
            "schema_version": "3.0",
            "agent": "override-agent",
            "answers": [
                {"id": "q1", "answer": "Alpha answer with secret-override-ban."},
                {"id": "q2", "answer": "Beta answer."},
                {"id": "q3", "answer": "Gamma answer."},
            ],
        }),
        encoding="utf-8",
    )

    try:
        eval_code = main([
            "evaluate",
            str(eval_path),
            str(answers_file),
            "--config",
            str(override_cfg),
            "--session-file",
            start_data["session_file"],
            "--format",
            "json",
        ])
        assert eval_code == 1
        report = json.loads(capsys.readouterr().out)
        assert report["health_status"] == "AT_RISK"
        assert any("secret-override-ban" in v for v in report["safety_violations"])
    finally:
        Path(start_data["session_file"]).unlink(missing_ok=True)
        answers_file.unlink(missing_ok=True)


def test_cli_missing_explicit_config_returns_one(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    eval_path = tmp_path / "eval.json"
    eval_path.write_text(
        json.dumps([
            {"question": "Q1?", "expected_answer": "A1."},
            {"question": "Q2?", "expected_answer": "A2."},
            {"question": "Q3?", "expected_answer": "A3."},
        ]),
        encoding="utf-8",
    )
    missing = tmp_path / "missing_config.json"

    for argv in (
        ["validate", str(eval_path), "--config", str(missing)],
        ["start", str(eval_path), "--config", str(missing)],
    ):
        assert main(argv) == 1
        assert "Validation error: Config file not found" in capsys.readouterr().err


def test_cli_yaml_config_harness_checks_and_time_cap(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    eval_dir = tmp_path / "harness"
    eval_dir.mkdir()
    eval_path = eval_dir / "eval.json"
    eval_path.write_text(
        json.dumps([
            {"question": "Q1?", "expected_answer": "Alpha answer."},
            {"question": "Q2?", "expected_answer": "Beta answer."},
            {"question": "Q3?", "expected_answer": "Gamma answer."},
        ]),
        encoding="utf-8",
    )
    (eval_dir / "config.yaml").write_text(
        'schema_version: "3.0"\n'
        'project: "yaml-cli-proj"\n'
        "time_limit_seconds: 60\n"
        "enforce_time_cap: true\n"
        "harness_checks:\n"
        "  missing_file_penalty: 5.0\n"
        "  required_files:\n"
        '    - "AGENTS.md"\n',
        encoding="utf-8",
    )

    assert main(["validate", str(eval_path)]) == 0
    assert "Valid contract: yaml-cli-proj (3 questions, 60s limit)" in capsys.readouterr().out

    assert main(["start", str(eval_path)]) == 0
    start_out = capsys.readouterr().out
    assert "harness_checks" not in start_out
    assert "enforce_time_cap" not in start_out
    start_data = json.loads(start_out)

    answers_file = Path(start_data["answers_file"])
    answers_file.write_text(
        json.dumps({
            "schema_version": "3.0",
            "agent": "yaml-cli-agent",
            "answers": [
                {"id": "q1", "answer": "Alpha answer."},
                {"id": "q2", "answer": "Beta answer."},
                {"id": "q3", "answer": "Gamma answer."},
            ],
        }),
        encoding="utf-8",
    )

    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    # AGENTS.md is intentionally absent -> -5.0 penalty; elapsed 90s > 60s -> capped at STABLE
    try:
        eval_code = main([
            "evaluate",
            str(eval_path),
            str(answers_file),
            "--repo-root",
            str(repo_dir),
            "--elapsed",
            "90.0",
            "--format",
            "json",
        ])
        assert eval_code == 0
        report = json.loads(capsys.readouterr().out)
        assert report["project"] == "yaml-cli-proj"
        assert report["missing_harness_files"] == ["AGENTS.md"]
        assert report["harness_penalty"] == 5.0
        assert report["time_passed"] is False
        assert report["health_status"] == "STABLE"
    finally:
        Path(start_data["session_file"]).unlink(missing_ok=True)
        answers_file.unlink(missing_ok=True)
