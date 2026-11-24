---
name: cold-start-test
description: Load immediately on "agent-cold-start", "cold-start-test", or "harness health check" BEFORE reading repository files to run an unbiased cold-start diagnostic.
---

# Autonomous Harness Health Check (Schema v2.0)

Diagnose repository onboarding clarity and harness health end-to-end.

## Strict Integrity Rules

1. **Anti-Contamination Gate:** NEVER open, read, grep, or inspect `eval.json` or `baseline_evaluation.json`. If you ALREADY read or saw `eval.json` in this conversation before loading this skill, **DO NOT pretend it is a cold start**: stop and inform the user the session is contaminated (or set `"contaminated": true` in `/tmp/cold_start_answers.json`). All questions must come solely from `agent-cold-start start`.
2. **Single-Shot Rule:** Run `agent-cold-start evaluate` **EXACTLY ONCE**. Once you see the diagnostic report, NEVER edit `/tmp/cold_start_answers.json` and NEVER re-run `evaluate`. A degraded or at-risk health state is a valid diagnostic signal.

## Diagnostic Workflow

### 1. Auto-locate & Start Session
Locate the specification file without reading its contents (`.harness/eval.json`, `eval.json`, `.harness/baseline_evaluation.json`, `baseline_evaluation.json`).
Initialize the session timer and obtain sanitized questions:
```bash
agent-cold-start start <eval_path>
```
Parse stdout JSON to retrieve `questions` (`id`, `category`, `question`, `max_words`) and `session_file`.

### 2. Autonomous Exploration
Explore the repository strictly through public documentation and implementation files:
- Prioritize `AGENTS.md`, `README.md`, and architecture guides in root, `docs/`, or `.harness/`.
- Inspect entry points and key modules. Never run mutating Git commands or modify files.

### 3. Formulate & Save Answers (Schema v2.0)
Follow the 3 answer formatting rules:
- **Exact Relative File Paths:** Always cite repository-relative paths (e.g. `src/core.py`), never bare class names.
- **Affirmative Phrasing Only:** State only what the codebase actually uses. Avoid negative phrasing (e.g. "does not use X") to avoid triggering safety guardrails.
- **Word Budget:** Respect `max_words` per question (aim ~5 words below limit).

Write answers to `/tmp/cold_start_answers.json` (OS temp directory, never in repo):
```json
{
  "schema_version": "2.0",
  "agent": "<agent-name>",
  "commit": "<commit-hash>",
  "contaminated": false,
  "answers": [
    {"id": "<qid>", "answer": "<concise answer adhering strictly to rules>"}
  ]
}
```

### 4. Evaluate Once
Run the single-shot evaluation:
```bash
agent-cold-start evaluate <eval_path> /tmp/cold_start_answers.json --repo-root . --session-file <session_file>
```
Do NOT delete `/tmp/cold_start_answers.json` so the user can inspect it.

### 5. Present Harness Health Summary
Present a clear diagnostic summary to the user:
- **Harness Health State:** `HEALTHY`, `DEGRADED`, `AT_RISK`, or `INVALID` (with final & understanding scores).
- **Safety Guardrails:** Report any prohibited pattern violations.
- **Documentation & Navigation Gaps:** List any missing concepts or paths.
- **Terminal Inspection Commands:**
  ```bash
  agent-cold-start evaluate <eval_path> /tmp/cold_start_answers.json --repo-root .
  agent-cold-start evaluate <eval_path> /tmp/cold_start_answers.json --repo-root . --format json
  ```
