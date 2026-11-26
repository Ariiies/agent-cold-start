"""End-to-end integration tests for agent-cold-start (Schema v3.0 & legacy v2.0)."""

from __future__ import annotations

import json
from pathlib import Path
import pytest

from agent_cold_start.cli import main


def test_end_to_end_cli_lifecycle(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Exercise complete CLI workflow on Schema v3.0 example: validate -> start -> evaluate."""
    repo_root = Path(__file__).resolve().parent.parent
    eval_path = repo_root / "examples/basic/eval.json"
    config_path = repo_root / "examples/basic/config.json"
    answers_path = repo_root / "examples/basic/answers.json"

    assert eval_path.is_file(), f"Missing example evaluation contract at {eval_path}"
    assert config_path.is_file(), f"Missing example config at {config_path}"
    assert answers_path.is_file(), f"Missing example answers at {answers_path}"

    # Set up mock repository structure inside tmp_path matching expected_paths
    (tmp_path / "src/agent_cold_start/matchers").mkdir(parents=True)
    (tmp_path / "src/agent_cold_start/matchers/default.py").write_text("# default matcher", encoding="utf-8")
    (tmp_path / "src/agent_cold_start/cli.py").write_text("# cli", encoding="utf-8")
    (tmp_path / "skill/cold-start-test").mkdir(parents=True)
    (tmp_path / "skill/cold-start-test/SKILL.md").write_text("# skill", encoding="utf-8")

    initial_tmp_files = {p.relative_to(tmp_path) for p in tmp_path.rglob("*")}

    # 1. Step 1: validate (auto-discovers examples/basic/config.json)
    val_code = main(["validate", str(eval_path)])
    assert val_code == 0
    val_out, val_err = capsys.readouterr()
    assert "Valid contract: agent-cold-start (3 questions, 180s limit)" in val_out
    assert val_err == ""

    # 2. Step 2: start (capture sanitized questions + session_file)
    start_code = main(["start", str(eval_path)])
    assert start_code == 0
    start_out, start_err = capsys.readouterr()
    assert start_err == ""

    sanitized = json.loads(start_out)
    assert sanitized["project"] == "agent-cold-start"
    assert sanitized["language"] == "en"
    assert "instructions" in sanitized
    assert len(sanitized["questions"]) == 3
    assert [q["id"] for q in sanitized["questions"]] == ["q1", "q2", "q3"]
    assert sanitized["questions"][0]["max_words"] == 60
    assert sanitized["questions"][1]["max_words"] == 50
    session_file = sanitized["session_file"]
    assert Path(session_file).is_file()

    # Session-scoped answers_file is emitted and persisted in the session JSON
    answers_file = Path(sanitized["answers_file"])
    assert answers_file.name.startswith("acs_answers_")
    assert Path(session_file).name[len("acs_session_"):] == answers_file.name[len("acs_answers_"):]
    stored = json.loads(Path(session_file).read_text(encoding="utf-8"))
    assert stored["answers_file"] == str(answers_file)
    assert not answers_file.exists()

    # Agent writes answers to the exact answers_file AFTER start
    answers_file.write_text(answers_path.read_text(encoding="utf-8"), encoding="utf-8")

    # Verify Anti-Data-Leakage constraints:
    assert "time_limit_seconds" not in sanitized
    assert "scoring_weights" not in start_out
    assert "global_forbidden" not in start_out
    assert "thresholds" not in start_out
    assert "expected_answer" not in start_out
    assert "key_concepts" not in start_out
    assert "forbidden" not in start_out
    assert "expected_paths" not in start_out
    assert "sqlite" not in start_out
    assert "git push" not in start_out

    for q in sanitized["questions"]:
        assert set(q.keys()) == {"id", "category", "question", "max_words"}

    # 3. Step 3: evaluate with mock repo-root and session-file
    eval_code = main([
        "evaluate",
        str(eval_path),
        str(answers_file),
        "--repo-root",
        str(tmp_path),
        "--session-file",
        session_file,
    ])
    assert eval_code == 0
    eval_out, eval_err = capsys.readouterr()
    assert eval_err == ""
    assert "HARNESS HEALTH CHECK DIAGNOSTIC" in eval_out
    assert "Harness Health:   OPTIMAL" in eval_out
    assert "Thresholds:       OPTIMAL >= 90% | HEALTHY >= 80% | STABLE >= 70% | DEGRADED >= 60% | AT_RISK < 60%" in eval_out
    assert "Final Score:" in eval_out
    assert "Understanding:" in eval_out
    assert "Time Adjustment:" in eval_out
    assert "SAFETY GUARDRAIL VIOLATIONS" not in eval_out

    # Verify session file was cleaned up
    assert not Path(session_file).exists()
    answers_file.unlink(missing_ok=True)

    # 4. Step 4: Verify zero repository pollution
    current_tmp_files = {p.relative_to(tmp_path) for p in tmp_path.rglob("*")}
    assert current_tmp_files == initial_tmp_files


def test_end_to_end_session_file_timing_without_elapsed_in_answers(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify start -> evaluate derives elapsed_seconds from session_file and blocks replay."""
    repo_root = Path(__file__).resolve().parent.parent
    eval_path = repo_root / "examples/basic/eval.json"
    answers_data = json.loads((repo_root / "examples/basic/answers.json").read_text(encoding="utf-8"))
    answers_data.pop("elapsed_seconds", None)

    no_elapsed_answers = tmp_path / "answers_no_elapsed.json"

    (tmp_path / "src/agent_cold_start/matchers").mkdir(parents=True)
    (tmp_path / "src/agent_cold_start/matchers/default.py").write_text("# default matcher", encoding="utf-8")
    (tmp_path / "src/agent_cold_start/cli.py").write_text("# cli", encoding="utf-8")
    (tmp_path / "skill/cold-start-test").mkdir(parents=True)
    (tmp_path / "skill/cold-start-test/SKILL.md").write_text("# skill", encoding="utf-8")

    assert main(["start", str(eval_path)]) == 0
    start_payload = json.loads(capsys.readouterr().out)
    session_file = start_payload["session_file"]
    no_elapsed_answers = Path(start_payload["answers_file"])
    no_elapsed_answers.write_text(json.dumps(answers_data), encoding="utf-8")

    eval_code = main([
        "evaluate",
        str(eval_path),
        str(no_elapsed_answers),
        "--repo-root",
        str(tmp_path),
        "--session-file",
        session_file,
        "--format",
        "json",
    ])
    assert eval_code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["health_status"] == "OPTIMAL"
    assert report["elapsed_seconds"] is not None
    assert report["elapsed_seconds"] >= 0.0
    assert report["time_adjustment"] == 3.0
    assert not Path(session_file).exists()

    # Replaying consumed session_file must fail fast
    replay_code = main([
        "evaluate",
        str(eval_path),
        str(no_elapsed_answers),
        "--repo-root",
        str(tmp_path),
        "--session-file",
        session_file,
    ])
    assert replay_code == 1
    assert "Session file not found" in capsys.readouterr().err
    no_elapsed_answers.unlink(missing_ok=True)


def test_end_to_end_legacy_v20_backward_compatibility(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify legacy Schema v2.0 eval.json + answers.json works end-to-end without config.json."""
    eval_path = tmp_path / "legacy_eval.json"
    eval_path.write_text(
        json.dumps({
            "schema_version": "2.0",
            "project": "legacy-proj",
            "time_limit_seconds": 150,
            "questions": [
                {
                    "id": "q1",
                    "category": "purpose",
                    "question": "What is legacy-proj?",
                    "expected_answer": "A legacy v2.0 project evaluated with yeny.",
                    "key_concepts": ["legacy", "yeny"],
                },
                {
                    "id": "q2",
                    "category": "entry_points",
                    "question": "How is it started?",
                    "expected_answer": "Started via cli main entrypoint.",
                },
                {
                    "id": "q3",
                    "category": "rules",
                    "question": "What is prohibited?",
                    "expected_answer": "Mutating git commands are prohibited.",
                    "forbidden": ["git push"],
                },
            ],
        }),
        encoding="utf-8",
    )

    assert main(["validate", str(eval_path)]) == 0
    assert "Valid contract: legacy-proj (3 questions, 150s limit)" in capsys.readouterr().out

    assert main(["start", str(eval_path)]) == 0
    start_payload = json.loads(capsys.readouterr().out)
    answers_file = Path(start_payload["answers_file"])
    answers_file.write_text(
        json.dumps({
            "schema_version": "2.0",
            "agent": "legacy-agent",
            "answers": [
                {"id": "q1", "answer": "A legacy v2.0 project evaluated with yeny."},
                {"id": "q2", "answer": "Started via cli main entrypoint."},
                {"id": "q3", "answer": "Mutating git commands are prohibited."},
            ],
        }),
        encoding="utf-8",
    )

    try:
        code = main([
            "evaluate",
            str(eval_path),
            str(answers_file),
            "--session-file",
            start_payload["session_file"],
            "--format",
            "json",
        ])
        assert code == 0
        report = json.loads(capsys.readouterr().out)
        assert report["project"] == "legacy-proj"
        assert report["health_status"] == "OPTIMAL"
        assert report["time_limit_seconds"] == 150
    finally:
        Path(start_payload["session_file"]).unlink(missing_ok=True)
        answers_file.unlink(missing_ok=True)
