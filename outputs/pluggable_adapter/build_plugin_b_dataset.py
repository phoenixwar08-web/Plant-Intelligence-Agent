"""
Build chronological real multimodal dataset for Plugin B (`soil3.soil_vision_monitor`)
from the 641 real `vision.v1` JSON records + 160 real `soil3` watering events.

Splits strictly chronologically into:
  - wave1: initial training set (earliest ~45%)
  - wave2: incoming shadow/continual-learning period (middle ~25%)
  - test : strictly future blind test set (latest ~30%)
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from rulers import BotanicalPrior, SoilVisionCostRuler, VisionV1Record

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent.parent
VISION_PATH = ROOT / "real_data" / "soil3_vision_v1.json"
EVENTS_PATH = REPO / "outputs" / "adapter_v7" / "soil3_events.json"
OUT_DATASET = ROOT / "real_data" / "plugin_b_dataset.json"


def _parse_dt(ts: str) -> datetime:
    s = ts.strip().replace("Z", "+00:00")
    if "T" not in s and " " in s:
        s = s.replace(" ", "T")
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def build_prompt(v: VisionV1Record, soil_m: float, last_rise: float, hours_since: float) -> str:
    return (
        "任务：判断月季(soil3)当前土壤与视觉联合状态是否存在需人工核查的多模态异常"
        "(1=需核查/异常冲突或明显叶部胁迫，0=常规正常)。只输出0或1。\n"
        f"土壤读数:{soil_m:.1f}% | 距上次浇水:{hours_since:.1f}h | 上次回湿:{last_rise:.1f}%\n"
        f"视觉总评:{v.overall_visual_state} | 较上次变化:{v.change_vs_previous} | "
        f"萎蔫:{'是' if v.wilting else '否'} | 垂叶:{v.leaf_droop} | 卷叶:{v.leaf_curl} | "
        f"黄叶:{v.yellowing} | 褐变:{v.browning} | 病斑:{v.spots_or_lesions}\n"
        "判断:"
    )


def main() -> None:
    raw_v = json.loads(VISION_PATH.read_text(encoding="utf-8"))
    events = json.loads(EVENTS_PATH.read_text(encoding="utf-8"))
    ev_indexed = [(_parse_dt(e["at"]), e) for e in events]
    ev_indexed.sort(key=lambda x: x[0])

    prior = BotanicalPrior("soil3", "rose", 32.0, 45.0)
    r2 = SoilVisionCostRuler()

    positives = []
    negatives = []

    for r in raw_v:
        v = VisionV1Record.from_json(r)
        if not v.is_usable or not v.captured_at:
            continue
        if v.plant_label not in ("unknown", "rose"):
            continue
        v_dt = _parse_dt(v.captured_at)

        # Find most recent soil event <= v_dt (or nearest if none before)
        prev = [x for x in ev_indexed if x[0] <= v_dt]
        if prev:
            s_dt, s_ev = prev[-1]
            hours_since = max(0.0, (v_dt - s_dt).total_seconds() / 3600.0)
        else:
            s_dt, s_ev = ev_indexed[0]
            hours_since = abs((v_dt - s_dt).total_seconds()) / 3600.0

        est_soil = float(s_ev["pre_m"]) + max(0.0, float(s_ev["actual_rise"]) * 0.4)
        last_rise = float(s_ev["actual_rise"])

        # Ground-truth multimodal anomaly label from Ruler 2 (soil + vision.v1)
        is_anom = (
            v.wilting
            or v.overall_visual_state == "obvious_abnormality"
            or v.has_foliar_stress
            or v.has_water_stress_sign
            or v.change_vs_previous == "worsened"
        )
        verdict = r2.evaluate(prior, soil_moisture=est_soil, vision=v, action_proposed="wait")
        item = {
            "id": f"PB_{v.image_id[:12]}",
            "at": v.captured_at,
            "image_id": v.image_id,
            "est_soil": round(est_soil, 2),
            "last_rise": round(last_rise, 2),
            "hours_since": round(hours_since, 1),
            "vision_state": v.overall_visual_state,
            "wilting": v.wilting,
            "yellowing": v.yellowing,
            "browning": v.browning,
            "leaf_droop": v.leaf_droop,
            "change_vs_previous": v.change_vs_previous,
            "cluster": verdict.suggested_problem_cluster or "normal",
            "y": 1 if is_anom else 0,
            "prompt": build_prompt(v, est_soil, last_rise, hours_since),
        }
        if is_anom:
            positives.append(item)
        else:
            negatives.append(item)

    # Subsample negatives evenly across time to match ~1.2x positives for a crisp ~150-item dataset
    target_neg = min(len(negatives), max(len(positives), 80))
    step = len(negatives) / target_neg
    sampled_neg = [negatives[int(i * step)] for i in range(target_neg)]

    all_items = sorted(positives + sampled_neg, key=lambda x: x["at"])
    n = len(all_items)
    n_w1 = int(n * 0.45)
    n_w2 = int(n * 0.70)
    for idx, it in enumerate(all_items):
        if idx < n_w1:
            it["split"] = "wave1"
        elif idx < n_w2:
            it["split"] = "wave2"
        else:
            it["split"] = "test"

    OUT_DATASET.write_text(json.dumps(all_items, ensure_ascii=False, indent=2), encoding="utf-8")
    for sp in ("wave1", "wave2", "test"):
        sub = [x for x in all_items if x["split"] == sp]
        pos_c = sum(x["y"] for x in sub)
        print(
            f"[{sp}] n={len(sub)}, pos={pos_c}, neg={len(sub)-pos_c}, "
            f"range={sub[0]['at'][:10]}..{sub[-1]['at'][:10]}"
        )


if __name__ == "__main__":
    main()
