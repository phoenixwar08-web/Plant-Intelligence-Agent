"""
Train & Continually Evolve Incubated Plugin B (`soil3.soil_vision_monitor`)
on real `soil3` (soil + `vision.v1`) multimodal features extracted from frozen Qwen3.5-4B.

Demonstrates true continual learning on newly discovered real problems:
  - Stage 1 (Wave 1, Sep 17 - Nov 27, n=65): train initial `soil3_soil_vision_0.1.0_20261127.gguf`
  - Stage 2 (Wave 2, Nov 27 - Dec 07, n=36): shadow-run Wave 1 -> auto-capture unresolved hard cases
  - Stage 3A (Control): naive unweighted retrain from scratch
  - Stage 3B (Evolved): warm-start from Wave 1 + EWC anchoring + Anchor Replay + Hard-Case Upweighting
                        -> export `soil3_soil_vision_0.1.0_20261215.gguf`
  - Stage 4: Evaluate on strictly future blind test (Dec 07 - Dec 13, n=44) + Shadow Gate v2!
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent.parent
sys.path.insert(0, str(REPO / "outputs" / "adapter_v8"))

from shadow_gate import ShadowGateV2
from train_v8 import (
    compute_metrics,
    export_multimodule_gguf,
    load_head_weights,
    make_v8_forward,
    train_v8_adapter,
)

DATASET_PATH = ROOT / "real_data" / "plugin_b_dataset.json"
FEAT_NPZ = ROOT / "real_data" / "plugin_b_features.npz"
OUT_DIR = ROOT / "plugin_b_artifacts"


def predict_probs(adapted_head, state, a, r, ref, raw, idx: list[int]) -> np.ndarray:
    idx_t = torch.tensor(idx, dtype=torch.long)
    with torch.no_grad():
        logits = ref[idx_t] + (
            adapted_head(
                a[idx_t], r[idx_t],
                state["A_attn"], state["B_attn"],
                state["A_gate"], state["B_gate"],
                state["A_up"], state["B_up"],
                state["A_down"], state["B_down"],
            )
            - raw[idx_t]
        )
        return torch.sigmoid(logits[:, 1] - logits[:, 0]).numpy()


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    items = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    npz = np.load(FEAT_NPZ)
    assert list(npz["ids"]) == [x["id"] for x in items]

    a = torch.from_numpy(npz["a"])
    r = torch.from_numpy(npz["r"])
    ref = torch.from_numpy(npz["ref"])
    y = torch.tensor([x["y"] for x in items], dtype=torch.float32)

    ws = load_head_weights()
    bare_head, adapted_head = make_v8_forward(ws)
    with torch.no_grad():
        raw = bare_head(r)
        bare_probs = torch.sigmoid(ref[:, 1] - ref[:, 0]).numpy()

    w1_idx = [i for i, x in enumerate(items) if x["split"] == "wave1"]
    w2_idx = [i for i, x in enumerate(items) if x["split"] == "wave2"]
    te_idx = [i for i, x in enumerate(items) if x["split"] == "test"]

    # Split Wave 1 into train (80%) and validation/anchor (20%, balanced)
    w1_pos = [i for i in w1_idx if items[i]["y"] == 1]
    w1_neg = [i for i in w1_idx if items[i]["y"] == 0]
    va1_idx = w1_pos[-4:] + w1_neg[-8:]
    tr1_idx = [i for i in w1_idx if i not in va1_idx]
    anchor_idx = va1_idx  # Fixed balanced historical anchor set from Wave 1

    print(f"Splits: tr1={len(tr1_idx)}, anchor/va1={len(anchor_idx)}, wave2={len(w2_idx)}, future_test={len(te_idx)}")

    # --- Stage 1: Train Plugin B Wave 1 (0.1.0_20261127) ---
    state_w1, ep_w1, _, _ = train_v8_adapter(
        adapted_head, a, r, ref, raw, y,
        tr_idx=tr1_idx, va_idx=va1_idx,
        rank=8, epochs=65, lr=0.0018, wd=0.04, seed=42,
    )
    gguf_w1 = OUT_DIR / "soil3_soil_vision_0.1.0_20261127.gguf"
    params_w1 = export_multimodule_gguf(state_w1, rank=8, path=gguf_w1)

    p_w1_w2 = predict_probs(adapted_head, state_w1, a, r, ref, raw, w2_idx)
    p_w1_te = predict_probs(adapted_head, state_w1, a, r, ref, raw, te_idx)
    p_w1_an = predict_probs(adapted_head, state_w1, a, r, ref, raw, anchor_idx)

    # --- Stage 2: Shadow Run Wave 1 on Wave 2 -> Auto-capture Hard Cases ---
    hard_cases = []
    hard_idx = []
    for loc_i, glob_i in enumerate(w2_idx):
        p = float(p_w1_w2[loc_i])
        yt = int(items[glob_i]["y"])
        pred = 1 if p >= 0.5 else 0
        reasons = []
        if pred != yt:
            reasons.append("post_hoc_falsified_fn" if yt == 1 else "post_hoc_falsified_fp")
        if 0.35 <= p <= 0.65:
            reasons.append("probability_gray_zone")
        if reasons:
            hard_idx.append(glob_i)
            hard_cases.append({
                "id": items[glob_i]["id"],
                "at": items[glob_i]["at"],
                "y": yt,
                "wave1_prob": round(p, 4),
                "cluster": items[glob_i]["cluster"],
                "reasons": reasons,
            })
    (OUT_DIR / "plugin_b_hard_case_pool.json").write_text(
        json.dumps(hard_cases, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Wave 2 shadow run captured {len(hard_cases)}/{len(w2_idx)} unresolved hard cases.")

    # --- Stage 3A: Naive Unweighted Retrain from scratch (Control) ---
    tr_all = tr1_idx + w2_idx
    state_naive, ep_naive, _, _ = train_v8_adapter(
        adapted_head, a, r, ref, raw, y,
        tr_idx=tr_all, va_idx=va1_idx,
        rank=8, epochs=65, lr=0.0018, wd=0.04, seed=99,
    )
    gguf_naive = OUT_DIR / "soil3_soil_vision_naive.gguf"
    export_multimodule_gguf(state_naive, rank=8, path=gguf_naive)
    p_naive_te = predict_probs(adapted_head, state_naive, a, r, ref, raw, te_idx)
    p_naive_an = predict_probs(adapted_head, state_naive, a, r, ref, raw, anchor_idx)

    # --- Stage 3B: Continual Evolution (Warm-start from Wave 1 + EWC + Anchor Replay + Hard-Case Upweight) ---
    tr_guided = tr1_idx + w2_idx
    weights = []
    hard_set = set(hard_idx)
    for gi in tr_guided:
        if gi in hard_set:
            weights.append(2.5)
        else:
            weights.append(1.0)
    w_t = torch.tensor(weights, dtype=torch.float32)

    state_w2, ep_w2, _, _ = train_v8_adapter(
        adapted_head, a, r, ref, raw, y,
        tr_idx=tr_guided, va_idx=va1_idx,
        anchor_idx=anchor_idx,
        sample_weights=w_t,
        init_state=state_w1,
        ewc_lambda=0.03,
        rank=8, epochs=45, lr=0.0010, wd=0.04, seed=42,
    )
    gguf_w2 = OUT_DIR / "soil3_soil_vision_0.1.0_20261215.gguf"
    params_w2 = export_multimodule_gguf(state_w2, rank=8, path=gguf_w2)
    p_w2_te = predict_probs(adapted_head, state_w2, a, r, ref, raw, te_idx)
    p_w2_an = predict_probs(adapted_head, state_w2, a, r, ref, raw, anchor_idx)

    y_te = np.array([items[i]["y"] for i in te_idx])
    y_an = np.array([items[i]["y"] for i in anchor_idx])

    m_bare = compute_metrics(y_te, bare_probs[te_idx])
    m_w1 = compute_metrics(y_te, p_w1_te)
    m_naive = compute_metrics(y_te, p_naive_te)
    m_w2 = compute_metrics(y_te, p_w2_te)

    # Compute multimodal asymmetric risk cost on future blind test (missed anomaly=3.0, false alarm=1.0)
    def multimodal_cost(y_arr, p_arr):
        cost = 0.0
        caught = 0
        total_pos = int((y_arr == 1).sum())
        for yt, pr in zip(y_arr, p_arr):
            pred = 1 if pr >= 0.5 else 0
            if yt == 1 and pred == 1:
                caught += 1
            elif yt == 1 and pred == 0:
                cost += 3.0
            elif yt == 0 and pred == 1:
                cost += 1.0
        return round(cost, 3), caught, total_pos

    c_w1, caught_w1, tot_pos = multimodal_cost(y_te, p_w1_te)
    c_w2, caught_w2, _ = multimodal_cost(y_te, p_w2_te)
    c_naive, caught_naive, _ = multimodal_cost(y_te, p_naive_te)

    gate = ShadowGateV2()
    gate_w2 = gate.evaluate(
        plant_id="soil3",
        plugin_type="soil_vision_monitor",
        candidate_version="0.1.0",
        data_snapshot="20261215",
        new_problem_y=y_te.tolist(),
        incumbent_new_prob=p_w1_te.tolist(),
        candidate_new_prob=p_w2_te.tolist(),
        anchor_y=y_an.tolist(),
        incumbent_anchor_prob=p_w1_an.tolist(),
        candidate_anchor_prob=p_w2_an.tolist(),
        incumbent_joint_cost=c_w1,
        candidate_joint_cost=c_w2,
        incumbent_conflict_caught=caught_w1,
        candidate_conflict_caught=caught_w2,
        total_conflicts=tot_pos,
        other_plants_untouched=True,
        gguf_integrity_ok=gguf_w2.exists() and params_w2 == 335872,
    )

    summary = {
        "params": params_w2,
        "gguf_bytes": gguf_w2.stat().st_size,
        "hard_cases_captured_in_wave2": len(hard_cases),
        "future_blind_test_n": len(te_idx),
        "metrics_future_blind_test": {
            "bare_qwen": m_bare,
            "wave1_0_1_0_20261127": m_w1,
            "naive_retrain_control": m_naive,
            "wave2_ewc_0_1_0_20261215": m_w2,
        },
        "multimodal_cost": {
            "wave1": {"cost": c_w1, "caught": caught_w1, "total_pos": tot_pos},
            "naive": {"cost": c_naive, "caught": caught_naive, "total_pos": tot_pos},
            "wave2_ewc": {"cost": c_w2, "caught": caught_w2, "total_pos": tot_pos},
        },
        "shadow_gate_v2": gate_w2.to_dict(),
    }
    (OUT_DIR / "plugin_b_training_report.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print("\n=== PLUGIN B (SOIL + VISION.V1) FUTURE BLIND TEST (n=44, Dec 07 - Dec 13) ===")
    for name, m in summary["metrics_future_blind_test"].items():
        print(f"  {name:26s}: Acc={m['acc']*100:5.1f}% | Bal-Acc={m['bal_acc']*100:5.1f}% | Rec={m['recall']*100 if m['recall'] is not None else 0:5.1f}% | Spec={m['specificity']*100 if m['specificity'] is not None else 0:5.1f}% | F1={m['f1']}")
    print(f"\nMultimodal Risk Cost: Wave1={c_w1} ({caught_w1}/{tot_pos}) -> Wave2 EWC={c_w2} ({caught_w2}/{tot_pos}) | Naive={c_naive} ({caught_naive}/{tot_pos})")
    print(f"Shadow Gate v2 PASSED: {gate_w2.passed}")
    for d in gate_w2.dimensions:
        print(f"  [{'PASS' if d.passed else 'FAIL'}] {d.name}: {d.summary}")


if __name__ == "__main__":
    main()
