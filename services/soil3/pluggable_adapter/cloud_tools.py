"""
Cloud LLM 4-Hands Toolbox (2.0.0).

Equips the Cloud LLM with four strictly scoped hands when local Qwen3.5-4B + adapters escalate:
  Hand 1 (Query - Read-Only):
    - query_soil_and_watering_history
    - query_vision_history
  Hand 2 (Deterministic Compute + Botanical Prior):
    - run_metric_calculator
    - lookup_botanical_prior
  Hand 3 (Bounded Action - Never bypasses Phase3 hardware guardrails):
    - adjust_care_policy (writes to UnifiedPolicyManager within safe corridor + TTL)
    - create_inspection_ticket (generates human checklist for Ruler 3 feedback)
  Hand 4 (Cloud -> Edge Feedback):
    - commit_verified_case (writes confirmed new/hard cases into per-plant Archive/Incubator)
"""
from __future__ import annotations

import statistics
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Literal

from .archive_incubator import NewProblemArchive
from .policy_config import UnifiedPolicyManager
from .rulers import BotanicalPrior, RulerVerdict, VisionV1Record

WebSearchFn = Callable[[str, str], dict[str, Any] | None]


def _to_dt(ts: str) -> datetime:
    s = ts.strip().replace("Z", "+00:00")
    if "T" not in s and " " in s:
        s = s.replace(" ", "T")
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


BOTANICAL_PRIOR_DB: dict[str, dict[str, Any]] = {
    "rose": {
        "species": "rose",
        "optimal_moisture_low": 32.0,
        "optimal_moisture_high": 45.0,
        "expected_min_rise_pct": 2.0,
        "expected_min_eff_pct_per_s": 0.25,
        "notes": "月季喜疏松透气、见干见湿；持续积水易闷根黄叶褐边，长期低于30%易萎蔫垂叶。",
        "source": "botanical_literature_prior_rose",
    },
    "spider plant": {
        "species": "spider plant",
        "optimal_moisture_low": 28.0,
        "optimal_moisture_high": 48.0,
        "expected_min_rise_pct": 1.8,
        "expected_min_eff_pct_per_s": 0.22,
        "notes": "吊兰肉质根耐旱怕涝，土壤略干时叶片仍可保持挺拔。",
        "source": "botanical_literature_prior_chlorophytum",
    },
}


@dataclass
class InspectionTicket:
    ticket_id: str
    device_code: str
    created_at: str
    hypotheses: list[str]
    checklist: list[str]
    evidence_summary: dict[str, Any]
    status: str = "open"


class CloudToolbox:
    """Unified 4-hands interface for Cloud LLM escalation handling."""

    def __init__(
        self,
        *,
        device_code: str,
        soil_events: list[dict[str, Any]],
        vision_records: list[VisionV1Record],
        policy_manager: UnifiedPolicyManager,
        archive: NewProblemArchive,
        web_search_fn: WebSearchFn | None = None,
    ):
        self.device_code = device_code
        self.soil_events = soil_events
        self.vision_records = vision_records
        self.policy_manager = policy_manager
        self.archive = archive
        self.web_search_fn = web_search_fn
        self._prior_cache: dict[str, BotanicalPrior] = {}
        self.tickets: list[InspectionTicket] = []

    # --- Hand 1: Read-Only Multi-Source Query ---
    def query_soil_and_watering_history(self, ref_iso: str, hours: int = 72) -> dict[str, Any]:
        ref_dt = _to_dt(ref_iso)
        start_dt = ref_dt - timedelta(hours=hours)
        rows = [
            e for e in self.soil_events
            if start_dt <= _to_dt(e["at"]) <= ref_dt
        ]
        weak_cnt = sum(1 for e in rows if int(e.get("y", 0)) == 1)
        avg_rise = round(sum(float(e.get("actual_rise", 0.0)) for e in rows) / max(len(rows), 1), 3)
        return {
            "device_code": self.device_code,
            "window_hours": hours,
            "event_count": len(rows),
            "weak_response_count": weak_cnt,
            "avg_actual_rise_pct": avg_rise,
            "recent_events": rows[-5:],
        }

    def query_vision_history(self, ref_iso: str, days: int = 7) -> dict[str, Any]:
        ref_dt = _to_dt(ref_iso)
        start_dt = ref_dt - timedelta(days=days)
        rows = [
            v for v in self.vision_records
            if v.captured_at and start_dt <= _to_dt(v.captured_at) <= ref_dt
        ]
        usable = [v for v in rows if v.is_usable]
        return {
            "device_code": self.device_code,
            "window_days": days,
            "total_frames": len(rows),
            "usable_frames": len(usable),
            "wilting_frames": sum(1 for v in usable if v.wilting),
            "obvious_abnormality_frames": sum(1 for v in usable if v.overall_visual_state == "obvious_abnormality"),
            "moderate_yellowing_frames": sum(1 for v in usable if v.yellowing in ("moderate", "severe")),
            "moderate_browning_frames": sum(1 for v in usable if v.browning in ("moderate", "severe")),
            "worsened_frames": sum(1 for v in usable if v.change_vs_previous == "worsened"),
            "latest_usable": asdict(usable[-1]) if usable else None,
        }

    # --- Hand 2: Deterministic Calculator & Botanical Prior ---
    def run_metric_calculator(
        self,
        *,
        current_moisture: float,
        target_low: float,
        target_high: float,
        last_watering_iso: str,
        now_iso: str,
    ) -> dict[str, Any]:
        delta_low = round(current_moisture - target_low, 3)
        delta_high = round(current_moisture - target_high, 3)
        elapsed_min = round((_to_dt(now_iso) - _to_dt(last_watering_iso)).total_seconds() / 60.0, 2)
        return {
            "below_target_low": current_moisture < target_low,
            "above_target_high": current_moisture > target_high,
            "delta_from_low": delta_low,
            "delta_from_high": delta_high,
            "minutes_since_last_watering": elapsed_min,
            "cooldown_25m_satisfied": elapsed_min >= self.policy_manager.guardrails.min_cooldown_min,
        }

    def lookup_botanical_prior(
        self,
        species: str,
        *,
        query: str | None = None,
        force_refresh: bool = False,
    ) -> BotanicalPrior:
        """
        Hand 2 (Compute & Prior):
        Looks up soft botanical reference (dry-down trigger & peak range) for ANY species:
          1. Live cloud web/literature search via `web_search_fn` when configured.
          2. Built-in seed for known species.
          3. Conservative fallback flagging `needs_cloud_web_search=True` for unknown species.
        Also attaches factual historical `ref_eff_pct_per_s` when normal soil_events exist.
        Provides soft context for models & Ruler 1 — never forces rigid if/else watering actions.
        """
        sp_key = species.lower().strip()
        if not force_refresh and sp_key in self._prior_cache:
            return self._prior_cache[sp_key]

        # Compute factual per-pot median efficiency from normal historical events if available
        effs = [
            float(e["actual_rise"]) / float(e["dose_s"])
            for e in self.soil_events
            if int(e.get("y", 0)) == 0 and float(e.get("dose_s", 0.0)) > 0.5 and float(e.get("actual_rise", 0.0)) > 0.5
        ]
        ref_eff = round(statistics.median(effs), 3) if len(effs) >= 5 else None

        prior: BotanicalPrior | None = None
        if self.web_search_fn is not None:
            q = query or f"{species} potted soil moisture dry-down watering range root rot prevention"
            res = self.web_search_fn(species, q)
            if isinstance(res, dict) and "optimal_moisture_low" in res and "optimal_moisture_high" in res:
                lo = max(15.0, min(float(res["optimal_moisture_low"]), 45.0))
                hi = max(lo + 5.0, min(float(res["optimal_moisture_high"]), 55.0))
                prior = BotanicalPrior(
                    plant_id=self.device_code,
                    species=species,
                    optimal_moisture_low=round(lo, 2),
                    optimal_moisture_high=round(hi, 2),
                    ref_eff_pct_per_s=ref_eff,
                    source=str(res.get("source") or "cloud_web_search"),
                    needs_cloud_web_search=False,
                    calibrated_samples=len(effs),
                    notes=str(res.get("notes") or ""),
                )

        if prior is None and sp_key in BOTANICAL_PRIOR_DB:
            info = BOTANICAL_PRIOR_DB[sp_key]
            prior = BotanicalPrior(
                plant_id=self.device_code,
                species=info["species"],
                optimal_moisture_low=info["optimal_moisture_low"],
                optimal_moisture_high=info["optimal_moisture_high"],
                expected_min_rise_pct=info["expected_min_rise_pct"],
                expected_min_eff_pct_per_s=info["expected_min_eff_pct_per_s"],
                ref_eff_pct_per_s=ref_eff,
                source=info["source"],
                needs_cloud_web_search=False,
                calibrated_samples=len(effs),
                notes=info.get("notes", ""),
            )

        if prior is None:
            prior = BotanicalPrior(
                plant_id=self.device_code,
                species=species,
                optimal_moisture_low=30.0,
                optimal_moisture_high=38.0,
                ref_eff_pct_per_s=ref_eff,
                source="unknown_species_fallback",
                needs_cloud_web_search=True,
                calibrated_samples=len(effs),
                notes=f"未知品种 '{species}'，建议云端联网检索该品种养护先验。",
            )

        self._prior_cache[sp_key] = prior
        return prior

    # --- Hand 3: Bounded Policy Action & Inspection Ticket ---
    def adjust_care_policy(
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
    ) -> dict[str, Any]:
        return self.policy_manager.apply_cloud_override(
            target_moisture_low=target_moisture_low,
            target_moisture_high=target_moisture_high,
            obs_window_min=obs_window_min,
            watering_mode=watering_mode,
            ttl_hours=ttl_hours,
            now_iso=now_iso,
            reason=reason,
            evidence_ids=evidence_ids,
        )

    def create_inspection_ticket(
        self,
        *,
        now_iso: str,
        hypotheses: list[str],
        checklist: list[str],
        evidence_summary: dict[str, Any],
    ) -> InspectionTicket:
        tid = f"TKT-{self.device_code}-{len(self.tickets) + 1:04d}"
        ticket = InspectionTicket(
            ticket_id=tid,
            device_code=self.device_code,
            created_at=now_iso,
            hypotheses=hypotheses,
            checklist=checklist,
            evidence_summary=evidence_summary,
        )
        self.tickets.append(ticket)
        return ticket

    # --- Hand 4: Cloud -> Edge Verified Case Feedback ---
    def commit_verified_case(
        self,
        *,
        case_id: str,
        timestamp: str,
        verdict: RulerVerdict,
        quality_gate_passed: bool,
        summary: dict[str, Any],
    ) -> dict[str, Any]:
        return self.archive.ingest(
            case_id=case_id,
            plant_id=self.device_code,
            timestamp=timestamp,
            verdict=verdict,
            quality_gate_passed=quality_gate_passed,
            summary=summary,
        )
