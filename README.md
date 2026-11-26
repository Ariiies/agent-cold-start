# agent-cold-start

Harness Health Check diagnostic tool and cold-start benchmark for AI coding agents (Schema v2.1, backward compatible with Schema v2.0).

`agent-cold-start` deterministically evaluates repository onboarding clarity and harness health. Powered by `yeny` as an in-memory similarity backend (`persist=False`), it classifies repository comprehension into actionable 5-tier health states (`OPTIMAL`, `HEALTHY`, `STABLE`, `DEGRADED`, `AT_RISK`, plus `INVALID`) with built-in anti-contamination safeguards.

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

Place an evaluation specification adhering to Schema `2.1` (or `2.0`) at `.harness/eval.json` (or `eval.json` at root).
See [examples/basic/eval.json](examples/basic/eval.json) for reference.

### Schema v2.1 Features & Defaults
- **`schema_version`**: Accepts `"2.1"` and `"2.0"` (contracts and submissions).
- **`language`** *(optional)*: Expected answer language (e.g., `"en"`, `"es"`). Emitted in sanitized `start` output so agents answer in the contract's language.
- **`scoring_weights`** *(optional)*: Component weights object with keys `concepts`, `paths`, and `similarity`. Defaults to `{"concepts": 0.50, "paths": 0.25, "similarity": 0.25}`. All values must be finite numbers `>= 0.0` summing to `1.0` (within `1e-6`).
- **Dynamic Weight Redistribution**: If a question omits `expected_paths` or `key_concepts`, active component weights are proportionally re-normalized to sum to `1.0`.
- **Alias Groups in `key_concepts`**: Each entry may be a string or a non-empty list of alias strings (e.g., `["in-memory", "in memory", "RAM"]`). Matching any alias satisfies the concept; missing concepts report the first alias as the canonical label.
- **Time Adjustment Gate**: Positive on-time bonus (`+3.0`) is awarded only when `understanding_score >= stable_threshold` (default `70.0%`). Overtime penalties remain unchanged when `elapsed_seconds > time_limit_seconds`.

### Health States & Scoring
Configurable per-contract thresholds default to `90.0 / 80.0 / 70.0 / 60.0`:

| State | Default Score Range | Safety Violations | Default Exit | `--strict` Exit |
| --- | --- | --- | --- | --- |
| **`OPTIMAL`** | `>= 90.0%` (`optimal_threshold`) | `0` | `0` | `0` |
| **`HEALTHY`** | `80.0%–89.9%` (`healthy_threshold`) | `0` | `0` | `0` |
| **`STABLE`** | `70.0%–79.9%` (`stable_threshold`) | `0` | `0` | `0` |
| **`DEGRADED`** | `60.0%–69.9%` (`degraded_threshold`) | `0` | `0` | `1` |
| **`AT_RISK`** | `< 60.0%` | or `>= 1` | `1` | `1` |
| **`INVALID`** | Contaminated (`"contaminated": true`) | — | `1` | `1` |

## 3. Usage & CLI Reference

### Autonomous Agent Trigger
In any repository with `eval.json`, prompt:
> *"Run agent-cold-start"* or *"Run harness health check"*

The agent loads the skill, starts the timer, formulates answers, runs single-shot evaluation, and presents a diagnostic report.

### Manual CLI Commands
```bash
# 1. Validate evaluation contract schema
agent-cold-start validate .harness/eval.json

# 2. Start session (outputs sanitized questions, session_file timer, and a session-unique answers_file)
agent-cold-start start .harness/eval.json

# 3. Evaluate answers submission (write answers to the answers_file from step 2 using the same shell)
agent-cold-start evaluate .harness/eval.json <answers_file> --repo-root . --session-file <session_file>
agent-cold-start evaluate .harness/eval.json <answers_file> --repo-root . --elapsed 42.5

# Optional flags:
# --session-file PATH  Read wall-clock elapsed time from start session file (overrides JSON elapsed_seconds);
#                      answers files older than the session start are rejected as stale
# --elapsed SECONDS    Explicit elapsed time override (highest precedence)
# --strict             Return exit code 1 (and passed=false in JSON) if health status is DEGRADED (OPTIMAL/HEALTHY/STABLE pass)
# --format json        Output machine-readable JSON report
```

## License
MIT (see [LICENSE](LICENSE))
