"""Unit tests and CPU speed check for the 4-dimension care quality package."""
from __future__ import annotations

import time
import numpy as np
import pytest

from services.soil3.pluggable_adapter.care_quality.care_evaluator import (
    SoilWindowSummary,
    VisualDayPoint,
    evaluate_care_quality,
)
from services.soil3.pluggable_adapter.care_quality.rgb_indices import compute_rgb_indices_from_array
from services.soil3.pluggable_adapter.care_quality.vision_extended_prompt import validate_extended_vlm_fields


def test_rgb_indices_green_vs_yellowing_and_speed():
    # Synthetic 480x640 plant_zone: healthy green leaves on neutral background
    healthy = np.full((480, 640, 3), 120, dtype=np.uint8)
    healthy[80:400, 120:520] = [40, 165, 50]

    t0 = time.perf_counter()
    idx_h = compute_rgb_indices_from_array(healthy)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    # Partially yellowing/browning plant
    stressed = healthy.copy()
    stressed[80:240, 120:520] = [185, 165, 45]  # yellow/chlorotic patch
    idx_s = compute_rgb_indices_from_array(stressed)

    assert idx_h.gcc > idx_s.gcc
    assert idx_h.exg > idx_s.exg
    assert idx_h.pla_ratio > idx_s.pla_ratio
    assert idx_h.yellow_brown_ratio < 0.01
    assert idx_s.yellow_brown_ratio > 0.40
    assert elapsed_ms < 250.0  # Lightweight CPU-only check


def test_extended_vlm_validation():
    ok = validate_extended_vlm_fields(
        {
            "image_quality": "good",
            "target_detected": True,
            "visual_quality_score": 4.5,
            "turgor_level": "upright",
            "new_growth_visible": True,
        }
    )
    assert ok["visual_quality_score"] == 4.5

    with pytest.raises(ValueError):
        validate_extended_vlm_fields(
            {
                "image_quality": "good",
                "target_detected": True,
                "visual_quality_score": 4.3,  # not 0.5 increment
                "turgor_level": "upright",
                "new_growth_visible": False,
            }
        )

    with pytest.raises(ValueError):
        validate_extended_vlm_fields(
            {
                "image_quality": "unusable",
                "target_detected": False,
                "visual_quality_score": 4.0,  # must be null
                "turgor_level": None,
                "new_growth_visible": None,
            }
        )


def test_care_evaluator_thriving_and_visual_veto():
    good_visual = [
        VisualDayPoint(0.0, 4.5, 0.44, 0.42, 0.03, new_growth_visible=False),
        VisualDayPoint(3.0, 4.5, 0.45, 0.44, 0.03, new_growth_visible=True),
        VisualDayPoint(7.0, 5.0, 0.46, 0.47, 0.02, new_growth_visible=True),
    ]
    good_soil = SoilWindowSummary(
        time_in_zone_ratio=0.92,
        completed_drydown_cycles=2,
        wet_zone_overstay_ratio=0.02,
        eff_values=(1.65, 1.72),
        eff_baseline_median=1.70,
        decay_slope_pct_per_day=3.2,
        decay_baseline_14d=3.0,
        sensor_jitter_ratio=0.0,
        pump_events_total=2,
        wet_zone_pump_events=0,
        fragmented_burst_events=0,
    )
    res_good = evaluate_care_quality(good_visual, good_soil, window_type="long_7d")
    assert res_good.grade_en == "Thriving"
    assert not res_good.veto_triggered
    assert res_good.composite_score >= 85.0

    # Even with PERFECT soil & restraint, visual < 3.0 triggers hard veto!
    bad_visual = [
        VisualDayPoint(0.0, 3.0, 0.39, 0.35, 0.15),
        VisualDayPoint(7.0, 2.5, 0.35, 0.28, 0.32),
    ]
    res_veto = evaluate_care_quality(bad_visual, good_soil, window_type="long_7d")
    assert res_veto.veto_triggered
    assert res_veto.grade_en == "Stressed"


def test_daytime_hour_hard_filter_excludes_dawn_and_dusk():
    # Dawn (5.8h) and dusk (18.8h) frames with low GCC/PLA must be ignored when daytime frames exist
    mixed = [
        VisualDayPoint(0.0, 4.5, 0.45, 0.44, 0.03, hour_cst=12.5),
        VisualDayPoint(1.0, 3.0, 0.30, 0.05, 0.40, hour_cst=5.8),   # dawn noise -> filtered out
        VisualDayPoint(2.0, 3.0, 0.31, 0.06, 0.38, hour_cst=18.8),  # dusk noise -> filtered out
        VisualDayPoint(3.0, 4.5, 0.46, 0.45, 0.03, hour_cst=13.0),
    ]
    good_soil = SoilWindowSummary(0.9, 2, 0.0, (1.7,), 1.7, 3.0, 3.0, 0.0, 2, 0, 0)
    res = evaluate_care_quality(mixed, good_soil, window_type="short_72h")
    assert res.visual_static_1_to_5 == 4.5
    assert res.grade_en == "Thriving"
