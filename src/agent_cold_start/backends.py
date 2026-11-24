"""Pluggable similarity search backend protocol and yeny in-memory implementation."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

try:
    from yeny import Yeny
except ImportError:  # pragma: no cover
    Yeny = None  # type: ignore[assignment]


@runtime_checkable
class SimilarityBackend(Protocol):
    """Protocol for pluggable text similarity search backends."""

    def index(self, documents: dict[str, str]) -> None:
        """Index a mapping of document ID to text content.

        Args:
            documents: Mapping of document IDs to text strings.
        """
        ...

    def search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
        """Search the indexed corpus for a query string.

        Args:
            query: Query string to search for.
            top_k: Maximum number of search results to return.

        Returns:
            A list of (doc_id, score) tuples sorted descending by score.
        """
        ...


class YenyBackend:
    """In-memory pure-Python full-text search backend powered by yeny."""

    def __init__(self) -> None:
        self._engine: Any | None = None

    def index(self, documents: dict[str, str]) -> None:
        """Build an in-memory search index for the provided documents.

        Never writes any files or directories to disk (persist=False).

        Args:
            documents: Mapping of document IDs to text content.
        """
        if not documents:
            self._engine = None
            return

        if Yeny is None:  # pragma: no cover
            raise RuntimeError("The 'yeny' package is required but not installed.")

        self._engine = Yeny.from_dict(
            documents,
            name="cold_start_eval",
            engine="core",
            persist=False,
        )

    def search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
        """Search the in-memory index for matching documents.

        Args:
            query: Query string to match against indexed documents.
            top_k: Maximum number of ranked results to return.

        Returns:
            List of (doc_id, score) tuples sorted descending by score.
        """
        if self._engine is None or not query or not query.strip():
            return []

        response = self._engine.search(query, top_k=top_k)
        if not response or not response.results:
            return []

        results = [(str(r.doc_id), float(r.score)) for r in response.results]
        results.sort(key=lambda item: item[1], reverse=True)
        return results


__all__ = [
    "SimilarityBackend",
    "YenyBackend",
]
