"""
Shadow Gate v2 — 4-Dimensional Joint Scorecard (2.0.0).

Judges whether an updated adapter (after sudden new data + real `vision.v1` observations)
actually learned better instead of memorizing or forgetting:
  Dim 1: New-Problem Held-Out Generalization (recall & cost on unseen new-problem cases).
  Dim 2: Anchor Anti-Forgetting (continuous LogLoss & Brier Score + Bal-Acc drop <= 2% + healthy FP guard).
  Dim 3: Soil + Real `vision.v1` Joint Cost Reduction (Total Joint Cost strictly lower than incumbent).
  Dim 4: Per-Plant Isolation & GGUF Integrity.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any


def _clip_prob(p: float, eps: float = 1e-6) -> float:
    return min(max(float(p), eps), 1.0 - eps)


def compute_prob_metrics(y_true: list[int], y_prob: list[float], threshold: float = 0.5) -> dict[str, float]:
    n = len(y_true)
    if n == 0:
        return {"n": 0, "acc": 0.0, "bal_acc": 0.0, "logloss": 0.0, "brier": 0.0, "fp_rate": 0.0, "recall": 0.0}
    tp = fp = tn = fn = 0
    ll = 0.0
    brier = 0.0
    for y, p_raw in zip(y_true, y_prob):
        p = _clip_prob(p_raw)
        pred = 1 if p >= threshold else 0
        if y == 1 and pred == 1:
            tp += 1
        elif y == 0 and pred == 1:
            fp += 1
        elif y == 0 and pred == 0:
            tn += 1
        else:
            fn += 1
        ll += -(y * math.log(p) + (1 - y) * math.log(1 - p))
        brier += (p - y) ** 2

    tpr = tp / max(tp + fn, 1)
    tnr = tn / max(tn + fp, 1)
    fpr = fp / max(fp + tn, 1)
    return {
        "n": n,
        "acc": round((tp + tn) / n, 4),
        "bal_acc": round(0.5 * (tpr + tnr), 4),
        "recall": round(tpr, 4),
        "fp_rate": round(fpr, 4),
        "logloss": round(ll / n, 4),
        "brier": round(brier / n, 4),
    }


@dataclass
class GateDimensionResult:
    name: str
    passed: bool
    summary: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class ShadowGateReport:
    plant_id: str
    plugin_type: str
    candidate_version: str
    data_snapshot: str
    passed: bool
    dimensions: list[GateDimensionResult]

    def to_dict(self) -> dict[str, Any]:
        return {
            "plant_id": self.plant_id,
            "plugin_type": self.plugin_type,
            "candidate_version": self.candidate_version,
            "data_snapshot": self.data_snapshot,
            "passed": self.passed,
            "dimensions": [asdict(d) for d in self.dimensions],
        }


class ShadowGateV2:
    """4-dimensional promotion gate for continual adapter updates."""

    def __init__(
        self,
        *,
        max_anchor_bal_acc_drop: float = 0.02,
        max_anchor_logloss_increase: float = 0.08,
        max_healthy_fp_increase: float = 0.05,
    ):
        self.max_anchor_bal_acc_drop = max_anchor_bal_acc_drop
        self.max_anchor_logloss_increase = max_anchor_logloss_increase
        self.max_healthy_fp_increase = max_healthy_fp_increase

    def evaluate(
        self,
        *,
        plant_id: str,
        plugin_type: str,
        candidate_version: str,
        data_snapshot: str,
        # Dim 1: Held-out new/hard cases
        new_problem_y: list[int],
        incumbent_new_prob: list[float],
        candidate_new_prob: list[float],
        # Dim 2: Fixed balanced anchor set
        anchor_y: list[int],
        incumbent_anchor_prob: list[float],
        candidate_anchor_prob: list[float],
        # Dim 3: Multimodal Soil + vision.v1 joint cost totals
        incumbent_joint_cost: float,
        candidate_joint_cost: float,
        incumbent_conflict_caught: int,
        candidate_conflict_caught: int,
        total_conflicts: int,
        # Dim 4: Isolation & GGUF integrity
        other_plants_untouched: bool,
        gguf_integrity_ok: bool,
    ) -> ShadowGateReport:
        dims: list[GateDimensionResult] = []

        # --- Dim 1: Held-out new-problem generalization ---
        inc_new = compute_prob_metrics(new_problem_y, incumbent_new_prob)
        cand_new = compute_prob_metrics(new_problem_y, candidate_new_prob)
        d1_pass = (
            cand_new["bal_acc"] >= inc_new["bal_acc"]
            and cand_new["brier"] <= inc_new["brier"] + 0.01
            and (cand_new["recall"] > inc_new["recall"] or cand_new["bal_acc"] > inc_new["bal_acc"])
        )
        dims.append(
            GateDimensionResult(
                name="dim1_new_problem_generalization",
                passed=d1_pass,
                summary=(
                    f"Held-out Bal-Acc {inc_new['bal_acc']*100:.1f}% -> {cand_new['bal_acc']*100:.1f}%, "
                    f"Recall {inc_new['recall']*100:.1f}% -> {cand_new['recall']*100:.1f}%, "
                    f"Brier {inc_new['brier']:.4f} -> {cand_new['brier']:.4f}"
                ),
                details={"incumbent": inc_new, "candidate": cand_new},
            )
        )

        # --- Dim 2: Anchor anti-forgetting ---
        inc_anc = compute_prob_metrics(anchor_y, incumbent_anchor_prob)
        cand_anc = compute_prob_metrics(anchor_y, candidate_anchor_prob)
        bal_drop = inc_anc["bal_acc"] - cand_anc["bal_acc"]
        ll_inc = cand_anc["logloss"] - inc_anc["logloss"]
        fp_inc = cand_anc["fp_rate"] - inc_anc["fp_rate"]
        d2_pass = (
            bal_drop <= self.max_anchor_bal_acc_drop
            and ll_inc <= self.max_anchor_logloss_increase
            and fp_inc <= self.max_healthy_fp_increase
        )
        dims.append(
            GateDimensionResult(
                name="dim2_anchor_anti_forgetting",
                passed=d2_pass,
                summary=(
                    f"Anchor Bal-Acc {inc_anc['bal_acc']*100:.1f}% -> {cand_anc['bal_acc']*100:.1f}% "
                    f"(drop={bal_drop*100:+.1f}%), LogLoss {inc_anc['logloss']:.4f} -> {cand_anc['logloss']:.4f}, "
                    f"FP-Rate {inc_anc['fp_rate']*100:.1f}% -> {cand_anc['fp_rate']*100:.1f}%"
                ),
                details={"incumbent": inc_anc, "candidate": cand_anc},
            )
        )

        # --- Dim 3: Soil + vision.v1 multimodal joint cost ---
        cost_delta = round(candidate_joint_cost - incumbent_joint_cost, 3)
        d3_pass = (candidate_joint_cost < incumbent_joint_cost) and (candidate_conflict_caught >= incumbent_conflict_caught)
        dims.append(
            GateDimensionResult(
                name="dim3_soil_vision_joint_cost",
                passed=d3_pass,
                summary=(
                    f"Joint Cost {incumbent_joint_cost:.2f} -> {candidate_joint_cost:.2f} ({cost_delta:+.2f}), "
                    f"Multimodal Conflicts Caught {incumbent_conflict_caught}/{total_conflicts} -> "
                    f"{candidate_conflict_caught}/{total_conflicts}"
                ),
                details={
                    "incumbent_joint_cost": incumbent_joint_cost,
                    "candidate_joint_cost": candidate_joint_cost,
                    "cost_delta": cost_delta,
                    "incumbent_conflict_caught": incumbent_conflict_caught,
                    "candidate_conflict_caught": candidate_conflict_caught,
                    "total_conflicts": total_conflicts,
                },
            )
        )

        # --- Dim 4: Per-plant isolation & GGUF integrity ---
        d4_pass = bool(other_plants_untouched and gguf_integrity_ok)
        dims.append(
            GateDimensionResult(
                name="dim4_isolation_and_gguf_integrity",
                passed=d4_pass,
                summary=f"other_plants_untouched={other_plants_untouched}, gguf_integrity_ok={gguf_integrity_ok}",
                details={"other_plants_untouched": other_plants_untouched, "gguf_integrity_ok": gguf_integrity_ok},
            )
        )

        return ShadowGateReport(
            plant_id=plant_id,
            plugin_type=plugin_type,
            candidate_version=candidate_version,
            data_snapshot=data_snapshot,
            passed=all(d.passed for d in dims),
            dimensions=dims,
        )
