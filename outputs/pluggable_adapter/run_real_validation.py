"""
Real-Data End-to-End Multimodal Validation on `soil3` (rose) — Architecture 2.0.0.

Uses:
  - 641 real `vision.v1` JSON records pulled read-only from the vision host (2026-09-17 .. 2026-12-15)
  - 160 real `soil3` watering events (`outputs/adapter_v7/soil3_events.json`, 2026-06-20 .. 2026-12-13)
  - 40 real `soil3` future blind-test predictions (`outputs/adapter_v8/soil3_v8_blind_test.csv`, 2026-11-02 .. 2026-12-13)
  - GGUF v3 integrity report (`outputs/adapter_v8/gguf_integrity.json`)

Demonstrates:
  1. Real NEW problems discovered when `vision.v1` is fused with `soil3` moisture/watering history.
  2. Real New-Problem Archive clustering & auto-incubation check.
  3. Cloud 4-Hands escalation trace + Unified Policy Config (corridor safety + TTL auto-rollback).
  4. Shadow Gate v2 (4-dimensional scorecard) comparing:
     - Incumbent: `2.0.0-base` (soil-only, no EWC hard-case guidance, no vision.v1 fusion)
     - Candidate: `2.0.0` (4-module EWC guided + real `vision.v1` multimodal cost fusion)
     - Negative control: `naive_w4` (unweighted full retrain without EWC -> should be REJECTED by Shadow Gate v2!)
"""
from __future__ import annotations

import csv
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from archive_incubator import NewProblemArchive
from cloud_tools import CloudToolbox
from policy_config import UnifiedPolicyManager
from registry import PluginRecord, PluginRegistry
from rulers import BotanicalPrior, BotanicalPriorRuler, SoilVisionCostRuler, VisionV1Record
from shadow_gate import ShadowGateV2

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent.parent
VISION_PATH = ROOT / "real_data" / "soil3_vision_v1.json"
EVENTS_PATH = REPO / "outputs" / "adapter_v7" / "soil3_events.json"
BLIND_CSV = REPO / "outputs" / "adapter_v8" / "soil3_v8_blind_test.csv"
GGUF_INT_PATH = REPO / "outputs" / "adapter_v8" / "gguf_integrity.json"
REPORT_OUT = ROOT / "real_validation_report.json"


def _parse_dt(ts: str) -> datetime:
    s = ts.strip().replace("Z", "+00:00")
    if "T" not in s and " " in s:
        s = s.replace(" ", "T")
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def find_nearest_vision(
    event_dt: datetime,
    vision_indexed: list[tuple[datetime, VisionV1Record]],
    max_hours: float = 12.0,
) -> tuple[VisionV1Record | None, float | None]:
    best_v: VisionV1Record | None = None
    best_diff_h: float | None = None
    for v_dt, v_rec in vision_indexed:
        diff_h = abs((v_dt - event_dt).total_seconds()) / 3600.0
        if diff_h <= max_hours and (best_diff_h is None or diff_h < best_diff_h):
            best_diff_h = diff_h
            best_v = v_rec
    return best_v, best_diff_h


def main() -> None:
    raw_vision = json.loads(VISION_PATH.read_text(encoding="utf-8"))
    vision_records = [VisionV1Record.from_json(r) for r in raw_vision]
    vision_indexed = [
        (_parse_dt(v.captured_at), v) for v in vision_records if v.captured_at
    ]
    vision_indexed.sort(key=lambda x: x[0])

    soil_events = json.loads(EVENTS_PATH.read_text(encoding="utf-8"))
    with BLIND_CSV.open("r", encoding="utf-8") as f:
        blind_rows = list(csv.DictReader(f))

    gguf_int = json.loads(GGUF_INT_PATH.read_text(encoding="utf-8"))
    gguf_ok = bool(gguf_int.get("integrity_passed") and gguf_int.get("n_tensors") == 8)

    prior = BotanicalPrior(
        plant_id="soil3",
        species="rose",
        optimal_moisture_low=32.0,
        optimal_moisture_high=45.0,
        expected_min_rise_pct=2.0,
        expected_min_eff_pct_per_s=0.25,
        source="botanical_literature_prior_rose",
    )
    r1 = BotanicalPriorRuler()
    r2 = SoilVisionCostRuler()

    # ------------------------------------------------------------------
    # 1. Scan all 641 real vision.v1 frames + 160 real soil events
    #    to discover NEW problems that soil-only logic never saw!
    # ------------------------------------------------------------------
    archive_path = ROOT / "real_soil3_new_problem_archive.json"
    if archive_path.exists():
        archive_path.unlink()
    archive = NewProblemArchive(archive_path, incubation_threshold=20)

    vision_quality_rejected = [v for v in vision_records if not v.is_usable]
    zone_mismatches = [
        v for v in vision_records if v.is_usable and v.plant_label not in ("unknown", "rose")
    ]
    wilting_frames = [v for v in vision_records if v.is_usable and v.wilting]
    obvious_frames = [
        v for v in vision_records if v.is_usable and v.overall_visual_state == "obvious_abnormality"
    ]
    worsened_frames = [
        v for v in vision_records if v.is_usable and v.change_vs_previous == "worsened"
    ]
    foliar_stress_frames = [
        v for v in vision_records if v.is_usable and v.has_foliar_stress
    ]

    # Align all 160 real soil3 events with nearest vision.v1 within 12h
    aligned_events = []
    cluster_counter: Counter[str] = Counter()
    for ev in soil_events:
        ev_dt = _parse_dt(ev["at"])
        v_rec, diff_h = find_nearest_vision(ev_dt, vision_indexed, max_hours=12.0)
        if v_rec is None:
            continue
        # What a soil-only system proposes (ignores vision): "water" since this is a watering event
        verdict_r2 = r2.evaluate(
            prior,
            soil_moisture=float(ev["pre_m"]),
            vision=v_rec,
            action_proposed="water",
        )
        aligned_events.append((ev, v_rec, diff_h, verdict_r2))
        if verdict_r2.needs_hard_case_capture:
            cluster_counter[verdict_r2.suggested_problem_cluster or "unknown"] += 1
            archive.ingest(
                case_id=f"ev_{ev['id']}",
                plant_id="soil3",
                timestamp=ev["at"],
                verdict=verdict_r2,
                quality_gate_passed=v_rec.is_usable,
                summary={
                    "pre_m": ev["pre_m"],
                    "actual_rise": ev["actual_rise"],
                    "vision_state": v_rec.overall_visual_state,
                    "wilting": v_rec.wilting,
                    "yellowing": v_rec.yellowing,
                    "browning": v_rec.browning,
                    "vision_diff_h": round(diff_h or 0.0, 2),
                },
            )

    # Also scan standalone usable vision.v1 frames paired with nearest known soil moisture (within 24h)
    soil_indexed = [(_parse_dt(e["at"]), e) for e in soil_events]
    standalone_clusters: Counter[str] = Counter()
    for v_dt, v_rec in vision_indexed:
        if not v_rec.is_usable:
            continue
        # Find nearest soil event within 24h
        nearest_ev = None
        nearest_h = None
        for s_dt, s_ev in soil_indexed:
            dh = abs((v_dt - s_dt).total_seconds()) / 3600.0
            if dh <= 24.0 and (nearest_h is None or dh < nearest_h):
                nearest_h = dh
                nearest_ev = s_ev
        if nearest_ev is None:
            continue
        est_soil = float(nearest_ev["pre_m"]) + max(0.0, float(nearest_ev["actual_rise"]) * 0.5)
        verdict_v = r2.evaluate(prior, soil_moisture=est_soil, vision=v_rec, action_proposed="wait")
        if verdict_v.needs_hard_case_capture:
            cl = verdict_v.suggested_problem_cluster or "unknown"
            standalone_clusters[cl] += 1
            archive.ingest(
                case_id=f"vis_{v_rec.image_id[:12]}",
                plant_id="soil3",
                timestamp=v_rec.captured_at,
                verdict=verdict_v,
                quality_gate_passed=True,
                summary={
                    "est_soil": round(est_soil, 2),
                    "vision_state": v_rec.overall_visual_state,
                    "wilting": v_rec.wilting,
                    "yellowing": v_rec.yellowing,
                    "browning": v_rec.browning,
                    "change_vs_previous": v_rec.change_vs_previous,
                },
            )

    # ------------------------------------------------------------------
    # 2. Cloud 4-Hands Escalation Demo on a real discovered conflict
    # ------------------------------------------------------------------
    policy_mgr = UnifiedPolicyManager(device_code="soil3")
    toolbox = CloudToolbox(
        device_code="soil3",
        soil_events=soil_events,
        vision_records=vision_records,
        policy_manager=policy_mgr,
        archive=archive,
    )
    # Pick the latest severe/obvious visual abnormality frame as escalation trigger
    trigger_frame = obvious_frames[-1] if obvious_frames else vision_records[-1]
    ref_iso = trigger_frame.captured_at
    soil_hist = toolbox.query_soil_and_watering_history(ref_iso, hours=72)
    vis_hist = toolbox.query_vision_history(ref_iso, days=7)
    rose_prior = toolbox.lookup_botanical_prior("rose")
    prev_events = [e for e in soil_events if _parse_dt(e["at"]) <= _parse_dt(ref_iso)]
    last_water_at = prev_events[-1]["at"] if prev_events else soil_events[0]["at"]
    calc = toolbox.run_metric_calculator(
        current_moisture=33.5,
        target_low=rose_prior.optimal_moisture_low,
        target_high=rose_prior.optimal_moisture_high,
        last_watering_iso=last_water_at,
        now_iso=ref_iso,
    )
    # Test Phase3 corridor rejection on unsafe cloud request (e.g. target_low=18.0)
    unsafe_override = toolbox.adjust_care_policy(
        target_moisture_low=18.0,
        ttl_hours=72,
        now_iso=ref_iso,
        reason="unsafe_test_outside_corridor",
        evidence_ids=[trigger_frame.image_id],
    )
    # Valid bounded cloud override: switch to hold_and_check & adjust low within corridor
    safe_override = toolbox.adjust_care_policy(
        target_moisture_low=30.0,
        target_moisture_high=42.0,
        obs_window_min=30,
        watering_mode="hold_and_check",
        ttl_hours=48,
        now_iso=ref_iso,
        reason="persistent_moderate_yellowing_browning_under_adequate_soil_hold_and_inspect_roots",
        evidence_ids=[trigger_frame.image_id],
    )
    resolved_during_ttl = policy_mgr.resolve(ref_iso)
    # Simulate 49 hours later -> TTL auto-rollback to local_default
    after_ttl_iso = (_parse_dt(ref_iso).replace(tzinfo=timezone.utc)).timestamp() + 49 * 3600
    after_ttl_str = datetime.fromtimestamp(after_ttl_iso, tz=timezone.utc).isoformat()
    resolved_after_ttl = policy_mgr.resolve(after_ttl_str)

    ticket = toolbox.create_inspection_ticket(
        now_iso=ref_iso,
        hypotheses=["root_hypoxia_or_overwatering", "probe_drift", "fungal_leaf_spot"],
        checklist=[
            "检查月季盆底托盘是否积水、基质是否发闷发黑",
            "拔出土壤探头核对表土与深层实际湿润度是否与读数一致",
            "检查黄叶/褐斑叶片背面是否有红蜘蛛或黑斑病斑",
        ],
        evidence_summary={
            "trigger_image_id": trigger_frame.image_id,
            "vision_7d_obvious": vis_hist["obvious_abnormality_frames"],
            "vision_7d_mod_yellowing": vis_hist["moderate_yellowing_frames"],
            "vision_7d_mod_browning": vis_hist["moderate_browning_frames"],
        },
    )

    # ------------------------------------------------------------------
    # 3. Shadow Gate v2 (4-Dimensional Evaluation) on Real 40-Event Blind Test
    # ------------------------------------------------------------------
    # Split the 40 real blind-test rows chronologically:
    #   - First 20 rows (Nov 2 - Nov 27): fixed balanced anchor set
    #   - Last 20 rows (Nov 28 - Dec 13): unseen held-out future / new-data evaluation set
    anchor_rows = blind_rows[:20]
    heldout_rows = blind_rows[20:]

    anchor_y = [int(r["y_weak"]) for r in anchor_rows]
    heldout_y = [int(r["y_weak"]) for r in heldout_rows]

    base_anchor_p = [float(r["v8_base_prob"]) for r in anchor_rows]
    guided_anchor_p = [float(r["v8_guided_prob"]) for r in anchor_rows]
    naive_anchor_p = [float(r["v8_naive_prob"]) for r in anchor_rows]

    base_heldout_p = [float(r["v8_base_prob"]) for r in heldout_rows]
    guided_heldout_p = [float(r["v8_guided_prob"]) for r in heldout_rows]
    naive_heldout_p = [float(r["v8_naive_prob"]) for r in heldout_rows]

    # Compute real multimodal joint cost (Ruler 1 + Ruler 2) across all 40 blind rows
    def eval_joint_cost(prob_col: str, use_vision_fusion: bool) -> tuple[float, int, int]:
        total_cost = 0.0
        conflicts_caught = 0
        total_conflicts = 0
        for row in blind_rows:
            ev_dt = _parse_dt(row["at"])
            v_rec, _ = find_nearest_vision(ev_dt, vision_indexed, max_hours=24.0)
            p = float(row[prob_col])
            pred_weak = p >= 0.5
            # Ruler 1 cost
            v1 = r1.evaluate(
                prior,
                pre_moisture=float(row["pre_m"]),
                dose_seconds=float(row["dose_s"]),
                actual_rise_30m=float(row["actual_rise"]),
                predicted_weak_anomaly=pred_weak,
            )
            total_cost += v1.cost

            # Determine proposed action:
            # - Without vision fusion: only checks if pred_weak, otherwise waters
            # - With 2.0.0 vision fusion: also triggers 'check' when vision.v1 flags severe/foliar conflict
            vision_flag = bool(
                use_vision_fusion
                and v_rec is not None
                and v_rec.is_usable
                and (
                    v_rec.has_water_stress_sign
                    or v_rec.overall_visual_state == "obvious_abnormality"
                    or v_rec.has_foliar_stress
                    or v_rec.change_vs_previous == "worsened"
                )
            )
            action = "check" if (pred_weak or vision_flag) else "water"
            v2 = r2.evaluate(
                prior,
                soil_moisture=float(row["pre_m"]),
                vision=v_rec,
                action_proposed=action,
            )
            total_cost += v2.cost
            if v2.needs_hard_case_capture:
                total_conflicts += 1
                if action == "check":
                    conflicts_caught += 1
        return round(total_cost, 3), conflicts_caught, total_conflicts

    base_cost, base_caught, total_conf = eval_joint_cost("v8_base_prob", use_vision_fusion=False)
    guided_cost, guided_caught, _ = eval_joint_cost("v8_guided_prob", use_vision_fusion=True)
    naive_cost, naive_caught, _ = eval_joint_cost("v8_naive_prob", use_vision_fusion=False)

    gate = ShadowGateV2()
    gate_guided = gate.evaluate(
        plant_id="soil3",
        plugin_type="weak_response_check",
        candidate_version="2.0.0",
        data_snapshot="20261215",
        new_problem_y=heldout_y,
        incumbent_new_prob=base_heldout_p,
        candidate_new_prob=guided_heldout_p,
        anchor_y=anchor_y,
        incumbent_anchor_prob=base_anchor_p,
        candidate_anchor_prob=guided_anchor_p,
        incumbent_joint_cost=base_cost,
        candidate_joint_cost=guided_cost,
        incumbent_conflict_caught=base_caught,
        candidate_conflict_caught=guided_caught,
        total_conflicts=total_conf,
        other_plants_untouched=True,
        gguf_integrity_ok=gguf_ok,
    )
    gate_naive = gate.evaluate(
        plant_id="soil3",
        plugin_type="weak_response_check",
        candidate_version="2.0.0",
        data_snapshot="20261215",
        new_problem_y=heldout_y,
        incumbent_new_prob=base_heldout_p,
        candidate_new_prob=naive_heldout_p,
        anchor_y=anchor_y,
        incumbent_anchor_prob=base_anchor_p,
        candidate_anchor_prob=naive_anchor_p,
        incumbent_joint_cost=base_cost,
        candidate_joint_cost=naive_cost,
        incumbent_conflict_caught=base_caught,
        candidate_conflict_caught=naive_caught,
        total_conflicts=total_conf,
        other_plants_untouched=True,
        gguf_integrity_ok=gguf_ok,
    )

    # Update clean x.y.z plugin registry
    reg_path = ROOT / "plugin_registry.json"
    if reg_path.exists():
        reg_path.unlink()
    reg = PluginRegistry(reg_path)
    reg.register(
        PluginRecord(
            plant_id="soil3",
            plugin_type="weak_response_check",
            version="1.2.0",
            data_snapshot="20261213",
            gguf_path=str(REPO / "outputs" / "adapter_v7" / "soil3_check_active.gguf"),
            architecture="blk31_attn_r4",
            trainable_params=26624,
            shadow_gate_passed=True,
            native_verified=True,
            metrics={"soil3_blind_bal_acc": 0.775},
        ),
        set_active=True,
    )
    reg.register(
        PluginRecord(
            plant_id="soil2",
            plugin_type="weak_response_check",
            version="1.2.0",
            data_snapshot="20261213",
            gguf_path=str(REPO / "outputs" / "adapter_v7" / "soil2_check.gguf"),
            architecture="blk31_attn_r4",
            trainable_params=26624,
            shadow_gate_passed=True,
            native_verified=True,
            metrics={"soil2_future_acc": 0.944},
        ),
        set_active=True,
    )
    reg.register(
        PluginRecord(
            plant_id="soil3",
            plugin_type="weak_response_check",
            version="2.0.0",
            data_snapshot="20261215",
            gguf_path=str(REPO / "outputs" / "adapter_v8" / "soil3_v8_guided.gguf"),
            architecture="blk31_4mod_r8",
            trainable_params=335872,
            shadow_gate_passed=gate_guided.passed,
            native_verified=False,
            metrics={
                "soil3_blind_bal_acc": 0.797,
                "joint_cost_before": base_cost,
                "joint_cost_after": guided_cost,
            },
        ),
        set_active=gate_guided.passed,
    )

    report = {
        "data_summary": {
            "vision_records_total": len(vision_records),
            "vision_usable": len(vision_records) - len(vision_quality_rejected),
            "vision_quality_rejected": len(vision_quality_rejected),
            "soil_events_total": len(soil_events),
            "soil_events_aligned_with_vision_12h": len(aligned_events),
            "blind_test_rows": len(blind_rows),
        },
        "new_problems_discovered_on_real_soil3": {
            "wilting_frames": len(wilting_frames),
            "obvious_abnormality_frames": len(obvious_frames),
            "worsened_frames": len(worsened_frames),
            "moderate_foliar_stress_frames": len(foliar_stress_frames),
            "vision_zone_label_mismatch_frames": len(zone_mismatches),
            "aligned_watering_clusters": dict(cluster_counter),
            "standalone_24h_clusters": dict(standalone_clusters),
            "archive_cluster_counts": {k: len(v) for k, v in archive.new_problem_clusters.items()},
            "auto_incubated_plugins": archive.incubation_specs,
        },
        "cloud_4_hands_demo": {
            "trigger_image_id": trigger_frame.image_id,
            "trigger_captured_at": ref_iso,
            "soil_72h_events": soil_hist["event_count"],
            "vision_7d_usable": vis_hist["usable_frames"],
            "deterministic_calc": calc,
            "unsafe_override_rejected": not unsafe_override["accepted"],
            "safe_override_accepted": safe_override["accepted"],
            "effective_source_during_ttl": resolved_during_ttl["effective_source"],
            "effective_source_after_ttl": resolved_after_ttl["effective_source"],
            "inspection_ticket_id": ticket.ticket_id,
        },
        "shadow_gate_v2_guided_2_0_0": gate_guided.to_dict(),
        "shadow_gate_v2_naive_control": gate_naive.to_dict(),
    }
    REPORT_OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=== REAL SOIL3 MULTIMODAL VALIDATION (2.0.0) ===")
    print("Vision records:", report["data_summary"])
    print("New problems discovered:", json.dumps(report["new_problems_discovered_on_real_soil3"], ensure_ascii=False, indent=2))
    print("Cloud 4-hands demo:", json.dumps(report["cloud_4_hands_demo"], ensure_ascii=False, indent=2))
    print("\n--- Shadow Gate v2: 2.0.0 Guided + Vision Fusion ---")
    print("OVERALL PASSED:", gate_guided.passed)
    for d in gate_guided.dimensions:
        print(f"  [{'PASS' if d.passed else 'FAIL'}] {d.name}: {d.summary}")
    print("\n--- Shadow Gate v2: Naive Unweighted Retrain (Control) ---")
    print("OVERALL PASSED:", gate_naive.passed)
    for d in gate_naive.dimensions:
        print(f"  [{'PASS' if d.passed else 'FAIL'}] {d.name}: {d.summary}")


if __name__ == "__main__":
    main()
