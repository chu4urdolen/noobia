"""OpenCV image quality assessment, low-light enhancement variants, and scene diff."""
from __future__ import annotations

import io
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image


class ImageInputError(ValueError):
    """Raised when an input image or video is missing, unreadable, or unsupported."""


def _first_frame(raw: bytes) -> Tuple[Optional[np.ndarray], bytes]:
    """What OpenCV cannot read, Pillow may: GIFs, such as the pictures on Iris's screen. Returned as PNG bytes."""
    try:
        with Image.open(io.BytesIO(raw)) as im:
            rgba = im.convert("RGBA")                      # the first frame; transparent parts become white
    except (OSError, ValueError, Image.DecompressionBombError):
        return None, raw
    flat = Image.new("RGB", rgba.size, "white")
    flat.paste(rgba, mask=rgba.getchannel("A"))
    out = io.BytesIO()
    flat.save(out, "PNG")
    return cv2.cvtColor(np.asarray(flat), cv2.COLOR_RGB2BGR), out.getvalue()


def load_image_bgr(path: str | Path) -> Tuple[np.ndarray, bytes]:
    p = Path(path)
    if not p.is_file():
        raise ImageInputError(f"Image file not found: {p}")
    raw = p.read_bytes()
    if not raw:
        raise ImageInputError(f"Image file is empty: {p}")
    arr = np.frombuffer(raw, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None or img.size == 0:
        img, raw = _first_frame(raw)
    if img is None or img.size == 0:
        raise ImageInputError(f"Unsupported or corrupt image file: {p}")
    return img, raw


def encode_jpeg(img_bgr: np.ndarray, quality: int = 90) -> bytes:
    ok, buf = cv2.imencode(".jpg", img_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
    if not ok:
        raise RuntimeError("OpenCV JPEG encoding failed")
    return buf.tobytes()


def measure_quality(img_bgr: np.ndarray) -> Dict[str, Any]:
    """Measure brightness, contrast, blur, clipping, and noise on original BGR image."""
    h, w = img_bgr.shape[:2]
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    gray_f = gray.astype(np.float32)

    mean_luma = float(np.mean(gray_f))
    std_contrast = float(np.std(gray_f))
    p5 = float(np.percentile(gray_f, 5))
    p95 = float(np.percentile(gray_f, 95))

    # Sharpness via variance of Laplacian
    lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())

    # Clipping ratios
    dark_clip = float(np.mean(gray <= 5))
    bright_clip = float(np.mean(gray >= 250))

    # Noise estimate via Immerkaer / high-pass Laplacian MAD
    med_blur = cv2.medianBlur(gray, 3)
    residual = gray_f - med_blur.astype(np.float32)
    noise_mad = float(np.median(np.abs(residual - np.median(residual))) * 1.4826)

    # Illumination classification
    if mean_luma < 35.0:
        illumination = "dark"
    elif mean_luma < 75.0:
        illumination = "low"
    elif mean_luma <= 205.0:
        illumination = "normal"
    else:
        illumination = "bright"

    # Overall quality rating
    issues: List[str] = []
    if illumination == "dark":
        issues.append("very dark frame; sensor detail may be insufficient")
    elif illumination == "low":
        issues.append("low-light frame")
    if lap_var < 35.0:
        issues.append("blurry or low-texture image")
    if dark_clip > 0.35:
        issues.append(f"heavy shadow clipping ({dark_clip * 100:.0f}%)")
    if bright_clip > 0.25:
        issues.append(f"highlight clipping ({bright_clip * 100:.0f}%)")
    if noise_mad > 12.0:
        issues.append(f"elevated sensor noise (MAD {noise_mad:.1f})")

    if len(issues) == 0:
        rating = "good"
    elif len(issues) <= 2 and illumination != "dark":
        rating = "moderate"
    else:
        rating = "poor"

    recommended_profile = "night" if illumination in ("dark", "low") else "fast"

    return {
        "kind": "measurement",
        "width": int(w),
        "height": int(h),
        "mean_brightness": round(mean_luma, 2),
        "contrast_std": round(std_contrast, 2),
        "p5_brightness": round(p5, 1),
        "p95_brightness": round(p95, 1),
        "blur_laplacian_var": round(lap_var, 2),
        "dark_clipping_ratio": round(dark_clip, 4),
        "bright_clipping_ratio": round(bright_clip, 4),
        "noise_mad": round(noise_mad, 2),
        "illumination": illumination,
        "quality_rating": rating,
        "recommended_profile": recommended_profile,
        "issues": issues,
    }


def enhance_clahe_gamma(img_bgr: np.ndarray, mean_brightness: float) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Create a low-light enhanced variant using adaptive gamma + LAB CLAHE.

    Never modifies the original array in place.
    """
    # Choose gentle adaptive gamma based on current brightness
    if mean_brightness < 25.0:
        gamma = 0.45
    elif mean_brightness < 55.0:
        gamma = 0.58
    elif mean_brightness < 85.0:
        gamma = 0.72
    else:
        gamma = 0.85

    lut = np.array([min(255, int(round(((i / 255.0) ** gamma) * 255.0))) for i in range(256)], dtype=np.uint8)
    gamma_img = cv2.LUT(img_bgr, lut)

    lab = cv2.cvtColor(gamma_img, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
    l_eq = clahe.apply(l_ch)
    merged = cv2.merge((l_eq, a_ch, b_ch))
    out = cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)
    # Mild edge-preserving denoise if frame was very dark
    if mean_brightness < 45.0:
        out = cv2.fastNlMeansDenoisingColored(out, None, 5, 5, 7, 15)

    meta = {
        "name": "clahe_gamma",
        "method": "adaptive_gamma + LAB_CLAHE" + (" + mild_nlm_denoise" if mean_brightness < 45.0 else ""),
        "gamma": gamma,
        "note": "Derived enhancement variant; original image is preserved unchanged.",
    }
    return out, meta


def compare_image_frames(img_a: np.ndarray, img_b: np.ndarray) -> Dict[str, Any]:
    """Compare two BGR frames accounting for brightness shift and camera translation."""
    # Resize B to A's shape if dimensions differ
    h, w = img_a.shape[:2]
    b_resized = cv2.resize(img_b, (w, h)) if img_b.shape[:2] != (h, w) else img_b

    ga = cv2.cvtColor(img_a, cv2.COLOR_BGR2GRAY).astype(np.float32)
    gb = cv2.cvtColor(b_resized, cv2.COLOR_BGR2GRAY).astype(np.float32)

    brightness_delta = float(np.mean(gb) - np.mean(ga))

    # Estimate global camera shift via phase correlation on downscaled gray
    small_w, small_h = min(320, w), min(240, h)
    sa = cv2.resize(ga, (small_w, small_h))
    sb = cv2.resize(gb, (small_w, small_h))
    shift_xy = (0.0, 0.0)
    try:
        (dx, dy), response = cv2.phaseCorrelate(sa, sb)
        if response > 0.15:
            shift_xy = (round(float(dx * (w / small_w)), 1), round(float(dy * (h / small_h)), 1))
    except Exception:
        pass
    camera_moved = math.hypot(shift_xy[0], shift_xy[1]) > max(8.0, min(w, h) * 0.02)

    # Normalize brightness before pixel-change measurement so lighting shifts don't fake motion
    ga_norm = ga - float(np.mean(ga))
    gb_norm = gb - float(np.mean(gb))
    diff = np.abs(gb_norm - ga_norm)
    changed_mask = diff > 25.0
    changed_fraction = float(np.mean(changed_mask))

    return {
        "brightness_delta": round(brightness_delta, 2),
        "lighting_changed": abs(brightness_delta) > 15.0,
        "estimated_shift_px": [shift_xy[0], shift_xy[1]],
        "camera_motion_suspected": camera_moved,
        "normalized_changed_pixel_fraction": round(changed_fraction, 4),
    }
