"""Lightweight deterministic RGB vegetation & stress pixel indices for Vision V1.

Runs on pure Pillow + NumPy (zero OpenCV / GPU dependency).
Literature basis:
- ExG / ExGR: Meyer & Neto (2008), Computers and Electronics in Agriculture, 63(2), 282-293.
- GCC: Sonnentag et al. (2012), Agricultural and Forest Meteorology, 152, 159-177.
"""
from __future__ import annotations

import io
from typing import Any

import numpy as np

try:
    from PIL import Image, UnidentifiedImageError
except ModuleNotFoundError:  # pragma: no cover - optional in minimal CI runners
    Image = None
    UnidentifiedImageError = OSError


def _rgb_to_hsv_np(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Vectorized RGB (0..1) -> HSV (H in 0..360, S in 0..1, V in 0..1)."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    cmax = np.maximum(np.maximum(r, g), b)
    cmin = np.minimum(np.minimum(r, g), b)
    delta = cmax - cmin

    h = np.zeros_like(cmax)
    mask = delta > 1e-6
    rm = mask & (cmax == r)
    gm = mask & (cmax == g)
    bm = mask & (cmax == b)

    h[rm] = 60.0 * (((g[rm] - b[rm]) / delta[rm]) % 6.0)
    h[gm] = 60.0 * (((b[gm] - r[gm]) / delta[gm]) + 2.0)
    h[bm] = 60.0 * (((r[bm] - g[bm]) / delta[bm]) + 4.0)

    s = np.where(cmax > 1e-6, delta / np.maximum(cmax, 1e-6), 0.0)
    v = cmax
    return h, s, v


def compute_rgb_indices_from_array(rgb_uint8: np.ndarray) -> dict[str, float | int]:
    """Compute GCC, ExG, PLA ratio, yellow/brown ratio, and brightness on an HxWx3 uint8 crop."""
    if rgb_uint8.ndim != 3 or rgb_uint8.shape[2] < 3:
        raise ValueError("Expected HxWx3 RGB image array")
    arr = rgb_uint8[..., :3]
    rgb = arr.astype(np.float32) / 255.0
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    total = np.maximum(r + g + b, 1e-6)
    rn, gn, bn = r / total, g / total, b / total

    # Meyer & Neto (2008) ExG & ExGR (ExG - ExR); Sonnentag et al. (2012) GCC
    exg_map = 2.0 * gn - rn - bn
    exr_map = 1.4 * rn - gn
    exgr_map = exg_map - exr_map
    gcc_map = gn
    brightness = float(np.mean(0.299 * r + 0.587 * g + 0.114 * b))

    h_deg, s, v = _rgb_to_hsv_np(rgb)

    green_mask = (exgr_map > 0.0) & (h_deg >= 65.0) & (h_deg <= 165.0) & (s > 0.15) & (v > 0.12)
    yb_mask = (~green_mask) & (h_deg >= 15.0) & (h_deg < 65.0) & (s >= 0.22) & (v >= 0.15) & (v <= 0.92)

    foliage_mask = green_mask | yb_mask
    n_total = int(arr.shape[0] * arr.shape[1])
    n_green = int(np.sum(green_mask))
    n_yb = int(np.sum(yb_mask))
    n_foliage = n_green + n_yb

    if n_foliage > 0:
        gcc_val = float(np.mean(gcc_map[foliage_mask]))
        exg_val = float(np.mean(exg_map[foliage_mask]))
        yb_ratio = float(n_yb / n_foliage)
    else:
        gcc_val = float(np.mean(gcc_map))
        exg_val = float(np.mean(exg_map))
        yb_ratio = 0.0

    pla_ratio = float(n_green / max(n_total, 1))
    return {
        "gcc": round(gcc_val, 5),
        "exg": round(exg_val, 5),
        "pla_ratio": round(pla_ratio, 5),
        "yellow_brown_ratio": round(yb_ratio, 5),
        "brightness_mean": round(brightness, 5),
        "pixel_count": n_total,
    }


def compute_rgb_indices_from_bytes(
    image_bytes: bytes,
    *,
    max_side: int = 512,
) -> dict[str, Any] | None:
    """Decode JPEG/PNG crop bytes via Pillow and return deterministic RGB indices, or None."""
    if not image_bytes or Image is None:
        return None
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            rgb_img = img.convert("RGB")
            if max(rgb_img.size) > max_side:
                resample = getattr(Image, "Resampling", Image).BILINEAR
                rgb_img.thumbnail((max_side, max_side), resample)
            arr = np.asarray(rgb_img, dtype=np.uint8)
    except (UnidentifiedImageError, OSError, ValueError):
        return None
    return compute_rgb_indices_from_array(arr)
