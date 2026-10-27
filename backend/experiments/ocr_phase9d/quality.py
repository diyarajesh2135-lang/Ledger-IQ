"""Image-quality measurements for the isolated Phase 9D OCR experiment."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Any

import cv2
import numpy as np


@dataclass(frozen=True)
class QualityThresholds:
    """Starting thresholds, not universal cutoffs; calibrate per scanner/domain."""
    low_resolution_short_side_px: int = 600
    low_contrast_std: float = 28.0
    severe_low_contrast_std: float = 18.0
    uneven_illumination_std: float = 18.0
    high_noise_mad: float = 3.0
    blur_laplacian_variance_below: float = 45.0
    minimum_deskew_angle_deg: float = 1.0
    maximum_deskew_angle_deg: float = 8.0
    minimum_skew_confidence: float = 0.36
    analysis_grid: int = 4
    hough_min_line_fraction: float = 0.07
    hough_angle_limit_deg: float = 15.0


def _validate_image(image: np.ndarray) -> np.ndarray:
    if not isinstance(image, np.ndarray) or image.size == 0:
        raise ValueError("image must be a non-empty numpy array")
    if image.ndim == 2:
        return image
    if image.ndim == 3 and image.shape[2] in (3, 4):
        if image.shape[2] == 4:
            return cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
        return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    raise ValueError(f"unsupported image shape: {getattr(image, 'shape', None)}")


def estimate_skew(gray: np.ndarray, thresholds: QualityThresholds | None = None) -> tuple[float, float]:
    """Estimate dominant near-horizontal line angle with a support confidence.

    The confidence combines total horizontal-line support and angular
    consistency. It is a heuristic, not a probability; text strokes, borders,
    tables, and sparse layouts can make it unreliable.
    """
    thresholds = thresholds or QualityThresholds()
    h, w = gray.shape[:2]
    if min(h, w) < 24:
        return 0.0, 0.0
    analysis = gray
    longest = max(h, w)
    if longest > 1200:
        scale = 1200.0 / longest
        analysis = cv2.resize(gray, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
    ah, aw = analysis.shape[:2]
    edges = cv2.Canny(cv2.GaussianBlur(analysis, (3, 3), 0), 60, 160)
    min_line = max(18, int(aw * thresholds.hough_min_line_fraction))
    lines = cv2.HoughLinesP(
        edges, 1, np.pi / 180.0, threshold=max(18, int(aw * 0.025)),
        minLineLength=min_line, maxLineGap=max(5, int(aw * 0.02)),
    )
    if lines is None:
        return 0.0, 0.0
    accepted: list[tuple[float, float]] = []
    for line in lines[:, 0, :]:
        x1, y1, x2, y2 = (float(v) for v in line)
        length = math.hypot(x2 - x1, y2 - y1)
        if length <= 0:
            continue
        angle = math.degrees(math.atan2(y2 - y1, x2 - x1))
        while angle > 90:
            angle -= 180
        while angle < -90:
            angle += 180
        if abs(angle) <= thresholds.hough_angle_limit_deg:
            accepted.append((angle, length))
    if not accepted:
        return 0.0, 0.0
    accepted.sort(key=lambda item: item[0])
    total_weight = sum(weight for _, weight in accepted)
    half_weight = total_weight / 2.0
    cumulative = 0.0
    median = accepted[-1][0]
    for angle, weight in accepted:
        cumulative += weight
        if cumulative >= half_weight:
            median = angle
            break
    consistent_weight = sum(weight for angle, weight in accepted if abs(angle - median) <= 2.5)
    support = min(1.0, total_weight / max(aw * 0.35, 1.0))
    consistency = consistent_weight / max(total_weight, 1.0)
    confidence = float(max(0.0, min(1.0, support * consistency)))
    return float(median), confidence


def analyze_image_quality(
    image: np.ndarray,
    thresholds: QualityThresholds | None = None,
) -> dict[str, Any]:
    """Return interpretable, non-destructive quality features for one image."""
    thresholds = thresholds or QualityThresholds()
    gray = _validate_image(image)
    height, width = gray.shape[:2]
    if height < 2 or width < 2:
        raise ValueError("image dimensions must be at least 2x2 pixels")

    values = gray.astype(np.float32)
    brightness = float(values.mean())
    contrast_std = float(values.std())
    contrast_range = float(np.percentile(values, 95) - np.percentile(values, 5))
    laplacian_variance = float(cv2.Laplacian(gray, cv2.CV_64F).var())

    # Tile means estimate broad illumination variation. They confound page
    # content and shading, so they are a decision cue, not a lighting label.
    grid = max(2, int(thresholds.analysis_grid))
    small = cv2.resize(gray, (min(width, 512), min(height, 512)), interpolation=cv2.INTER_AREA)
    tile_means = []
    for ys in np.array_split(np.arange(small.shape[0]), grid):
        for xs in np.array_split(np.arange(small.shape[1]), grid):
            if len(ys) and len(xs):
                tile_means.append(float(small[np.ix_(ys, xs)].mean()))
    illumination_std = float(np.std(tile_means)) if tile_means else 0.0

    smooth = cv2.GaussianBlur(gray, (3, 3), 0).astype(np.float32)
    residual = values - smooth
    residual_median = float(np.median(residual))
    noise_mad = float(1.4826 * np.median(np.abs(residual - residual_median)))
    skew_angle, skew_confidence = estimate_skew(gray, thresholds)

    # Physical DPI cannot be inferred from pixels alone. Report a pixel-based
    # effective-resolution proxy and leave DPI unknown unless metadata exists.
    return {
        "width_px": int(width),
        "height_px": int(height),
        "pixel_count": int(width * height),
        "short_side_px": int(min(width, height)),
        "effective_resolution_proxy_short_side_px": int(min(width, height)),
        "dpi": None,
        "brightness_mean_0_255": brightness,
        "contrast_std_0_255": contrast_std,
        "contrast_p95_minus_p5": contrast_range,
        "laplacian_variance_blur_indicator": laplacian_variance,
        "tile_mean_illumination_std_0_255": illumination_std,
        "high_frequency_residual_mad_0_255": noise_mad,
        "skew_angle_deg": skew_angle,
        "skew_confidence_heuristic": skew_confidence,
        "thresholds_used": asdict(thresholds),
        "limitations": [
            "Laplacian variance changes with image scale, text density, and compression; it is not a calibrated blur probability.",
            "Tile mean variation mixes page shading with layout/content changes.",
            "High-frequency residual also responds to fine text and faint punctuation, not only sensor noise.",
            "Hough skew confidence is heuristic and can be low or misleading for borderless or sparse documents.",
            "Pixel dimensions are not physical DPI; no DPI is inferred without reliable source metadata.",
        ],
    }
