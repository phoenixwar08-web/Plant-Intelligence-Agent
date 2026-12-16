"""
Pluggable Agent Runtime v2 (System Design 2.0.0).

Replaces the legacy v1 `cloud_trigger -> cloud_gate -> cloud_strategy` pipeline with:
  1. Edge-first frozen-backbone routing via `PluginRegistry` (per-plant isolated .gguf adapters).
  2. Read-only consumption of upstream soil state + real `vision.v1` JSON via Three Rulers.
  3. Escalation to Cloud 4-Hands (`CloudToolbox`) ONLY on gray-zone uncertainty, multimodal
     soil-vs-vision conflicts, or unresolved new problems.
  4. Single unified policy output (`UnifiedPolicyManager`) consumed by `Phase3` as the sole
     actuator authority (hardware guardrails immutable).
  5. Automatic ingestion of unresolved/verified cases into `NewProblemArchive` for
     auto-incubation and `ShadowGateV2` gated evolution.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal

from .archive_incubator import NewProblemArchive
from .cloud_tools import CloudToolbox
from .policy_config import UnifiedPolicyManager
from .registry import PluginRegistry
from .rulers import BotanicalPrior, SoilVisionCostRuler, VisionV1Record


@dataclass
class EdgeInferenceSignal:
    """Output produced by local frozen Qwen3.5-4B + active pluggable adapter(s)."""
    plugin_a_weak_prob: float | None = None
    plugin_b_multimodal_prob: float | None = None
    proposed_action: Literal["wait", "water", "check", "water_and_check"] = "wait"


class PluggableAgentRuntimeV2:
    """Primary 2.0.0 edge-cloud decision orchestrator."""

    SYSTEM_VERSION = "2.0.0"

    def __init__(
        self,
        *,
        device_code: str,
        species: str,
        registry: PluginRegistry,
        policy_manager: UnifiedPolicyManager,
        archive: NewProblemArchive,
        cloud_toolbox: CloudToolbox,
        gray_zone: tuple[float, float] = (0.35, 0.65),
    ):
        self.device_code = device_code
        self.species = species
        self.registry = registry
        self.policy_manager = policy_manager
        self.archive = archive
        self.cloud_toolbox = cloud_toolbox
        self.gray_zone = gray_zone
        self.soil_vision_ruler = SoilVisionCostRuler()

    def _in_gray_zone(self, prob: float | None) -> bool:
        if prob is None:
            return False
        return self.gray_zone[0] <= prob <= self.gray_zone[1]

    def evaluate_step(
        self,
        *,
        case_id: str,
        now_iso: str,
        soil_moisture: float,
        vision_json: dict[str, Any] | None,
        edge_signal: EdgeInferenceSignal,
    ) -> dict[str, Any]:
        """
        Execute one 2.0.0 decision step:
          - Route active local plugins for (device_code, plugin_type).
          - Evaluate Soil + real vision.v1 via Ruler 2.
          - Decide whether edge handles locally or escalates to Cloud 4-Hands.
          - Resolve effective policy via UnifiedPolicyManager for Phase3.
        """
        route_a = self.registry.route(self.device_code, "weak_response_check")
        route_b = self.registry.route(self.device_code, "soil_vision_timing")
        prior: BotanicalPrior = self.cloud_toolbox.lookup_botanical_prior(self.species)
        vision_rec = VisionV1Record.from_json(vision_json) if vision_json is not None else None

        verdict_r2 = self.soil_vision_ruler.evaluate(
            prior,
            soil_moisture=soil_moisture,
            vision=vision_rec,
            action_proposed=edge_signal.proposed_action,
        )

        escalation_reasons: list[str] = []
        if self._in_gray_zone(edge_signal.plugin_a_weak_prob):
            escalation_reasons.append("plugin_a_gray_zone")
        if self._in_gray_zone(edge_signal.plugin_b_multimodal_prob):
            escalation_reasons.append("plugin_b_gray_zone")
        if verdict_r2.needs_hard_case_capture:
            escalation_reasons.append(f"ruler2_conflict:{verdict_r2.suggested_problem_cluster}")

        cloud_result: dict[str, Any] | None = None
        archive_result: dict[str, Any] | None = None

        if escalation_reasons:
            # Escalate to Cloud 4-Hands: query -> deterministic calc -> bounded action -> archive feedback
            soil_hist = self.cloud_toolbox.query_soil_and_watering_history(now_iso, hours=72)
            vis_hist = self.cloud_toolbox.query_vision_history(now_iso, days=7)
            override_res = None
            ticket_id = None
            if verdict_r2.suggested_problem_cluster in (
                "soil_vision_conflict_or_probe_drift",
                "chronic_foliar_stress_or_root_issue",
            ):
                override_res = self.cloud_toolbox.adjust_care_policy(
                    target_moisture_low=max(
                        self.policy_manager.guardrails.corridor_target_low_min,
                        min(prior.optimal_moisture_low, self.policy_manager.guardrails.corridor_target_low_max),
                    ),
                    watering_mode="hold_and_check",
                    ttl_hours=48,
                    now_iso=now_iso,
                    reason=f"v2_cloud_escalation:{verdict_r2.suggested_problem_cluster}",
                    evidence_ids=[case_id],
                )
                ticket = self.cloud_toolbox.create_inspection_ticket(
                    now_iso=now_iso,
                    hypotheses=[verdict_r2.suggested_problem_cluster or "multimodal_anomaly"],
                    checklist=["核对土壤实际湿度与探头读数", "检查叶片萎蔫/黄褐原因与盆底排水"],
                    evidence_summary={"soil_72h": soil_hist["event_count"], "vision_7d": vis_hist["usable_frames"]},
                )
                ticket_id = ticket.ticket_id

            if verdict_r2.needs_hard_case_capture:
                archive_result = self.cloud_toolbox.commit_verified_case(
                    case_id=case_id,
                    timestamp=now_iso,
                    verdict=verdict_r2,
                    quality_gate_passed=(vision_rec.is_usable if vision_rec is not None else True),
                    summary={
                        "soil_moisture": soil_moisture,
                        "edge_signal": asdict(edge_signal),
                        "escalation_reasons": escalation_reasons,
                    },
                )

            cloud_result = {
                "escalated": True,
                "reasons": escalation_reasons,
                "policy_override": override_res,
                "inspection_ticket_id": ticket_id,
            }

        effective_policy = self.policy_manager.resolve(now_iso)
        return {
            "system_version": self.SYSTEM_VERSION,
            "device_code": self.device_code,
            "routes": {"plugin_a": route_a, "plugin_b": route_b},
            "ruler_2_verdict": asdict(verdict_r2),
            "cloud_escalation": cloud_result or {"escalated": False, "reasons": []},
            "archive_result": archive_result,
            "effective_policy_for_phase3": effective_policy,
        }
