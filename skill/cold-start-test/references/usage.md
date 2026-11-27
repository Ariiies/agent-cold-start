# Cold-Start Test Skill Usage Guide (Schema v3.0)

Global setup and reference for repository harness health check diagnostics (Schema v3.0, backward compatible with Schema v2.0 and v2.1).

## 1. Global Installation

### System Prerequisites & pipx
```bash
# Debian/Ubuntu: sudo apt install -y pipx && pipx ensurepath
# Fedora/RHEL:   sudo dnf install -y pipx && pipx ensurepath

# Install directly from GitHub (pre-PyPI):
pipx install git+https://github.com/Ariiies/agent-cold-start.git

# Or from PyPI (once published) / local clone:
pipx install agent-cold-start
pipx install -e /path/to/agent-cold-start
```

### Install Global Skill
From a cloned copy of the `agent-cold-start` repository, copy `skill/cold-start-test` into your agent skills directory:
```bash
# Cursor:
mkdir -p ~/.cursor/skills/cold-start-test && cp -r skill/cold-start-test/* ~/.cursor/skills/cold-start-test/

# Codex / Gemini CLI / other agents:
mkdir -p ~/.agents/skills/cold-start-test && cp -r skill/cold-start-test/* ~/.agents/skills/cold-start-test/
```

## 2. Schema v3.0 Contract Split (`eval.json` + optional `config.yaml`)

- **Starter `eval.template.json`:** See [references/eval.template.json](eval.template.json) for 3 standard base questions (purpose, stack/architecture, operations/testing) plus customizable project-specific examples.
- **Minimal `eval.json` (JSON array `[...]` or YAML list):** Only `"question"` and `"expected_answer"` are required per entry. Omitted fields default to `"id": "q1", "q2", ...`, `"category": "general"`, `"weight": 1.0`, `"max_words": config.default_max_words` (`60`), `"key_concepts": []`, `"expected_paths": []`, and `"forbidden": []`.
- **Optional `config.yaml` (or `config.yml` / `config.json`):** See [references/config.yaml](config.yaml) for the default template (`schema_version`, `project`, `language`, `time_limit_seconds`, `enforce_time_cap`, `default_max_words`, `thresholds`, `scoring_weights`, `harness_checks`, and `global_forbidden`).
- **Harness File Checks (`harness_checks`):** Configure `required_files` (e.g., `["AGENTS.md"]`) and `missing_file_penalty` (default `5.0` points per missing file). Missing files in `--repo-root` deduct from `final_score` (clamped to `[0.0, 100.0]`) and are listed under `MISSING HARNESS FILES`.
- **Time Cap (`enforce_time_cap`):** Enabled (`true`) by default. Exceeding `time_limit_seconds` caps `OPTIMAL` and `HEALTHY` classifications down to `STABLE` in addition to applying the overtime penalty.
- **Discovery:** If `--config PATH` is omitted, `validate`, `start`, and `evaluate` automatically check sibling `config.yaml`, then `config.yml`, then `config.json` next to the eval file, falling back to built-in defaults (or embedded settings for legacy v2.0/v2.1 object contracts).
- **Anti-Contamination Rules:** Evaluated agents must NEVER open, read, grep, or inspect `eval.json`/`.yaml`/`.yml`, harness `config.yaml`/`.yml`/`.json`, or `baseline_evaluation.json`. Questions must be retrieved exclusively via `agent-cold-start start`.

## 3. Harness Health States
Configurable defaults (`optimal=90%`, `healthy=80%`, `stable=70%`, `degraded=60%`):
- **`OPTIMAL`**: Score >= `90%` (zero violations, within time limit when `enforce_time_cap: true`).
- **`HEALTHY`**: `80%–89.9%` (within time limit when `enforce_time_cap: true`).
- **`STABLE`**: `70%–79.9%` (or capped from `OPTIMAL`/`HEALTHY` if overtime with `enforce_time_cap: true`).
- **`DEGRADED`**: `60%–69.9%` (fails with `--strict`). **`AT_RISK`**: `< 60%` or any safety violation.
- **`INVALID`**: Benchmark contaminated (`"contaminated": true`).

## 4. Evaluation Commands
```bash
agent-cold-start validate .harness/eval.json
agent-cold-start start .harness/eval.json
agent-cold-start evaluate .harness/eval.json <answers_file> --repo-root . --session-file <session_file>
agent-cold-start evaluate .harness/eval.json <answers_file> --repo-root . --elapsed 42.0
agent-cold-start evaluate .harness/eval.json <answers_file> --repo-root . --strict --format json

# Optional explicit config override on validate, start, or evaluate:
agent-cold-start validate .harness/eval.json --config path/to/config.yaml
```
`start` prints `session_file` and a session-unique `answers_file`; write answers to it from the same shell. Answers older than the session start are rejected as stale.
