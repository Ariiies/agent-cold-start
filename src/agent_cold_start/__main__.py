"""Module execution entrypoint for python -m agent_cold_start."""

from __future__ import annotations

import sys

from agent_cold_start.cli import main

if __name__ == "__main__":
    sys.exit(main())
