"""Core Edge Detection and Sub-Pixel Snapping Engine (Sections 4, 5, 6, 13, 14).

Coordinates local ROI gradient analysis (Scharr/Sobel), tool-aware measurement
normal estimation, 1D parabolic sub-pixel refinement, and 6-factor confidence
validation. Also provides analytical sub-pixel synthetic edge generators and
the quantitative validation benchmark suite.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence

import numpy as np
import numpy.typing as npt

from app.constants import MeasurementToolType
from core.edge_detection.edge_snap_models import (
    EdgeSnapConfig,
    EdgeSnapResult,
    EdgeSnapStatus,
     is_point_snap_applicable,
)
from core.edge_detection.edge_snap_validator import EdgeSnapValidator
from core.edge_detection.gradient_analyzer import GradientAnalyzer, LocalGradientPatch
from core.edge_detection.subpixel_refiner import SubPixelRefiner
from core.measurement.coordinate_transform import Point2D


@dataclass(frozen=True)
class BenchmarkSampleRecord:
    """Single trial record in the Sub-Pixel Edge Snapping validation benchmark (Section 14)."""

    scenario: str
    orientation_deg: float
    ground_truth_point: Point2D
    clicked_point: Point2D
    refined_point: Point2D
    original_error_px: float
    refined_error_px: float
    confidence: float
    status: str
    accepted: bool


@dataclass(frozen=True)
class BenchmarkScenarioSummary:
    """Aggregated error metrics for a benchmark scenario."""

    scenario: str
    trial_count: int
    success_rate: float
    original_mae_px: float
    refined_mae_px: float
    original_rmse_px: float
    refined_rmse_px: float
    original_std_px: float
    refined_std_px: float
    improvement_ratio: float


class EdgeDetectionEngine:
    """Pure computational engine for local sub-pixel edge detection and coordinate refinement."""

    def __init__(self, default_config: EdgeSnapConfig | None = None) -> None:
        self.default_config: EdgeSnapConfig = default_config or EdgeSnapConfig()

    def snap_point(
        self,
        image: npt.NDArray[np.generic] | None,
        clicked_point: Point2D,
        *,
        config: EdgeSnapConfig | None = None,
        tool: MeasurementToolType | None = None,
        prior_points: Sequence[Point2D] | None = None,
        explicit_normal: tuple[float, float] | None = None,
        input_color_order: str = "BGR",
    ) -> EdgeSnapResult:
        """Analyze a local image region around `clicked_point` and return a validated EdgeSnapResult.

        Never modifies `image`. Always preserves `original_point = clicked_point` and
        falls back to `refined_point = clicked_point` whenever confidence is insufficient
        or no valid edge is found.
        """
        cfg = config or self.default_config

        # 1. Validate inputs
        if image is None or not isinstance(image, np.ndarray) or image.size == 0 or image.ndim not in (2, 3):
            return self._invalid_result(
                clicked_point,
                cfg,
                status=EdgeSnapStatus.INVALID_INPUT,
                reason="Invalid or empty image buffer.",
            )

        if not (math.isfinite(clicked_point.x) and math.isfinite(clicked_point.y)):
            return self._invalid_result(
                clicked_point,
                cfg,
                status=EdgeSnapStatus.INVALID_INPUT,
                reason="Clicked coordinate contains NaN or Inf.",
            )

        img_h, img_w = int(image.shape[0]), int(image.shape[1])
        if not (0.0 <= clicked_point.x <= float(img_w - 1) and 0.0 <= clicked_point.y <= float(img_h - 1)):
            return self._invalid_result(
                clicked_point,
                cfg,
                status=EdgeSnapStatus.OUT_OF_RANGE,
                reason=(
                    f"Clicked coordinate ({clicked_point.x:.2f}, {clicked_point.y:.2f}) "
                    f"is outside image bounds ({img_w}x{img_h})."
                ),
            )

        # Check tool-level applicability (e.g. center point of Circle Center-Radius is not a boundary)
        pt_idx = len(prior_points) if prior_points is not None else 0
        if tool is not None and not is_point_snap_applicable(tool, pt_idx):
            return self._invalid_result(
                clicked_point,
                cfg,
                status=EdgeSnapStatus.NO_EDGE_FOUND,
                reason=f"Point {pt_idx + 1} of {tool.value} is a geometric center rather than an edge boundary.",
            )

        # 2. Extract local ROI gradient patch
        try:
            patch = GradientAnalyzer.extract_local_gradient_patch(
                image,
                clicked_point,
                search_radius_px=cfg.search_radius_px,
                operator=cfg.operator,
                input_color_order=input_color_order,
            )
        except ValueError as exc:
            return self._invalid_result(
                clicked_point,
                cfg,
                status=EdgeSnapStatus.INVALID_INPUT,
                reason=str(exc),
            )

        # 3. Determine search normal (Section 4.2)
        search_normal = self.resolve_search_normal(
            patch=patch,
            clicked_point=clicked_point,
            search_radius_px=cfg.search_radius_px,
            tool=tool,
            prior_points=prior_points,
            explicit_normal=explicit_normal,
        )

        # 4. Sample 1D directional profile along search normal
        profile = GradientAnalyzer.sample_directional_profile(
            patch=patch,
            center=clicked_point,
            search_radius_px=cfg.search_radius_px,
            search_normal=search_normal,
        )

        # 5. Find and refine candidate peaks via parabolic interpolation (Section 5)
        candidates = SubPixelRefiner.find_and_refine_candidates(
            profile=profile,
            original_point=clicked_point,
            image_dimensions=(img_w, img_h),
            enable_subpixel=cfg.subpixel_interpolation,
        )

        # 6. Validate candidate peaks and compute 6-factor confidence (Section 6)
        return EdgeSnapValidator.select_and_validate(
            original_point=clicked_point,
            candidates=candidates,
            profile=profile,
            config=cfg,
        )

    @staticmethod
    def resolve_search_normal(
        *,
        patch: LocalGradientPatch,
        clicked_point: Point2D,
        search_radius_px: int,
        tool: MeasurementToolType | None = None,
        prior_points: Sequence[Point2D] | None = None,
        explicit_normal: tuple[float, float] | None = None,
    ) -> tuple[float, float]:
        """Determine the 1D search normal `(nx, ny)` for `clicked_point` (Section 4.2).

        - If `explicit_normal` is provided, normalizes and returns it.
        - For `HORIZONTAL_DISTANCE`, searches along `(1, 0)` if horizontal gradient dominates,
          otherwise uses the local gradient normal.
        - For `VERTICAL_DISTANCE`, searches along `(0, 1)` if vertical gradient dominates,
          otherwise uses the local gradient normal.
        - For `CIRCLE_CENTER` and `RADIUS` (point index 1 with center `prior_points[0]`),
          uses the radial unit vector from center through `clicked_point` if aligned with
          local gradient, else blends with local gradient normal.
        - For general linear/polygon/point tools, uses the structure-tensor local edge normal
          (which is perpendicular to the local edge tangent at any arbitrary angle).
        """
        if explicit_normal is not None:
            norm = math.hypot(explicit_normal[0], explicit_normal[1])
            if norm > 1e-9:
                return (explicit_normal[0] / norm, explicit_normal[1] / norm)

        grad_nx, grad_ny = GradientAnalyzer.estimate_local_edge_normal(
            patch, clicked_point, search_radius_px
        )

        if tool == MeasurementToolType.HORIZONTAL_DISTANCE:
            if abs(grad_nx) >= 0.35:
                return (1.0 if grad_nx >= 0 else -1.0, 0.0)
            return (grad_nx, grad_ny)

        if tool == MeasurementToolType.VERTICAL_DISTANCE:
            if abs(grad_ny) >= 0.35:
                return (0.0, 1.0 if grad_ny >= 0 else -1.0)
            return (grad_nx, grad_ny)

        if (
            tool in (MeasurementToolType.CIRCLE_CENTER, MeasurementToolType.RADIUS)
            and prior_points
            and len(prior_points) == 1
        ):
            center = prior_points[0]
            dx = clicked_point.x - center.x
            dy = clicked_point.y - center.y
            r_len = math.hypot(dx, dy)
            if r_len > 2.0:
                rx, ry = dx / r_len, dy / r_len
                # If local edge gradient agrees with radial direction within ~45 deg, use radial normal
                if abs(rx * grad_nx + ry * grad_ny) >= 0.70:
                    return (rx, ry)

        return (grad_nx, grad_ny)

    @staticmethod
    def _invalid_result(
        point: Point2D,
        cfg: EdgeSnapConfig,
        *,
        status: EdgeSnapStatus,
        reason: str,
    ) -> EdgeSnapResult:
        return EdgeSnapResult(
            original_point=point,
            refined_point=point,
            gradient_magnitude=0.0,
            edge_orientation_deg=0.0,
            search_normal=(1.0, 0.0),
            search_distance_px=0.0,
            search_radius_px=cfg.search_radius_px,
            confidence=0.0,
            status=status,
            rejection_reason=reason,
            operator=cfg.operator,
            subpixel_interpolation=cfg.subpixel_interpolation,
            algorithm=cfg.algorithm_name,
            candidates=tuple(),
        )


# ======================================================================
# Synthetic Sub-Pixel Ground-Truth Generators & Benchmark (Sections 13 & 14)
# ======================================================================


def _erf_vec(z: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
    """Vectorized error function erf(z) using math.erf."""
    vfunc = np.vectorize(math.erf, otypes=[np.float64])
    return vfunc(z)


def generate_synthetic_linear_edge_image(
    width: int = 256,
    height: int = 256,
    *,
    edge_point: Point2D = Point2D(128.372, 128.0),
    normal_angle_deg: float = 0.0,
    low_intensity: float = 35.0,
    high_intensity: float = 220.0,
    blur_sigma_px: float = 1.0,
    noise_std: float = 0.0,
    illumination_gradient: float = 0.0,
    channels: int = 3,
    seed: int = 42,
) -> npt.NDArray[np.uint8]:
    """Generate a synthetic image with a mathematically known fractional-pixel linear edge.

    The true edge passes through `edge_point` with unit normal `(cos(theta), sin(theta))`.
    Signed distance from `(x, y)` to the edge is:
        d(x, y) = (x - edge_point.x) * cos(theta) + (y - edge_point.y) * sin(theta)
    Intensity follows the exact Gaussian-integrated step response:
        I(x, y) = low + 0.5 * (high - low) * (1 + erf(d(x, y) / (sqrt(2) * sigma)))
    """
    theta = math.radians(float(normal_angle_deg))
    nx = math.cos(theta)
    ny = math.sin(theta)

    yy, xx = np.mgrid[0:height, 0:width].astype(np.float64)
    signed_dist = (xx - edge_point.x) * nx + (yy - edge_point.y) * ny

    sigma = max(0.35, float(blur_sigma_px))
    denom = math.sqrt(2.0) * sigma
    step = 0.5 * (1.0 + _erf_vec(signed_dist / denom))
    img_f = float(low_intensity) + (float(high_intensity) - float(low_intensity)) * step

    if abs(illumination_gradient) > 1e-6:
        illum = illumination_gradient * ((xx / max(1.0, float(width - 1))) - 0.5)
        img_f = img_f + illum

    if noise_std > 0.0:
        rng = np.random.default_rng(seed)
        img_f = img_f + rng.normal(0.0, float(noise_std), size=img_f.shape)

    gray_u8 = np.clip(np.round(img_f), 0, 255).astype(np.uint8)
    if channels == 1:
        return gray_u8
    return np.stack([gray_u8] * channels, axis=-1)


def generate_synthetic_circular_edge_image(
    width: int = 256,
    height: int = 256,
    *,
    center: Point2D = Point2D(128.25, 127.75),
    radius_px: float = 60.42,
    inside_intensity: float = 215.0,
    outside_intensity: float = 35.0,
    blur_sigma_px: float = 1.0,
    noise_std: float = 0.0,
    channels: int = 3,
    seed: int = 42,
) -> npt.NDArray[np.uint8]:
    """Generate a synthetic circular boundary with exact fractional-pixel center and radius."""
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float64)
    radial_dist = np.hypot(xx - center.x, yy - center.y)
    signed_dist = float(radius_px) - radial_dist

    sigma = max(0.35, float(blur_sigma_px))
    step = 0.5 * (1.0 + _erf_vec(signed_dist / (math.sqrt(2.0) * sigma)))
    img_f = float(outside_intensity) + (float(inside_intensity) - float(outside_intensity)) * step

    if noise_std > 0.0:
        rng = np.random.default_rng(seed)
        img_f = img_f + rng.normal(0.0, float(noise_std), size=img_f.shape)

    gray_u8 = np.clip(np.round(img_f), 0, 255).astype(np.uint8)
    if channels == 1:
        return gray_u8
    return np.stack([gray_u8] * channels, axis=-1)


def generate_synthetic_double_edge_image(
    width: int = 256,
    height: int = 256,
    *,
    center_x: float = 128.0,
    separation_px: float = 4.0,
    blur_sigma_px: float = 0.9,
    channels: int = 3,
) -> npt.NDArray[np.uint8]:
    """Generate two parallel vertical edges at `center_x - separation_px/2` and `center_x + separation_px/2`."""
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float64)
    x_left = center_x - 0.5 * separation_px
    x_right = center_x + 0.5 * separation_px
    denom = math.sqrt(2.0) * max(0.35, blur_sigma_px)
    stripe = 0.5 * (_erf_vec((xx - x_left) / denom) - _erf_vec((xx - x_right) / denom))
    img_f = 35.0 + 185.0 * stripe
    gray_u8 = np.clip(np.round(img_f), 0, 255).astype(np.uint8)
    if channels == 1:
        return gray_u8
    return np.stack([gray_u8] * channels, axis=-1)


def run_validation_benchmark() -> tuple[list[BenchmarkScenarioSummary], list[BenchmarkSampleRecord]]:
    """Run the Section 14 synthetic validation benchmark comparing manual click vs sub-pixel refinement."""
    engine = EdgeDetectionEngine()
    cfg = EdgeSnapConfig(
        enabled=True,
        search_radius_px=5,
        subpixel_interpolation=True,
        min_confidence=0.50,
    )

    scenarios = [
        ("Vertical High-Contrast (0°)", 0.0, 30.0, 225.0, 1.0, 0.0),
        ("Horizontal High-Contrast (90°)", 90.0, 30.0, 225.0, 1.0, 0.0),
        ("Diagonal 45° Edge", 45.0, 30.0, 225.0, 1.0, 0.0),
        ("Slanted 22.5° Edge", 22.5, 30.0, 225.0, 1.0, 0.0),
        ("Blurred Edge (sigma=1.8 px)", 0.0, 30.0, 225.0, 1.8, 0.0),
        ("Moderate Noise (std=6.0)", 30.0, 35.0, 220.0, 1.0, 6.0),
        ("Medium-Low Contrast (ΔI=60)", 0.0, 95.0, 155.0, 1.0, 2.0),
    ]

    summaries: list[BenchmarkScenarioSummary] = []
    all_records: list[BenchmarkSampleRecord] = []

    subpixel_fracs = (-0.42, -0.28, -0.14, 0.12, 0.27, 0.39)
    click_offsets = (-2.0, -1.2, 0.8, 1.7, -2.5, 2.2)

    for name, angle_deg, low_i, high_i, sigma, noise in scenarios:
        theta = math.radians(angle_deg)
        nx, ny = math.cos(theta), math.sin(theta)
        orig_errs: list[float] = []
        ref_errs: list[float] = []
        successes = 0

        for idx, (frac, click_off) in enumerate(zip(subpixel_fracs, click_offsets)):
            gt_pt = Point2D(128.0 + frac * nx, 128.0 + frac * ny)
            img = generate_synthetic_linear_edge_image(
                256,
                256,
                edge_point=gt_pt,
                normal_angle_deg=angle_deg,
                low_intensity=low_i,
                high_intensity=high_i,
                blur_sigma_px=sigma,
                noise_std=noise,
                seed=100 + idx,
            )
            clicked = Point2D(gt_pt.x + click_off * nx, gt_pt.y + click_off * ny)
            res = engine.snap_point(img, clicked, config=cfg)

            # Signed perpendicular distance from ground truth line
            orig_err = abs((clicked.x - gt_pt.x) * nx + (clicked.y - gt_pt.y) * ny)
            ref_err = abs((res.refined_point.x - gt_pt.x) * nx + (res.refined_point.y - gt_pt.y) * ny)
            if res.is_success:
                successes += 1

            orig_errs.append(orig_err)
            ref_errs.append(ref_err)
            all_records.append(
                BenchmarkSampleRecord(
                    scenario=name,
                    orientation_deg=angle_deg,
                    ground_truth_point=gt_pt,
                    clicked_point=clicked,
                    refined_point=res.refined_point,
                    original_error_px=orig_err,
                    refined_error_px=ref_err,
                    confidence=res.confidence,
                    status=res.status.value,
                    accepted=res.is_success,
                )
            )

        orig_arr = np.asarray(orig_errs, dtype=np.float64)
        ref_arr = np.asarray(ref_errs, dtype=np.float64)
        orig_mae = float(np.mean(orig_arr))
        ref_mae = float(np.mean(ref_arr))
        orig_rmse = float(np.sqrt(np.mean(orig_arr**2)))
        ref_rmse = float(np.sqrt(np.mean(ref_arr**2)))
        orig_std = float(np.std(orig_arr))
        ref_std = float(np.std(ref_arr))
        imp = orig_mae / max(1e-6, ref_mae)

        summaries.append(
            BenchmarkScenarioSummary(
                scenario=name,
                trial_count=len(orig_errs),
                success_rate=successes / len(orig_errs),
                original_mae_px=orig_mae,
                refined_mae_px=ref_mae,
                original_rmse_px=orig_rmse,
                refined_rmse_px=ref_rmse,
                original_std_px=orig_std,
                refined_std_px=ref_std,
                improvement_ratio=imp,
            )
        )

    return summaries, all_records
