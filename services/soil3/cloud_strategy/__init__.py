"""DEPRECATED (v1 legacy — compat-only). Superseded by `services.soil3.pluggable_adapter` (System Design 2.0.0)."""

LEGACY_V1_DEPRECATED = True
SUPERSEDED_BY = "services.soil3.pluggable_adapter"

from .validator import StrategyValidator, ValidationResult

__all__ = ["StrategyValidator", "ValidationResult"]
