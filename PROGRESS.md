# Progress Checklist

- [x] Paso 1 — Actualizar protocolo (matchers/base.py): Renombrar SimilarityBackend a TextMatcher con fit(reference_docs: dict[str, str]) -> None y score(doc_id: str, candidate: str) -> float.
- [x] Paso 2 — Implementar DefaultMatcher (matchers/default.py): Migrar TfidfSimilarityBackend a DefaultMatcher usando yeny.utils.index (build_index, get_bow, get_doc_len, compute_idf, compute_document_vector) y yeny.utils.math.core (sparse_cosine_similarity), combinando coseno + cobertura ponderada por IDF (0.65 / 0.35 configurable) y lanzando MatcherError si falta yeny.
- [x] Paso 3 — Actualizar core/evaluator.py y cli.py: Usar matcher: TextMatcher | None = None (default DefaultMatcher()) y MatcherError.
- [x] Paso 4 — Tests y calibración: Actualizar los mocks/fakes, ejemplos y pruebas unitarias a TextMatcher, DefaultMatcher, MatcherError y matcher=.
