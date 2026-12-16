# Pluggable Continual Adapter (`2.0.0`)

Primary edge-cloud decision package for `services/soil3/`.

## Bundled Pluggable Adapters (`adapters/`, 1.34 MB each)

- `adapters/soil3_weak_response_check_sys2.0.0_20261215.gguf` — **Plugin A** (`soil3` 浇前弱响应异常核查, `blk31_4mod_r8`, 335,872 params, native `llama.cpp` Bal-Acc `79.67%`).
- `adapters/soil3_soil_vision_timing_sys2.0.0_20261127.gguf` — **Plugin B** (`soil3` 土壤 + `vision.v1` 多模态异常监测, `blk31_4mod_r8`, 335,872 params, native `llama.cpp` Acc `97.73%`, `0/13` false alarms).

## Local Frozen Backbone (`Qwen3.5-4B-Q4_K_M.gguf`, 2.81 GiB)

Because `Qwen3.5-4B-Q4_K_M.gguf` (`2.81 GiB`) exceeds GitHub's 100 MB single-file limit, the base model is **not** committed to Git. Place it locally on the edge host (e.g. `D:\Models\gguf\Qwen3.5-4B-Q4_K_M.gguf` on Windows or `/root/models/Qwen3.5-4B-Q4_K_M.gguf` on openEuler) and point `LOCAL_BACKBONE_GGUF` (or `config/pluggable_adapter.example.json`) to it.
