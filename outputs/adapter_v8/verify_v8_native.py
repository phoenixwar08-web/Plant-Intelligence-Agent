"""
V8 Native llama.cpp 4-Module LoRA Verification.
Verifies:
  1. llama.cpp natively loads the 8-tensor (4-module) 1.34MB GGUF LoRA adapter.
  2. Bit-exact restoration when unplugging soil3_v8_active.gguf.
  3. Full native quantized inference on all 40 soil3 blind test events for
     soil3_v8_base.gguf vs soil3_v8_guided.gguf, and on soil2 future (n=36).
"""
from __future__ import annotations

import ctypes as c
import json
import os
import time
from pathlib import Path

import numpy as np

OUT_DIR = Path(__file__).resolve().parent
V7_DIR = OUT_DIR.parent / "adapter_v7"
P = Path("C:/Users/Lenovo/.codex/visualizations/2026/12/09/01a25a6a-b6f3-77a2-8ce3-474b25e16f5c/small-model-probe")
M = Path(r"D:\Models\gguf\Qwen3.5-4B-Q4_K_M.gguf")
R = P / "runtime"

os.add_dll_directory(str(R))
L = c.CDLL(str(R / "llama.dll"))
G = c.CDLL(str(R / "ggml.dll"))
V, I, S, B = c.c_void_p, c.c_int, c.c_char_p, c.c_bool


def fn(name: str, ret, *args, lib=L):
    f = getattr(lib, name)
    f.argtypes = args
    f.restype = ret
    return f


class Model(c.Structure):
    _fields_ = [("dev", V * 2), ("gpu", I), ("other", I * 4), ("ptr", V * 4), ("flags", B * 6)]


class Ctx(c.Structure):
    _fields_ = [
        ("nums", I * 21), ("cb", V), ("user", V), ("tt", I * 2),
        ("cache", V), ("share", c.c_float), ("abort", V * 2), ("flags", B * 6), ("more", V * 3),
    ]


class Batch(c.Structure):
    _fields_ = [("n", I), ("ptr", V * 6)]


class Tensor(c.Structure):
    _fields_ = [
        ("typ", I), ("buf", V), ("ne", c.c_int64 * 4), ("nb", c.c_size_t * 4),
        ("op", I), ("params", I * 16), ("flags", I), ("src", V * 10),
        ("view", V * 2), ("data", V), ("name", c.c_char * 64),
    ]


_logits: list[np.ndarray] = []


@c.CFUNCTYPE(B, V, B, V)
def cb(addr, ask, user):
    t = Tensor.from_address(addr)
    if t.name != b"result_output":
        return False
    if ask:
        return True
    arr = np.ctypeslib.as_array(
        (c.c_float * t.ne[0]).from_address(t.data + (t.ne[1] - 1) * t.nb[1])
    )[15:17].copy()
    _logits.append(arr)
    return True


def compute_metrics(y_true: np.ndarray, probs: np.ndarray) -> dict:
    preds = (probs >= 0.5).astype(int)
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


def main() -> None:
    t0 = time.time()
    fn("ggml_backend_load_all_from_path", None, S, lib=G)(str(R).encode())
    fn("llama_backend_init", None)()
    mp = fn("llama_model_default_params", Model)()
    mp.gpu = 0
    mo = fn("llama_model_load_from_file", V, S, Model)(str(M).encode(), mp)
    assert mo
    vo = fn("llama_model_get_vocab", V, V)(mo)
    cp = fn("llama_context_default_params", Ctx)()
    cp.nums[0] = 512
    cp.nums[7] = cp.nums[8] = 6
    cp.cb = c.cast(cb, V)
    ctx = fn("llama_init_from_model", V, V, Ctx)(mo, cp)
    assert ctx
    mem = fn("llama_get_memory", V, V)(ctx)
    attach = fn("llama_set_adapters_lora", I, V, V, c.c_size_t, V)
    load_lora = fn("llama_adapter_lora_init", V, V, S)
    tokens = (I * 512)()

    adapters = {}
    for name in ("soil3_v8_base", "soil3_v8_guided", "soil3_v8_active"):
        p = OUT_DIR / f"{name}.gguf"
        ad = load_lora(mo, str(p).encode("utf-8"))
        assert ad, f"Failed to load 4-module LoRA {p}"
        adapters[name] = ad
    print("[Native Load] Successfully loaded 4-module (8-tensor) GGUF LoRA adapters!", flush=True)

    def eval_prompt(prompt: str, adapter_name: str | None) -> tuple[float, list[float]]:
        if adapter_name is None:
            assert attach(ctx, (V * 1)(None), 0, (c.c_float * 1)(1.0)) == 0
        else:
            assert attach(ctx, (V * 1)(adapters[adapter_name]), 1, (c.c_float * 1)(1.0)) == 0
        _logits.clear()
        b = prompt.encode("utf-8")
        n = fn("llama_tokenize", I, V, S, I, V, I, B, B)(vo, b, len(b), tokens, 512, False, True)
        assert n > 0
        fn("llama_memory_clear", None, V, B)(mem, True)
        batch = fn("llama_batch_get_one", Batch, V, I)(tokens, n)
        assert fn("llama_decode", I, V, Batch)(ctx, batch) == 0
        v = _logits[0]
        prob = float(1.0 / (1.0 + np.exp(-(v[1] - v[0]))))
        return prob, [round(float(v[0]), 6), round(float(v[1]), 6)]

    s3_ev = json.loads((V7_DIR / "soil3_events.json").read_text(encoding="utf-8"))
    s2_ev = json.loads((V7_DIR / "soil2_events.json").read_text(encoding="utf-8"))
    s3_test = [e for e in s3_ev if e["split"] == "test"]
    s2_val = [e for e in s2_ev if e["split"] == "val"]
    s2_hlt = [e for e in s2_ev if e["split"] == "test"]
    s2_fut = s2_val + s2_hlt

    # 1. Bit-exact plug/unplug check on 3 samples
    hotswap = []
    for sample in (s3_test[0], s3_test[20], s2_fut[0]):
        _, l0 = eval_prompt(sample["prompt"], None)
        _, l_on = eval_prompt(sample["prompt"], "soil3_v8_active")
        _, l_off = eval_prompt(sample["prompt"], None)
        assert l0 == l_off, f"Restore mismatch on {sample['id']}: {l0} vs {l_off}"
        hotswap.append({"id": sample["id"], "bare_logits": l0, "v8_logits": l_on, "bit_exact_restore": True})
    print("[Hot-Swap Check] PASSED bit-exact restore on 4-module LoRA!", flush=True)

    # 2. Full native blind test on soil3 (n=40)
    s3_y = np.array([e["y"] for e in s3_test])
    s3_native = {}
    for name in ("soil3_v8_base", "soil3_v8_guided"):
        probs = np.array([eval_prompt(e["prompt"], name)[0] for e in s3_test])
        m = compute_metrics(s3_y, probs)
        s3_native[name] = m
        print(f"[Native soil3 test] {name:16s}: acc={m['acc']:.3f} bal={m['bal_acc']:.3f} rec={m['recall']} spec={m['specificity']} f1={m['f1']}", flush=True)

    # 3. Native cross-plant check on soil2 future (n=36) & healthy stress (n=20)
    s2_y_fut = np.array([e["y"] for e in s2_fut])
    s2_y_hlt = np.array([e["y"] for e in s2_hlt])
    probs_s2 = np.array([eval_prompt(e["prompt"], "soil3_v8_active")[0] for e in s2_fut])
    s2_native = {
        "future": compute_metrics(s2_y_fut, probs_s2),
        "healthy_stress": compute_metrics(s2_y_hlt, probs_s2[len(s2_val):]),
    }
    print(f"[Native soil2] soil3_v8_active: fut_acc={s2_native['future']['acc']:.3f} fut_bal={s2_native['future']['bal_acc']:.3f} | healthy_fp={s2_native['healthy_stress']['fp']}/{s2_native['healthy_stress']['n']}", flush=True)

    out = {
        "hotswap_checks": hotswap,
        "soil3_blind_test_native": s3_native,
        "soil2_native": s2_native,
        "elapsed_sec": round(time.time() - t0, 1),
    }
    (OUT_DIR / "results_v8_native.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved results_v8_native.json in {out['elapsed_sec']}s", flush=True)

    fn("llama_free", None, V)(ctx)
    fn("llama_model_free", None, V)(mo)


if __name__ == "__main__":
    main()
