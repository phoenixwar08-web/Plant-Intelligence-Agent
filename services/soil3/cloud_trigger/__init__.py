"""DEPRECATED (v1 legacy — compat-only). Superseded by `services.soil3.pluggable_adapter` (System Design 2.0.0)."""

LEGACY_V1_DEPRECATED = True
SUPERSEDED_BY = "services.soil3.pluggable_adapter"

from .context_v1 import build_decision_context, semantic_projection
from .evaluator_v1 import (
    CALL_QWEN,
    LOCAL_SAFETY_ONLY,
    SKIP_CLOUD,
    TriggerDecision,
    enforce_cloud_min_interval,
    evaluate_trigger,
)
from .shadow_store import TriggerShadowError, TriggerShadowStore

__all__ = [
    "CALL_QWEN",
    "LOCAL_SAFETY_ONLY",
    "SKIP_CLOUD",
    "TriggerDecision",
    "TriggerShadowError",
    "TriggerShadowStore",
    "build_decision_context",
    "enforce_cloud_min_interval",
    "evaluate_trigger",
    "semantic_projection",
]
