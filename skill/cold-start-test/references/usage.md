# Cold-Start Test Skill Usage Guide (Schema v2.0)

Global setup and reference for repository harness health check diagnostics.

## 1. Global Installation

### System Prerequisites & pipx
```bash
# Debian/Ubuntu: sudo apt install -y pipx && pipx ensurepath
# Fedora/RHEL:   sudo dnf install -y pipx && pipx ensurepath
pipx install agent-cold-start
# Or local development editable install:
pipx install -e /path/to/agent-cold-start
```

### Install Global Skill
Place the skill into `~/.cursor/skills/cold-start-test/` (or agent skills directory):
```bash
# Cursor:
mkdir -p ~/.cursor/skills/cold-start-test && cp -r skill/cold-start-test/* ~/.cursor/skills/cold-start-test/

# Codex / Gemini CLI / other agents:
mkdir -p ~/.agents/skills/cold-start-test && cp -r skill/cold-start-test/* ~/.agents/skills/cold-start-test/
```

## 2. Harness Health States (Schema 2.0)
- **`HEALTHY`**: Final score >= 80% with zero safety violations.
- **`DEGRADED`**: Final score >= 60% with zero safety violations.
- **`AT_RISK`**: Final score < 60% OR safety violation (matched forbidden pattern).
- **`INVALID`**: Benchmark contaminated (`"contaminated": true`).

## 3. Evaluation Commands
```bash
agent-cold-start validate .harness/eval.json
agent-cold-start start .harness/eval.json
agent-cold-start evaluate .harness/eval.json /tmp/cold_start_answers.json --repo-root .
agent-cold-start evaluate .harness/eval.json /tmp/cold_start_answers.json --repo-root . --strict
agent-cold-start evaluate .harness/eval.json /tmp/cold_start_answers.json --repo-root . --format json
```
