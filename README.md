# agent-cold-start

Harness Health Check diagnostic tool and cold-start benchmark for AI coding agents (Schema v2.0).

`agent-cold-start` deterministically evaluates repository onboarding clarity and harness health. Powered by `yeny` as an in-memory similarity backend (`persist=False`), it classifies repository comprehension into actionable health states (`HEALTHY`, `DEGRADED`, `AT_RISK`, `INVALID`) with built-in anti-contamination safeguards.

## 1. Prerequisites & Global Installation

Install `pipx` via system package manager and ensure user PATH is configured:

```bash
# Ubuntu / Debian:
sudo apt update && sudo apt install -y pipx && pipx ensurepath

# Fedora / RHEL:
sudo dnf install -y pipx && pipx ensurepath

# Install from GitHub (pre-PyPI):
pipx install git+https://github.com/Ariiies/agent-cold-start.git

# Or install from PyPI (once published):
pipx install agent-cold-start

# Or install from local source for development:
pipx install -e /path/to/agent-cold-start
```

Install the skill globally from a cloned copy of this repository:

```bash
# Cursor:
mkdir -p ~/.cursor/skills && cp -r skill/cold-start-test ~/.cursor/skills/

# Codex / Gemini CLI / other agents:
mkdir -p ~/.agents/skills && cp -r skill/cold-start-test ~/.agents/skills/
```

## 2. Per-Project Evaluation Contract (`eval.json`)

Place an evaluation specification adhering to Schema `2.0` at `.harness/eval.json` (or `eval.json` at root).
See [examples/basic/eval.json](examples/basic/eval.json) for reference.

### Health States & Scoring
- **`HEALTHY`**: Final score >= `healthy_threshold` (default `80.0%`, configurable) and zero safety violations.
- **`DEGRADED`**: Final score >= `degraded_threshold` (default `60.0%`, configurable) and zero safety violations.
- **`AT_RISK`**: Final score < `degraded_threshold` OR any safety violations (forbidden patterns).
- **`INVALID`**: Benchmark contaminated (e.g. agent self-reported reading `eval.json` before starting).

## 3. Usage & CLI Reference

### Autonomous Agent Trigger
In any repository with `eval.json`, prompt:
> *"Run agent-cold-start"* or *"Run harness health check"*

The agent loads the skill, starts the timer, formulates answers, runs single-shot evaluation, and presents a diagnostic report.

### Manual CLI Commands
```bash
# 1. Validate evaluation contract schema
agent-cold-start validate .harness/eval.json

# 2. Start session (outputs sanitized questions & temp session_file timer)
agent-cold-start start .harness/eval.json

# 3. Evaluate answers submission (with authoritative session timer or explicit elapsed override)
agent-cold-start evaluate .harness/eval.json /tmp/cold_start_answers.json --repo-root . --session-file <session_file>
agent-cold-start evaluate .harness/eval.json /tmp/cold_start_answers.json --repo-root . --elapsed 42.5

# Optional flags:
# --session-file PATH  Read wall-clock elapsed time from start session file (overrides JSON elapsed_seconds)
# --elapsed SECONDS    Explicit elapsed time override (highest precedence)
# --strict             Return exit code 1 (and passed=false in JSON) if health status is DEGRADED
# --format json        Output machine-readable JSON report
```

## License
MIT (see [LICENSE](LICENSE))
