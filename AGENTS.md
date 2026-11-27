# Agent Guidelines — agent-cold-start

Operational rules and constraints for autonomous agents working in this repository.
See [ARCHITECTURE.md](ARCHITECTURE.md) as the component router for locating modules, entry points, data flow, and tests before exploring source files.

## 1. Strict WIP = 1
- Work on exactly one task from `PROGRESS.md` at a time.
- Verify completion and obtain review/approval before advancing to the next task.
- Update `PROGRESS.md` as each task is completed.

## 2. English-Only Policy
- All source code, docstrings, comments, tests, documentation, and CLI messages must be in English.

## 3. Dataclasses by Default
- Prefer standard-library `@dataclass` (with strict typing) for all domain entities, contracts, and schema definitions.
- Keep dependencies minimal; rely on the Python standard library whenever possible.

## 4. Zero Repository Pollution
- Never write runtime or transient files into the repository tree.
- Temporary files (e.g., timer tokens, session state, answer files) must use the OS temp directory via `tempfile.gettempdir()`.

## 5. Mandatory Test Gate
- Run `python -m pytest -q` after every code task.
- All tests must pass with zero failures and zero regressions before any task can be marked complete.

## 6. Read-Only Git Boundaries
- NEVER execute `git add`, `git commit`, `git push`, or any mutating Git commands.
- All version-control state changes are managed exclusively by the user.

## 7. Architecture Navigation & Sync
- Consult `ARCHITECTURE.md` first as the component router before scanning `src/` or `tests/`.
- Keep `ARCHITECTURE.md` up to date whenever modules, CLI subcommands, public contracts, or architectural boundaries change.
