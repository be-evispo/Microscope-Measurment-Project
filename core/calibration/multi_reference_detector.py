"""Multi-Reference Calibration & Spatial Estimation System (Sections 4.2 & 5).

Detects multiple physical reference markings (horizontal/vertical stage micrometer
scales, 2D calibration dot/cross grids, and fiducial standards), rejects outliers
using Median/MAD and RANSAC consensus, fits spatial transformations (isotropic,
anisotropic, affine, projective when justified), and evaluates calibration quality.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
from typing import Any, Sequence

import cv2
import numpy as np
import numpy.typing as npt

from core.measurement.coordinate_transform import Point2D


@dataclass(frozen=True)
class DetectedReferenceMarker:
    """Single detected physical reference interval or marker pair."""

    marker_id: str
    reference_kind: str
    p1: Point2D
    p2: Point2D
    pixel_distance: float
    known_distance_um: float
    estimated_scale_um_per_px: float
    axis: str = "xy"  # "x", "y", or "xy"
    confidence: float = 1.0
    accepted: bool = True
    residual_um: float = 0.0


@dataclass(frozen=True)
class SpatialCalibrationFit:
    """Spatial calibration parameters estimated from 1D or 2D reference geometry."""

    scale_x_um_per_pixel: float
    scale_y_um_per_pixel: float
    rotation_deg: float = 0.0
    skew_deg: float = 0.0
    transformation_matrix: list[list[float]] | None = None
    transform_model: str = "isotropic"  # "isotropic", "anisotropic", "affine", "projective"
    residual_rms_um: float = 0.0


@dataclass(frozen=True)
class MultiReferenceQualityMetrics:
    """Quality and reliability metrics for a multi-reference calibration run."""

    detected_count: int
    accepted_count: int
    rejected_count: int
    scale_variation_cv: float
    residual_error_um: float
    detection_confidence: float
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    is_valid: bool = False
    invalid_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "detected_count": int(self.detected_count),
            "accepted_count": int(self.accepted_count),
            "rejected_count": int(self.rejected_count),
            "scale_variation_cv": float(self.scale_variation_cv),
            "residual_error_um": float(self.residual_error_um),
            "detection_confidence": float(self.detection_confidence),
            "timestamp": self.timestamp.isoformat(),
            "is_valid": bool(self.is_valid),
            "invalid_reason": self.invalid_reason,
        }


@dataclass(frozen=True)
class MultiReferenceDetectionResult:
    """Complete result of multi-reference detection and robust spatial estimation."""

    markers: tuple[DetectedReferenceMarker, ...]
    scale_x_um_per_pixel: float
    scale_y_um_per_pixel: float
    isotropic_scale_um_per_pixel: float
    spatial_fit: SpatialCalibrationFit
    quality: MultiReferenceQualityMetrics


def generate_multi_reference_target_image(
    width: int = 1280,
    height: int = 800,
    *,
    pitch_px: float = 50.0,
    pitch_px_y: float | None = None,
    grid_rows: int = 5,
    grid_cols: int = 7,
) -> npt.NDArray[np.uint8]:
    """Generate a traceable multi-reference stage micrometer & 2D dot grid target image."""
    py = float(pitch_px_y if pitch_px_y is not None else pitch_px)
    px = float(pitch_px)
    img = np.full((height, width, 3), 24, dtype=np.uint8)

    cx, cy = width // 2, height // 2

    # 1. Central 2D calibration dot grid with high-contrast circular fiducials
    start_x = cx - ((grid_cols - 1) * px) * 0.5
    start_y = cy - ((grid_rows - 1) * py) * 0.5 - 30.0
    for r in range(grid_rows):
        for c in range(grid_cols):
            gx = int(round(start_x + c * px))
            gy = int(round(start_y + r * py))
            if 20 <= gx < width - 20 and 20 <= gy < height - 20:
                cv2.circle(img, (gx, gy), 6, (240, 245, 250), -1, cv2.LINE_AA)
                cv2.circle(img, (gx, gy), 9, (90, 180, 240), 1, cv2.LINE_AA)

    # 2. Horizontal stage micrometer scale near bottom
    scale_y = height - 90
    num_ticks = 9
    half_span = ((num_ticks - 1) * px) * 0.5
    sx0 = int(round(cx - half_span))
    sx1 = int(round(cx + half_span))
    cv2.line(img, (sx0, scale_y), (sx1, scale_y), (235, 240, 245), 2)
    for idx in range(num_ticks):
        tx = int(round(sx0 + idx * px))
        tick_h = 18 if idx % 2 == 0 else 12
        cv2.line(img, (tx, scale_y - tick_h), (tx, scale_y + 4), (235, 240, 245), 2)

    # 3. Vertical stage micrometer scale on left side
    v_scale_x = 90
    v_num_ticks = 7
    v_half_span = ((v_num_ticks - 1) * py) * 0.5
    sy0 = int(round(cy - v_half_span))
    sy1 = int(round(cy + v_half_span))
    cv2.line(img, (v_scale_x, sy0), (v_scale_x, sy1), (235, 240, 245), 2)
    for idx in range(v_num_ticks):
        ty = int(round(sy0 + idx * py))
        tick_w = 18 if idx % 2 == 0 else 12
        cv2.line(img, (v_scale_x - 4, ty), (v_scale_x + tick_w, ty), (235, 240, 245), 2)

    return img


class MultiReferenceDetector:
    """Detects and evaluates multiple physical calibration references using robust statistics."""

    def __init__(
        self,
        *,
        min_accepted_references: int = 3,
        mad_threshold: float = 2.5,
        ransac_inlier_ratio_tol: float = 0.035,
        max_scale_variation_cv: float = 0.05,
        min_confidence: float = 0.60,
    ) -> None:
        self.min_accepted_references: int = max(1, int(min_accepted_references))
        self.mad_threshold: float = max(0.5, float(mad_threshold))
        self.ransac_inlier_ratio_tol: float = max(0.005, float(ransac_inlier_ratio_tol))
        self.max_scale_variation_cv: float = max(0.001, float(max_scale_variation_cv))
        self.min_confidence: float = max(0.1, min(1.0, float(min_confidence)))

    # ------------------------------------------------------------------
    # Robust Statistical Estimators (Median/MAD & RANSAC)
    # ------------------------------------------------------------------

    def filter_outliers_median_mad(
        self,
        values: Sequence[float],
    ) -> tuple[float, list[bool]]:
        """Compute robust median and inlier mask using Median Absolute Deviation (MAD).

        Never blindly averages all detected references.
        """
        if not values:
            return 0.0, []
        arr = np.asarray(values, dtype=np.float64)
        median_val = float(np.median(arr))
        if len(arr) < 3:
            spread = float(np.max(np.abs(arr - median_val))) / max(1e-9, abs(median_val))
            inliers = [spread <= self.max_scale_variation_cv for _ in values]
            return median_val, inliers

        abs_dev = np.abs(arr - median_val)
        mad = float(np.median(abs_dev))
        # Consistent normal-equivalent sigma from MAD (1.4826 * MAD), with relative floor
        sigma_est = max(1.4826 * mad, 0.0075 * abs(median_val))
        mask = [bool(abs(v - median_val) <= self.mad_threshold * sigma_est) for v in arr]
        inlier_vals = arr[np.asarray(mask, dtype=bool)]
        robust_center = float(np.median(inlier_vals)) if len(inlier_vals) > 0 else median_val
        return robust_center, mask

    def ransac_scale_consensus(
        self,
        values: Sequence[float],
    ) -> tuple[float, list[bool]]:
        """Deterministic RANSAC consensus over 1D scale hypotheses."""
        if not values:
            return 0.0, []
        arr = np.asarray(values, dtype=np.float64)
        best_inliers: np.ndarray = np.zeros(len(arr), dtype=bool)
        best_count = -1
        best_var = float("inf")

        for hypothesis in arr:
            if hypothesis <= 0:
                continue
            rel_err = np.abs(arr - hypothesis) / hypothesis
            inlier_mask = rel_err <= self.ransac_inlier_ratio_tol
            count = int(np.sum(inlier_mask))
            if count > 0:
                inlier_subset = arr[inlier_mask]
                var = float(np.var(inlier_subset))
                if count > best_count or (count == best_count and var < best_var):
                    best_count = count
                    best_var = var
                    best_inliers = inlier_mask

        if best_count <= 0:
            return self.filter_outliers_median_mad(values)

        # Refine on consensus set using Median/MAD
        consensus_vals = arr[best_inliers]
        med = float(np.median(consensus_vals))
        abs_dev = np.abs(consensus_vals - med)
        mad = float(np.median(abs_dev))
        sigma = max(1.4826 * mad, 0.0075 * abs(med))

        final_mask: list[bool] = []
        for idx, val in enumerate(arr):
            is_in = bool(best_inliers[idx]) and (abs(val - med) <= self.mad_threshold * sigma)
            final_mask.append(is_in)

        accepted_arr = arr[np.asarray(final_mask, dtype=bool)]
        final_scale = float(np.median(accepted_arr)) if len(accepted_arr) > 0 else med
        return final_scale, final_mask

    # ------------------------------------------------------------------
    # Evaluation from Explicit Reference Markers
    # ------------------------------------------------------------------

    def evaluate_markers(
        self,
        candidate_markers: Sequence[DetectedReferenceMarker],
        *,
        grid_correspondences: Sequence[tuple[Point2D, Point2D]] | None = None,
        allow_affine: bool = True,
        allow_projective: bool = False,
    ) -> MultiReferenceDetectionResult:
        """Evaluate candidate reference markers, reject outliers, and compute robust calibration."""
        now = datetime.now(timezone.utc)
        total_detected = len(candidate_markers)
        if total_detected == 0:
            empty_fit = SpatialCalibrationFit(
                scale_x_um_per_pixel=0.0,
                scale_y_um_per_pixel=0.0,
                transform_model="none",
            )
            empty_q = MultiReferenceQualityMetrics(
                detected_count=0,
                accepted_count=0,
                rejected_count=0,
                scale_variation_cv=1.0,
                residual_error_um=0.0,
                detection_confidence=0.0,
                timestamp=now,
                is_valid=False,
                invalid_reason="No physical reference markers detected.",
            )
            return MultiReferenceDetectionResult(
                markers=(),
                scale_x_um_per_pixel=0.0,
                scale_y_um_per_pixel=0.0,
                isotropic_scale_um_per_pixel=0.0,
                spatial_fit=empty_fit,
                quality=empty_q,
            )

        # Separate X, Y, and general markers
        x_indices = [i for i, m in enumerate(candidate_markers) if m.axis == "x"]
        y_indices = [i for i, m in enumerate(candidate_markers) if m.axis == "y"]
        all_scales = [m.estimated_scale_um_per_px for m in candidate_markers]

        iso_scale, global_mask = self.ransac_scale_consensus(all_scales)

        # If dedicated X and Y markers exist, estimate separate X and Y scales
        accepted_flags = list(global_mask)
        if len(x_indices) >= 2 and len(y_indices) >= 2:
            x_scales = [candidate_markers[i].estimated_scale_um_per_px for i in x_indices]
            y_scales = [candidate_markers[i].estimated_scale_um_per_px for i in y_indices]
            scale_x, x_mask = self.ransac_scale_consensus(x_scales)
            scale_y, y_mask = self.ransac_scale_consensus(y_scales)
            for local_i, global_i in enumerate(x_indices):
                accepted_flags[global_i] = x_mask[local_i]
            for local_i, global_i in enumerate(y_indices):
                accepted_flags[global_i] = y_mask[local_i]
            iso_scale = 0.5 * (scale_x + scale_y)
        else:
            scale_x = iso_scale
            scale_y = iso_scale

        evaluated_markers: list[DetectedReferenceMarker] = []
        residuals_um: list[float] = []
        accepted_scales: list[float] = []
        accepted_confidences: list[float] = []

        for idx, m in enumerate(candidate_markers):
            is_acc = accepted_flags[idx] and m.confidence >= self.min_confidence
            ref_scale = (
                scale_x
                if m.axis == "x"
                else (scale_y if m.axis == "y" else iso_scale)
            )
            pred_um = m.pixel_distance * ref_scale
            res_um = abs(pred_um - m.known_distance_um)
            evaluated_markers.append(
                DetectedReferenceMarker(
                    marker_id=m.marker_id,
                    reference_kind=m.reference_kind,
                    p1=m.p1,
                    p2=m.p2,
                    pixel_distance=m.pixel_distance,
                    known_distance_um=m.known_distance_um,
                    estimated_scale_um_per_px=m.estimated_scale_um_per_px,
                    axis=m.axis,
                    confidence=m.confidence,
                    accepted=is_acc,
                    residual_um=res_um,
                )
            )
            if is_acc:
                residuals_um.append(res_um)
                accepted_scales.append(m.estimated_scale_um_per_px)
                accepted_confidences.append(m.confidence)

        accepted_count = len(accepted_scales)
        rejected_count = total_detected - accepted_count

        if accepted_count > 1:
            # For anisotropic setups, compute axis-normalized relative variation
            norm_devs: list[float] = []
            for m in evaluated_markers:
                if not m.accepted:
                    continue
                target_s = scale_x if m.axis == "x" else (scale_y if m.axis == "y" else iso_scale)
                if target_s > 0:
                    norm_devs.append((m.estimated_scale_um_per_px - target_s) / target_s)
            scale_cv = float(np.std(norm_devs)) if norm_devs else 0.0
        elif accepted_count == 1:
            scale_cv = 0.0
        else:
            scale_cv = 1.0

        rms_residual_um = (
            float(math.sqrt(sum(r * r for r in residuals_um) / len(residuals_um)))
            if residuals_um
            else 0.0
        )
        mean_conf = (
            float(sum(accepted_confidences) / len(accepted_confidences))
            if accepted_confidences
            else 0.0
        )

        # Fit 2D spatial transformation if 2D grid correspondences are available
        if grid_correspondences and len(grid_correspondences) >= 4:
            spatial_fit = self.fit_spatial_grid_transformation(
                grid_correspondences,
                fallback_scale_x=scale_x,
                fallback_scale_y=scale_y,
                allow_affine=allow_affine,
                allow_projective=allow_projective,
            )
            scale_x = spatial_fit.scale_x_um_per_pixel
            scale_y = spatial_fit.scale_y_um_per_pixel
            iso_scale = 0.5 * (scale_x + scale_y)
            rms_residual_um = min(rms_residual_um, spatial_fit.residual_rms_um) if rms_residual_um > 0 else spatial_fit.residual_rms_um
        else:
            is_aniso = not math.isclose(scale_x, scale_y, rel_tol=1e-4)
            spatial_fit = SpatialCalibrationFit(
                scale_x_um_per_pixel=scale_x,
                scale_y_um_per_pixel=scale_y,
                rotation_deg=0.0,
                skew_deg=0.0,
                transformation_matrix=None,
                transform_model="anisotropic" if is_aniso else "isotropic",
                residual_rms_um=rms_residual_um,
            )

        # Quality gate checks
        reasons: list[str] = []
        if accepted_count < self.min_accepted_references:
            reasons.append(
                f"Insufficient accepted references ({accepted_count} < {self.min_accepted_references})."
            )
        if scale_cv > self.max_scale_variation_cv:
            reasons.append(
                f"Scale variation CV ({scale_cv * 100.0:.2f}%) exceeds threshold ({self.max_scale_variation_cv * 100.0:.2f}%)."
            )
        if mean_conf < self.min_confidence:
            reasons.append(
                f"Detection confidence ({mean_conf:.2f}) below minimum ({self.min_confidence:.2f})."
            )
        if scale_x <= 0 or scale_y <= 0:
            reasons.append("Estimated physical scale is non-positive.")

        is_valid = len(reasons) == 0
        quality = MultiReferenceQualityMetrics(
            detected_count=total_detected,
            accepted_count=accepted_count,
            rejected_count=rejected_count,
            scale_variation_cv=scale_cv,
            residual_error_um=rms_residual_um,
            detection_confidence=mean_conf,
            timestamp=now,
            is_valid=is_valid,
            invalid_reason=" ".join(reasons),
        )
        return MultiReferenceDetectionResult(
            markers=tuple(evaluated_markers),
            scale_x_um_per_pixel=scale_x,
            scale_y_um_per_pixel=scale_y,
            isotropic_scale_um_per_pixel=iso_scale,
            spatial_fit=spatial_fit,
            quality=quality,
        )

    # ------------------------------------------------------------------
    # 2D Spatial Grid Transformation Fitting (Least Squares + SVD)
    # ------------------------------------------------------------------

    @staticmethod
    def fit_spatial_grid_transformation(
        correspondences: Sequence[tuple[Point2D, Point2D]],
        *,
        fallback_scale_x: float = 1.0,
        fallback_scale_y: float = 1.0,
        allow_affine: bool = True,
        allow_projective: bool = False,
    ) -> SpatialCalibrationFit:
        """Estimate X/Y scale, rotation, skew, and optional affine/projective matrix from 2D grid points.

        Starts with the simplest valid model and only adopts complex geometric correction
        when experimentally justified by non-collinear 2D points and improved residual error.
        """
        n = len(correspondences)
        if n < 3:
            return SpatialCalibrationFit(
                scale_x_um_per_pixel=fallback_scale_x,
                scale_y_um_per_pixel=fallback_scale_y,
                transform_model="isotropic",
            )

        src = np.array([[p_img.x, p_img.y] for p_img, _ in correspondences], dtype=np.float64)
        dst = np.array([[p_um.x, p_um.y] for _, p_um in correspondences], dtype=np.float64)

        # 1. Axis-aligned anisotropic model: x_um = sx * x + tx, y_um = sy * y + ty
        src_mean = np.mean(src, axis=0)
        dst_mean = np.mean(dst, axis=0)
        src_c = src - src_mean
        dst_c = dst - dst_mean

        denom_x = float(np.sum(src_c[:, 0] ** 2))
        denom_y = float(np.sum(src_c[:, 1] ** 2))
        sx_simple = float(np.sum(src_c[:, 0] * dst_c[:, 0]) / denom_x) if denom_x > 1e-9 else fallback_scale_x
        sy_simple = float(np.sum(src_c[:, 1] * dst_c[:, 1]) / denom_y) if denom_y > 1e-9 else fallback_scale_y
        sx_simple = abs(sx_simple) if sx_simple != 0 else fallback_scale_x
        sy_simple = abs(sy_simple) if sy_simple != 0 else fallback_scale_y

        pred_simple = np.column_stack(
            [
                src_c[:, 0] * sx_simple + dst_mean[0],
                src_c[:, 1] * sy_simple + dst_mean[1],
            ]
        )
        rms_simple = float(np.sqrt(np.mean(np.sum((pred_simple - dst) ** 2, axis=1))))

        if not allow_affine or denom_x <= 1e-6 or denom_y <= 1e-6:
            is_aniso = not math.isclose(sx_simple, sy_simple, rel_tol=1e-4)
            return SpatialCalibrationFit(
                scale_x_um_per_pixel=sx_simple,
                scale_y_um_per_pixel=sy_simple,
                rotation_deg=0.0,
                skew_deg=0.0,
                transformation_matrix=None,
                transform_model="anisotropic" if is_aniso else "isotropic",
                residual_rms_um=rms_simple,
            )

        # 2. Least-squares 2x3 Affine fit: [x_um, y_um]^T = A [x, y]^T + t
        design = np.column_stack([src, np.ones(n, dtype=np.float64)])
        params_x, _, _, _ = np.linalg.lstsq(design, dst[:, 0], rcond=None)
        params_y, _, _, _ = np.linalg.lstsq(design, dst[:, 1], rcond=None)
        affine_mat = np.vstack([params_x, params_y])  # shape (2, 3)

        pred_affine = (design @ affine_mat.T)
        rms_affine = float(np.sqrt(np.mean(np.sum((pred_affine - dst) ** 2, axis=1))))

        # QR decomposition of linear 2x2 block to extract scale_x, scale_y, rotation, and skew
        a00, a01 = float(affine_mat[0, 0]), float(affine_mat[0, 1])
        a10, a11 = float(affine_mat[1, 0]), float(affine_mat[1, 1])
        sx_aff = math.hypot(a00, a10)
        rotation_rad = math.atan2(a10, a00)
        rotation_deg = math.degrees(rotation_rad)

        cos_r, sin_r = math.cos(rotation_rad), math.sin(rotation_rad)
        shear = a01 * cos_r + a11 * sin_r
        sy_aff = abs(-a01 * sin_r + a11 * cos_r)
        skew_deg = math.degrees(math.atan2(shear, sy_aff)) if sy_aff > 1e-9 else 0.0

        # Adopt affine model only if rotation/skew is non-trivial and reduces residual error
        has_rotation_or_skew = abs(rotation_deg) > 0.05 or abs(skew_deg) > 0.05
        if has_rotation_or_skew and rms_affine < rms_simple * 0.85:
            # 3. Optional projective homography check only if explicitly allowed and >= 6 points
            if allow_projective and n >= 6:
                homog, _ = cv2.findHomography(src, dst, method=0)
                if homog is not None:
                    src_h = np.column_stack([src, np.ones(n)])
                    proj_raw = (src_h @ homog.T)
                    w = proj_raw[:, 2:3]
                    if np.all(np.abs(w) > 1e-6):
                        pred_proj = proj_raw[:, :2] / w
                        rms_proj = float(np.sqrt(np.mean(np.sum((pred_proj - dst) ** 2, axis=1))))
                        if rms_proj < rms_affine * 0.70:
                            return SpatialCalibrationFit(
                                scale_x_um_per_pixel=sx_aff,
                                scale_y_um_per_pixel=sy_aff,
                                rotation_deg=rotation_deg,
                                skew_deg=skew_deg,
                                transformation_matrix=homog.tolist(),
                                transform_model="projective",
                                residual_rms_um=rms_proj,
                            )

            return SpatialCalibrationFit(
                scale_x_um_per_pixel=sx_aff,
                scale_y_um_per_pixel=sy_aff,
                rotation_deg=rotation_deg,
                skew_deg=skew_deg,
                transformation_matrix=affine_mat.tolist(),
                transform_model="affine",
                residual_rms_um=rms_affine,
            )

        is_aniso = not math.isclose(sx_simple, sy_simple, rel_tol=1e-4)
        return SpatialCalibrationFit(
            scale_x_um_per_pixel=sx_simple,
            scale_y_um_per_pixel=sy_simple,
            rotation_deg=rotation_deg,
            skew_deg=skew_deg,
            transformation_matrix=None,
            transform_model="anisotropic" if is_aniso else "isotropic",
            residual_rms_um=rms_simple,
        )

    # ------------------------------------------------------------------
    # Image-Based Reference Detection (Stage Micrometer & 2D Grid)
    # ------------------------------------------------------------------

    def detect_from_image(
        self,
        image_bgr: npt.NDArray[np.uint8],
        *,
        known_pitch_um: float = 100.0,
        known_pitch_y_um: float | None = None,
        allow_affine: bool = True,
    ) -> MultiReferenceDetectionResult:
        """Detect physical reference markings in a microscope image and compute calibration.

        Inspects for:
        1. 2D circular dot calibration grid patterns.
        2. Horizontal stage micrometer tick mark sequences.
        3. Vertical stage micrometer tick mark sequences.
        """
        if image_bgr is None or image_bgr.size == 0 or known_pitch_um <= 0:
            return self.evaluate_markers(())

        pitch_x_um = float(known_pitch_um)
        pitch_y_um = float(known_pitch_y_um if known_pitch_y_um is not None else known_pitch_um)

        gray = (
            cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
            if image_bgr.ndim == 3
            else image_bgr
        )

        markers: list[DetectedReferenceMarker] = []
        grid_correspondences: list[tuple[Point2D, Point2D]] = []

        # 1. Detect 2D circular calibration dots if present
        dot_markers, dot_corresp = self._detect_2d_dot_grid(gray, pitch_x_um, pitch_y_um)
        markers.extend(dot_markers)
        grid_correspondences.extend(dot_corresp)

        # 2. Detect horizontal stage micrometer tick intervals
        horiz_markers = self._detect_horizontal_scale_ticks(gray, pitch_x_um)
        markers.extend(horiz_markers)

        # 3. Detect vertical stage micrometer tick intervals
        vert_markers = self._detect_vertical_scale_ticks(gray, pitch_y_um)
        markers.extend(vert_markers)

        return self.evaluate_markers(
            markers,
            grid_correspondences=grid_correspondences if len(grid_correspondences) >= 4 else None,
            allow_affine=allow_affine,
        )

    def _detect_2d_dot_grid(
        self,
        gray: npt.NDArray[np.uint8],
        pitch_x_um: float,
        pitch_y_um: float,
    ) -> tuple[list[DetectedReferenceMarker], list[tuple[Point2D, Point2D]]]:
        """Detect a regular 2D array of circular fiducial dots and extract X/Y intervals."""
        _, thresh = cv2.threshold(gray, 200, 255, cv2.THRESH_BINARY)
        contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        dot_centers: list[Point2D] = []
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if not (25.0 <= area <= 450.0):
                continue
            perim = cv2.arcLength(cnt, True)
            if perim <= 0:
                continue
            circularity = 4.0 * math.pi * area / (perim * perim)
            if circularity < 0.72:
                continue
            moments = cv2.moments(cnt)
            if moments["m00"] > 0:
                cx = float(moments["m10"] / moments["m00"])
                cy = float(moments["m01"] / moments["m00"])
                dot_centers.append(Point2D(cx, cy))

        if len(dot_centers) < 6:
            return [], []

        # Cluster dots into rows by Y coordinate
        sorted_by_y = sorted(dot_centers, key=lambda p: p.y)
        rows: list[list[Point2D]] = []
        row_tol_px = 12.0
        for pt in sorted_by_y:
            if not rows or abs(pt.y - rows[-1][-1].y) > row_tol_px:
                rows.append([pt])
            else:
                rows[-1].append(pt)

        valid_rows = [ sorted(r, key=lambda p: p.x) for r in rows if len(r) >= 3 ]
        if len(valid_rows) < 2:
            return [], []

        markers: list[DetectedReferenceMarker] = []
        correspondences: list[tuple[Point2D, Point2D]] = []
        m_idx = 0

        # Horizontal neighbor pairs along each row
        for r_idx, row in enumerate(valid_rows):
            for c_idx in range(len(row) - 1):
                p1, p2 = row[c_idx], row[c_idx + 1]
                dist_px = p1.distance_to(p2)
                if dist_px > 5.0:
                    m_idx += 1
                    markers.append(
                        DetectedReferenceMarker(
                            marker_id=f"GRID-X-{m_idx:02d}",
                            reference_kind="grid_cell_x",
                            p1=p1,
                            p2=p2,
                            pixel_distance=dist_px,
                            known_distance_um=pitch_x_um,
                            estimated_scale_um_per_px=pitch_x_um / dist_px,
                            axis="x",
                            confidence=0.95,
                        )
                    )
            for c_idx, pt in enumerate(row):
                correspondences.append(
                    (pt, Point2D(float(c_idx) * pitch_x_um, float(r_idx) * pitch_y_um))
                )

        # Vertical neighbor pairs across adjacent rows with matching column count
        min_cols = min(len(r) for r in valid_rows)
        for r_idx in range(len(valid_rows) - 1):
            r_top = valid_rows[r_idx]
            r_bot = valid_rows[r_idx + 1]
            if len(r_top) == len(r_bot):
                for c_idx in range(min_cols):
                    p1, p2 = r_top[c_idx], r_bot[c_idx]
                    dist_px = p1.distance_to(p2)
                    if dist_px > 5.0:
                        m_idx += 1
                        markers.append(
                            DetectedReferenceMarker(
                                marker_id=f"GRID-Y-{m_idx:02d}",
                                reference_kind="grid_cell_y",
                                p1=p1,
                                p2=p2,
                                pixel_distance=dist_px,
                                known_distance_um=pitch_y_um,
                                estimated_scale_um_per_px=pitch_y_um / dist_px,
                                axis="y",
                                confidence=0.95,
                            )
                        )

        return markers, correspondences

    def _detect_horizontal_scale_ticks(
        self,
        gray: npt.NDArray[np.uint8],
        known_pitch_um: float,
    ) -> list[DetectedReferenceMarker]:
        """Detect horizontal stage micrometer tick intervals near the bottom of the frame."""
        h, w = gray.shape[:2]
        if h < 120 or w < 200:
            return []

        # Search bottom band where stage micrometer scales are positioned
        y_band_top = max(0, h - 130)
        y_band_bot = min(h, h - 75)
        band = gray[y_band_top:y_band_bot, :]
        if band.size == 0:
            return []

        # locate horizontal baseline row (highest bright row count)
        bright_mask = (band >= 210).astype(np.uint8)
        row_counts = np.sum(bright_mask, axis=1)
        baseline_rel_y = int(np.argmax(row_counts))
        if row_counts[baseline_rel_y] < 120:
            return []

        baseline_y = y_band_top + baseline_rel_y
        # Sample tick profile 8 pixels above the baseline
        sample_y = max(0, baseline_y - 8)
        if sample_y >= h:
            return []

        profile = gray[sample_y, :]
        tick_cols = np.where(profile >= 210)[0]
        if len(tick_cols) < 4:
            return []

        # Group contiguous bright columns into sub-pixel tick centers
        tick_centers_x: list[float] = []
        group: list[int] = [int(tick_cols[0])]
        for col in tick_cols[1:]:
            if int(col) - group[-1] <= 2:
                group.append(int(col))
            else:
                if len(group) <= 6:
                    tick_centers_x.append(float(sum(group)) / len(group))
                group = [int(col)]
        if len(group) <= 6:
            tick_centers_x.append(float(sum(group)) / len(group))

        if len(tick_centers_x) < 4:
            return []

        # Check periodicity of adjacent tick intervals
        spacings = [
            tick_centers_x[i + 1] - tick_centers_x[i]
            for i in range(len(tick_centers_x) - 1)
            if tick_centers_x[i + 1] - tick_centers_x[i] >= 5.0
        ]
        if len(spacings) < 3:
            return []

        med_spacing = float(np.median(spacings))
        # Group into major intervals if ticks are fine subdivisions (e.g. 10 px minor ticks for 50/100 px major)
        markers: list[DetectedReferenceMarker] = []
        step_stride = 5 if med_spacing < 20.0 and len(tick_centers_x) >= 15 else 1
        for idx in range(0, len(tick_centers_x) - step_stride, step_stride):
            x0 = tick_centers_x[idx]
            x1 = tick_centers_x[idx + step_stride]
            dist_px = x1 - x0
            if dist_px <= 4.0:
                continue
            p1 = Point2D(x0, float(baseline_y))
            p2 = Point2D(x1, float(baseline_y))
            markers.append(
                DetectedReferenceMarker(
                    marker_id=f"H-TICK-{len(markers) + 1:02d}",
                    reference_kind="horizontal_tick_interval",
                    p1=p1,
                    p2=p2,
                    pixel_distance=dist_px,
                    known_distance_um=known_pitch_um,
                    estimated_scale_um_per_px=known_pitch_um / dist_px,
                    axis="x",
                    confidence=0.90,
                )
            )
        return markers

    def _detect_vertical_scale_ticks(
        self,
        gray: npt.NDArray[np.uint8],
        known_pitch_y_um: float,
    ) -> list[DetectedReferenceMarker]:
        """Detect vertical stage micrometer tick intervals along the left margin."""
        h, w = gray.shape[:2]
        if h < 200 or w < 150:
            return []

        x_band_left = 60
        x_band_right = min(w, 130)
        band = gray[:, x_band_left:x_band_right]
        if band.size == 0:
            return []

        bright_mask = (band >= 210).astype(np.uint8)
        col_counts = np.sum(bright_mask, axis=0)
        baseline_rel_x = int(np.argmax(col_counts))
        if col_counts[baseline_rel_x] < 100:
            return []

        baseline_x = x_band_left + baseline_rel_x
        sample_x = min(w - 1, baseline_x + 8)
        profile = gray[:, sample_x]
        tick_rows = np.where(profile >= 210)[0]
        if len(tick_rows) < 4:
            return []

        tick_centers_y: list[float] = []
        group: list[int] = [int(tick_rows[0])]
        for row in tick_rows[1:]:
            if int(row) - group[-1] <= 2:
                group.append(int(row))
            else:
                if len(group) <= 6:
                    tick_centers_y.append(float(sum(group)) / len(group))
                group = [int(row)]
        if len(group) <= 6:
            tick_centers_y.append(float(sum(group)) / len(group))

        if len(tick_centers_y) < 4:
            return []

        markers: list[DetectedReferenceMarker] = []
        for idx in range(len(tick_centers_y) - 1):
            y0 = tick_centers_y[idx]
            y1 = tick_centers_y[idx + 1]
            dist_px = y1 - y0
            if dist_px <= 4.0:
                continue
            p1 = Point2D(float(baseline_x), y0)
            p2 = Point2D(float(baseline_x), y1)
            markers.append(
                DetectedReferenceMarker(
                    marker_id=f"V-TICK-{len(markers) + 1:02d}",
                    reference_kind="vertical_tick_interval",
                    p1=p1,
                    p2=p2,
                    pixel_distance=dist_px,
                    known_distance_um=known_pitch_y_um,
                    estimated_scale_um_per_px=known_pitch_y_um / dist_px,
                    axis="y",
                    confidence=0.90,
                )
            )
        return markers
