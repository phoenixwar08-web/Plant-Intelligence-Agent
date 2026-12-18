"""AHP + Entropy-Weighted TOPSIS & Sensitivity Analysis for 4-Dimension Care Quality.

Literature basis:
- Saaty, T. L. (1980): Analytic Hierarchy Process (AHP) pairwise consistency (CR < 0.1).
- Agricultural Water Management (2024, Q1), DOI: 10.1016/j.agwat.2024.108840
  (Entropy-weighted TOPSIS for multi-objective irrigation evaluation).
- Hao et al. (2022), Frontiers in Plant Science, DOI: 10.3389/fpls.2022.853546
  (Comprehensive evaluation of crop quality & water use efficiency via improved TOPSIS).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Sequence

import numpy as np

DIM_NAMES = ("visual_health_vigor", "drydown_rhythm", "soil_dynamics", "care_restraint")

# Saaty Random Index (RI) for n = 1..6
_SAATY_RI = {1: 0.0, 2: 0.0, 3: 0.58, 4: 0.90, 5: 1.12, 6: 1.24}

# Horticultural priority pairwise comparison matrix A (4x4):
# Visual outcome > Dry-down rhythm >= Soil process dynamics > Care restraint
DEFAULT_AHP_MATRIX = np.array(
    [
        [1.0,   2.0,   3.0, 5.0],
        [0.5,   1.0,   1.5, 3.0],
        [1/3.0, 2/3.0, 1.0, 2.0],
        [0.2,   1/3.0, 0.5, 1.0],
    ],
    dtype=np.float64,
)


@dataclass(frozen=True)
class AhpResult:
    weights: tuple[float, ...]
    lambda_max: float
    ci: float
    cr: float
    consistent: bool

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class WeightingReport:
    dim_names: tuple[str, ...]
    weighting_mode: str
    ahp_weights: tuple[float, ...]
    ahp_cr: float
    entropy_weights: tuple[float, ...] | None
    combined_weights: tuple[float, ...]
    topsis_scores_100: tuple[float, ...]
    sensitivity_min_spearman: float | None
    sensitivity_max_score_shift: float | None
    sensitivity_top1_stable: bool | None

    def to_dict(self) -> dict:
        return asdict(self)


def compute_ahp_weights(matrix: np.ndarray = DEFAULT_AHP_MATRIX) -> AhpResult:
    """Compute AHP subjective weights and verify Saaty consistency ratio (CR < 0.1)."""
    A = np.asarray(matrix, dtype=np.float64)
    n = A.shape[0]
    eigvals, eigvecs = np.linalg.eig(A)
    idx = int(np.argmax(eigvals.real))
    lambda_max = float(eigvals[idx].real)
    w = np.abs(eigvecs[:, idx].real)
    w = w / np.sum(w)
    ci = (lambda_max - n) / max(n - 1, 1)
    ri = _SAATY_RI.get(n, 1.12)
    cr = (ci / ri) if ri > 0 else 0.0
    return AhpResult(
        weights=tuple(round(float(x), 5) for x in w),
        lambda_max=round(lambda_max, 5),
        ci=round(ci, 5),
        cr=round(cr, 5),
        consistent=(cr < 0.10),
    )


def compute_entropy_weights(score_matrix: np.ndarray) -> np.ndarray:
    """Compute objective Shannon Entropy Weights across M evaluation windows (M x 4)."""
    X = np.asarray(score_matrix, dtype=np.float64)
    m, n = X.shape
    if m < 2:
        return np.full(n, 1.0 / n, dtype=np.float64)

    # Normalize each column to [0.01, 1.0] (preserving positive scale and avoiding log(0))
    col_min = np.min(X, axis=0)
    col_max = np.max(X, axis=0)
    span = col_max - col_min
    norm = np.where(span > 1e-9, (X - col_min) / np.where(span > 1e-9, span, 1.0), 0.5)
    norm = 0.01 + 0.99 * norm

    p = norm / np.sum(norm, axis=0, keepdims=True)
    k = 1.0 / np.log(m)
    e = -k * np.sum(p * np.log(np.maximum(p, 1e-12)), axis=0)
    d = np.maximum(1.0 - e, 1e-6)
    return d / np.sum(d)


def combine_ahp_entropy_weights(
    w_ahp: np.ndarray,
    w_ewm: np.ndarray,
    *,
    alpha: float = 0.5,
) -> np.ndarray:
    """Convex subjective-objective combination: w = alpha * w_ahp + (1 - alpha) * w_ewm.

    Prevents zero-variance safety dimensions (e.g., D4=100 across all windows) from collapsing to 0.
    """
    a = float(np.clip(alpha, 0.0, 1.0))
    comb = a * np.asarray(w_ahp, dtype=np.float64) + (1.0 - a) * np.asarray(w_ewm, dtype=np.float64)
    total = float(np.sum(comb))
    return comb / total if total > 1e-12 else np.asarray(w_ahp, dtype=np.float64)


def compute_topsis_scores(score_matrix: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """Compute TOPSIS closeness C_i in [0, 100] against fixed physical ideal [100] & anti-ideal [0]."""
    # Using fixed physical bounds [0, 100] ensures scores are comparable across runs & windows
    Z = (np.asarray(score_matrix, dtype=np.float64) / 100.0) * np.asarray(weights, dtype=np.float64)
    ideal_pos = np.asarray(weights, dtype=np.float64)  # All dimensions = 100
    ideal_neg = np.zeros_like(ideal_pos)               # All dimensions = 0

    d_pos = np.linalg.norm(Z - ideal_pos, axis=1)
    d_neg = np.linalg.norm(Z - ideal_neg, axis=1)
    c = d_neg / np.maximum(d_pos + d_neg, 1e-12)
    return np.round(c * 100.0, 2)


def _spearman_rank_corr(a: np.ndarray, b: np.ndarray) -> float:
    if len(a) < 2:
        return 1.0
    ra = np.argsort(np.argsort(a)).astype(np.float64)
    rb = np.argsort(np.argsort(b)).astype(np.float64)
    ra -= np.mean(ra)
    rb -= np.mean(rb)
    denom = float(np.linalg.norm(ra) * np.linalg.norm(rb))
    return float(np.dot(ra, rb) / denom) if denom > 1e-12 else 1.0


def evaluate_windows_ahp_entropy_topsis(
    score_matrix: Sequence[Sequence[float]],
    *,
    ahp_matrix: np.ndarray = DEFAULT_AHP_MATRIX,
    perturbation: float = 0.10,
) -> WeightingReport:
    """Run AHP + Entropy combined TOPSIS and +/-10% weight perturbation sensitivity analysis."""
    X = np.asarray(score_matrix, dtype=np.float64)
    if X.ndim != 2 or X.shape[1] != 4:
        raise ValueError("Expected M x 4 matrix of [dim1, dim2, dim3, dim4] scores in [0, 100]")

    ahp = compute_ahp_weights(ahp_matrix)
    if not ahp.consistent:
        raise ValueError(f"AHP matrix inconsistent: CR={ahp.cr} >= 0.10")
    w_ahp = np.asarray(ahp.weights, dtype=np.float64)

    if X.shape[0] >= 3:
        w_ewm = compute_entropy_weights(X)
        w_comb = combine_ahp_entropy_weights(w_ahp, w_ewm)
        mode = "ahp_entropy_combined_topsis"
        ewm_tuple = tuple(round(float(x), 5) for x in w_ewm)
    else:
        w_comb = w_ahp
        mode = "ahp_only_small_n"
        ewm_tuple = None

    base_scores = compute_topsis_scores(X, w_comb)

    if X.shape[0] >= 3:
        min_rho = 1.0
        max_shift = 0.0
        base_top1 = int(np.argmax(base_scores))
        top1_stable = True
        for j in range(4):
            for sign in (-1.0, 1.0):
                wp = w_comb.copy()
                wp[j] = max(1e-4, wp[j] * (1.0 + sign * perturbation))
                wp = wp / np.sum(wp)
                ps = compute_topsis_scores(X, wp)
                rho = _spearman_rank_corr(base_scores, ps)
                min_rho = min(min_rho, rho)
                max_shift = max(max_shift, float(np.max(np.abs(ps - base_scores))))
                if int(np.argmax(ps)) != base_top1:
                    top1_stable = False
        min_rho_out = round(min_rho, 4)
        max_shift_out = round(max_shift, 2)
    else:
        min_rho_out = None
        max_shift_out = None
        top1_stable = None

    return WeightingReport(
        dim_names=DIM_NAMES,
        weighting_mode=mode,
        ahp_weights=ahp.weights,
        ahp_cr=ahp.cr,
        entropy_weights=ewm_tuple,
        combined_weights=tuple(round(float(x), 5) for x in w_comb),
        topsis_scores_100=tuple(float(x) for x in base_scores),
        sensitivity_min_spearman=min_rho_out,
        sensitivity_max_score_shift=max_shift_out,
        sensitivity_top1_stable=top1_stable,
    )
