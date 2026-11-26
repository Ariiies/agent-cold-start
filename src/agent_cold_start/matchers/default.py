"""Default pairwise TF-IDF text matcher powered by standalone yeny utilities."""

from __future__ import annotations

import math
from typing import Any

from agent_cold_start.exceptions import MatcherError

try:
    from yeny.utils.index import (
        build_index,
        compute_document_vector,
        compute_idf,
        get_bow,
        get_doc_len,
    )
    from yeny.utils.math.core import sparse_cosine_similarity
except ImportError:  # pragma: no cover
    build_index = None  # type: ignore[assignment]
    compute_document_vector = None  # type: ignore[assignment]
    compute_idf = None  # type: ignore[assignment]
    get_bow = None  # type: ignore[assignment]
    get_doc_len = None  # type: ignore[assignment]
    sparse_cosine_similarity = None  # type: ignore[assignment]


class DefaultMatcher:
    """In-memory pairwise TF-IDF matcher combining cosine similarity and IDF coverage."""

    def __init__(self, cosine_weight: float = 0.65) -> None:
        if (
            not isinstance(cosine_weight, (int, float))
            or isinstance(cosine_weight, bool)
            or not math.isfinite(cosine_weight)
            or not (0.0 <= float(cosine_weight) <= 1.0)
        ):
            raise ValueError(
                f"cosine_weight must be a finite number in [0.0, 1.0], got {cosine_weight!r}."
            )
        self._cosine_weight = float(cosine_weight)
        self._index: dict[str, Any] = {}
        self._total_docs: int = 0
        self._reference_vectors: dict[str, dict[str, float]] = {}

    @property
    def cosine_weight(self) -> float:
        """Return configured cosine similarity weight in [0.0, 1.0]."""
        return self._cosine_weight

    @staticmethod
    def _require_yeny() -> None:
        """Ensure required yeny utility functions are available."""
        if (
            build_index is None
            or compute_document_vector is None
            or compute_idf is None
            or get_bow is None
            or get_doc_len is None
            or sparse_cosine_similarity is None
        ):
            raise MatcherError("The 'yeny' package is required but not installed.")

    def fit(self, reference_docs: dict[str, str]) -> None:
        """Build inverted index and cache TF-IDF vectors for all reference documents.

        Args:
            reference_docs: Mapping of document IDs to reference text strings.
        """
        self._index = {}
        self._total_docs = 0
        self._reference_vectors = {}

        if not reference_docs:
            return

        self._require_yeny()

        doc_ids = list(reference_docs.keys())
        texts = [reference_docs[doc_id] for doc_id in doc_ids]
        total_docs = len(texts)

        try:
            index = build_index(texts)
            doc_lengths = get_doc_len(index, total_docs)
            reference_vectors = {
                doc_id: compute_document_vector(i, index, doc_lengths, total_docs)
                for i, doc_id in enumerate(doc_ids)
            }
        except MatcherError:  # pragma: no cover
            raise
        except Exception as err:  # pragma: no cover
            raise MatcherError(f"DefaultMatcher error during fit: {err}") from err

        self._index = index
        self._total_docs = total_docs
        self._reference_vectors = reference_vectors

    def score(self, doc_id: str, candidate: str) -> float:
        """Compute blended cosine + IDF-coverage similarity in [0.0, 1.0].

        Args:
            doc_id: Identifier of the fitted reference document.
            candidate: Candidate text to score against the reference document.

        Returns:
            Finite similarity score in [0.0, 1.0].
        """
        expected_vec = self._reference_vectors.get(doc_id)
        if not expected_vec or not candidate or not candidate.strip():
            return 0.0

        expected_weight_sum = sum(expected_vec.values())
        if not math.isfinite(expected_weight_sum) or expected_weight_sum <= 0.0:
            return 0.0

        self._require_yeny()

        try:
            bow = get_bow(candidate)
            total_tokens = sum(bow.values())
            if total_tokens <= 0:
                return 0.0

            candidate_vec = {
                term: (count / total_tokens) * compute_idf(term, self._index, self._total_docs)
                for term, count in bow.items()
            }
            cosine = sparse_cosine_similarity(expected_vec, candidate_vec)
        except MatcherError:  # pragma: no cover
            raise
        except Exception as err:  # pragma: no cover
            raise MatcherError(f"DefaultMatcher error during score: {err}") from err

        if not math.isfinite(cosine):
            cosine = 0.0

        matched_weight = sum(w for term, w in expected_vec.items() if term in candidate_vec)
        idf_coverage = matched_weight / expected_weight_sum
        if not math.isfinite(idf_coverage):
            idf_coverage = 0.0

        combined = self._cosine_weight * cosine + (1.0 - self._cosine_weight) * idf_coverage
        if not math.isfinite(combined):
            return 0.0

        return max(0.0, min(1.0, float(combined)))


__all__ = ["DefaultMatcher"]
