"""Quality-guided OCR preprocessing isolated from production services."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import time
from typing import Any

import cv2
import numpy as np

from experiments.ocr_phase9d.quality import QualityThresholds, analyze_image_quality


@dataclass(frozen=True)
class AdaptiveConfig:
    quality: QualityThresholds = QualityThresholds()
    target_short_side_px: int = 900
    maximum_upscale_factor: float = 1.65
    maximum_dimension_px: int = 3000
    unsharp_amount: float = 0.45
    unsharp_sigma: float = 1.0
    clahe_clip_limit: float = 1.6
    clahe_grid: int = 8
    denoise_h: float = 4.0
    enable_adaptive_threshold: bool = True
    adaptive_threshold_block_size: int = 31
    adaptive_threshold_c: int = 9
    # Post-transform quality metrics are diagnostic only; disabling their
    # computation must not change the image passed to OCR.
    measure_quality_after: bool = True
    # Perspective correction is intentionally disabled: this experiment has no
    # validated, high-confidence page-boundary detector.
    perspective_correction_enabled: bool = False


@dataclass
class AdaptivePreprocessResult:
    original_image: np.ndarray
    processed_image: np.ndarray
    quality_before: dict[str, Any]
    quality_after: dict[str, Any] | None
    operations: list[str]
    fallback_used: bool = False
    fallback_reason: str | None = None
    config: dict[str, Any] | None = None
    stage_latencies_ms: dict[str, float] = field(default_factory=dict)


def _gray(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        return image.copy()
    if image.shape[2] == 4:
        return cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def _rotate_expanded(gray: np.ndarray, angle_degrees: float) -> np.ndarray:
    height, width = gray.shape[:2]
    center = (width / 2.0, height / 2.0)
    matrix = cv2.getRotationMatrix2D(center, angle_degrees, 1.0)
    cosine, sine = abs(matrix[0, 0]), abs(matrix[0, 1])
    new_width = int(math_ceil(height * sine + width * cosine))
    new_height = int(math_ceil(height * cosine + width * sine))
    matrix[0, 2] += new_width / 2.0 - center[0]
    matrix[1, 2] += new_height / 2.0 - center[1]
    border = int(np.median(np.concatenate((gray[0, :], gray[-1, :], gray[:, 0], gray[:, -1]))))
    return cv2.warpAffine(gray, matrix, (new_width, new_height), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=border)


def math_ceil(value: float) -> int:
    return int(np.ceil(value))


def adaptive_preprocess_image(
    image: np.ndarray,
    config: AdaptiveConfig | None = None,
) -> AdaptivePreprocessResult:
    """Apply only quality-triggered operations; never mutate or discard input."""
    config = config or AdaptiveConfig()
    if not isinstance(image, np.ndarray) or image.size == 0 or image.ndim not in (2, 3):
        raise ValueError("image must be a non-empty grayscale or color numpy array")
    total_started = time.perf_counter()
    stage_latencies_ms: dict[str, float] = {}
    original = image.copy()
    stage_started = time.perf_counter()
    quality_before = analyze_image_quality(original, config.quality)
    stage_latencies_ms["quality_assessment_before_ms"] = (time.perf_counter() - stage_started) * 1000.0
    operations: list[str] = []
    current = original
    try:
        stage_started = time.perf_counter()
        current = _gray(current)
        if original.ndim == 3:
            operations.append("convert_to_grayscale")

        short_side = min(current.shape[:2])
        if short_side < config.quality.low_resolution_short_side_px:
            requested = config.target_short_side_px / max(short_side, 1)
            dimension_cap = config.maximum_dimension_px / max(current.shape[:2])
            scale = min(requested, config.maximum_upscale_factor, dimension_cap)
            if scale > 1.02:
                current = cv2.resize(
                    current,
                    (max(2, int(round(current.shape[1] * scale))), max(2, int(round(current.shape[0] * scale)))),
                    interpolation=cv2.INTER_CUBIC,
                )
                operations.append(f"upscale_low_resolution_x{scale:.3f}")
        stage_latencies_ms["grayscale_and_resizing_ms"] = (time.perf_counter() - stage_started) * 1000.0

        stage_started = time.perf_counter()
        if quality_before["high_frequency_residual_mad_0_255"] >= config.quality.high_noise_mad:
            current = cv2.fastNlMeansDenoising(
                current, None, h=float(config.denoise_h), templateWindowSize=7, searchWindowSize=21
            )
            operations.append(f"mild_nlmeans_denoise_h{config.denoise_h:g}")
        stage_latencies_ms["denoising_ms"] = (time.perf_counter() - stage_started) * 1000.0

        stage_started = time.perf_counter()
        if (
            quality_before["laplacian_variance_blur_indicator"] < config.quality.blur_laplacian_variance_below
            and quality_before["high_frequency_residual_mad_0_255"] < config.quality.high_noise_mad
        ):
            softened = cv2.GaussianBlur(current, (0, 0), sigmaX=float(config.unsharp_sigma))
            current = cv2.addWeighted(current, 1.0 + float(config.unsharp_amount), softened, -float(config.unsharp_amount), 0)
            operations.append(f"mild_unsharp_mask_low_blur_amount{config.unsharp_amount:g}")
        stage_latencies_ms["sharpening_ms"] = (time.perf_counter() - stage_started) * 1000.0

        stage_started = time.perf_counter()
        low_contrast = quality_before["contrast_std_0_255"] < config.quality.low_contrast_std
        uneven = quality_before["tile_mean_illumination_std_0_255"] >= config.quality.uneven_illumination_std
        if low_contrast or uneven:
            clahe = cv2.createCLAHE(
                clipLimit=float(config.clahe_clip_limit),
                tileGridSize=(int(config.clahe_grid), int(config.clahe_grid)),
            )
            current = clahe.apply(current)
            reasons = "+".join(name for name, active in (("low_contrast", low_contrast), ("uneven_illumination", uneven)) if active)
            operations.append(f"clahe_{reasons}_clip{config.clahe_clip_limit:g}")
        stage_latencies_ms["contrast_enhancement_ms"] = (time.perf_counter() - stage_started) * 1000.0

        stage_started = time.perf_counter()
        angle = float(quality_before["skew_angle_deg"])
        confidence = float(quality_before["skew_confidence_heuristic"])
        if (
            confidence >= config.quality.minimum_skew_confidence
            and config.quality.minimum_deskew_angle_deg <= abs(angle) <= config.quality.maximum_deskew_angle_deg
        ):
            # Hough angle uses image coordinates. A positive detected slope is
            # corrected with a positive OpenCV rotation in this coordinate frame.
            current = _rotate_expanded(current, angle)
            operations.append(f"deskew_{angle:+.2f}deg_conf{confidence:.2f}")
        stage_latencies_ms["geometric_correction_ms"] = (time.perf_counter() - stage_started) * 1000.0

        stage_started = time.perf_counter()
        if (
            config.enable_adaptive_threshold
            and config.quality.severe_low_contrast_std > 0
            and quality_before["contrast_std_0_255"] < config.quality.severe_low_contrast_std
            and quality_before["high_frequency_residual_mad_0_255"] < config.quality.high_noise_mad
            and not uneven
        ):
            block = max(3, int(config.adaptive_threshold_block_size) | 1)
            current = cv2.adaptiveThreshold(
                current, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY,
                block, int(config.adaptive_threshold_c),
            )
            operations.append(f"adaptive_threshold_block{block}_c{config.adaptive_threshold_c}")
        stage_latencies_ms["adaptive_threshold_ms"] = (time.perf_counter() - stage_started) * 1000.0

        if config.measure_quality_after:
            stage_started = time.perf_counter()
            after = analyze_image_quality(current, config.quality)
            stage_latencies_ms["quality_assessment_after_ms"] = (time.perf_counter() - stage_started) * 1000.0
        else:
            after = None
            stage_latencies_ms["quality_assessment_after_ms"] = 0.0
        stage_latencies_ms["adaptive_total_ms"] = (time.perf_counter() - total_started) * 1000.0
        return AdaptivePreprocessResult(
            original_image=original,
            processed_image=current,
            quality_before=quality_before,
            quality_after=after,
            operations=operations,
            config=asdict(config),
            stage_latencies_ms=stage_latencies_ms,
        )
    except Exception as exc:
        # Return a fresh copy of the actual source image on any processing error.
        return AdaptivePreprocessResult(
            original_image=original,
            processed_image=original.copy(),
            quality_before=quality_before,
            quality_after=quality_before,
            operations=operations,
            fallback_used=True,
            fallback_reason=f"{type(exc).__name__}: {exc}",
            config=asdict(config),
            stage_latencies_ms={**stage_latencies_ms, "adaptive_total_ms": (time.perf_counter() - total_started) * 1000.0},
        )
