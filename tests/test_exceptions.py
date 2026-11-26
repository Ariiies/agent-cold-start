"""Unit tests for custom domain exceptions and matcher error handling."""

from __future__ import annotations

import pytest

from agent_cold_start.exceptions import (
    AgentColdStartError,
    MatcherError,
    SchemaValidationError,
    SessionError,
)
from agent_cold_start.matchers import default as default_matcher_module


def test_exception_hierarchy() -> None:
    assert issubclass(SchemaValidationError, AgentColdStartError)
    assert issubclass(SchemaValidationError, ValueError)
    assert issubclass(SessionError, AgentColdStartError)
    assert issubclass(MatcherError, AgentColdStartError)
    assert issubclass(MatcherError, RuntimeError)


def test_default_matcher_raises_matcher_error_when_yeny_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(default_matcher_module, "build_index", None)
    matcher = default_matcher_module.DefaultMatcher()
    with pytest.raises(MatcherError, match="yeny"):
        matcher.fit({"q1": "sample document"})
