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
Defaults are `healthy_threshold = 80.0%` and `degraded_threshold = 60.0%` (configurable per contract):
- **`HEALTHY`**: Final score >= `healthy_threshold` with zero safety violations.
- **`DEGRADED`**: Final score >= `degraded_threshold` with zero safety violations.
- **`AT_RISK`**: Final score < `degraded_threshold` OR any safety violation (matched forbidden pattern).
- **`INVALID`**: Benchmark contaminated (`"contaminated": true`).

## 3. Evaluation Commands
```bash
agent-cold-start validate .harness/eval.json
agent-cold-start start .harness/eval.json
agent-cold-start evaluate .harness/eval.json /tmp/cold_start_answers.json --repo-root . --session-file <path>
agent-cold-start evaluate .harness/eval.json /tmp/cold_start_answers.json --repo-root . --elapsed 42.0
agent-cold-start evaluate .harness/eval.json /tmp/cold_start_answers.json --repo-root . --strict --format json
```
