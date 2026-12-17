"""Extended single-frame VLM observation schema & prompt (additive over vision.v1).

Design rule:
- Stateless single-frame extraction ONLY (no cross-day comparison by VLM).
- No percentage guessing by VLM (pixel ratios are computed deterministically by rgb_indices.py).
- Adds 3 grounded horticultural semantic fields:
  1. visual_quality_score: 1.0..5.0 (0.5 step, Zollinger et al. 2006 / HortScience)
  2. turgor_level: "upright" | "slightly_drooping" | "drooping" | "wilted" | null
  3. new_growth_visible: true | false | null
"""
from __future__ import annotations

from collections.abc import Mapping
import math
from typing import Any

TURGOR_LEVELS = frozenset({"upright", "slightly_drooping", "drooping", "wilted"})

EXTENDED_VLM_FIELDS = frozenset(
    {
        "visual_quality_score",
        "turgor_level",
        "new_growth_visible",
    }
)

SINGLE_FRAME_VLM_PROMPT = """Return JSON only, with no markdown and no care, watering, or treatment recommendation.

You are shown ONE fixed region of a camera frame containing a potted plant. Assess ONLY this single
current frame. Do NOT compare against previous days, and do NOT estimate numeric percentages.

Report all standard vision.v1 single-frame fields PLUS these 3 horticultural quality fields:
- visual_quality_score: a number from 1.0 to 5.0 in 0.5 increments (or null if unusable/no plant),
  following standard horticultural Visual Quality Rating (Zollinger et al. 2006 / HortScience):
    5.0 = Excellent: fully turgid, vibrant foliage, no visible damage.
    4.0 = Good: healthy overall with only minor/localized old-leaf blemish.
    3.0 = Minimally acceptable: noticeable stress, chlorosis, browning, or droop.
    2.0 = Poor: severe symptoms affecting a substantial portion of foliage.
    1.0 = Critical / dead: severely wilted, necrotic, or mostly defoliated.
- turgor_level: "upright", "slightly_drooping", "drooping", "wilted", or null - overall leaf/stem
  firmness and posture.
- new_growth_visible: true, false, or null - whether fresh new shoots, young leaves, or buds are
  visibly present on the plant.

If image_quality is "unusable" or target_detected is not true, set visual_quality_score,
turgor_level, and new_growth_visible to null."""


def validate_extended_vlm_fields(record: Mapping[str, Any]) -> dict[str, Any]:
    """Validate the 3 additive single-frame VLM fields (non-breaking over vision.v1)."""
    out = dict(record)
    unusable = out.get("image_quality") == "unusable" or out.get("target_detected") is not True

    score = out.get("visual_quality_score")
    turgor = out.get("turgor_level")
    new_growth = out.get("new_growth_visible")

    if unusable:
        if score is not None or turgor is not None or new_growth is not None:
            raise ValueError("Unusable/undetected frame must set extended VLM fields to null")
        return out

    if score is not None:
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score):
            raise ValueError("visual_quality_score must be a finite number in [1.0, 5.0]")
        score_f = float(score)
        if score_f < 1.0 or score_f > 5.0 or abs(score_f * 2.0 - round(score_f * 2.0)) > 1e-6:
            raise ValueError("visual_quality_score must be in [1.0, 5.0] in 0.5 increments")
        out["visual_quality_score"] = round(score_f, 1)

    if turgor is not None and turgor not in TURGOR_LEVELS:
        raise ValueError(f"Invalid turgor_level: {turgor!r}")

    if new_growth is not None and not isinstance(new_growth, bool):
        raise ValueError("new_growth_visible must be bool or null")

    return out
