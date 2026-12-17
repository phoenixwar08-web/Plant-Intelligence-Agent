"""
Species-Agnostic Care Advisor & Cloud Botanical Knowledge Retriever (2.0.0).

Avoids hardcoding a single species' thresholds (like rose 31%-40%) across all plants:
  1. For any new plant species, Cloud LLM invokes `BotanicalKnowledgeRetriever` (plugging
     into online web/literature search via `web_search_fn`) to look up species-specific
     dry-down trigger, post-watering peak target, and root-rot aeration needs.
  2. Once the plant accumulates real watering + `vision.v1` history, `CareAdvisor`
     automatically calibrates its per-plant dose efficiency (`eff_pct_per_s`) and peak target.
  3. During operation, `CareAdvisor.advise()` enforces a healthy dry-down cycle
     ("见干见湿": let roots breathe down to trigger_low, then dose precisely up to peak_target)
     strictly bounded by Phase3 `HardwareGuardrails`.
"""
from __future__ import annotations

import json
import statistics
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Literal

from .policy_config import HardwareGuardrails
from .rulers import VisionV1Record

WebSearchFn = Callable[[str, str], dict[str, Any] | None]


@dataclass
class PlantCareProfile:
    plant_id: str
    species: str
    dry_down_trigger_low: float        # Let soil dry down here so roots breathe (见干)
    post_watering_peak_target: float   # Stop watering once peak reaches here (防闷根)
    eff_pct_per_s: float = 1.5         # Moisture rise (%) per pump second (calibrated per pot)
    needs_dry_down_cycle: bool = True
    source: str = "cloud_botanical_search"
    needs_cloud_web_search: bool = False
    calibrated_events: int = 0
    notes: str = ""


@dataclass
class CareAdvice:
    action: Literal["wait_dry_down", "wait_vision_healthy", "water_precise", "hold_and_check"]
    recommended_dose_s: float
    expected_peak_moisture: float
    reason: str
    profile_source: str


# Minimal offline fallback seed (only used when cloud web search is unavailable)
OFFLINE_SPECIES_SEED: dict[str, dict[str, Any]] = {
    "rose": {
        "dry_down_trigger_low": 31.5,
        "post_watering_peak_target": 40.0,
        "eff_pct_per_s": 1.70,
        "needs_dry_down_cycle": True,
        "notes": "月季喜见干见湿与透气，忌长期高于42%闷根，亦忌拖至<30%疏水。",
    },
    "spider plant": {
        "dry_down_trigger_low": 28.0,
        "post_watering_peak_target": 39.0,
        "eff_pct_per_s": 1.50,
        "needs_dry_down_cycle": True,
        "notes": "吊兰肉质根耐旱怕涝，需充分干湿交替。",
    },
}


class BotanicalKnowledgeRetriever:
    """
    Cloud LLM knowledge retrieval hand for arbitrary new plant species.
    Calls `web_search_fn(species, query)` when configured; safely validates bounds
    and persists per-plant profiles so each pot keeps its own calibrated knowledge.
    """

    def __init__(
        self,
        *,
        web_search_fn: WebSearchFn | None = None,
        cache_dir: Path | None = None,
    ):
        self.web_search_fn = web_search_fn
        self.cache_dir = cache_dir

    def _cache_path(self, plant_id: str) -> Path | None:
        if self.cache_dir is None:
            return None
        return self.cache_dir / f"{plant_id}_care_profile.json"

    def load_cached(self, plant_id: str) -> PlantCareProfile | None:
        cp = self._cache_path(plant_id)
        if cp is not None and cp.exists():
            return PlantCareProfile(**json.loads(cp.read_text(encoding="utf-8")))
        return None

    def save_profile(self, profile: PlantCareProfile) -> None:
        cp = self._cache_path(profile.plant_id)
        if cp is not None:
            cp.parent.mkdir(parents=True, exist_ok=True)
            cp.write_text(json.dumps(asdict(profile), ensure_ascii=False, indent=2), encoding="utf-8")

    def retrieve_or_search(
        self,
        *,
        plant_id: str,
        species: str,
        query: str | None = None,
        force_refresh: bool = False,
    ) -> PlantCareProfile:
        if not force_refresh:
            cached = self.load_cached(plant_id)
            if cached is not None and cached.species.lower() == species.lower().strip():
                return cached

        sp_key = species.lower().strip()
        q = query or f"{species} indoor potted soil moisture dry-down watering range root rot prevention"

        # 1. Prefer live Cloud web/literature search when available
        if self.web_search_fn is not None:
            res = self.web_search_fn(species, q)
            if isinstance(res, dict) and "dry_down_trigger_low" in res and "post_watering_peak_target" in res:
                lo = max(15.0, min(float(res["dry_down_trigger_low"]), 45.0))
                hi = max(lo + 5.0, min(float(res["post_watering_peak_target"]), 55.0))
                prof = PlantCareProfile(
                    plant_id=plant_id,
                    species=species,
                    dry_down_trigger_low=round(lo, 2),
                    post_watering_peak_target=round(hi, 2),
                    eff_pct_per_s=float(res.get("eff_pct_per_s", 1.5)),
                    needs_dry_down_cycle=bool(res.get("needs_dry_down_cycle", True)),
                    source=str(res.get("source") or "cloud_web_search"),
                    needs_cloud_web_search=False,
                    notes=str(res.get("notes") or ""),
                )
                self.save_profile(prof)
                return prof

        # 2. Offline seed fallback for known species
        if sp_key in OFFLINE_SPECIES_SEED:
            seed = OFFLINE_SPECIES_SEED[sp_key]
            prof = PlantCareProfile(
                plant_id=plant_id,
                species=species,
                dry_down_trigger_low=seed["dry_down_trigger_low"],
                post_watering_peak_target=seed["post_watering_peak_target"],
                eff_pct_per_s=seed["eff_pct_per_s"],
                needs_dry_down_cycle=seed["needs_dry_down_cycle"],
                source="offline_species_seed",
                needs_cloud_web_search=False,
                notes=seed["notes"],
            )
            self.save_profile(prof)
            return prof

        # 3. Unknown species without live web search -> conservative generic profile + flag cloud search needed
        prof = PlantCareProfile(
            plant_id=plant_id,
            species=species,
            dry_down_trigger_low=30.0,
            post_watering_peak_target=38.0,
            eff_pct_per_s=1.5,
            needs_dry_down_cycle=True,
            source="conservative_unknown_species_fallback",
            needs_cloud_web_search=True,
            notes=f"未知品种 '{species}'，建议触发云端联网检索以获取该品种专属干湿交替区间。",
        )
        return prof


class CareAdvisor:
    """
    Active dry-down & precise-dose advisor ("见干见湿 + 精准小剂量补水").
    Works for any plant profile retrieved by Cloud search and/or calibrated from history.
    """

    def calibrate_from_history(
        self,
        profile: PlantCareProfile,
        soil_events: list[dict[str, Any]],
    ) -> PlantCareProfile:
        """Calibrate per-plant `eff_pct_per_s` from normal (non-weak) historical watering events."""
        effs = [
            float(e["actual_rise"]) / float(e["dose_s"])
            for e in soil_events
            if int(e.get("y", 0)) == 0 and float(e.get("dose_s", 0.0)) > 0.5 and float(e.get("actual_rise", 0.0)) > 0.5
        ]
        if len(effs) >= 5:
            med_eff = round(statistics.median(effs), 3)
            profile = PlantCareProfile(
                plant_id=profile.plant_id,
                species=profile.species,
                dry_down_trigger_low=profile.dry_down_trigger_low,
                post_watering_peak_target=profile.post_watering_peak_target,
                eff_pct_per_s=max(0.3, min(med_eff, 5.0)),
                needs_dry_down_cycle=profile.needs_dry_down_cycle,
                source=f"{profile.source}+history_calibrated",
                needs_cloud_web_search=profile.needs_cloud_web_search,
                calibrated_events=len(effs),
                notes=profile.notes,
            )
        return profile

    def advise(
        self,
        profile: PlantCareProfile,
        *,
        current_moisture: float,
        vision: VisionV1Record | None = None,
        guardrails: HardwareGuardrails | None = None,
    ) -> CareAdvice:
        g = guardrails or HardwareGuardrails()
        usable_v = vision is not None and vision.is_usable

        # 1. Visual conflict / foliar stress under non-dry soil -> never water blindly!
        if usable_v and current_moisture >= profile.dry_down_trigger_low:
            if vision.has_water_stress_sign or vision.overall_visual_state == "obvious_abnormality" or vision.has_foliar_stress:
                return CareAdvice(
                    action="hold_and_check",
                    recommended_dose_s=0.0,
                    expected_peak_moisture=current_moisture,
                    reason="soil_not_dry_but_vision_shows_stress_prevent_root_rot",
                    profile_source=profile.source,
                )

        # 2. Dry-down aeration phase (见干透气期): still above trigger_low -> do NOT water
        if current_moisture >= profile.dry_down_trigger_low:
            return CareAdvice(
                action="wait_dry_down",
                recommended_dose_s=0.0,
                expected_peak_moisture=current_moisture,
                reason=f"in_dry_down_aeration_phase(m={current_moisture:.1f}>=trigger={profile.dry_down_trigger_low:.1f})",
                profile_source=profile.source,
            )

        # 3. Just below trigger_low (within 1.5%) AND leaves look completely healthy -> allow extra aeration
        if (
            usable_v
            and (profile.dry_down_trigger_low - current_moisture) <= 1.5
            and vision.overall_visual_state in ("healthy", "normal")
            and not vision.has_water_stress_sign
        ):
            return CareAdvice(
                action="wait_vision_healthy",
                recommended_dose_s=0.0,
                expected_peak_moisture=current_moisture,
                reason="slightly_below_trigger_but_leaves_healthy_allow_extra_aeration",
                profile_source=profile.source,
            )

        # 4. Precise dose to lift from current_moisture up to post_watering_peak_target (capped by Phase3 guardrail)
        needed_rise = max(0.0, profile.post_watering_peak_target - current_moisture)
        raw_dose = needed_rise / max(profile.eff_pct_per_s, 0.2)
        capped_dose = round(min(raw_dose, g.max_single_dose_s), 2)
        expected_peak = round(current_moisture + capped_dose * profile.eff_pct_per_s, 2)
        return CareAdvice(
            action="water_precise",
            recommended_dose_s=capped_dose,
            expected_peak_moisture=expected_peak,
            reason=f"dry_down_complete_dose_to_peak({profile.post_watering_peak_target:.1f}%)",
            profile_source=profile.source,
        )
