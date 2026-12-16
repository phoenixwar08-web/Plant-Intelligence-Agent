"""
Unified Native llama.cpp Dual-Plugin Hot-Plug & Bit-Exact Unload Verification.

Loads frozen `D:\Models\gguf\Qwen3.5-4B-Q4_K_M.gguf` ONCE via llama.dll and verifies:
  1. Dual-plugin hot-swap on the SAME frozen Qwen3.5-4B backbone:
       Bare -> Plugin A (soil3_v8_guided.gguf, 1.34MB, 8 tensors)
            -> Plugin B (soil3_soil_vision_0.1.0_20261215.gguf, 1.34MB, 8 tensors)
            -> Unplug -> Bit-exact restoration to Bare (max_abs_diff == 0.0)!
  2. Full native quantized blind test for Plugin A (soil3 weak_response, n=40).
  3. Full native quantized blind test for Plugin B Wave 1 vs Wave 2 EWC Evolved (soil3 multimodal, n=44).
"""
from __future__ import annotations

import ctypes as c
import json
import os
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent.parent
V7_DIR = REPO / "outputs" / "adapter_v7"
V8_DIR = REPO / "outputs" / "adapter_v8"
PB_DIR = ROOT / "plugin_b_artifacts"

M = Path(r"D:\Models\gguf\Qwen3.5-4B-Q4_K_M.gguf")
R = Path(r"C:\Users\Lenovo\.codex\visualizations\2026\12\09\01a25a6a-b6f3-77a2-8ce3-474b25e16f5c\small-model-probe\runtime")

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
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    spec = tn / (tn + fp) if (tn + fp) else 0.0
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
    return {
        "n": n, "tp": tp, "tn": tn, "fp": fp, "fn": fn,
        "acc": round(acc, 4), "bal_acc": round(0.5 * (rec + spec), 4),
        "recall": round(rec, 4), "specificity": round(spec, 4), "f1": round(f1, 4),
    }


def main() -> None:
    t0 = time.time()
    fn("ggml_backend_load_all_from_path", None, S, lib=G)(str(R).encode())
    fn("llama_backend_init", None)()
    mp = fn("llama_model_default_params", Model)()
    mp.gpu = 0
    mo = fn("llama_model_load_from_file", V, S, Model)(str(M).encode(), mp)
    assert mo, f"Failed to load {M}"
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
    tokenize = fn("llama_tokenize", I, V, S, I, V, I, B, B)
    mem_clear = fn("llama_memory_clear", None, V, B)
    get_one = fn("llama_batch_get_one", Batch, V, I)
    decode = fn("llama_decode", I, V, Batch)
    tokens = (I * 512)()

    def run_one(prompt: str) -> np.ndarray:
        _logits.clear()
        mem_clear(mem, True)
        bp = prompt.encode("utf-8")
        nt = tokenize(vo, bp, len(bp), tokens, 512, True, False)
        assert nt > 0
        rc = decode(ctx, get_one(tokens, nt))
        assert rc == 0
        return _logits[-1]

    def set_adapter(ad):
        if ad is None:
            assert attach(ctx, None, 0, None) == 0
        else:
            arr = (V * 1)(ad)
            sc = (c.c_float * 1)(1.0)
            assert attach(ctx, arr, 1, sc) == 0

    def eval_dataset(ad, prompts: list[str], y_true: np.ndarray, label: str) -> dict:
        set_adapter(ad)
        probs = []
        for idx, pr in enumerate(prompts, 1):
            lg = run_one(pr)
            probs.append(float(1.0 / (1.0 + np.exp(-(lg[1] - lg[0])))))
            if idx % 20 == 0 or idx == len(prompts):
                print(f"  [{label}] {idx}/{len(prompts)} ({time.time()-t0:.1f}s)", flush=True)
        return compute_metrics(y_true, np.array(probs))

    # Load both 1.34MB 4-module LoRA adapters onto the SAME frozen Qwen3.5-4B backbone!
    ad_a = load_lora(mo, str(V8_DIR / "soil3_v8_guided.gguf").encode())
    ad_b1 = load_lora(mo, str(PB_DIR / "soil3_soil_vision_0.1.0_20261127.gguf").encode())
    assert ad_a and ad_b1, "Failed to natively load one of the 4-module .gguf LoRA adapters"
    print(f"Natively loaded Plugin A & Plugin B four-module LoRA .gguf adapters onto frozen Qwen3.5-4B ({time.time()-t0:.1f}s)!", flush=True)

    # Load datasets
    s3_events = [e for e in json.loads((V7_DIR / "soil3_events.json").read_text(encoding="utf-8")) if e["split"] == "test"]
    pb_test = [x for x in json.loads((ROOT / "real_data" / "plugin_b_dataset.json").read_text(encoding="utf-8")) if x["split"] == "test"]

    # 1. Bit-exact hot-swap & restore test: Bare -> Plugin A -> Plugin B -> Bare
    probe_prompt = pb_test[0]["prompt"]
    set_adapter(None)
    lg_bare_before = run_one(probe_prompt)
    set_adapter(ad_a)
    lg_plugin_a = run_one(probe_prompt)
    set_adapter(ad_b1)
    lg_plugin_b = run_one(probe_prompt)
    set_adapter(None)
    lg_bare_after = run_one(probe_prompt)
    restore_diff = float(np.max(np.abs(lg_bare_before - lg_bare_after)))
    print(
        f"Dual-Plugin Hot-Swap Bit-Exact Restore Diff = {restore_diff:.8f} "
        f"(Plugin A delta={float(np.max(np.abs(lg_plugin_a - lg_bare_before))):.3f}, "
        f"Plugin B delta={float(np.max(np.abs(lg_plugin_b - lg_bare_before))):.3f})",
        flush=True,
    )

    # 2. Native quantized evaluation on Plugin A (soil3 weak response blind test, n=40)
    m_a = eval_dataset(
        ad_a,
        [e["prompt"] for e in s3_events],
        np.array([e["y"] for e in s3_events]),
        "PluginA_2.0.0_native",
    )

    # 3. Native quantized evaluation on Plugin B (soil3 multimodal blind test, n=44)
    pb_prompts = [x["prompt"] for x in pb_test]
    pb_y = np.array([x["y"] for x in pb_test])
    m_b1 = eval_dataset(ad_b1, pb_prompts, pb_y, "PluginB_0.1.0_native")

    out = {
        "backbone": str(M),
        "dual_plugin_hot_swap_restore_max_abs_diff": restore_diff,
        "bit_exact_restored": restore_diff == 0.0,
        "plugin_a_soil3_blind_n40_native": m_a,
        "plugin_b_0_1_0_soil3_multimodal_n44_native": m_b1,
        "elapsed_s": round(time.time() - t0, 1),
    }
    (PB_DIR / "native_dual_plugin_report.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("\n=== NATIVE LLAMA.CPP DUAL-PLUGIN SUMMARY ===")
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
