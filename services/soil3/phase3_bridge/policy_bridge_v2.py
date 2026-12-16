"""
Phase3 Policy Bridge v2 (System Design 2.0.0).

Consumes the resolved policy from `UnifiedPolicyManager` (Hardware Guardrails >
Human Manual > Cloud Bounded Override with TTL > Local Default) and produces a
Phase3-safe execution directive without ever bypassing Phase3 hardware safety limits.
"""
from __future__ import annotations

from typing import Any

from services.soil3.pluggable_adapter.policy_config import UnifiedPolicyManager


class Phase3PolicyBridgeV2:
    """Single-exit policy bridge into Phase3 for the 2.0.0 architecture."""

    def __init__(self, policy_manager: UnifiedPolicyManager):
        self.policy_manager = policy_manager

    def build_phase3_directive(
        self,
        *,
        now_iso: str,
        current_moisture: float,
        daily_dose_used_s: float = 0.0,
        minutes_since_last_dose: float = 999.0,
    ) -> dict[str, Any]:
        resolved = self.policy_manager.resolve(now_iso)
        g = resolved["hardware_guardrails"]
        pol = resolved["policy"]

        # 1. Immutable Phase3 hardware disaster guardrails (highest priority)
        if not (g["sensor_min_valid"] <= current_moisture <= g["sensor_max_valid"]):
            return {
                "allowed_to_water": False,
                "blocked_by": "hardware_guardrail:sensor_out_of_range",
                "effective_source": resolved["effective_source"],
                "policy": pol,
            }
        if daily_dose_used_s >= g["max_daily_dose_s"]:
            return {
                "allowed_to_water": False,
                "blocked_by": "hardware_guardrail:max_daily_dose_reached",
                "effective_source": resolved["effective_source"],
                "policy": pol,
            }
        if minutes_since_last_dose < g["min_cooldown_min"]:
            return {
                "allowed_to_water": False,
                "blocked_by": "hardware_guardrail:min_cooldown_active",
                "effective_source": resolved["effective_source"],
                "policy": pol,
            }

        # 2. Policy mode check (human / cloud hold_and_check / paused)
        if pol["watering_mode"] in ("hold_and_check", "paused"):
            return {
                "allowed_to_water": False,
                "blocked_by": f"policy_mode:{pol['watering_mode']}",
                "effective_source": resolved["effective_source"],
                "policy": pol,
            }

        # 3. Moisture threshold check using unified resolved target_moisture_low
        should_water = current_moisture < pol["target_moisture_low"]
        return {
            "allowed_to_water": should_water,
            "blocked_by": None if should_water else "moisture_above_target_low",
            "effective_source": resolved["effective_source"],
            "max_single_dose_s": g["max_single_dose_s"],
            "remaining_daily_dose_s": round(max(0.0, g["max_daily_dose_s"] - daily_dose_used_s), 3),
            "policy": pol,
        }
