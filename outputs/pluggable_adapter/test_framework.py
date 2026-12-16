"""
Unit & Integration Tests for Pluggable Continual Adapter Framework (2.0.0).
"""
from __future__ import annotations

from pathlib import Path

from archive_incubator import NewProblemArchive
from cloud_tools import CloudToolbox
from policy_config import UnifiedPolicyManager
from registry import PluginRecord, PluginRegistry
from rulers import (
    BotanicalPrior,
    BotanicalPriorRuler,
    HumanReceipt,
    RootCauseReceiptRuler,
    SoilVisionCostRuler,
    VisionV1Record,
)
from shadow_gate import ShadowGateV2
from versioning import SemVer, format_artifact_name

ROOT = Path(__file__).resolve().parent


def test_semver_decoupled_from_data() -> None:
    v = SemVer.parse("2.0.0")
    assert str(v.bump("data_only")) == "2.0.0"
    assert str(v.bump("patch")) == "2.0.1"
    assert str(v.bump("minor")) == "2.1.0"
    assert str(v.bump("major")) == "3.0.0"
    assert format_artifact_name("soil3", "weak_response_check", v, "20261215") == (
        "soil3_weak_response_check_2.0.0_20261215.gguf"
    )
    print("[PASS] 1. Strict x.y.z versioning decoupled from data_YYYYMMDD")


def test_real_vision_v1_rulers() -> None:
    prior = BotanicalPrior("soil3", "rose", optimal_moisture_low=32.0, optimal_moisture_high=45.0)
    r1 = BotanicalPriorRuler()
    r2 = SoilVisionCostRuler()
    r3 = RootCauseReceiptRuler()

    assert r1.evaluate(prior, pre_moisture=33.0, dose_seconds=8.0, actual_rise_30m=0.5, predicted_weak_anomaly=True).cost == 0.0

    # Real vision.v1 conflict: moist soil (35%) + wilting=True -> high cost if action='water'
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
    assert v_conflict.needs_hard_case_capture and v_conflict.suggested_problem_cluster == "soil_vision_conflict_or_probe_drift"
    assert v_conflict.cost >= 3.0

    # Slightly low soil (31%) + visually healthy -> gentle wait penalty
    vis_ok = VisionV1Record.from_json({
        "device_code": "soil3",
        "plant_zone": {"label": "rose"},
        "confidence": 0.9,
        "image_quality": "good",
        "target_detected": True,
        "overall_visual_state": "healthy",
        "wilting": False,
    })
    v_ok = r2.evaluate(prior, soil_moisture=31.0, vision=vis_ok, action_proposed="wait")
    assert v_ok.cost <= 0.2 and not v_ok.needs_hard_case_capture

    # Ruler 3 receipt
    v_rc = r3.evaluate(["probe_drift", "pump_clog"], HumanReceipt("probe_drift", True))
    assert v_rc.score == 1.0
    print("[PASS] 2. Three Rulers aligned with real vision.v1 JSON")


def test_unified_policy_and_cloud_hands() -> None:
    mgr = UnifiedPolicyManager("soil3")
    arch_p = ROOT / "_tmp_test_archive.json"
    if arch_p.exists():
        arch_p.unlink()
    arch = NewProblemArchive(arch_p, incubation_threshold=2)
    tb = CloudToolbox(device_code="soil3", soil_events=[], vision_records=[], policy_manager=mgr, archive=arch)

    # Outside safe corridor -> rejected by Phase3
    bad = tb.adjust_care_policy(target_moisture_low=15.0, ttl_hours=24, now_iso="2026-12-15T10:00:00Z", reason="bad", evidence_ids=[])
    assert not bad["accepted"]

    # Inside safe corridor -> accepted, then auto-rollbacks after TTL
    ok = tb.adjust_care_policy(target_moisture_low=35.0, ttl_hours=24, now_iso="2026-12-15T10:00:00Z", reason="rose_droop", evidence_ids=["img1"])
    assert ok["accepted"]
    assert mgr.resolve("2026-12-15T12:00:00Z")["effective_source"] == "cloud_override"
    assert mgr.resolve("2026-12-16T11:00:00Z")["effective_source"] == "local_default"
    if arch_p.exists():
        arch_p.unlink()
    print("[PASS] 3. Unified Policy Config + Cloud 4-Hands + Corridor/TTL Rollback")


def test_registry_isolation_and_shadow_gate_v2() -> None:
    reg_p = ROOT / "_tmp_test_registry.json"
    if reg_p.exists():
        reg_p.unlink()
    reg = PluginRegistry(reg_p)
    # Unpassed gate refused activation
    try:
        reg.register(
            PluginRecord("soil3", "weak_response_check", "2.0.0", "20261215", "a.gguf", "blk31_4mod_r8", 335872, False, False),
            set_active=True,
        )
        raise AssertionError("Should refuse activation when shadow_gate_passed=False")
    except PermissionError:
        pass

    reg.register(
        PluginRecord("soil3", "weak_response_check", "2.0.0", "20261215", "a.gguf", "blk31_4mod_r8", 335872, True, True),
        set_active=True,
    )
    assert reg.route("soil4", "weak_response_check")["mode"] == "cold_start_shadow_transfer"

    gate = ShadowGateV2()
    rep = gate.evaluate(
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
    assert rep.passed
    if reg_p.exists():
        reg_p.unlink()
    print("[PASS] 4. Registry Per-Plant Isolation & 4-Dim Shadow Gate v2")


if __name__ == "__main__":
    test_semver_decoupled_from_data()
    test_real_vision_v1_rulers()
    test_unified_policy_and_cloud_hands()
    test_registry_isolation_and_shadow_gate_v2()
    print("\nALL 2.0.0 FRAMEWORK TESTS PASSED.")
