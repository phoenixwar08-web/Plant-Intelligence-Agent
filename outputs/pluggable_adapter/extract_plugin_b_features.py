"""
Extract frozen Qwen3.5-4B layer-31 hidden states (a, r, ref) for all 145 real
soil3 multimodal (soil + vision.v1) prompts via native llama.dll.
"""
from __future__ import annotations

import ctypes as c
import json
import os
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
DATASET_PATH = ROOT / "real_data" / "plugin_b_dataset.json"
OUT_NPZ = ROOT / "real_data" / "plugin_b_features.npz"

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


def tensor(addr: int) -> Tensor:
    return Tensor.from_address(addr)


def copy_last_token(t: Tensor) -> np.ndarray:
    assert t.typ == 0 and t.nb[1] == 4 * t.ne[0]
    return np.ctypeslib.as_array(
        (c.c_float * t.ne[0]).from_address(t.data + (t.ne[1] - 1) * t.nb[1])
    ).copy()


_buf: dict[str, np.ndarray] = {}


@c.CFUNCTYPE(B, V, B, V)
def cb(addr, ask, user):
    t = tensor(addr)
    n = t.name.decode(errors="ignore")
    if not (n.endswith("-31") or n in ("result_norm", "result_output")):
        return False
    if ask:
        return True
    if n == "attn_residual-31":
        _buf["r"] = copy_last_token(t)
    if t.src[0] and tensor(t.src[0]).name == b"blk.31.attn_output.weight":
        _buf["a"] = copy_last_token(tensor(t.src[1]))
    if n == "result_output":
        _buf["ref"] = copy_last_token(t)[15:17].copy()
    return True


def main() -> None:
    t0 = time.time()
    items = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    if OUT_NPZ.exists():
        ex = np.load(OUT_NPZ)
        if list(ex["ids"]) == [x["id"] for x in items]:
            print(f"Cache already up to date ({len(items)} items).")
            return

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
    tokens = (I * 512)()
    tokenize = fn("llama_tokenize", I, V, S, I, V, I, B, B)
    mem_clear = fn("llama_memory_clear", None, V, B)
    get_one = fn("llama_batch_get_one", Batch, V, I)
    decode = fn("llama_decode", I, V, Batch)

    ids, A_list, R_list, REF_list = [], [], [], []
    for idx, it in enumerate(items, 1):
        _buf.clear()
        mem_clear(mem, True)
        b_prompt = it["prompt"].encode("utf-8")
        nt = tokenize(vo, b_prompt, len(b_prompt), tokens, 512, True, False)
        assert nt > 0, f"Tokenize failed for {it['id']}"
        rc = decode(ctx, get_one(tokens, nt))
        assert rc == 0, f"Decode failed rc={rc}"
        ids.append(it["id"])
        A_list.append(_buf["a"])
        R_list.append(_buf["r"])
        REF_list.append(_buf["ref"])
        if idx % 25 == 0 or idx == len(items):
            print(f"Extracted {idx}/{len(items)} ({time.time()-t0:.1f}s)", flush=True)

    np.savez(
        OUT_NPZ,
        ids=np.array(ids),
        a=np.stack(A_list),
        r=np.stack(R_list),
        ref=np.stack(REF_list),
    )
    print(f"Saved {OUT_NPZ} ({len(items)} items, total {time.time()-t0:.1f}s)")


if __name__ == "__main__":
    main()
