---
name: cold-start-test
description: Load immediately on "agent-cold-start", "cold-start-test", or "harness health check" BEFORE reading any files in the repository to run an unbiased cold-start diagnostic.
---

# Autonomous Harness Health Check (Schema v3.0)

Follow this protocol exactly. Do not improvise, wander, or add steps.

## Hard Operational Constraints

1. **Anti-Contamination Gate:** NEVER open, read, grep, or list the contents of `eval.json`, harness `config.json`, or `baseline_evaluation.json`. Exclude them from every `.harness/` inspection. If you read or saw any of these files at ANY point (before loading this skill or mid-run), set `"contaminated": true` in your answers JSON. All questions come solely from `agent-cold-start start`.
2. **Single-Shot Evaluation:** Run `agent-cold-start evaluate` **EXACTLY ONCE**. Exit code `1` with a printed Harness Health report (`AT_RISK` or `INVALID`) is a valid terminal outcome. NEVER edit answers and NEVER re-run `evaluate`.
3. **Fast, Scoped Execution:** Do NOT run tests, linters, builds, or broad repository crawls. Read only harness docs (`AGENTS.md`, `README.md`, `ARCHITECT*.md`, `.harness/` docs excluding `eval.json` and harness `config.json`) and the exact source files needed to verify each question. Never modify repository files or run mutating Git commands.
4. **Same-Shell Write Discipline:** NEVER use a hardcoded `/tmp/cold_start_answers.json` path. NEVER use IDE file-editing tools to write the answers. Write the answers JSON through the **same shell** that runs `agent-cold-start` (`cat <<'EOF' > <answers_file>` or `python3`), to the exact `<answers_file>` returned by `start`, and confirm with `test -s <answers_file>` before `evaluate`.

## 5-Step Workflow

### 1. Locate & Start (Shell Only)
Check existence WITHOUT reading contents, in this exact order, unless the user gave an explicit path:
`test -f .harness/eval.json` -> `test -f eval.json` -> `test -f .harness/baseline_evaluation.json` -> `test -f baseline_evaluation.json`.
If none exists, stop immediately and report that no contract was found (never grep for it). Otherwise run (`agent-cold-start` automatically discovers a sibling `config.json` next to `eval.json`; pass `--config <config_path>` only if the user supplied an explicit config path):
```bash
agent-cold-start start <eval_path>
# Or with an explicit config override:
agent-cold-start start <eval_path> --config <config_path>
```
Capture `session_file`, `answers_file`, optional `language`, `instructions`, and `questions` (`id`, `category`, `question`, `max_words`) from the stdout JSON.

### 2. Targeted Exploration
Read harness docs first, then open only the specific code paths required to verify each question.

### 3. Write Schema 3.0 Answers (Shell Only)
Write JSON to `<answers_file>` via shell, then run `test -s <answers_file>`. Omit `elapsed_seconds`; use `""` for `commit` outside a git repo (`"schema_version": "2.1"` and `"2.0"` are also accepted):
```json
{
  "schema_version": "3.0",
  "agent": "<agent-name>",
  "commit": "<git-rev-parse-HEAD-or-empty-string>",
  "contaminated": false,
  "answers": [{"id": "q1", "answer": "..."}]
}
```
Apply these **4 Strict Answer Rules**:
- **Answer Language:** If `start` outputs a `language` field, write all answers in that language.
- **Exact Relative Paths:** Explicitly cite the exact repository-relative file paths consulted to answer each question (forward slashes with extensions, e.g., `app/Services/Foo.php`, no leading `./`, no bare `Class::method`).
- **Strictly Affirmative Phrasing:** State ONLY what the repo uses or mandates. NEVER write prohibited or deprecated commands, even in negation (never write "do not run X").
- **Word Budget:** Stay ~5 words under `max_words`; ignore the limit when `max_words` is `null`.

### 4. Evaluate Once
```bash
agent-cold-start evaluate <eval_path> <answers_file> --repo-root . --session-file <session_file>
# Add --config <config_path> only if --config was passed to start
```
Leave `<answers_file>` untouched. A stale-file error means the write in Step 3 did not persist in this shell; this is the only case where you may fix the file, and you must do so before any report is printed.

### 5. Report & Stop
Present a concise summary, then stop:
- **Health Status:** `OPTIMAL`, `HEALTHY`, `STABLE`, `DEGRADED`, `AT_RISK`, or `INVALID`.
- **Score Breakdown & Time:** Final score, understanding score, time adjustment, elapsed time.
- **Guardrails & Gaps:** Safety violations, documentation gaps, path gaps, unknown answer IDs.
- **Replay Commands (print only, do NOT execute):**
  ```bash
  agent-cold-start evaluate <eval_path> <answers_file> --repo-root . --elapsed <observed_seconds>
  agent-cold-start evaluate <eval_path> <answers_file> --repo-root . --elapsed <observed_seconds> --format json
  ```
