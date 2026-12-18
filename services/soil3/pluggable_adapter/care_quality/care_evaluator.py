"""Deterministic 4-Dimension Plant Care Quality Evaluator ("养得好"评定标准 v1.0).

Weights (locked):
  1. Visual Health & Vigor (Dim 1):      45%  (70% static score + 30% cross-day deterministic trend)
  2. Dry-Down Rhythm & Band (Dim 2):     25%  (time-in-zone + dry-down cycle completeness)
  3. Soil Dynamics Regularity (Dim 3):   20%  (watering eff band + relative 14d decay regularity)
  4. Care Restraint / WUE (Dim 4):       10%  (penalizes wet-zone pumping & fragmented short bursts)

Hard Veto Gate:
  - If static visual_quality_score < 3.0 (HortScience minimum acceptable threshold) or visual
    trend is severely worsening, the overall grade CANNOT be "Thriving" (优), regardless of
    how high the other 3 dimensions score.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Sequence

WEIGHT_VISUAL = 0.45
WEIGHT_RHYTHM = 0.25
WEIGHT_SOIL_DYNAMICS = 0.20
WEIGHT_RESTRAINT = 0.10


@dataclass(frozen=True)
class VisualDayPoint:
    """One daytime good-quality visual observation (VLM semantic + deterministic RGB indices)."""

    day_index: float                 # Relative day timestamp (e.g., 0.0, 1.0, ..., 7.0)
    visual_quality_score: float      # 1.0..5.0 (Zollinger et al. 2006)
    gcc: float                       # Green Chromatic Coordinate (0..1)
    pla_ratio: float                 # Projected Leaf Area ratio (0..1)
    yellow_brown_ratio: float        # Deterministic yellow/brown foliage pixel fraction (0..1)
    image_quality: str = "good"
    brightness_mean: float = 0.45
    hour_cst: float | None = None    # Local daytime hour (0..24); if provided, strictly filtered to [9.0, 16.0]
    turgor_level: str = "upright"
    new_growth_visible: bool = False


@dataclass(frozen=True)
class SoilWindowSummary:
    """Soil & watering summary over a 48-72h (short) or 7-day (long) evaluation window."""

    time_in_zone_ratio: float        # Fraction of timestamps with moisture in [low, high] (0..1)
    completed_drydown_cycles: int    # Number of clean wet-peak -> dry-down cycles in window
    wet_zone_overstay_ratio: float   # Fraction of time above high_limit (root-rot risk, 0..1)
    eff_values: tuple[float, ...]    # Observed watering efficiencies (%/s) in window
    eff_baseline_median: float       # Recent normal efficiency median for this pot (%/s)
    decay_slope_pct_per_day: float   # Observed natural dry-down rate (%/day, positive = drying)
    decay_baseline_14d: float        # 14-day self-baseline dry-down rate (%/day)
    sensor_jitter_ratio: float       # Fraction of abnormal non-monotonic spikes (0..1)
    pump_events_total: int           # Total pump actuations in window
    wet_zone_pump_events: int        # Pump actuations triggered while already above high_limit
    fragmented_burst_events: int     # Short repeated bursts within 24h without full cycle


@dataclass(frozen=True)
class CareQualityAssessment:
    """Final 4-dimension care quality score and 4-tier grade."""

    window_type: str                 # "short_72h" or "long_7d"
    dim1_visual_score: float         # 0..100
    dim2_rhythm_score: float         # 0..100
    dim3_soil_dynamics_score: float  # 0..100
    dim4_restraint_score: float      # 0..100
    composite_score: float           # 0..100
    visual_static_1_to_5: float      # Mean daytime static visual score (1..5)
    visual_delta_score: float        # End - start visual_quality_score
    gcc_delta: float                 # End - start GCC
    pla_delta: float                 # End - start PLA ratio
    yb_ratio_delta: float            # End - start yellow/brown ratio
    veto_triggered: bool
    veto_reason: str | None
    grade_en: str                    # "Thriving" | "Stable" | "Sub-optimal" | "Stressed"
    grade_zh: str                    # "优(养得好)" | "良(稳态维持)" | "亚健康(需微调)" | "差(胁迫)"

    def to_dict(self) -> dict:
        return asdict(self)


def _clip100(x: float) -> float:
    return round(max(0.0, min(100.0, float(x))), 2)


def evaluate_visual_dimension(points: Sequence[VisualDayPoint]) -> tuple[float, float, float, float, float, float]:
    """Compute Dim 1 (0..100) from daytime (09:00-16:00) good-quality frames: 70% static + 30% trend."""
    valid = [
        p
        for p in points
        if p.image_quality == "good"
        and p.brightness_mean >= 0.15
        and (p.hour_cst is None or (9.0 <= p.hour_cst <= 16.0))
    ]
    if not valid:
        raise ValueError("No valid daytime (09:00-16:00) good-quality visual frames available for evaluation")

    valid.sort(key=lambda p: p.day_index)
    mean_vqs = sum(p.visual_quality_score for p in valid) / len(valid)
    # Map 1..5 -> 0..100
    static_100 = (mean_vqs - 1.0) / 4.0 * 100.0

    # Cross-day deterministic delta (first frame vs last frame in window)
    first, last = valid[0], valid[-1]
    delta_vqs = last.visual_quality_score - first.visual_quality_score
    delta_gcc = last.gcc - first.gcc
    delta_pla = last.pla_ratio - first.pla_ratio
    delta_yb = last.yellow_brown_ratio - first.yellow_brown_ratio

    # Neutral baseline = 75 so stable 5.0 healthy plants are not penalized for not rising further
    trend_100 = 75.0
    trend_100 += delta_vqs * 20.0
    trend_100 += delta_gcc * 300.0
    trend_100 += delta_pla * 150.0
    trend_100 -= delta_yb * 250.0
    if any(p.new_growth_visible for p in valid[-2:]):
        trend_100 += 8.0
    trend_100 = max(0.0, min(100.0, trend_100))

    dim1 = _clip100(0.70 * static_100 + 0.30 * trend_100)
    return dim1, round(mean_vqs, 3), round(delta_vqs, 3), round(delta_gcc, 5), round(delta_pla, 5), round(delta_yb, 5)


def evaluate_rhythm_dimension(soil: SoilWindowSummary, window_type: str) -> float:
    """Compute Dim 2 (0..100): time-in-zone + dry-down cycle completeness - overstay penalty."""
    tiz_score = max(0.0, min(1.0, soil.time_in_zone_ratio)) * 100.0
    target_cycles = 1 if window_type == "short_72h" else 2
    cycle_score = min(1.0, soil.completed_drydown_cycles / max(target_cycles, 1)) * 100.0
    overstay_penalty = max(0.0, min(1.0, soil.wet_zone_overstay_ratio)) * 45.0
    return _clip100(0.65 * tiz_score + 0.35 * cycle_score - overstay_penalty)


def evaluate_soil_dynamics_dimension(soil: SoilWindowSummary) -> float:
    """Compute Dim 3 (0..100): watering eff regularity + relative 14d decay slope regularity."""
    if soil.eff_values and soil.eff_baseline_median > 1e-6:
        in_band = sum(
            1 for e in soil.eff_values
            if 0.5 * soil.eff_baseline_median <= e <= 1.5 * soil.eff_baseline_median
        )
        eff_score = (in_band / len(soil.eff_values)) * 100.0
    else:
        eff_score = 80.0  # Neutral when no pump event occurred in a healthy dry-down window

    if soil.decay_baseline_14d > 1e-6:
        ratio = soil.decay_slope_pct_per_day / soil.decay_baseline_14d
        if 0.5 <= ratio <= 1.6:
            decay_score = 100.0
        elif ratio < 0.2:
            # Stagnant waterlogging / root inactivity risk
            decay_score = 25.0
        else:
            decay_score = max(30.0, 100.0 - abs(ratio - 1.0) * 55.0)
    else:
        decay_score = 75.0

    jitter_penalty = max(0.0, min(1.0, soil.sensor_jitter_ratio)) * 40.0
    return _clip100(0.50 * eff_score + 0.50 * decay_score - jitter_penalty)


def evaluate_restraint_dimension(soil: SoilWindowSummary) -> float:
    """Compute Dim 4 (0..100): low-intervention water efficiency without starving the plant."""
    score = 100.0
    score -= soil.wet_zone_pump_events * 30.0
    score -= soil.fragmented_burst_events * 15.0
    return _clip100(score)


def evaluate_care_quality(
    visual_points: Sequence[VisualDayPoint],
    soil: SoilWindowSummary,
    *,
    window_type: str = "long_7d",
) -> CareQualityAssessment:
    """Run the full 4-dimension care quality assessment with hard visual veto gate."""
    if window_type not in ("short_72h", "long_7d"):
        raise ValueError("window_type must be 'short_72h' or 'long_7d'")

    dim1, mean_vqs, d_vqs, d_gcc, d_pla, d_yb = evaluate_visual_dimension(visual_points)
    dim2 = evaluate_rhythm_dimension(soil, window_type)
    dim3 = evaluate_soil_dynamics_dimension(soil)
    dim4 = evaluate_restraint_dimension(soil)

    composite = _clip100(
        WEIGHT_VISUAL * dim1
        + WEIGHT_RHYTHM * dim2
        + WEIGHT_SOIL_DYNAMICS * dim3
        + WEIGHT_RESTRAINT * dim4
    )

    veto = False
    veto_reason = None
    if mean_vqs < 3.0:
        veto = True
        veto_reason = f"visual_quality_below_horticultural_minimum({mean_vqs:.2f}<3.0)"
    elif d_vqs <= -1.0 or d_yb >= 0.12:
        veto = True
        veto_reason = f"rapid_visual_deterioration(d_vqs={d_vqs:+.2f},d_yb={d_yb:+.3f})"

    if veto:
        if mean_vqs < 3.0 or composite < 55.0:
            grade_en, grade_zh = "Stressed", "差(胁迫)"
        else:
            grade_en, grade_zh = "Sub-optimal", "亚健康(需微调)"
    else:
        if composite >= 82.0 and mean_vqs >= 4.0 and d_vqs >= -0.25:
            grade_en, grade_zh = "Thriving", "优(养得好)"
        elif composite >= 68.0 and mean_vqs >= 3.5:
            grade_en, grade_zh = "Stable", "良(稳态维持)"
        elif composite >= 52.0:
            grade_en, grade_zh = "Sub-optimal", "亚健康(需微调)"
        else:
            grade_en, grade_zh = "Stressed", "差(胁迫)"

    return CareQualityAssessment(
        window_type=window_type,
        dim1_visual_score=dim1,
        dim2_rhythm_score=dim2,
        dim3_soil_dynamics_score=dim3,
        dim4_restraint_score=dim4,
        composite_score=composite,
        visual_static_1_to_5=mean_vqs,
        visual_delta_score=d_vqs,
        gcc_delta=d_gcc,
        pla_delta=d_pla,
        yb_ratio_delta=d_yb,
        veto_triggered=veto,
        veto_reason=veto_reason,
        grade_en=grade_en,
        grade_zh=grade_zh,
    )
