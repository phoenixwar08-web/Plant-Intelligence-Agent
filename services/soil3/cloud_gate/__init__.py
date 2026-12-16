"""DEPRECATED (v1 legacy — compat-only). Superseded by `services.soil3.pluggable_adapter` (System Design 2.0.0)."""

LEGACY_V1_DEPRECATED = True
SUPERSEDED_BY = "services.soil3.pluggable_adapter"

from .gate_v1 import GatePolicy
from .gate_v2 import evaluate_gate_v2

__all__ = ["GatePolicy", "evaluate_gate_v2"]
