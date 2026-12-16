"""
Primary 2.0.0 Agent Runtime entry point for `services.soil3.agent_runtime`.
Supersedes legacy v1 `runtime_v1.py` (`cloud_trigger -> cloud_gate -> cloud_strategy`).
"""
from services.soil3.pluggable_adapter.runtime_v2 import (
    EdgeInferenceSignal,
    PluggableAgentRuntimeV2,
)

__all__ = ["EdgeInferenceSignal", "PluggableAgentRuntimeV2"]
