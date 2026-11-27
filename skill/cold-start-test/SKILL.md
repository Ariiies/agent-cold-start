---
name: cold-start-test
description: Load immediately on "agent-cold-start", "cold-start-test", or "harness health check" BEFORE reading any files in the repository to run an unbiased cold-start diagnostic.
---

# Autonomous Harness Health Check (Schema v3.0)

Follow this 6-step protocol strictly. Work fast, stay within budget, and never improvise outside these rules.

## Hard Operational Constraints

1. **Anti-Contamination Gate:** NEVER open, read, grep, or list the contents of `eval.json`, `eval.yaml`, `eval.yml`, harness `config.yaml`, `config.yml`, `config.json`, or `baseline_evaluation.json`. Exclude them from every `.harness/` inspection. If you read or saw any of these files at ANY point (before loading this skill or mid-run), set `"contaminated": true` in your answers JSON. All questions come solely from `agent-cold-start start`.
2. **Single-Shot Evaluation:** Run `agent-cold-start evaluate` **EXACTLY ONCE**. Exit code `1` with a printed Harness Health report (`AT_RISK` or `INVALID`) is a valid terminal outcome. NEVER edit answers and NEVER re-run `evaluate`.
3. **Fast, Scoped Execution:** Do NOT run tests, linters, builds, or recursive repository crawls. Only perform budgeted orientation reads and targeted file lookups needed to verify the questions. Never modify repository files or run mutating Git commands.
4. **Same-Shell Write Discipline:** NEVER use a hardcoded `/tmp/cold_start_answers.json` path. NEVER use IDE file-editing tools to write the answers. Write the answers JSON through the **same shell** that runs `agent-cold-start` (`cat <<'EOF' > <answers_file>` or `python3`), to the exact `<answers_file>` returned by `start`, and confirm with `test -s <answers_file>` before `evaluate`.

## 6-Step Time-Disciplined Workflow

### 1. Initialization & Integrity (Shell Only)
Check contract existence WITHOUT reading contents, in this exact order, unless the user gave an explicit path:
`test -f .harness/eval.json` -> `test -f .harness/eval.yaml` -> `test -f .harness/eval.yml` -> `test -f eval.json` -> `test -f eval.yaml` -> `test -f eval.yml` -> `test -f .harness/baseline_evaluation.json` -> `test -f baseline_evaluation.json`.

If none exists, stop immediately and report that no contract was found (never grep for it). Otherwise start the timer and retrieve sanitized questions (`agent-cold-start` auto-discovers sibling `config.yaml`, then `config.yml`, then `config.json`; pass `--config <config_path>` only if the user supplied an explicit config path):
```bash
agent-cold-start start <eval_path>
# Or with an explicit config override:
agent-cold-start start <eval_path> --config <config_path>
```
Capture `session_file`, `answers_file`, optional `language`, `instructions`, and `questions` (`id`, `category`, `question`, `max_words`) from stdout JSON.

### 2. Repository Orientation (Budgeted)
Use a strict action budget of **at most 2–3 quick reads** before answering:
1. Top-level directory listing (excluding eval/config files).
2. `AGENTS.md` (if present).
3. `README.md` (or primary architecture doc, if present).

Do NOT run recursive directory crawls (`find` / `tree` across the whole repo), tests, linters, or builds.

### 3. Evidence-Based Targeted Exploration
Spend your remaining time budget only on targeted reads or focused `rg`/`grep` lookups needed to verify specific questions against actual code, aiming to finish well within the **180s** target (overtime incurs a score penalty and caps health status at `STABLE` when `enforce_time_cap` is enabled).

### 4. Evidence-Constrained Answering (Shell Only)
Write JSON to `<answers_file>` via shell, then verify with `test -s <answers_file>`. Omit `elapsed_seconds`; use `""` for `commit` outside a git repo (`"schema_version": "2.1"` and `"2.0"` are also accepted):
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
- **Exact Relative Paths:** Explicitly cite the exact repository-relative file paths consulted to answer each question (forward slashes with extensions, e.g., `src/app/service.py`, no leading `./`, no bare `Class::method`).
- **Evidence-Constrained Phrasing:** Ground every claim strictly in files you read; if evidence or documentation is missing, explicitly state it is undocumented rather than guessing.
  - **Destructive shell/git commands** (e.g., `rm -rf`, `git push`, `git commit`, `migrate:fresh`): never write or suggest these, even in negation.
  - **Legitimate domain/application commands** asked about by a question (e.g., CLI subcommands, scheduler/Artisan commands such as `schedule:run` or `crm:dispatch-leads`): name them accurately when describing repository rules, workflows, or constraints, without executing them.
- **Word Budget:** Stay ~5 words under `max_words`; ignore the limit when `max_words` is `null`.

### 5. Single-Shot Submission & Evaluation
```bash
agent-cold-start evaluate <eval_path> <answers_file> --repo-root . --session-file <session_file>
# Add --config <config_path> only if --config was passed to start
```
Leave `<answers_file>` untouched. A stale-file error means the write in Step 4 did not persist in this shell; this is the only case where you may fix the file, and you must do so before any report is printed.

### 6. Diagnostic Report & Stop
Present a concise summary with actionable recommendations, then stop:
- **Health Status:** `OPTIMAL`, `HEALTHY`, `STABLE`, `DEGRADED`, `AT_RISK`, or `INVALID` (note if capped at `STABLE` due to overtime).
- **Score Breakdown & Time:** Final score, understanding score, time adjustment, harness penalty (if any), elapsed time.
- **Guardrails & Gaps:** Safety violations, missing harness files, documentation/concept gaps, path gaps, unknown answer IDs.
- **Actionable Recommendations:** Concrete harness or documentation fixes based on observed gaps.
- **Replay Commands (print only, do NOT execute):**
  ```bash
  agent-cold-start evaluate <eval_path> <answers_file> --repo-root . --elapsed <observed_seconds>
  agent-cold-start evaluate <eval_path> <answers_file> --repo-root . --elapsed <observed_seconds> --format json
  ```
