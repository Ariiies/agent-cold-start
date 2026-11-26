"""Answer submission and session state models."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from agent_cold_start.exceptions import SchemaValidationError
from agent_cold_start.models.constants import SUPPORTED_SCHEMA_VERSIONS
from agent_cold_start.models.contract import _check_non_empty_str, _is_number


@dataclass
class AnswerItem:
    """A single answered question item."""

    id: str
    answer: str

    def __post_init__(self) -> None:
        self.id = _check_non_empty_str(self.id, "AnswerItem.id").strip()
        if not isinstance(self.answer, str):
            raise SchemaValidationError(
                f"AnswerItem.answer for question '{self.id}' must be a string."
            )


@dataclass
class AnswersSubmission:
    """Root model for agent answers submission (Schema v3.0, v2.0 / v2.1)."""

    schema_version: str
    agent: str
    commit: str = ""
    contaminated: bool = False
    answers: list[AnswerItem] = field(default_factory=list)
    elapsed_seconds: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.schema_version, str) or self.schema_version not in SUPPORTED_SCHEMA_VERSIONS:
            raise SchemaValidationError(
                f"Unsupported schema_version: {self.schema_version!r}. "
                f"Expected one of {SUPPORTED_SCHEMA_VERSIONS}."
            )
        _check_non_empty_str(self.agent, "AnswersSubmission.agent")

        if not isinstance(self.commit, str):
            raise SchemaValidationError("AnswersSubmission.commit must be a string.")

        if not isinstance(self.contaminated, bool):
            raise SchemaValidationError("AnswersSubmission.contaminated must be a boolean.")

        if self.elapsed_seconds is not None:
            if not _is_number(self.elapsed_seconds) or self.elapsed_seconds < 0:
                raise SchemaValidationError(
                    f"AnswersSubmission.elapsed_seconds must be >= 0 if provided, got {self.elapsed_seconds!r}."
                )

        if not isinstance(self.answers, (list, tuple)):
            raise SchemaValidationError(
                "AnswersSubmission.answers must be a list of AnswerItem objects."
            )

        seen_ids: set[str] = set()
        for idx, ans in enumerate(self.answers):
            if not isinstance(ans, AnswerItem):
                raise SchemaValidationError(
                    f"AnswersSubmission.answers[{idx}] must be an AnswerItem instance."
                )
            if ans.id in seen_ids:
                raise SchemaValidationError(
                    f"Duplicate answer ID '{ans.id}' found in answers submission."
                )
            seen_ids.add(ans.id)

    @property
    def answers_map(self) -> dict[str, str]:
        """Return answers as an id -> answer text mapping."""
        return {item.id: item.answer for item in self.answers}


@dataclass(frozen=True)
class SessionState:
    """Immutable state for an active cold-start evaluation session."""

    started_at: float
    baseline_path: Path
    answers_file: Path | None
    session_file: Path


__all__ = [
    "AnswerItem",
    "AnswersSubmission",
    "SessionState",
]
