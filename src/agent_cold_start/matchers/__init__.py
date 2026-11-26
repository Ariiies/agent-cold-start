"""Text matcher interfaces and implementations."""

from __future__ import annotations

from agent_cold_start.matchers.base import TextMatcher
from agent_cold_start.matchers.default import DefaultMatcher

__all__ = [
    "DefaultMatcher",
    "TextMatcher",
]
