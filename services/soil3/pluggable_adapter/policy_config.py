"""
Unified Care Policy Configuration & Phase3 Single-Exit Arbitration (2.0.0).

Separates:
  1. Hardware Disaster Guardrails (IMMUTABLE by local or cloud models; enforced by Phase3):
     - max_single_dose_s, max_daily_dose_s, min_cooldown_min, sensor_valid_range.
  2. Tunable Care Strategy Parameters (SHARED config; cloud may override within safe corridor + TTL):
     - target_moisture_low, target_moisture_high, obs_window_min, watering_mode.

Arbitration Priority (highest -> lowest):
  Phase3 Hardware Guardrails > Human Manual Override > Cloud Bounded Override (with TTL) > Local Default.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Literal


def _parse_iso(ts: str) -> datetime:
    s = ts.strip().replace("Z", "+00:00")
    if "T" not in s and " " in s:
        s = s.replace(" ", "T")
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


@dataclass(frozen=True)
class HardwareGuardrails:
    """Immutable Phase3 physical safety limits."""
    max_single_dose_s: float = 12.0
    max_daily_dose_s: float = 30.0
    min_cooldown_min: int = 25
    sensor_min_valid: float = 5.0
    sensor_max_valid: float = 95.0
    # Bounded safe corridor within which Cloud may adjust target_moisture_low
    corridor_target_low_min: float = 25.0
    corridor_target_low_max: float = 38.0
    corridor_obs_window_min: tuple[int, int] = (15, 60)
    max_cloud_ttl_hours: int = 168


@dataclass
class CarePolicyLayer:
    source: Literal["local_default", "cloud_override", "human_manual"]
    target_moisture_low: float
    target_moisture_high: float
    obs_window_min: int = 30
    watering_mode: Literal["auto", "hold_and_check", "paused"] = "auto"
    updated_at: str = ""
    expires_at: str | None = None
    reason: str = ""
    evidence_ids: list[str] = field(default_factory=list)


class UnifiedPolicyManager:
    """
    Single unified configuration read by Phase3 (sole actuator authority).
    Both Local and Cloud write to their own layer; Phase3 resolves the effective policy.
    """

    def __init__(self, device_code: str, guardrails: HardwareGuardrails | None = None):
        self.device_code = device_code
        self.guardrails = guardrails or HardwareGuardrails()
        self.local_default = CarePolicyLayer(
            source="local_default",
            target_moisture_low=32.0,
            target_moisture_high=45.0,
            obs_window_min=30,
            watering_mode="auto",
            reason="initial_local_baseline",
        )
        self.cloud_override: CarePolicyLayer | None = None
        self.human_manual: CarePolicyLayer | None = None
        self.audit_log: list[dict] = []

    def apply_cloud_override(
        self,
        *,
        target_moisture_low: float,
        target_moisture_high: float | None = None,
        obs_window_min: int = 30,
        watering_mode: Literal["auto", "hold_and_check", "paused"] = "auto",
        ttl_hours: int = 72,
        now_iso: str,
        reason: str,
        evidence_ids: list[str],
    ) -> dict:
        g = self.guardrails
        if not (g.corridor_target_low_min <= target_moisture_low <= g.corridor_target_low_max):
            err = (
                f"Rejected by Phase3 corridor: target_moisture_low={target_moisture_low} "
                f"outside [{g.corridor_target_low_min}, {g.corridor_target_low_max}]"
            )
            self.audit_log.append({"at": now_iso, "action": "cloud_override_rejected", "reason": err})
            return {"accepted": False, "error": err}

        hi = target_moisture_high if target_moisture_high is not None else self.local_default.target_moisture_high
        if hi <= target_moisture_low + 4.0 or hi > 60.0:
            err = f"Rejected by Phase3 corridor: target_moisture_high={hi} invalid for low={target_moisture_low}"
            self.audit_log.append({"at": now_iso, "action": "cloud_override_rejected", "reason": err})
            return {"accepted": False, "error": err}

        lo_obs, hi_obs = g.corridor_obs_window_min
        if not (lo_obs <= obs_window_min <= hi_obs):
            err = f"Rejected by Phase3 corridor: obs_window_min={obs_window_min} outside [{lo_obs}, {hi_obs}]"
            self.audit_log.append({"at": now_iso, "action": "cloud_override_rejected", "reason": err})
            return {"accepted": False, "error": err}

        if not (1 <= ttl_hours <= g.max_cloud_ttl_hours):
            err = f"Rejected by Phase3 corridor: ttl_hours={ttl_hours} outside [1, {g.max_cloud_ttl_hours}]"
            self.audit_log.append({"at": now_iso, "action": "cloud_override_rejected", "reason": err})
            return {"accepted": False, "error": err}

        now_dt = _parse_iso(now_iso)
        exp_iso = (now_dt + timedelta(hours=ttl_hours)).isoformat()
        self.cloud_override = CarePolicyLayer(
            source="cloud_override",
            target_moisture_low=target_moisture_low,
            target_moisture_high=hi,
            obs_window_min=obs_window_min,
            watering_mode=watering_mode,
            updated_at=now_iso,
            expires_at=exp_iso,
            reason=reason,
            evidence_ids=list(evidence_ids),
        )
        self.audit_log.append({"at": now_iso, "action": "cloud_override_accepted", "policy": asdict(self.cloud_override)})
        return {"accepted": True, "expires_at": exp_iso, "active_source": "cloud_override"}

    def rollback_cloud_override(self, now_iso: str, reason: str) -> dict:
        if self.cloud_override is None:
            return {"rolled_back": False, "reason": "no_active_cloud_override"}
        prev = asdict(self.cloud_override)
        self.cloud_override = None
        self.audit_log.append({"at": now_iso, "action": "cloud_override_rolled_back", "reason": reason, "previous": prev})
        return {"rolled_back": True, "reason": reason, "fallback_source": "local_default"}

    def resolve(self, now_iso: str) -> dict:
        """Resolve the single effective policy for Phase3 at `now_iso`."""
        now_dt = _parse_iso(now_iso)
        if self.human_manual is not None:
            return {
                "device_code": self.device_code,
                "effective_source": "human_manual",
                "policy": asdict(self.human_manual),
                "hardware_guardrails": asdict(self.guardrails),
            }

        if self.cloud_override is not None:
            if self.cloud_override.expires_at and now_dt >= _parse_iso(self.cloud_override.expires_at):
                self.rollback_cloud_override(now_iso, "ttl_expired_auto_fallback_to_local")
            else:
                return {
                    "device_code": self.device_code,
                    "effective_source": "cloud_override",
                    "policy": asdict(self.cloud_override),
                    "hardware_guardrails": asdict(self.guardrails),
                }

        return {
            "device_code": self.device_code,
            "effective_source": "local_default",
            "policy": asdict(self.local_default),
            "hardware_guardrails": asdict(self.guardrails),
        }
