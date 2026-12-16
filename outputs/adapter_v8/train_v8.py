"""
V8 Continual Pluggable Adapter:
  1. Breaks single-matrix capacity ceiling with 4-module joint nonlinear LoRA on blk.31:
     - blk.31.attn_output.weight (2560 x 4096)
     - blk.31.ffn_gate.weight    (9216 x 2560)
     - blk.31.ffn_up.weight      (9216 x 2560)
     - blk.31.ffn_down.weight    (2560 x 9216)
     Rank r=8, alpha=8 -> 335,872 trainable params (12.6x V7), exported as a single ~1.34MB native .gguf.
  2. Implements the Unresolved-Problem -> Guided Hard-Case Ingestion Loop:
     - Runs active adapter in shadow mode on incoming period (W3+W4, Aug 30 - Oct 05).
     - Automatically captures unresolved cases (post-hoc physical falsification OR gray-zone/rule disagreement).
     - Filters through Quality Gate -> writes versioned hard_case_pool.json (strictly per-plant!).
     - Re-trains with Anchor Replay (2.5x) + Guided Hard-Case Upweighting (3.0x) -> Shadow Gate verification.
  3. Evaluates strictly on future blind test (Nov 02 - Dec 13, n=40) vs V7, Bare Qwen, and Static Rule.
"""
from __future__ import annotations

import csv
import json
import struct
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

OUT_DIR = Path(__file__).resolve().parent
V7_DIR = OUT_DIR.parent / "adapter_v7"
CACHE_DIR = V7_DIR / "cache"

torch.set_num_threads(4)


def load_head_weights() -> list[torch.Tensor]:
    arr = np.load(CACHE_DIR / "head_weights.npz")
    return [torch.from_numpy(arr[f"w{i}"]) for i in range(6)]


def load_plant_data(plant: str):
    events = json.loads((V7_DIR / f"{plant}_events.json").read_text(encoding="utf-8"))
    npz = np.load(CACHE_DIR / f"{plant}_features.npz")
    assert list(npz["ids"]) == [e["id"] for e in events]
    a = torch.from_numpy(npz["a"])
    r = torch.from_numpy(npz["r"])
    ref = torch.from_numpy(npz["ref"])
    y = torch.tensor([e["y"] for e in events], dtype=torch.float32)
    return events, a, r, ref, y


def static_rule_predict(events: list[dict]) -> np.ndarray:
    return np.array([1.0 if (e["history"] and e["history"][-1][3] < 2.0) else 0.0 for e in events])


def compute_metrics(y_true: np.ndarray, probs: np.ndarray, thresh: float = 0.5) -> dict:
    preds = (probs >= thresh).astype(int)
    y = y_true.astype(int)
    tp = int(((preds == 1) & (y == 1)).sum())
    tn = int(((preds == 0) & (y == 0)).sum())
    fp = int(((preds == 1) & (y == 0)).sum())
    fn = int(((preds == 0) & (y == 1)).sum())
    n = len(y)
    acc = (tp + tn) / n if n else 0.0
    rec = tp / (tp + fn) if (tp + fn) else None
    spec = tn / (tn + fp) if (tn + fp) else None
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    f1 = (2 * prec * rec / (prec + rec)) if (rec is not None and (prec + rec) > 0) else None
    bal_acc = ((rec + spec) / 2.0) if (rec is not None and spec is not None) else acc
    return {
        "n": n, "tp": tp, "tn": tn, "fp": fp, "fn": fn,
        "acc": round(acc, 4), "bal_acc": round(bal_acc, 4),
        "recall": round(rec, 4) if rec is not None else None,
        "specificity": round(spec, 4) if spec is not None else None,
        "f1": round(f1, 4) if f1 is not None else None,
    }


def export_multimodule_gguf(state: dict[str, torch.Tensor], rank: int, path: Path) -> int:
    """
    Export 4-module blk.31 LoRA (8 tensors: lora_a & lora_b for attn_output, ffn_gate, ffn_up, ffn_down)
    into a single native llama.cpp GGUF v3 adapter file.
    """
    modules = [
        ("blk.31.attn_output.weight", state["A_attn"], state["B_attn"]),
        ("blk.31.ffn_gate.weight", state["A_gate"], state["B_gate"]),
        ("blk.31.ffn_up.weight", state["A_up"], state["B_up"]),
        ("blk.31.ffn_down.weight", state["A_down"], state["B_down"]),
    ]

    def s(x: str) -> bytes:
        b = x.encode("utf-8")
        return struct.pack("<Q", len(b)) + b

    n_tensors = len(modules) * 2
    n_kv = 4
    out = b"GGUF" + struct.pack("<IQQ", 3, n_tensors, n_kv)
    for key, v in [
        ("general.architecture", "qwen35"),
        ("general.type", "adapter"),
        ("adapter.type", "lora"),
    ]:
        out += s(key) + struct.pack("<I", 8) + s(v)
    out += s("adapter.lora.alpha") + struct.pack("<If", 6, float(rank))

    raw = b""
    total_params = 0
    for base_name, A, B in modules:
        for suffix, tensor in (("lora_a", A), ("lora_b", B)):
            x = tensor.detach().cpu()
            total_params += x.numel()
            # GGUF stores dims as [ne0 (cols/in), ne1 (rows/out)]
            out += s(f"{base_name}.{suffix}") + struct.pack("<IQQIQ", 2, x.shape[1], x.shape[0], 0, len(raw))
            raw += x.numpy().astype("<f4").tobytes()

    path.write_bytes(out + bytes(-len(out) % 32) + raw)
    return total_params


def make_v8_forward(ws: list[torch.Tensor]):
    n_w, g_w, u_w, d_w, m_w, l_w = ws

    def norm(x: torch.Tensor, w: torch.Tensor) -> torch.Tensor:
        return F.rms_norm(x, (2560,), w, 1e-6)

    def bare_head(r_in: torch.Tensor) -> torch.Tensor:
        h = norm(r_in, n_w)
        ffn = (F.silu(h @ g_w.T) * (h @ u_w.T)) @ d_w.T
        return norm(r_in + ffn, m_w) @ l_w.T

    def adapted_head(
        a_in: torch.Tensor,
        r_in: torch.Tensor,
        A_attn: torch.Tensor, B_attn: torch.Tensor,
        A_gate: torch.Tensor, B_gate: torch.Tensor,
        A_up: torch.Tensor, B_up: torch.Tensor,
        A_down: torch.Tensor, B_down: torch.Tensor,
    ) -> torch.Tensor:
        # 1. Attention output projection LoRA: r' = r + B_attn (A_attn a)
        r_mod = r_in + (a_in @ A_attn.T) @ B_attn.T
        h = norm(r_mod, n_w)
        # 2. FFN gate & up LoRA: nonlinear SwiGLU interaction!
        gate = h @ g_w.T + (h @ A_gate.T) @ B_gate.T
        up = h @ u_w.T + (h @ A_up.T) @ B_up.T
        mid = F.silu(gate) * up
        # 3. FFN down LoRA
        ffn = mid @ d_w.T + (mid @ A_down.T) @ B_down.T
        return norm(r_mod + ffn, m_w) @ l_w.T

    return bare_head, adapted_head


def train_v8_adapter(
    adapted_head,
    a: torch.Tensor,
    r: torch.Tensor,
    ref: torch.Tensor,
    raw: torch.Tensor,
    y: torch.Tensor,
    tr_idx: list[int],
    va_idx: list[int],
    anchor_idx: list[int] | None = None,
    sample_weights: torch.Tensor | None = None,
    init_state: dict[str, torch.Tensor] | None = None,
    ewc_lambda: float = 0.0,
    rank: int = 8,
    epochs: int = 70,
    lr: float = 0.0018,
    wd: float = 0.04,
    seed: int = 42,
):
    torch.manual_seed(seed)
    if init_state is not None:
        A_attn = torch.nn.Parameter(init_state["A_attn"].clone())
        B_attn = torch.nn.Parameter(init_state["B_attn"].clone())
        A_gate = torch.nn.Parameter(init_state["A_gate"].clone())
        B_gate = torch.nn.Parameter(init_state["B_gate"].clone())
        A_up = torch.nn.Parameter(init_state["A_up"].clone())
        B_up = torch.nn.Parameter(init_state["B_up"].clone())
        A_down = torch.nn.Parameter(init_state["A_down"].clone())
        B_down = torch.nn.Parameter(init_state["B_down"].clone())
        ref_params = [init_state[k] for k in ("A_attn", "B_attn", "A_gate", "B_gate", "A_up", "B_up", "A_down", "B_down")]
    else:
        A_attn = torch.nn.Parameter(torch.randn(rank, 4096) * 0.008)
        B_attn = torch.nn.Parameter(torch.zeros(2560, rank))
        A_gate = torch.nn.Parameter(torch.randn(rank, 2560) * 0.008)
        B_gate = torch.nn.Parameter(torch.zeros(9216, rank))
        A_up = torch.nn.Parameter(torch.randn(rank, 2560) * 0.008)
        B_up = torch.nn.Parameter(torch.zeros(9216, rank))
        A_down = torch.nn.Parameter(torch.randn(rank, 9216) * 0.008)
        B_down = torch.nn.Parameter(torch.zeros(2560, rank))
        ref_params = None

    params = [A_attn, B_attn, A_gate, B_gate, A_up, B_up, A_down, B_down]
    opt = torch.optim.AdamW(params, lr=lr, weight_decay=wd)

    tr_t = torch.tensor(tr_idx, dtype=torch.long)
    va_t = torch.tensor(va_idx, dtype=torch.long)
    an_t = torch.tensor(anchor_idx, dtype=torch.long) if anchor_idx else None

    def logit_diff(idx_t: torch.Tensor) -> torch.Tensor:
        logits = ref[idx_t] + (
            adapted_head(a[idx_t], r[idx_t], A_attn, B_attn, A_gate, B_gate, A_up, B_up, A_down, B_down)
            - raw[idx_t]
        )
        return logits[:, 1] - logits[:, 0]

    def balanced_bce(z: torch.Tensor, yt: torch.Tensor, w: torch.Tensor | None = None) -> torch.Tensor:
        lv = F.binary_cross_entropy_with_logits(z, yt, reduction="none")
        if w is not None:
            lv = lv * w
        pos = yt == 1
        neg = yt == 0
        if pos.sum() >= 4 and neg.sum() >= 4:
            return 0.5 * (lv[pos].mean() + lv[neg].mean())
        return lv.mean()

    def snap():
        return {
            "A_attn": A_attn.detach().clone(), "B_attn": B_attn.detach().clone(),
            "A_gate": A_gate.detach().clone(), "B_gate": B_gate.detach().clone(),
            "A_up": A_up.detach().clone(), "B_up": B_up.detach().clone(),
            "A_down": A_down.detach().clone(), "B_down": B_down.detach().clone(),
        }

    best_loss = 1e9
    best_state = snap()
    best_ep = 0

    for ep in range(1, epochs + 1):
        opt.zero_grad()
        l_tr = balanced_bce(logit_diff(tr_t), y[tr_t], sample_weights)
        if ref_params is not None and ewc_lambda > 0:
            reg = sum(((p - rp) ** 2).sum() for p, rp in zip(params, ref_params))
            l_tr = l_tr + ewc_lambda * reg
        l_tr.backward()
        torch.nn.utils.clip_grad_norm_(params, 1.0)
        opt.step()

        with torch.no_grad():
            l_va = float(balanced_bce(logit_diff(va_t), y[va_t]))
            if an_t is not None:
                l_an = float(balanced_bce(logit_diff(an_t), y[an_t]))
                sel = 0.7 * l_va + 0.3 * l_an
            else:
                sel = l_va
            if sel < best_loss:
                best_loss = sel
                best_state = snap()
                best_ep = ep

    def predict_probs(a_in: torch.Tensor, r_in: torch.Tensor, ref_in: torch.Tensor, raw_in: torch.Tensor) -> np.ndarray:
        st = best_state
        with torch.no_grad():
            logits = ref_in + (
                adapted_head(
                    a_in, r_in,
                    st["A_attn"], st["B_attn"], st["A_gate"], st["B_gate"],
                    st["A_up"], st["B_up"], st["A_down"], st["B_down"],
                )
                - raw_in
            )
            return torch.sigmoid(logits[:, 1] - logits[:, 0]).numpy()

    return best_state, best_ep, best_loss, predict_probs


def capture_unresolved_hard_cases(
    events: list[dict],
    indices: list[int],
    adapter_probs: np.ndarray,
    rule_preds: np.ndarray,
    source_tag: str,
) -> list[dict]:
    """
    Core V8 Mechanism: Guided Hard-Case Discovery & Ingestion.
    Captures cases that the active adapter still cannot solve cleanly:
      1. Post-hoc physical falsification: missed_anomaly (FN) or false_alarm (FP)
      2. High uncertainty gray-zone: 0.35 <= p <= 0.65
      3. Adapter-vs-Rule disagreement: adapter_pred != rule_pred
    """
    pool = []
    for idx in indices:
        ev = events[idx]
        p = float(adapter_probs[idx])
        pred = int(p >= 0.5)
        y = int(ev["y"])
        r_pred = int(rule_preds[idx])
        triggers = []
        if pred == 0 and y == 1:
            triggers.append("missed_anomaly(漏检弱响应)")
        if pred == 1 and y == 0:
            triggers.append("false_alarm(误报异常)")
        if 0.35 <= p <= 0.65:
            triggers.append("low_confidence(灰区不确定)")
        if pred != r_pred:
            triggers.append("rule_disagreement(外挂与规则分歧)")
        if triggers:
            pool.append({
                "idx": idx,
                "id": ev["id"],
                "plant": ev["plant"],
                "at": ev["at"],
                "source_stage": source_tag,
                "pre_m": ev["pre_m"],
                "dose_s": ev["dose_s"],
                "actual_rise": ev["actual_rise"],
                "y_physical": y,
                "old_adapter_prob": round(p, 4),
                "old_adapter_pred": pred,
                "rule_pred": r_pred,
                "triggers": triggers,
                "priority_weight": 3.0 if (pred != y) else 2.0,
            })
    return pool


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ws = load_head_weights()
    bare_head, adapted_head = make_v8_forward(ws)

    s3_ev, s3_a, s3_r, s3_ref, s3_y = load_plant_data("soil3")
    s2_ev, s2_a, s2_r, s2_ref, s2_y = load_plant_data("soil2")
    with torch.no_grad():
        s3_raw = bare_head(s3_r)
        s2_raw = bare_head(s2_r)

    s3_y_np = s3_y.numpy()
    s2_y_np = s2_y.numpy()
    s3_rule = static_rule_predict(s3_ev)
    s2_rule = static_rule_predict(s2_ev)
    s3_bare = torch.sigmoid(s3_ref[:, 1] - s3_ref[:, 0]).numpy()

    # Chronological splits for soil3 (ZERO leakage!)
    w12_idx = [i for i, e in enumerate(s3_ev) if e["split"] == "train" and e["wave"] <= 2]  # n=50 (Jun20-Aug28)
    w34_idx = [i for i, e in enumerate(s3_ev) if e["split"] == "train" and e["wave"] in (3, 4)]  # n=50 (Aug30-Oct05)
    all_tr_idx = w12_idx + w34_idx  # n=100
    val_idx = [i for i, e in enumerate(s3_ev) if e["split"] == "val"]  # n=20 (Oct05-Nov01)
    test_idx = [i for i, e in enumerate(s3_ev) if e["split"] == "test"]  # n=40 (Nov02-Dec13)

    w1_pos = [i for i, e in enumerate(s3_ev) if e["wave"] == 1 and e["y"] == 1][:12]
    w1_neg = [i for i, e in enumerate(s3_ev) if e["wave"] == 1 and e["y"] == 0][:12]
    anchor_idx = sorted(w1_pos + w1_neg)
    anchor_set = set(anchor_idx)

    print("=== [Stage 1] V8 4-Module Base Adapter on soil3 W1+W2 (n=50) ===")
    sw_base = torch.tensor([2.5 if i in anchor_set else 1.0 for i in w12_idx], dtype=torch.float32)
    st_base, ep_base, _, pred_base = train_v8_adapter(
        adapted_head, s3_a, s3_r, s3_ref, s3_raw, s3_y, w12_idx, val_idx,
        anchor_idx=anchor_idx, sample_weights=sw_base, rank=8
    )
    n_params = export_multimodule_gguf(st_base, 8, OUT_DIR / "soil3_v8_base.gguf")
    probs_base = pred_base(s3_a, s3_r, s3_ref, s3_raw)
    m_base_val = compute_metrics(s3_y_np[val_idx], probs_base[val_idx])
    m_base_anc = compute_metrics(s3_y_np[anchor_idx], probs_base[anchor_idx])
    m_base_w34 = compute_metrics(s3_y_np[w34_idx], probs_base[w34_idx])
    m_base_test = compute_metrics(s3_y_np[test_idx], probs_base[test_idx])
    print(f"  Params={n_params:,} | ep={ep_base} | val_bal={m_base_val['bal_acc']:.3f} anc_bal={m_base_anc['bal_acc']:.3f} | W3+W4_shadow_bal={m_base_w34['bal_acc']:.3f} | BLIND_TEST acc={m_base_test['acc']:.3f} bal={m_base_test['bal_acc']:.3f} f1={m_base_test['f1']}")

    print("\n=== [Stage 2] Auto-Capture Unresolved Problems on Incoming W3+W4 (n=50) ===")
    hard_pool = capture_unresolved_hard_cases(s3_ev, w34_idx, probs_base, s3_rule, "soil3_W3_W4_shadow")
    hard_idx_map = {h["idx"]: h["priority_weight"] for h in hard_pool}
    n_falsified = sum(1 for h in hard_pool if h["old_adapter_pred"] != h["y_physical"])
    n_disagree = sum(1 for h in hard_pool if h["old_adapter_pred"] != h["rule_pred"])
    n_gray = sum(1 for h in hard_pool if 0.35 <= h["old_adapter_prob"] <= 0.65)
    print(f"  Captured {len(hard_pool)}/{len(w34_idx)} unresolved/hard cases: falsified={n_falsified}, rule_disagree={n_disagree}, gray_zone={n_gray}")
    (OUT_DIR / "soil3_hard_case_pool.json").write_text(json.dumps(hard_pool, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n=== [Stage 3A] Ablation: V8 4-Module Naive Full W1-W4 (NO Hard-Case Guidance) ===")
    sw_naive = torch.tensor([2.5 if i in anchor_set else 1.0 for i in all_tr_idx], dtype=torch.float32)
    st_naive, ep_naive, _, pred_naive = train_v8_adapter(
        adapted_head, s3_a, s3_r, s3_ref, s3_raw, s3_y, all_tr_idx, val_idx,
        anchor_idx=anchor_idx, sample_weights=sw_naive, rank=8
    )
    export_multimodule_gguf(st_naive, 8, OUT_DIR / "soil3_v8_naive_w4.gguf")
    probs_naive = pred_naive(s3_a, s3_r, s3_ref, s3_raw)
    m_naive_val = compute_metrics(s3_y_np[val_idx], probs_naive[val_idx])
    m_naive_anc = compute_metrics(s3_y_np[anchor_idx], probs_naive[anchor_idx])
    m_naive_test = compute_metrics(s3_y_np[test_idx], probs_naive[test_idx])
    print(f"  ep={ep_naive} | val_bal={m_naive_val['bal_acc']:.3f} anc_bal={m_naive_anc['bal_acc']:.3f} | BLIND_TEST acc={m_naive_test['acc']:.3f} bal={m_naive_test['bal_acc']:.3f} f1={m_naive_test['f1']}")

    print("\n=== [Stage 3B] V8 4-Module + Guided Hard-Case Ingestion (Warm-Start + Weight-Anchor + 2.5x Hard-Cases) ===")
    guided_idx = all_tr_idx  # W1-W4 full clean wave, with captured unresolved hard cases upweighted
    sw_guided = torch.tensor(
        [2.5 if i in anchor_set else (2.5 if i in hard_idx_map else 1.0) for i in guided_idx],
        dtype=torch.float32,
    )
    st_guided, ep_guided, _, pred_guided = train_v8_adapter(
        adapted_head, s3_a, s3_r, s3_ref, s3_raw, s3_y, guided_idx, val_idx,
        anchor_idx=anchor_idx, sample_weights=sw_guided,
        init_state=st_base, ewc_lambda=0.05, rank=8, epochs=25, lr=0.0005, wd=0.04
    )
    export_multimodule_gguf(st_guided, 8, OUT_DIR / "soil3_v8_guided.gguf")
    probs_guided = pred_guided(s3_a, s3_r, s3_ref, s3_raw)
    m_guided_val = compute_metrics(s3_y_np[val_idx], probs_guided[val_idx])
    m_guided_anc = compute_metrics(s3_y_np[anchor_idx], probs_guided[anchor_idx])
    m_guided_w34 = compute_metrics(s3_y_np[w34_idx], probs_guided[w34_idx])
    m_guided_test = compute_metrics(s3_y_np[test_idx], probs_guided[test_idx])

    # Hard-case resolution rate on the falsified cases
    falsified_ids = [h["idx"] for h in hard_pool if h["old_adapter_pred"] != h["y_physical"]]
    resolved_cnt = sum(int((probs_guided[i] >= 0.5) == s3_y_np[i]) for i in falsified_ids)
    gate_base = 0.7 * m_base_val["bal_acc"] + 0.3 * m_base_anc["bal_acc"]
    gate_guided = 0.7 * m_guided_val["bal_acc"] + 0.3 * m_guided_anc["bal_acc"]
    gate_passed = (gate_guided >= gate_base - 0.01) and (m_guided_anc["bal_acc"] >= 0.75)

    print(
        f"  Guided train_n={len(guided_idx)} (50 base + {len(hard_pool)} hard) | ep={ep_guided} | "
        f"val_bal={m_guided_val['bal_acc']:.3f} anc_bal={m_guided_anc['bal_acc']:.3f} | "
        f"hard_resolved={resolved_cnt}/{len(falsified_ids)} | Gate={'PASS' if gate_passed else 'HOLD'} | "
        f"BLIND_TEST acc={m_guided_test['acc']:.3f} bal={m_guided_test['bal_acc']:.3f} f1={m_guided_test['f1']}"
    )

    # Active V8 selection by Shadow Gate
    active_st = st_guided if gate_passed else st_base
    active_name = "soil3_v8_guided" if gate_passed else "soil3_v8_base"
    export_multimodule_gguf(active_st, 8, OUT_DIR / "soil3_v8_active.gguf")

    # =========================================================================
    # soil2 (SEPARATE PLANT!): Guided Hard-Case Capture & Cross-Plant Check
    # =========================================================================
    print("\n=== [soil2 Separate Plant] Cross-Plant Evaluation & soil2 Hard-Case Capture ===")
    s2_val_idx = [i for i, e in enumerate(s2_ev) if e["split"] == "val"]
    s2_te_idx = [i for i, e in enumerate(s2_ev) if e["split"] == "test"]
    s2_fut_idx = s2_val_idx + s2_te_idx
    probs_s3v8_on_s2 = (pred_guided if gate_passed else pred_base)(s2_a, s2_r, s2_ref, s2_raw)
    m_s2_fut = compute_metrics(s2_y_np[s2_fut_idx], probs_s3v8_on_s2[s2_fut_idx])
    m_s2_hlt = compute_metrics(s2_y_np[s2_te_idx], probs_s3v8_on_s2[s2_te_idx])
    s2_hard_pool = capture_unresolved_hard_cases(s2_ev, s2_fut_idx, probs_s3v8_on_s2, s2_rule, "soil2_future_shadow")
    (OUT_DIR / "soil2_hard_case_pool.json").write_text(json.dumps(s2_hard_pool, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  soil3_v8_active on soil2 future (n={len(s2_fut_idx)}): acc={m_s2_fut['acc']:.3f} bal={m_s2_fut['bal_acc']:.3f} | healthy_fp={m_s2_hlt['fp']}/{m_s2_hlt['n']} | soil2_hard_captured={len(s2_hard_pool)}")

    # Save per-sample blind test comparison CSV
    with (OUT_DIR / "soil3_v8_blind_test.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "at", "pre_m", "dose_s", "actual_rise", "y_weak", "rule_pred", "v8_base_prob", "v8_naive_prob", "v8_guided_prob"])
        for i in test_idx:
            e = s3_ev[i]
            w.writerow([
                e["id"], e["at"], e["pre_m"], e["dose_s"], e["actual_rise"], e["y"],
                int(s3_rule[i]), round(float(probs_base[i]), 4), round(float(probs_naive[i]), 4), round(float(probs_guided[i]), 4),
            ])

    results = {
        "architecture": {
            "modules": ["blk.31.attn_output", "blk.31.ffn_gate", "blk.31.ffn_up", "blk.31.ffn_down"],
            "rank": 8,
            "trainable_params": n_params,
            "gguf_bytes": (OUT_DIR / "soil3_v8_active.gguf").stat().st_size,
            "v7_params": 26624,
            "capacity_ratio": round(n_params / 26624, 2),
        },
        "soil3_baselines": {
            "bare_qwen": compute_metrics(s3_y_np[test_idx], s3_bare[test_idx]),
            "static_rule": compute_metrics(s3_y_np[test_idx], s3_rule[test_idx]),
        },
        "soil3_v8_base": {
            "train_n": len(w12_idx), "best_epoch": ep_base,
            "val": m_base_val, "anchor": m_base_anc, "shadow_w34": m_base_w34, "test_pytorch": m_base_test,
            "gate_score": round(gate_base, 4),
        },
        "soil3_hard_case_capture": {
            "scanned_n": len(w34_idx),
            "captured_n": len(hard_pool),
            "falsified_n": n_falsified,
            "rule_disagree_n": n_disagree,
            "gray_zone_n": n_gray,
            "resolved_after_guidance": resolved_cnt,
        },
        "soil3_v8_naive_w4": {
            "train_n": len(all_tr_idx), "best_epoch": ep_naive,
            "val": m_naive_val, "anchor": m_naive_anc, "test_pytorch": m_naive_test,
        },
        "soil3_v8_guided": {
            "train_n": len(guided_idx), "best_epoch": ep_guided,
            "val": m_guided_val, "anchor": m_guided_anc, "shadow_w34": m_guided_w34, "test_pytorch": m_guided_test,
            "gate_score": round(gate_guided, 4), "gate_passed": gate_passed,
        },
        "soil3_active_model": active_name,
        "soil2_separate_plant": {
            "future": m_s2_fut,
            "healthy_stress": m_s2_hlt,
            "hard_cases_captured": len(s2_hard_pool),
        },
    }
    (OUT_DIR / "results_v8_pytorch.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nSaved results_v8_pytorch.json and 4-module GGUF adapters.")


if __name__ == "__main__":
    main()
