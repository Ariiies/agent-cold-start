"""Domain exceptions for agent-cold-start."""

from __future__ import annotations


class AgentColdStartError(Exception):
    """Base exception for all agent-cold-start domain errors."""


class SchemaValidationError(AgentColdStartError, ValueError):
    """Raised when a contract, config, or submission payload violates schema constraints."""


class SessionError(AgentColdStartError):
    """Raised when evaluation session creation, loading, or timing validation fails."""


class MatcherError(AgentColdStartError, RuntimeError):
    """Raised when a text matcher fails to initialize or execute scoring."""


__all__ = [
    "AgentColdStartError",
    "MatcherError",
    "SchemaValidationError",
    "SessionError",
]
