# Architecture — agent-cold-start

`agent-cold-start` (v0.2.0, Python `>=3.10`, dependencies: `yeny>=0.1.1,<1.0`, `pyyaml>=6.0`) is a deterministic CLI and autonomous agent skill for repository cold-start onboarding evaluation and harness health diagnostics (Schema v3.0, backward compatible with Schema v2.0 / v2.1).

The codebase follows an acyclic, layered architecture: a **Thin CLI** (`cli.py`) delegates to the **Core Engine** (`core/`), which relies on **Domain Models & Exceptions** (`models/`, `exceptions.py`) and is flanked by pluggable **Matchers** (`matchers/`) and **Formatters** (`formatters/`), alongside the standalone **Agent Skill** (`skill/cold-start-test/`) and **Example Fixtures** (`examples/basic/`).

---

## 1. Component Router ("Where to Look")

Use this table to jump straight to the responsible module and symbols before scanning source directories.

| Task / Concern | Target File(s) | Key Symbols |
| --- | --- | --- |
| CLI subcommands (`validate`, `start`, `evaluate`), flags, exit codes, error handling | [cli.py](src/agent_cold_start/cli.py), [__main__.py](src/agent_cold_start/__main__.py) | `build_parser`, `main`, `_cmd_validate`, `_cmd_start`, `_cmd_evaluate`, `_handle_domain_error` |
| Public Python package exports & version | [__init__.py](src/agent_cold_start/__init__.py) | `__version__`, `__all__` |
| Contract, config, and question schema dataclasses & field validators | [contract.py](src/agent_cold_start/models/contract.py), [constants.py](src/agent_cold_start/models/constants.py) | `EvalContract`, `EvalConfig`, `QuestionSpec`, `HarnessChecks`, `ScoringWeights`, `Thresholds`, `VALID_CATEGORIES` |
| Agent submission & session state dataclasses | [submission.py](src/agent_cold_start/models/submission.py) | `AnswersSubmission`, `AnswerItem`, `SessionState` |
| YAML/JSON loading, Schema v3.0 vs v2.0/v2.1 resolution, sibling config discovery | [loader.py](src/agent_cold_start/core/loader.py) | `load_contract`, `load_config`, `load_submission`, `validate_contract_dict`, `validate_config_dict`, `validate_submission_dict` |
| Session timer creation in OS temp dir, question sanitization, stale-answer rejection, elapsed-time precedence | [session.py](src/agent_cold_start/core/session.py) | `create_session`, `build_start_payload`, `load_session`, `compute_session_elapsed`, `resolve_elapsed_seconds`, `cleanup_session_file` |
| End-to-end evaluation orchestration | [evaluator.py](src/agent_cold_start/core/evaluator.py) | `evaluate` |
| Per-question & aggregate scoring, concept aliases, repo path checks, harness file penalties, forbidden patterns, time modifier, health classification | [scoring.py](src/agent_cold_start/core/scoring.py) | `score_key_concepts`, `check_expected_paths`, `check_harness_files`, `check_forbidden_patterns`, `compute_question_score`, `aggregate_understanding_score`, `compute_time_adjustment`, `determine_health_status` |
| Post-hoc verbatim contamination heuristic | [contamination.py](src/agent_cold_start/core/contamination.py) | `detect_suspected_contamination` |
| Similarity matcher interface & in-memory TF-IDF (`yeny`) implementation | [base.py](src/agent_cold_start/matchers/base.py), [default.py](src/agent_cold_start/matchers/default.py) | `TextMatcher`, `DefaultMatcher` |
| Evaluation report models & health-tier enum | [report.py](src/agent_cold_start/models/report.py) | `HarnessHealth`, `EvaluationReport`, `QuestionResult`, `PathCheckResult` |
| Terminal text & JSON report serialization | [text.py](src/agent_cold_start/formatters/text.py), [json.py](src/agent_cold_start/formatters/json.py) | `format_text_report`, `format_json_report` |
| Domain exception hierarchy | [exceptions.py](src/agent_cold_start/exceptions.py) | `AgentColdStartError`, `SchemaValidationError`, `SessionError`, `MatcherError` |
| Autonomous cold-start agent protocol, skill config & eval templates | [SKILL.md](skill/cold-start-test/SKILL.md), [usage.md](skill/cold-start-test/references/usage.md), [config.yaml](skill/cold-start-test/references/config.yaml), [eval.template.json](skill/cold-start-test/references/eval.template.json) | 6-step protocol, anti-contamination gate, Schema v3.0 templates |
| Example Schema v3.0 evaluation fixtures | [eval.json](examples/basic/eval.json), [config.json](examples/basic/config.json), [answers.json](examples/basic/answers.json) | Sample contract, config, and answers submission |

---

## 2. Layer & Module Breakdown

### Top-Level Package (`src/agent_cold_start/`)
- `__init__.py` — Re-exports the public library API and `__version__`.
- `__main__.py` — Enables `python -m agent_cold_start` execution via `cli.main()`.
- `cli.py` — `argparse` interface defining `validate`, `start`, and `evaluate`, translating domain exceptions to stderr and mapping health states to exit codes.
- `exceptions.py` — Typed domain exception hierarchy (`AgentColdStartError` base with `SchemaValidationError`, `SessionError`, and `MatcherError`).

### Domain Models (`src/agent_cold_start/models/`)
- `constants.py` — Schema version tuples (`2.0`, `2.1`, `3.0`), sibling config discovery order (`config.yaml`, `config.yml`, `config.json`), default word cap (`60`), scoring weight keys, and `VALID_CATEGORIES`.
- `contract.py` — Strict `@dataclass` contracts (`Thresholds`, `ScoringWeights`, `QuestionSpec`, `HarnessChecks`, `EvalConfig`, `EvalContract`) and shared validation helpers.
- `submission.py` — `AnswerItem`, `AnswersSubmission`, and immutable `SessionState`.
- `report.py` — `HarnessHealth` enum and immutable `PathCheckResult`, `QuestionResult`, and `EvaluationReport` dataclasses.

### Core Engine (`src/agent_cold_start/core/`)
- `loader.py` — Parses `.json` and `.yaml`/`.yml` contracts and configs, resolves Schema v3.0 arrays (with optional sibling or explicit config) and legacy v2.0/v2.1 object contracts, and validates `answers.json` submissions.
- `session.py` — Creates paired temporary session/answer paths in `tempfile.gettempdir()`, builds sanitized `start` payloads, validates session files, detects stale answers predating `started_at`, resolves elapsed-time precedence, and cleans up temp session files.
- `evaluator.py` — Orchestrates `evaluate()`: fits the `TextMatcher` on expected answers, scores every question, aggregates weighted scores, applies time adjustments and harness file penalties, runs contamination checks, and returns `EvaluationReport`.
- `scoring.py` — Pure scoring functions: case-insensitive concept/alias coverage, boundary-aware forbidden pattern matching (merged global + per-question), repo-relative path verification against `repo_root`, required harness file checks, dynamic weight redistribution, gated `+3.0` on-time bonus / overtime penalty, and `HarnessHealth` classification with `enforce_time_cap`.
- `contamination.py` — `detect_suspected_contamination()` flags high verbatim overlap (`similarity_score` + `difflib.SequenceMatcher` ratio) on expected answers of at least 12 words.

### Matchers (`src/agent_cold_start/matchers/`)
- `base.py` — `@runtime_checkable` `TextMatcher` protocol (`fit`, `score`).
- `default.py` — `DefaultMatcher`, an in-memory pairwise TF-IDF scorer using `yeny.utils.index` and `yeny.utils.math.core` with zero disk footprint.

### Formatters (`src/agent_cold_start/formatters/`)
- `text.py` — Renders human-readable diagnostic reports with per-question breakdowns, guardrails, concept/path gaps, and missing harness files.
- `json.py` — Serializes `EvaluationReport` via `dataclasses.asdict()` with 2-space indentation.

### Skill & Examples (`skill/`, `examples/`)
- `skill/cold-start-test/` — Portable agent skill (`SKILL.md`) plus `references/` (`usage.md`, `config.yaml`, `eval.template.json`).
- `examples/basic/` — Minimal runnable Schema v3.0 contract, config, and answer fixture set.

---

## 3. Data & Dependency Flow

### Acyclic Module Dependencies
```text
cli.py
 ├──> core/ (loader, session, evaluator, scoring, contamination)
 ├──> formatters/ (text, json)
 └──> exceptions.py

core/ ──> matchers/ (base, default) ──> exceptions.py
  └──> models/ (constants, contract, submission, report) ──> exceptions.py
formatters/ ──> models/report.py
```

### CLI Execution Pipelines
```text
validate:
  eval.(json|yaml|yml) [+ config] ─> core.loader.load_contract() ─> summary stdout (exit 0)

start:
  eval.(json|yaml|yml) [+ config] ─> load_contract() ─> core.session.create_session()
                                                        └─> build_start_payload() (sanitized JSON + temp paths)

evaluate:
  eval + answers.json [+ config, --repo-root, --session-file / --elapsed]
    ─> load_contract() + load_submission()
    ─> resolve_elapsed_seconds()
    ─> core.evaluator.evaluate()
         ├─> DefaultMatcher.fit() / .score()        (yeny TF-IDF similarity)
         ├─> core.scoring.*                         (concepts, paths, forbidden, weights, harness_checks, time, health)
         └─> core.contamination.detect_suspected_contamination()
    ─> EvaluationReport
    ─> format_text_report() | format_json_report()
    ─> cleanup_session_file()
    ─> exit 0 (OPTIMAL/HEALTHY/STABLE, or DEGRADED without --strict) | exit 1 (AT_RISK/INVALID, or DEGRADED with --strict)
```

---

## 4. Key Architectural Invariants

1. **Zero Disk Footprint & Temp-Only State:** `DefaultMatcher` runs strictly in memory via `yeny` (`0.65` sparse cosine similarity + `0.35` IDF coverage). All runtime session timers (`acs_session_*.json`) and paired answer targets (`acs_answers_*.json`) live exclusively in `tempfile.gettempdir()`; `cleanup_session_file()` only deletes files verified to reside inside the OS temp directory.
2. **Anti-Contamination Boundary:** `build_start_payload()` exposes only `id`, `category`, `question`, and `max_words`, withholding `expected_answer`, `key_concepts`, `expected_paths`, `forbidden`, weights, and thresholds. Under `skill/cold-start-test/SKILL.md`, evaluated agents must never inspect `eval.*` or `config.*` files directly.
3. **Elapsed-Time Precedence:** `resolve_elapsed_seconds()` resolves timing in strict order: `--elapsed` > `--session-file` (which rejects answers whose mtime predates `started_at - 1.0s` as stale) > `answers.json` `elapsed_seconds` > `None`.
4. **Health Tiers, Time Cap & Exit Codes:** Health tiers are `OPTIMAL`, `HEALTHY`, `STABLE`, `DEGRADED`, `AT_RISK`, and `INVALID`. Safety violations force `AT_RISK`; self-reported `contaminated: true` forces `INVALID`; overtime (`elapsed_seconds > time_limit_seconds`) caps `OPTIMAL`/`HEALTHY` down to `STABLE` when `enforce_time_cap=True`. Exit code `1` triggers on `AT_RISK`, `INVALID`, or `DEGRADED` under `--strict`.
5. **Strict Typed Dataclasses:** All schemas, submissions, session states, and immutable evaluation reports use standard-library `@dataclass` with upfront validation in `__post_init__` and `core/loader.py`.

---

## 5. Test Suite Router (`tests/`)

| Test File | Primary Scope |
| --- | --- |
| [test_schema.py](tests/test_schema.py) | `models/contract.py`, `models/submission.py`, `core/loader.py` (Schema v3.0 & legacy v2.0/v2.1, YAML/JSON, config discovery) |
| [test_session.py](tests/test_session.py) | `core/session.py` (session creation, payload sanitization, stale-answer check, elapsed precedence, temp cleanup) |
| [test_evaluator.py](tests/test_evaluator.py) | `core/evaluator.py`, `core/scoring.py`, `matchers/default.py` (weights, aliases, paths, harness checks, time cap) |
| [test_contamination.py](tests/test_contamination.py) | `core/contamination.py` (`detect_suspected_contamination` heuristics) |
| [test_exceptions.py](tests/test_exceptions.py) | `exceptions.py` and `matchers/default.py` error handling |
| [test_cli.py](tests/test_cli.py) | `cli.py`, `formatters/text.py`, `formatters/json.py` (subcommands, flags, exit codes, diagnostic output) |
| [test_e2e.py](tests/test_e2e.py) | End-to-end CLI & evaluation workflows across Schema v3.0 and legacy v2.0/v2.1 contracts |
