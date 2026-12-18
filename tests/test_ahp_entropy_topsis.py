"""Unit tests for AHP + Entropy-Weighted TOPSIS and +/-10% sensitivity analysis."""
from __future__ import annotations

import numpy as np

from services.soil3.pluggable_adapter.care_quality.ahp_entropy_topsis import (
    compute_ahp_weights,
    evaluate_windows_ahp_entropy_topsis,
)


def test_ahp_consistency_and_ordering():
    ahp = compute_ahp_weights()
    assert ahp.consistent
    assert ahp.cr < 0.02
    assert abs(sum(ahp.weights) - 1.0) < 1e-4
    # Visual > Rhythm > SoilDynamics > Restraint
    assert ahp.weights[0] > ahp.weights[1] > ahp.weights[2] > ahp.weights[3]


def test_ahp_entropy_topsis_and_sensitivity():
    # 6 synthetic care windows spanning Thriving -> Stressed
    windows = [
        [92.0, 90.0, 88.0, 95.0],
        [85.0, 84.0, 82.0, 90.0],
        [76.0, 72.0, 75.0, 85.0],
        [68.0, 62.0, 65.0, 70.0],
        [54.0, 58.0, 50.0, 60.0],
        [42.0, 45.0, 40.0, 50.0],
    ]
    rep = evaluate_windows_ahp_entropy_topsis(windows)
    assert rep.weighting_mode == "ahp_entropy_combined_topsis"
    assert rep.ahp_cr < 0.10
    assert abs(sum(rep.combined_weights) - 1.0) < 1e-4
    # Scores strictly descending from best window to worst window
    assert list(rep.topsis_scores_100) == sorted(rep.topsis_scores_100, reverse=True)
    assert rep.sensitivity_min_spearman >= 0.95
    assert rep.sensitivity_top1_stable is True


def test_zero_variance_safety_dimension_retains_nonzero_weight():
    # When D4 (care restraint) is 100.0 in every window, convex AHP+EWM must NOT zero out D4
    windows = [
        [75.0, 88.0, 65.0, 100.0],
        [68.0, 72.0, 68.0, 100.0],
        [60.0, 58.0, 72.0, 100.0],
        [52.0, 54.0, 73.0, 100.0],
    ]
    rep = evaluate_windows_ahp_entropy_topsis(windows)
    assert rep.combined_weights[3] >= 0.04
    assert abs(sum(rep.combined_weights) - 1.0) < 1e-4
