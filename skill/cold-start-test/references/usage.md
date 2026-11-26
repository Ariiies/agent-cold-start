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

## 2. Schema v3.0 Contract Split (`eval.json` + optional `config.json`)

- **Minimal `eval.json` (JSON array `[...]`):** Only `"question"` and `"expected_answer"` are required per entry. Omitted fields default to `"id": "q1", "q2", ...`, `"category": "general"`, `"weight": 1.0`, `"max_words": config.default_max_words` (`60`), `"key_concepts": []`, `"expected_paths": []`, and `"forbidden": []`.
- **Optional `config.json`:** See [references/config.json](config.json) for the default template (`schema_version`, `project`, `language`, `time_limit_seconds`, `default_max_words`, `thresholds`, `scoring_weights`, and `global_forbidden`).
- **Discovery:** If `--config PATH` is omitted, `validate`, `start`, and `evaluate` automatically check for `config.json` in the same directory as `eval.json`, falling back to built-in defaults (or embedded settings for legacy v2.0/v2.1 object contracts).
- **Anti-Contamination Rules:** Evaluated agents must NEVER open, read, grep, or inspect `eval.json`, harness `config.json`, or `baseline_evaluation.json`. Questions must be retrieved exclusively via `agent-cold-start start`.

## 3. Harness Health States
Configurable defaults (`optimal=90%`, `healthy=80%`, `stable=70%`, `degraded=60%`):
- **`OPTIMAL`**: Score >= `90%` (zero violations). **`HEALTHY`**: `80%–89.9%`. **`STABLE`**: `70%–79.9%`.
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
agent-cold-start validate .harness/eval.json --config path/to/config.json
```
`start` prints `session_file` and a session-unique `answers_file`; write answers to it from the same shell. Answers older than the session start are rejected as stale.
