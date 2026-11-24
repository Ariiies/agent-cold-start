---
name: cold-start-test
description: Load immediately on "agent-cold-start", "cold-start-test", or "harness health check" BEFORE reading any files in the repository to run an unbiased cold-start diagnostic.
---

# Autonomous Harness Health Check (Schema v2.0)

Diagnose repository onboarding clarity and harness health end-to-end.

## Strict Integrity Rules

1. **Anti-Contamination Gate:** NEVER open, read, cat, or grep `eval.json` or `baseline_evaluation.json` (including inside `.harness/`). Exclude them from all directory reads and searches. If you read or saw either file at ANY point (before loading this skill or mid-run), set `"contaminated": true` in `/tmp/cold_start_answers.json` and submit without gaming answers. All questions must come solely from `agent-cold-start start`.
2. **Single-Shot Rule:** Run `agent-cold-start evaluate` **EXACTLY ONCE**. Exit code `1` with a printed Harness Health report (`AT_RISK` or `INVALID`) is a valid terminal diagnostic outcome—NEVER edit `/tmp/cold_start_answers.json` and NEVER retry `evaluate`.

## 5-Step Workflow

### 1. Auto-locate & Start
Unless an explicit path is given, check existence WITHOUT reading contents using `test -f` in priority order: `.harness/eval.json` -> `eval.json` -> `.harness/baseline_evaluation.json` -> `baseline_evaluation.json`. If none exist, stop cleanly and report that no contract was found (never grep the repository).
Run `start` to initialize the timer and fetch sanitized questions:
```bash
agent-cold-start start <eval_path>
```
Parse stdout JSON for `session_file` and sanitized `questions` (`id`, `category`, `question`, `max_words`).

### 2. Explore
Read repository documentation (`AGENTS.md`, `README.md`, `ARCHITECT*.md`, `.harness/` docs excluding `eval.json` and `baseline_evaluation.json`) and verify facts against actual code. Never modify files or run mutating Git commands (`git add`, `git commit`, `git push`).

### 3. Save Schema 2.0 Answers
Write `/tmp/cold_start_answers.json` using Schema `"2.0"` (omit `elapsed_seconds` so `--session-file` controls timing; use `""` for `commit` if not in a git repo):
```json
{
  "schema_version": "2.0",
  "agent": "<agent-name>",
  "commit": "<git-rev-parse-HEAD-or-empty-string>",
  "contaminated": false,
  "answers": [{"id": "q1", "answer": "..."}]
}
```
Adhere strictly to these **3 Answer Formatting Rules**:
- **Exact Relative File Paths:** Cite exact repository-relative paths with forward slashes, file extensions, and no leading `./` (e.g., `src/pkg/cli.py`, `.harness/ARCHITECTURE.md`) instead of bare class names.
- **Affirmative Phrasing Only:** State only what the repo *actually uses*; never mention unused or negated alternatives that may trigger safety guardrails.
- **Word Budget Margin:** When `max_words` is an integer, aim ~5 words below it; `null` means no word limit.

### 4. Evaluate Once
Run the single-shot evaluation (remember: exit code `1` for `AT_RISK`/`INVALID` is normal, do not retry):
```bash
agent-cold-start evaluate <eval_path> /tmp/cold_start_answers.json --repo-root . --session-file <session_file>
```
Keep `/tmp/cold_start_answers.json` intact for user inspection.

### 5. Report Harness Health
Present a concise summary with:
- **Health Status:** `health_status` (`OPTIMAL`, `HEALTHY`, `STABLE`, `DEGRADED`, `AT_RISK`, or `INVALID`).
- **Score Breakdown & Time:** Final score, understanding score, time adjustment, and elapsed time.
- **Guardrails & Gaps:** Safety guardrail violations, documentation gaps, path gaps, and any unknown answer IDs.
- **Terminal Inspection Commands (print only, do NOT execute):** Include `--elapsed <observed_seconds>` from Step 4 output (`Elapsed Time: Xs`) so re-running reproduces the exact score:
  ```bash
  agent-cold-start evaluate <eval_path> /tmp/cold_start_answers.json --repo-root . --elapsed <observed_seconds>
  agent-cold-start evaluate <eval_path> /tmp/cold_start_answers.json --repo-root . --elapsed <observed_seconds> --format json
  ```
