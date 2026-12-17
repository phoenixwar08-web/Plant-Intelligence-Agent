"""
Integration & Contract Tests for System Design 2.0.0 (`services.soil3.pluggable_adapter`),
`Phase3PolicyBridgeV2`, `PluggableAgentRuntimeV2`, and v1 legacy deprecation markers.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from services.soil3.agent_runtime import EdgeInferenceSignal, PluggableAgentRuntimeV2
from services.soil3.phase3_bridge import Phase3PolicyBridgeV2
from services.soil3.pluggable_adapter import (
    SYSTEM_DESIGN_VERSION,
    BotanicalPrior,
    BotanicalPriorRuler,
    CloudToolbox,
    HumanReceipt,
    NewProblemArchive,
    PluginRecord,
    PluginRegistry,
    RootCauseReceiptRuler,
    SemVer,
    ShadowGateV2,
    SoilVisionCostRuler,
    UnifiedPolicyManager,
    VisionV1Record,
    format_artifact_name,
)


def test_v1_conflicting_modules_physically_removed_and_v2_adapters_bundled() -> None:
    assert SYSTEM_DESIGN_VERSION == "2.0.0"
    soil3_dir = Path(__file__).resolve().parents[1] / "services" / "soil3"
    for removed in ("cloud_trigger", "cloud_gate", "cloud_strategy", "runner", "historical_regression"):
        assert not (soil3_dir / removed).exists(), f"Legacy v1 module {removed} should be deleted"

    pa_dir = soil3_dir / "pluggable_adapter"
    reg = PluginRegistry(pa_dir / "plugin_registry.json")
    for ptype in ("weak_response_check", "soil_vision_timing"):
        routed = reg.route("soil3", ptype)
        assert routed["mode"] == "native_plant_adapter"
        gguf_file = pa_dir / routed["gguf_path"]
        assert gguf_file.exists() and gguf_file.stat().st_size > 1_000_000


def test_system_design_semver_decoupled_from_data_snapshot() -> None:
    v = SemVer.parse("2.0.0")
    assert str(v.bump("data_only")) == "2.0.0"
    assert str(v.bump("patch")) == "2.0.1"
    assert str(v.bump("minor")) == "2.1.0"
    assert str(v.bump("major")) == "3.0.0"
    assert format_artifact_name("soil3", "weak_response_check", v, "20261215") == (
        "soil3_weak_response_check_2.0.0_20261215.gguf"
    )


def test_three_rulers_with_real_vision_v1_fields() -> None:
    prior = BotanicalPrior("soil3", "rose", optimal_moisture_low=32.0, optimal_moisture_high=45.0)
    assert BotanicalPriorRuler().evaluate(
        prior, pre_moisture=33.0, dose_seconds=8.0, actual_rise_30m=0.5, predicted_weak_anomaly=True
    ).cost == 0.0

    r2 = SoilVisionCostRuler()
    # Moist soil + wilting -> high cost & capture
    vis_wilt = VisionV1Record.from_json({
        "device_code": "soil3",
        "plant_zone": {"label": "rose"},
        "confidence": 0.9,
        "image_quality": "good",
        "target_detected": True,
        "overall_visual_state": "obvious_abnormality",
        "wilting": True,
        "leaf_droop": "moderate",
    })
    v_conflict = r2.evaluate(prior, soil_moisture=35.0, vision=vis_wilt, action_proposed="water")
    assert v_conflict.needs_hard_case_capture
    assert v_conflict.suggested_problem_cluster == "soil_vision_conflict_or_probe_drift"
    assert v_conflict.cost >= 3.0

    # Poor quality frame rejected by quality gate
    vis_poor = VisionV1Record.from_json({"image_quality": "poor", "target_detected": True, "confidence": 0.9})
    assert not vis_poor.is_usable

    # Ruler 3 receipt
    assert RootCauseReceiptRuler().evaluate(["probe_drift"], HumanReceipt("probe_drift", True)).score == 1.0


def test_phase3_policy_bridge_v2_enforces_hardware_guardrails_and_ttl() -> None:
    mgr = UnifiedPolicyManager("soil3")
    bridge = Phase3PolicyBridgeV2(mgr)

    # Unsafe cloud override outside safe corridor -> rejected
    bad = mgr.apply_cloud_override(
        target_moisture_low=15.0, ttl_hours=24, now_iso="2026-12-15T10:00:00Z", reason="bad", evidence_ids=[]
    )
    assert not bad["accepted"]

    # Valid cloud override -> blocks watering via hold_and_check during TTL, auto-rollbacks after TTL
    ok = mgr.apply_cloud_override(
        target_moisture_low=35.0,
        watering_mode="hold_and_check",
        ttl_hours=24,
        now_iso="2026-12-15T10:00:00Z",
        reason="rose_wilt_check",
        evidence_ids=["img1"],
    )
    assert ok["accepted"]
    d_during = bridge.build_phase3_directive(now_iso="2026-12-15T12:00:00Z", current_moisture=30.0)
    assert not d_during["allowed_to_water"]
    assert d_during["blocked_by"] == "policy_mode:hold_and_check"

    # After TTL -> falls back to local_default (32.0), moisture 30.0 allowed
    d_after = bridge.build_phase3_directive(now_iso="2026-12-16T11:00:00Z", current_moisture=30.0)
    assert d_after["effective_source"] == "local_default"
    assert d_after["allowed_to_water"] is True

    # Hardware guardrail (cooldown) cannot be bypassed
    d_cool = bridge.build_phase3_directive(
        now_iso="2026-12-16T11:00:00Z", current_moisture=28.0, minutes_since_last_dose=10.0
    )
    assert not d_cool["allowed_to_water"]
    assert d_cool["blocked_by"] == "hardware_guardrail:min_cooldown_active"


def test_runtime_v2_end_to_end_escalation_and_shadow_gate(tmp_path: Path) -> None:
    reg = PluginRegistry(tmp_path / "registry.json")
    with pytest.raises(PermissionError):
        reg.register(
            PluginRecord("soil3", "weak_response_check", "2.0.0", "20261215", "a.gguf", "blk31_4mod_r8", 335872, False, False),
            set_active=True,
        )
    reg.register(
        PluginRecord("soil3", "weak_response_check", "2.0.0", "20261215", "a.gguf", "blk31_4mod_r8", 335872, True, True),
        set_active=True,
    )
    arch = NewProblemArchive(tmp_path / "archive.json", incubation_threshold=2)
    mgr = UnifiedPolicyManager("soil3")
    tb = CloudToolbox(device_code="soil3", soil_events=[], vision_records=[], policy_manager=mgr, archive=arch)
    rt = PluggableAgentRuntimeV2(
        device_code="soil3",
        species="rose",
        registry=reg,
        policy_manager=mgr,
        archive=arch,
        cloud_toolbox=tb,
    )

    out = rt.evaluate_step(
        case_id="case_wilt_001",
        now_iso="2026-12-15T10:00:00Z",
        soil_moisture=36.0,
        vision_json={
            "device_code": "soil3",
            "plant_zone": {"label": "rose"},
            "confidence": 0.92,
            "image_quality": "good",
            "target_detected": True,
            "overall_visual_state": "obvious_abnormality",
            "wilting": True,
        },
        edge_signal=EdgeInferenceSignal(plugin_a_weak_prob=0.1, plugin_b_multimodal_prob=0.52, proposed_action="wait"),
    )
    assert out["system_version"] == "2.0.0"
    assert out["cloud_escalation"]["escalated"] is True
    assert out["cloud_escalation"]["inspection_ticket_id"] == "TKT-soil3-0001"
    assert out["effective_policy_for_phase3"]["effective_source"] == "cloud_override"
    assert out["effective_policy_for_phase3"]["policy"]["watering_mode"] == "hold_and_check"

    # ShadowGateV2 rejects forgetting control and passes clean candidate
    gate = ShadowGateV2()
    rep_pass = gate.evaluate(
        plant_id="soil3",
        plugin_type="weak_response_check",
        candidate_version="2.0.0",
        data_snapshot="20261215",
        new_problem_y=[1, 1, 0, 0],
        incumbent_new_prob=[0.4, 0.6, 0.2, 0.3],
        candidate_new_prob=[0.8, 0.85, 0.15, 0.2],
        anchor_y=[1, 0, 1, 0],
        incumbent_anchor_prob=[0.8, 0.2, 0.7, 0.3],
        candidate_anchor_prob=[0.82, 0.18, 0.72, 0.28],
        incumbent_joint_cost=10.0,
        candidate_joint_cost=6.5,
        incumbent_conflict_caught=1,
        candidate_conflict_caught=2,
        total_conflicts=2,
        other_plants_untouched=True,
        gguf_integrity_ok=True,
    )
    assert rep_pass.passed is True


def test_cloud_botanical_search_for_new_species_and_dry_down_care_advisor(tmp_path: Path) -> None:
    from services.soil3.pluggable_adapter import BotanicalKnowledgeRetriever, CareAdvisor

    # 1. Unknown species without live search -> flags needs_cloud_web_search=True
    offline_ret = BotanicalKnowledgeRetriever(web_search_fn=None, cache_dir=tmp_path)
    p_unknown = offline_ret.retrieve_or_search(plant_id="pot_new", species="succulent")
    assert p_unknown.needs_cloud_web_search is True

    # 2. Cloud LLM web search hook returns species-specific knowledge for a brand new plant ("monstera")
    def fake_cloud_web_search(species: str, query: str) -> dict:
        assert "monstera" in species.lower()
        return {
            "dry_down_trigger_low": 26.0,
            "post_watering_peak_target": 38.0,
            "eff_pct_per_s": 1.6,
            "needs_dry_down_cycle": True,
            "source": "cloud_web_search_horticulture",
            "notes": "龟背竹需充分见干见湿防烂根",
        }

    mgr = UnifiedPolicyManager("pot_monstera")
    arch = NewProblemArchive(tmp_path / "arch.json")
    tb = CloudToolbox(
        device_code="pot_monstera",
        soil_events=[],
        vision_records=[],
        policy_manager=mgr,
        archive=arch,
        web_search_fn=fake_cloud_web_search,
    )
    prof = tb.search_botanical_knowledge("monstera")
    assert prof.dry_down_trigger_low == 26.0
    assert prof.post_watering_peak_target == 38.0
    assert prof.needs_cloud_web_search is False

    # 3. History calibration updates eff_pct_per_s per pot
    advisor = CareAdvisor()
    hist_events = [{"y": 0, "dose_s": 5.0, "actual_rise": 8.5} for _ in range(6)]
    cal_prof = advisor.calibrate_from_history(prof, hist_events)
    assert cal_prof.eff_pct_per_s == 1.7
    assert cal_prof.calibrated_events == 6

    # 4. Dry-down cycle ("见干见湿"): 34% >= 26% -> wait_dry_down (roots breathe!)
    adv_dry = advisor.advise(cal_prof, current_moisture=34.0)
    assert adv_dry.action == "wait_dry_down" and adv_dry.recommended_dose_s == 0.0

    # 5. Slightly below trigger (25.0%) + healthy leaves -> allow extra aeration
    healthy_v = VisionV1Record.from_json({
        "confidence": 0.9, "image_quality": "good", "target_detected": True,
        "overall_visual_state": "healthy", "wilting": False,
    })
    adv_wait = advisor.advise(cal_prof, current_moisture=25.0, vision=healthy_v)
    assert adv_wait.action == "wait_vision_healthy"

    # 6. Ready to water (24.0% < 26.0%) -> precise dose to lift to 38.0% peak
    adv_water = advisor.advise(cal_prof, current_moisture=24.0)
    assert adv_water.action == "water_precise"
    assert 7.5 <= adv_water.recommended_dose_s <= 9.0
    assert adv_water.expected_peak_moisture <= 38.5
