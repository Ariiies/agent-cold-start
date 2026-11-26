"""Text matcher protocol for pairwise reference-candidate scoring."""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class TextMatcher(Protocol):
    """Protocol for pluggable pairwise text similarity matchers."""

    def fit(self, reference_docs: dict[str, str]) -> None:
        """Precompute corpus statistics and representations for reference documents.

        Args:
            reference_docs: Mapping of document IDs to reference text strings.
        """
        ...

    def score(self, doc_id: str, candidate: str) -> float:
        """Score candidate text similarity against a fitted reference document.

        Args:
            doc_id: Identifier of the reference document in reference_docs.
            candidate: Candidate answer text to compare against reference_docs[doc_id].

        Returns:
            Finite similarity score in [0.0, 1.0].
        """
        ...


__all__ = ["TextMatcher"]
