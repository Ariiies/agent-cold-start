"""Schema and scoring constants for agent-cold-start."""

from __future__ import annotations

SUPPORTED_SCHEMA_VERSIONS: tuple[str, ...] = ("2.0", "2.1", "3.0")
LEGACY_CONTRACT_SCHEMA_VERSIONS: tuple[str, ...] = ("2.0", "2.1")
CONFIG_SCHEMA_VERSION: str = "3.0"
SCORING_WEIGHT_KEYS: tuple[str, ...] = ("concepts", "paths", "similarity")
SCORING_WEIGHT_SUM_TOLERANCE: float = 1e-6
THRESHOLD_KEYS: tuple[str, ...] = ("optimal", "healthy", "stable", "degraded")
DEFAULT_MAX_WORDS: int = 60

VALID_CATEGORIES: tuple[str, ...] = (
    "general",
    "purpose",
    "architecture",
    "entry_points",
    "data_flow",
    "testing",
    "rules",
    "navigation",
)

__all__ = [
    "CONFIG_SCHEMA_VERSION",
    "DEFAULT_MAX_WORDS",
    "LEGACY_CONTRACT_SCHEMA_VERSIONS",
    "SCORING_WEIGHT_KEYS",
    "SCORING_WEIGHT_SUM_TOLERANCE",
    "SUPPORTED_SCHEMA_VERSIONS",
    "THRESHOLD_KEYS",
    "VALID_CATEGORIES",
]
