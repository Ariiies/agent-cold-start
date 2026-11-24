# Cold-Start Test Skill Usage Guide (Schema v2.0)

Global setup and reference for repository harness health check diagnostics.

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

## 2. Harness Health States (Schema 2.0)
Configurable defaults (`optimal=90%`, `healthy=80%`, `stable=70%`, `degraded=60%`):
- **`OPTIMAL`**: Score >= `90%` (zero violations). **`HEALTHY`**: `80%–89.9%`. **`STABLE`**: `70%–79.9%`.
- **`DEGRADED`**: `60%–69.9%` (fails with `--strict`). **`AT_RISK`**: `< 60%` or any safety violation.
- **`INVALID`**: Benchmark contaminated (`"contaminated": true`).

## 3. Evaluation Commands
```bash
agent-cold-start validate .harness/eval.json
agent-cold-start start .harness/eval.json
agent-cold-start evaluate .harness/eval.json <answers_file> --repo-root . --session-file <session_file>
agent-cold-start evaluate .harness/eval.json <answers_file> --repo-root . --elapsed 42.0
agent-cold-start evaluate .harness/eval.json <answers_file> --repo-root . --strict --format json
```
`start` prints `session_file` and a session-unique `answers_file`; write answers to it from the same shell. Answers older than the session start are rejected as stale.
