# Progress — `agent-cold-start` (MVP v0.1.0)

**Goal:** Build a lightweight, language-agnostic CLI and agent skill to evaluate how well an AI agent understands a repository in ≤ 180 seconds, powered by `yeny` as the default similarity backend.

## Constraints
- **WIP = 1:** Complete and verify strictly one task at a time before moving to the next.
- **Language:** All code, docs, comments, and CLI output in **English**.
- **Git Policy:** NEVER run `git add`, `git commit`, `git push`, or any mutating Git command.
- **Zero Repo Pollution:** Temporary timer/answer files must always be written to the OS temp dir (`tempfile.gettempdir()`), never inside the evaluated repository.
- **Test Gate:** Run `python -m pytest -q` after every code task.

## Task Queue (WIP = 1)
- [x] **Task 1 — Scaffold & Harness:** Create `pyproject.toml` (Python 3.10+, `yeny>=0.1.1`, CLI entrypoint `agent-cold-start`), `src/agent_cold_start/` layout, `AGENTS.md`, and `.gitignore`.
- [x] **Task 2 — JSON Contracts (`schema.py`):** Implement strict dataclasses + validation for `baseline_evaluation.json` and `answers.json` (schema v1.0), plus unit tests.
- [x] **Task 3 — Similarity Backend & Evaluator (`backends.py`, `evaluator.py`):** Define a `SimilarityBackend` Protocol, implement `YenyBackend` (`CoreEngine`, `persist=False`), and build the scoring engine (single unified index for IDF stability, critical-fact term/forbidden checks, and repo path existence validation).
- [x] **Task 4 — CLI & Reporter (`cli.py`, `reporter.py`):** Implement `validate`, `start` (outputs sanitized questions only + records start timestamp in temp dir to prevent data leakage), and `evaluate` (computes elapsed time, runs evaluator, prints PASS/FAIL report).
- [x] **Task 5 — Agent Skill (`skill/cold-start-test/SKILL.md`):** Write the thin orchestration skill instructing agents to use `start` -> explore -> save answers to temp file -> `evaluate` without ever reading `baseline_evaluation.json` directly.
- [x] **Task 6 — End-to-End Verification:** Add an end-to-end test with a sample baseline/answers pair and verify `python -m pytest -q` passes with zero regressions.

## Refactor — Harness Health Check Diagnostic Tool (Schema v2.0)
- [x] **Task 7 — Schema v2.0 Contracts (`schema.py`):** Define `EvalContract`, `QuestionSpec`, `AnswerItem`, `AnswersSubmission`, and validation with schema version "2.0".
- [x] **Task 8 — Health-State Scoring & Anti-Contamination (`evaluator.py`):** Implement dynamic score normalization, forbidden pattern safety checks, contamination detection, and `HarnessHealth` states.
- [x] **Task 9 — Diagnostic Reporter & CLI Exit Codes (`reporter.py`, `cli.py`):** Redesign text diagnostic report, update JSON report, implement `--strict` and health-based exit codes.
- [x] **Task 10 — Anti-Contamination Skill Hardening (`SKILL.md`):** Harden skill against pre-read contamination and single-shot evaluation rules (< 90 lines).
- [x] **Task 11 — Documentation, Examples & Test Suite Verification:** Update examples to Schema 2.0, update `README.md` and `usage.md`, expand test suite across all 4 health states and CLI exit codes, and verify `python -m pytest -q`.

## Skill Sync — Schema v2.0 Alignment
- [x] **Task 12 — Skill Documentation Rewrite:** Rewrite `skill/cold-start-test/SKILL.md` (< 90 lines) and sync `references/usage.md` (< 45 lines) to Schema 2.0 Harness Health Check.

