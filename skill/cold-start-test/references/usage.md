# Cold-Start Test Skill Usage Guide (Schema v2.0)

Global setup and usage reference for repository harness health checks.

## 1. Global Installation

### System Prerequisites & pipx
```bash
# Debian/Ubuntu: sudo apt install -y pipx && pipx ensurepath
# Fedora/RHEL:   sudo dnf install -y pipx && pipx ensurepath
pipx install agent-cold-start
# Or development editable install:
pipx install -e /path/to/agent-cold-start
```

### Install Global Skill
```bash
# Cursor:
mkdir -p ~/.cursor/skills && cp -r skill/cold-start-test ~/.cursor/skills/

# Codex / Gemini CLI:
mkdir -p ~/.agents/skills && cp -r skill/cold-start-test ~/.agents/skills/
```

## 2. Harness Health States
- **`HEALTHY`**: Score >= 80% with zero safety violations.
- **`DEGRADED`**: Score >= 60% with zero safety violations.
- **`AT_RISK`**: Score < 60% OR safety violation (matched forbidden pattern).
- **`INVALID`**: Contaminated session (`contaminated: true`).

## 3. Evaluation Commands
```bash
agent-cold-start validate .harness/eval.json
agent-cold-start start .harness/eval.json
agent-cold-start evaluate .harness/eval.json /tmp/cold_start_answers.json --repo-root .
agent-cold-start evaluate .harness/eval.json /tmp/cold_start_answers.json --repo-root . --strict
agent-cold-start evaluate .harness/eval.json /tmp/cold_start_answers.json --repo-root . --format json
```
