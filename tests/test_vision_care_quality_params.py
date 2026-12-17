"""Tests for additive Vision V1 care-quality single-frame VLM fields and RGB pixel indices."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

import numpy as np

try:
    from PIL import Image
except ModuleNotFoundError:
    Image = None

from services.soil3.vision.qwen_vision import _PROMPT
from services.soil3.vision.rgb_indices import compute_rgb_indices_from_array, compute_rgb_indices_from_bytes
from services.soil3.vision.vision_capture import CapturedFrame, EvidenceStore
from services.soil3.vision.vision_service import VisionService
from services.soil3.vision.vision_v1 import (
    EXTENDED_OBSERVATION_FIELDS,
    PlantZone,
    VisionValidationError,
    validate_vision_record,
)


def _make_rgb_array(color: tuple[int, int, int], patch: tuple[int, int, int] | None = None) -> np.ndarray:
    arr = np.full((240, 320, 3), 120, dtype=np.uint8)
    arr[40:200, 60:260] = color
    if patch is not None:
        arr[40:120, 60:260] = patch
    return arr


def _make_jpeg_bytes(color: tuple[int, int, int], patch: tuple[int, int, int] | None = None) -> bytes:
    arr = _make_rgb_array(color, patch)
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGB").save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def _base_record() -> dict:
    img_id = str(uuid4())
    frame_id = str(uuid4())
    return {
        "schema_version": "vision.v1",
        "device_code": "soil3",
        "plant_zone": {"id": "plant_zone_2", "rect": [0.36, 0.0, 0.55, 0.865], "label": "rose"},
        "image_id": img_id,
        "image_path": f"images/2026-12-17/{img_id}.jpg",
        "image_sha256": hashlib.sha256(b"crop").hexdigest(),
        "source_frame_id": frame_id,
        "source_frame_path": f"frames/2026-12-17/{frame_id}.jpg",
        "source_frame_sha256": hashlib.sha256(b"frame").hexdigest(),
        "previous_image_id": None,
        "captured_at": "2026-12-17T04:00:00Z",
        "analyzed_at": "2026-12-17T04:00:05Z",
        "model": {"provider": "qwen", "name": "qwen3-vl-flash", "prompt_version": "vision.v1"},
        "image_quality": "good",
        "target_detected": True,
        "target_ambiguity": "none",
        "leaf_droop": "none",
        "leaf_spread": "normal",
        "wilting": False,
        "yellowing": "none",
        "visible_damage": "none",
        "browning": "mild",
        "leaf_curl": "none",
        "spots_or_lesions": "none",
        "leaf_loss": "none",
        "stem_posture": "none",
        "occlusion": "none",
        "overall_visual_state": "mild_abnormality",
        "change_vs_previous": "unknown",
        "confidence": 0.92,
    }


class VisionCareQualityParamsTests(unittest.TestCase):
    def test_prompt_contains_extended_single_frame_fields_and_no_healthy(self):
        for field in sorted(EXTENDED_OBSERVATION_FIELDS):
            self.assertIn(field, _PROMPT)
        self.assertNotIn("healthy", _PROMPT)

    def test_rgb_indices_array_distinguish_green_and_chlorotic_yellow(self):
        idx_g = compute_rgb_indices_from_array(_make_rgb_array((40, 165, 50)))
        idx_y = compute_rgb_indices_from_array(_make_rgb_array((40, 165, 50), patch=(185, 165, 45)))

        self.assertGreater(idx_g["gcc"], idx_y["gcc"])
        self.assertGreater(idx_g["pla_ratio"], idx_y["pla_ratio"])
        self.assertLess(idx_g["yellow_brown_ratio"], 0.02)
        self.assertGreater(idx_y["yellow_brown_ratio"], 0.35)
        self.assertIsNone(compute_rgb_indices_from_bytes(b"not-a-jpeg"))

    @unittest.skipIf(Image is None, "Pillow not installed in minimal CI environment")
    def test_rgb_indices_jpeg_bytes_decode(self):
        idx_g = compute_rgb_indices_from_bytes(_make_jpeg_bytes((40, 165, 50)))
        self.assertIsNotNone(idx_g)
        self.assertGreater(idx_g["pla_ratio"], 0.4)

    def test_validate_vision_record_backward_compat_and_extended_fields(self):
        legacy = validate_vision_record(_base_record())
        self.assertEqual(legacy["schema_version"], "vision.v1")

        ext = _base_record()
        ext["visual_quality_score"] = 4.5
        ext["turgor_level"] = "upright"
        ext["new_growth_visible"] = True
        ext["rgb_indices"] = compute_rgb_indices_from_array(_make_rgb_array((40, 165, 50)))
        validated = validate_vision_record(ext)
        self.assertEqual(validated["visual_quality_score"], 4.5)
        self.assertEqual(validated["turgor_level"], "upright")
        self.assertTrue(validated["new_growth_visible"])
        self.assertIsNotNone(validated["rgb_indices"])

        with self.assertRaises(VisionValidationError):
            validate_vision_record(dict(ext, visual_quality_score=4.3))

        with self.assertRaises(VisionValidationError):
            validate_vision_record(dict(ext, random_extra=123))

    @unittest.skipIf(Image is None, "Pillow not installed in minimal CI environment")
    def test_vision_service_attaches_extended_fields_and_rgb_indices(self):
        jpg = _make_jpeg_bytes((40, 165, 50))

        class FakeCapture:
            def capture_one(self):
                return CapturedFrame(jpeg_bytes=jpg, captured_at=datetime(2026, 12, 17, 4, 0, tzinfo=timezone.utc))

        class FakeAnalyzer:
            def analyze(self, evidence, previous_jpeg=None):
                return {
                    "image_quality": "good",
                    "target_detected": True,
                    "target_ambiguity": "none",
                    "leaf_droop": "none",
                    "leaf_spread": "normal",
                    "wilting": False,
                    "yellowing": "none",
                    "visible_damage": "none",
                    "browning": "none",
                    "leaf_curl": "none",
                    "spots_or_lesions": "none",
                    "leaf_loss": "none",
                    "stem_posture": "none",
                    "occlusion": "none",
                    "overall_visual_state": "normal",
                    "change_vs_previous": "unknown",
                    "confidence": 0.95,
                    "visual_quality_score": 4.5,
                    "turgor_level": "upright",
                    "new_growth_visible": True,
                }

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            service = VisionService(
                data_root=root,
                device_code="soil3",
                capture=FakeCapture(),
                store=EvidenceStore(root),
                analyzer=FakeAnalyzer(),
                zones=(PlantZone("plant_zone_2", (0.1, 0.1, 0.9, 0.9), "rose"),),
            )
            run = service.capture_and_analyze_once()
            self.assertEqual(run.status, "success")
            rec = run.outcomes[0].vision
            self.assertEqual(rec["visual_quality_score"], 4.5)
            self.assertEqual(rec["turgor_level"], "upright")
            self.assertTrue(rec["new_growth_visible"])
            self.assertIn("rgb_indices", rec)
            self.assertGreater(rec["rgb_indices"]["pla_ratio"], 0.4)


if __name__ == "__main__":
    unittest.main()
