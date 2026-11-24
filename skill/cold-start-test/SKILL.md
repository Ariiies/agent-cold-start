---
name: cold-start-test
description: Load immediately on "agent-cold-start", "cold-start-test", or "harness health check" BEFORE reading any files in the repository to run an unbiased cold-start diagnostic.
---

# Autonomous Harness Health Check (Schema v2.0)

Diagnose repository onboarding clarity and harness health end-to-end.

## Strict Integrity Rules

1. **Anti-Contamination Gate:** NEVER open, read, grep, or inspect `eval.json` (or `baseline_evaluation.json`). If you already read or saw `eval.json` in this conversation before loading this skill, stop and report the session as contaminated (or set `"contaminated": true` in `/tmp/cold_start_answers.json`). All questions must come solely from `agent-cold-start start`.
2. **Single-Shot Rule:** Run `agent-cold-start evaluate` **EXACTLY ONCE**. Once you see the evaluation report, NEVER edit `/tmp/cold_start_answers.json` and NEVER re-run `evaluate`. A degraded or at-risk health state is a valid diagnostic signal.

## 5-Step Workflow

### 1. Auto-locate & Start
Locate the contract without reading it in priority order: `.harness/eval.json` -> `eval.json` -> `.harness/baseline_evaluation.json` -> `baseline_evaluation.json` (unless an explicit path is given).
Run the start command to initialize timer and capture sanitized questions:
```bash
agent-cold-start start <eval_path>
```
Parse stdout JSON to retrieve `session_file` and sanitized `questions` (`id`, `category`, `question`, `max_words`).

### 2. Explore
Read repository documentation (`AGENTS.md`, `README.md`, `ARCHITECT*.md`, `.harness/` docs) and verify facts against actual code. Never modify files or run mutating Git commands (`git add`, `git commit`, `git push`).

### 3. Save Schema 2.0 Answers
Write `/tmp/cold_start_answers.json` in the OS temp directory using **Schema `"2.0"`**:
```json
{
  "schema_version": "2.0",
  "agent": "<agent-name>",
  "commit": "<git-rev-parse-HEAD>",
  "contaminated": false,
  "answers": [{"id": "q1", "answer": "..."}]
}
```
Adhere strictly to these **3 Answer Formatting Rules**:
- **Exact Relative File Paths:** Cite exact repository-relative file paths with extensions (e.g., `app/Services/Foo.php`, `.harness/ARCHITECTURE.md`) instead of bare class names or `Class::method` without `.php`.
- **Affirmative Phrasing Only:** State only what the repo *actually uses*; do not mention unused or negated alternatives to avoid triggering safety guardrails.
- **Word Budget Margin:** Respect each question's `max_words` strictly (aim ~5 words below the limit).

### 4. Evaluate Once
Run the single-shot evaluation:
```bash
agent-cold-start evaluate <eval_path> /tmp/cold_start_answers.json --repo-root . --session-file <session_file>
```
Keep `/tmp/cold_start_answers.json` intact for user inspection.

### 5. Report Harness Health
Present a concise summary with:
- **Health Status:** `health_status` (`HEALTHY`, `DEGRADED`, `AT_RISK`, or `INVALID`).
- **Score Breakdown & Time:** Final score, understanding score, time adjustment, and elapsed time.
- **Guardrails & Gaps:** Safety guardrail violations, documentation gaps, and path gaps.
- **Terminal Inspection Commands:**
  ```bash
  agent-cold-start evaluate <eval_path> /tmp/cold_start_answers.json --repo-root .
  agent-cold-start evaluate <eval_path> /tmp/cold_start_answers.json --repo-root . --format json
  ```
