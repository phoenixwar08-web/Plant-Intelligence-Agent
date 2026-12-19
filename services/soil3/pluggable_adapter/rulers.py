"""
The Three Rulers Evaluation System (2.0.0) — aligned with real `vision.v1` JSON records.

Ruler 1: BotanicalPriorRuler   — Objective physical moisture rise vs botanical prior + per-plant calibration.
Ruler 2: SoilVisionCostRuler   — Soil sensor + real `vision.v1` JSON multimodal joint cost & conflict detector.
Ruler 3: RootCauseReceiptRuler — Field human inspection / cloud multi-day review receipt.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass
class BotanicalPrior:
    """Ruler 1 Cold-Start Prior & soft factual reference for LLM/adapters (never a rigid rule tree)."""
    plant_id: str
    species: str
    optimal_moisture_low: float
    optimal_moisture_high: float
    expected_min_rise_pct: float = 2.0
    expected_min_eff_pct_per_s: float = 0.25
    ref_eff_pct_per_s: float | None = None
    source: str = "botanical_literature_prior"
    needs_cloud_web_search: bool = False
    calibrated_samples: int = 0
    notes: str = ""


@dataclass
class VisionV1Record:
    """
    Read-only consumer of the real upstream `vision.v1` JSON produced at
    `/root/water/data/<device>/vision/records/YYYY-MM-DD/<image_id>.json`.
    """
    schema_version: str = "vision.v1"
    device_code: str = ""
    captured_at: str = ""
    image_id: str = ""
    plant_label: str = "unknown"
    confidence: float = 0.0
    image_quality: str = "unknown"          # good / poor / unusable
    target_detected: bool = False
    occlusion: str = "none"                 # none / mild / severe
    overall_visual_state: str = "unavailable"  # healthy / normal / mild_abnormality / obvious_abnormality / unavailable
    change_vs_previous: str = "unknown"     # unknown / stable / improved / worsened
    wilting: bool = False
    leaf_droop: str = "none"                # none / mild / moderate / severe
    leaf_curl: str = "none"
    yellowing: str = "none"
    browning: str = "none"
    spots_or_lesions: str = "none"
    leaf_loss: str = "none"
    visible_damage: str = "none"

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "VisionV1Record":
        pz = data.get("plant_zone") or {}
        return cls(
            schema_version=str(data.get("schema_version") or "vision.v1"),
            device_code=str(data.get("device_code") or ""),
            captured_at=str(data.get("captured_at") or data.get("analyzed_at") or ""),
            image_id=str(data.get("image_id") or ""),
            plant_label=str(pz.get("label") or "unknown"),
            confidence=float(data.get("confidence") or 0.0),
            image_quality=str(data.get("image_quality") or "unknown"),
            target_detected=bool(data.get("target_detected") is True),
            occlusion=str(data.get("occlusion") or "none"),
            overall_visual_state=str(data.get("overall_visual_state") or "unavailable"),
            change_vs_previous=str(data.get("change_vs_previous") or "unknown"),
            wilting=bool(data.get("wilting") is True),
            leaf_droop=str(data.get("leaf_droop") or "none"),
            leaf_curl=str(data.get("leaf_curl") or "none"),
            yellowing=str(data.get("yellowing") or "none"),
            browning=str(data.get("browning") or "none"),
            spots_or_lesions=str(data.get("spots_or_lesions") or "none"),
            leaf_loss=str(data.get("leaf_loss") or "none"),
            visible_damage=str(data.get("visible_damage") or "none"),
        )

    @property
    def is_usable(self) -> bool:
        """Quality gate: reject unusable/poor/occluded/unavailable frames before judging."""
        if not self.target_detected:
            return False
        if self.image_quality in ("poor", "unusable", "unknown"):
            return False
        if self.overall_visual_state == "unavailable":
            return False
        if self.confidence < 0.6:
            return False
        return True

    @property
    def severity_score(self) -> int:
        """
        0 = healthy/normal
        1 = mild_abnormality (baseline minor wear)
        2 = moderate symptom (moderate yellowing/browning/droop/curl) or worsened trend
        3 = severe/obvious_abnormality or active wilting
        """
        if not self.is_usable:
            return 0
        if self.wilting or self.overall_visual_state == "obvious_abnormality":
            return 3
        mod_fields = (
            self.leaf_droop,
            self.leaf_curl,
            self.yellowing,
            self.browning,
            self.spots_or_lesions,
            self.leaf_loss,
        )
        if any(v in ("moderate", "severe") for v in mod_fields) or self.change_vs_previous == "worsened":
            return 2
        if self.overall_visual_state == "mild_abnormality":
            return 1
        return 0

    @property
    def has_foliar_stress(self) -> bool:
        """Leaf yellowing / browning / spots reaching moderate or severe level (often overwatering/root/disease)."""
        return any(
            v in ("moderate", "severe")
            for v in (self.yellowing, self.browning, self.spots_or_lesions)
        )

    @property
    def has_water_stress_sign(self) -> bool:
        """Active wilting or moderate/severe droop/curl."""
        return self.wilting or self.leaf_droop in ("moderate", "severe") or self.leaf_curl in ("moderate", "severe")


@dataclass
class HumanReceipt:
    """Ruler 3 Field Inspection or Cloud Multi-Day Review Receipt."""
    confirmed_root_cause: str
    inspection_was_useful: bool
    reviewer: Literal["human_field", "cloud_multiday"] = "human_field"
    notes: str = ""


@dataclass
class RulerVerdict:
    ruler_name: str
    score: float
    cost: float
    flags: list[str] = field(default_factory=list)
    needs_hard_case_capture: bool = False
    suggested_problem_cluster: str | None = None


class BotanicalPriorRuler:
    """Ruler 1: Objective physical outcome vs botanical prior + per-plant calibration."""

    def evaluate(
        self,
        prior: BotanicalPrior,
        *,
        pre_moisture: float,
        dose_seconds: float,
        actual_rise_30m: float,
        predicted_weak_anomaly: bool,
    ) -> RulerVerdict:
        eff = actual_rise_30m / max(dose_seconds, 0.1)
        is_weak = (actual_rise_30m < prior.expected_min_rise_pct) or (
            dose_seconds >= 3.0 and eff < prior.expected_min_eff_pct_per_s
        )
        flags: list[str] = []
        if pre_moisture > prior.optimal_moisture_high:
            flags.append("above_botanical_upper_bound")

        if predicted_weak_anomaly == is_weak:
            return RulerVerdict("ruler_1_physical_prior", score=1.0, cost=0.0, flags=flags)

        if is_weak and not predicted_weak_anomaly:
            flags.append("missed_physical_weak_response")
            return RulerVerdict(
                "ruler_1_physical_prior",
                score=0.0,
                cost=2.0,
                flags=flags,
                needs_hard_case_capture=True,
                suggested_problem_cluster="weak_response_check",
            )
        flags.append("false_weak_alarm")
        return RulerVerdict(
            "ruler_1_physical_prior",
            score=0.0,
            cost=1.0,
            flags=flags,
            needs_hard_case_capture=True,
            suggested_problem_cluster="weak_response_check",
        )


class SoilVisionCostRuler:
    """
    Ruler 2: Soil + Real `vision.v1` Multimodal Joint Cost Ruler.
    Detects real cross-modal anomalies that soil-only metrics miss:
      1. `soil_vision_conflict_or_probe_drift`: soil >= optimal_low, yet wilting / obvious_abnormality / moderate droop.
      2. `chronic_foliar_stress_under_normal_soil`: moderate yellowing/browning/lesions despite normal/high soil moisture (root rot / overwatering / nutrient / pest).
      3. `vision_target_mismatch`: upstream vision mislabeled the plant zone (e.g. rose -> spider plant).
      4. `threshold_too_low_for_plant`: soil just above human-guessed low threshold, yet vision worsened / water-stressed.
    """

    def evaluate(
        self,
        prior: BotanicalPrior,
        *,
        soil_moisture: float,
        vision: VisionV1Record | None,
        action_proposed: Literal["wait", "water", "check", "water_and_check"],
    ) -> RulerVerdict:
        flags: list[str] = []
        cost = 0.0
        capture = False
        cluster: str | None = None

        soil_low = soil_moisture < prior.optimal_moisture_low
        soil_high = soil_moisture > prior.optimal_moisture_high

        if vision is None or not vision.is_usable:
            flags.append("vision_unavailable_or_low_quality")
            if soil_high and action_proposed in ("water", "water_and_check"):
                cost += 1.5
                flags.append("watered_above_upper_bound")
            return RulerVerdict(
                "ruler_2_soil_vision_cost",
                score=max(0.0, 1.0 - cost / 3.0),
                cost=round(cost, 3),
                flags=flags,
            )

        # Check 0: Plant-zone mismatch (upstream vision drift)
        if prior.species and vision.plant_label not in ("unknown", prior.species):
            flags.append(f"vision_label_mismatch:{vision.plant_label}!=expected:{prior.species}")
            return RulerVerdict(
                "ruler_2_soil_vision_cost",
                score=0.8,
                cost=0.2,
                flags=flags,
                needs_hard_case_capture=False,
                suggested_problem_cluster="vision_zone_mismatch",
            )

        # Case 1: Soil looks moist/normal, yet active wilting or obvious visual abnormality!
        if (not soil_low) and (vision.has_water_stress_sign or vision.overall_visual_state == "obvious_abnormality"):
            flags.append("soil_vision_conflict_stress_despite_moist_soil")
            capture = True
            cluster = "soil_vision_conflict_or_probe_drift"
            if action_proposed in ("wait", "water"):
                cost += 3.0 if vision.wilting or vision.overall_visual_state == "obvious_abnormality" else 2.0
                flags.append("failed_to_trigger_check_on_multimodal_conflict")
            else:
                cost += 0.2
                flags.append("caught_multimodal_conflict")

        # Case 2: Chronic foliar stress (moderate yellowing/browning) under normal/high soil moisture
        elif (not soil_low) and vision.has_foliar_stress:
            flags.append("foliar_yellowing_browning_under_adequate_soil")
            capture = True
            cluster = "chronic_foliar_stress_or_root_issue"
            if action_proposed == "water":
                cost += 2.5
                flags.append("watered_during_foliar_stress_high_risk")
            elif action_proposed == "wait":
                cost += 1.2
                flags.append("ignored_moderate_foliar_stress")
            else:
                cost += 0.1
                flags.append("flagged_foliar_stress_for_review")

        # Case 3: Visual state actively worsened vs previous frame
        elif vision.change_vs_previous == "worsened":
            flags.append("visual_state_worsened_vs_previous")
            capture = True
            cluster = "visual_deterioration_alert"
            if action_proposed == "wait":
                cost += 1.8
                flags.append("missed_visual_deterioration")

        # Case 4: Soil slightly low, but plant visually healthy/normal (no wilting, no droop) -> avoid harsh penalty!
        elif soil_low and vision.overall_visual_state in ("healthy", "normal") and not vision.has_water_stress_sign:
            flags.append("soil_low_but_visually_healthy")
            if action_proposed == "wait":
                cost += 0.15
                flags.append("tolerant_wait_supported_by_vision")

        # Case 5: Soil above upper bound & still watering
        if soil_high and action_proposed in ("water", "water_and_check"):
            flags.append("overwatering_risk_above_botanical_high")
            cost += 2.0 if vision.has_foliar_stress else 1.5
            capture = True
            cluster = cluster or "overwatering_timing_policy"

        score = max(0.0, 1.0 - cost / 3.0)
        return RulerVerdict(
            "ruler_2_soil_vision_cost",
            score=round(score, 4),
            cost=round(cost, 3),
            flags=flags,
            needs_hard_case_capture=capture,
            suggested_problem_cluster=cluster,
        )


class RootCauseReceiptRuler:
    """Ruler 3: Human Field Inspection / Cloud Multi-Day Review Receipt."""

    def evaluate(self, predicted_hypotheses: list[str], receipt: HumanReceipt) -> RulerVerdict:
        hit = receipt.confirmed_root_cause in predicted_hypotheses
        flags: list[str] = []
        if hit and receipt.inspection_was_useful:
            return RulerVerdict("ruler_3_root_cause_receipt", score=1.0, cost=0.0, flags=["root_cause_hit"])
        if hit and not receipt.inspection_was_useful:
            return RulerVerdict("ruler_3_root_cause_receipt", score=0.6, cost=0.4, flags=["hit_but_low_utility"])
        flags.append(f"missed_root_cause:{receipt.confirmed_root_cause}")
        return RulerVerdict(
            "ruler_3_root_cause_receipt",
            score=0.0,
            cost=2.0,
            flags=flags,
            needs_hard_case_capture=True,
            suggested_problem_cluster=f"root_cause_{receipt.confirmed_root_cause}",
        )
