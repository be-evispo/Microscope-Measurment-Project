"""Local ROI Gradient Analyzer for Sub-Pixel Edge Snapping (Section 4.1 & 4.2).

Computes noise-resistant 2D spatial gradients (Scharr and Sobel) strictly within
a small local ROI patch around the user's click, estimates local edge normals
for arbitrary edge orientations, and extracts 1D directional gradient profiles.
Never modifies the input image buffer.
"""

from __future__ import annotations

from dataclasses import dataclass
import math

import cv2
import numpy as np
import numpy.typing as npt

from core.edge_detection.edge_snap_models import GradientOperator
from core.measurement.coordinate_transform import Point2D


@dataclass(frozen=True)
class LocalGradientPatch:
    """Computed gradient fields for a local ROI patch in original image coordinates."""

    x0: int
    y0: int
    width: int
    height: int
    gray_patch: npt.NDArray[np.float64]
    gx: npt.NDArray[np.float64]
    gy: npt.NDArray[np.float64]
    magnitude: npt.NDArray[np.float64]
    orientation_rad: npt.NDArray[np.float64]
    noise_sigma: float
    dynamic_range: float


@dataclass(frozen=True)
class DirectionalProfileSample:
    """1D gradient and intensity profile sampled along a unit search normal."""

    offsets_px: npt.NDArray[np.float64]
    projected_gradients: npt.NDArray[np.float64]
    magnitudes: npt.NDArray[np.float64]
    intensities: npt.NDArray[np.float64]
    orientations_deg: npt.NDArray[np.float64]
    direction_consistencies: npt.NDArray[np.float64]
    search_normal: tuple[float, float]
    noise_sigma: float
    dynamic_range: float


class GradientAnalyzer:
    """Analyzes local spatial gradients and directional profiles around a selected point."""

    @staticmethod
    def extract_local_gradient_patch(
        image: npt.NDArray[np.generic],
        center: Point2D,
        search_radius_px: int,
        operator: GradientOperator = GradientOperator.SCHARR,
        *,
        gaussian_sigma: float = 0.75,
        input_color_order: str = "BGR",
    ) -> LocalGradientPatch:
        """Extract a padded local ROI around `center` and compute normalized gradients.

        Only the small ROI patch (`2 * (R + 4) + 1` px square) is converted to float64
        luminance and filtered, avoiding full-frame allocations.
        """
        if image is None or not isinstance(image, np.ndarray) or image.size == 0:
            raise ValueError("Input image must be a non-empty NumPy array.")
        if image.ndim not in (2, 3):
            raise ValueError(f"Unsupported image dimensions: {image.ndim}D.")
        if not (math.isfinite(center.x) and math.isfinite(center.y)):
            raise ValueError("Clicked center coordinate must be finite.")

        img_h, img_w = int(image.shape[0]), int(image.shape[1])
        r = max(1, min(50, int(search_radius_px)))
        margin = r + 5

        cx_int = int(round(center.x))
        cy_int = int(round(center.y))

        x0 = max(0, cx_int - margin)
        y0 = max(0, cy_int - margin)
        x1 = min(img_w, cx_int + margin + 1)
        y1 = min(img_h, cy_int + margin + 1)

        if x1 - x0 < 3 or y1 - y0 < 3:
            raise ValueError("Selected point is outside valid image bounds.")

        roi_raw = image[y0:y1, x0:x1]
        gray = GradientAnalyzer._to_luminance_float64(roi_raw, input_color_order=input_color_order)

        # Symmetric 3x3 Gaussian smoothing reduces high-frequency sensor noise
        # while introducing zero phase/location shift on symmetric edges.
        if gaussian_sigma > 0.0:
            smoothed = cv2.GaussianBlur(
                gray,
                (3, 3),
                sigmaX=float(gaussian_sigma),
                sigmaY=float(gaussian_sigma),
                borderType=cv2.BORDER_REPLICATE,
            )
        else:
            smoothed = gray

        # Normalize kernel scale so gx, gy represent intensity change per pixel (dI/dx, dI/dy):
        # - Scharr 3x3 has weight sum 16 on each side -> divide by 32.0
        # - Sobel 3x3 has weight sum 4 on each side -> divide by 8.0
        if operator == GradientOperator.SCHARR:
            gx = cv2.Scharr(smoothed, cv2.CV_64F, 1, 0, borderType=cv2.BORDER_REPLICATE) / 32.0
            gy = cv2.Scharr(smoothed, cv2.CV_64F, 0, 1, borderType=cv2.BORDER_REPLICATE) / 32.0
        else:
            gx = cv2.Sobel(smoothed, cv2.CV_64F, 1, 0, ksize=3, borderType=cv2.BORDER_REPLICATE) / 8.0
            gy = cv2.Sobel(smoothed, cv2.CV_64F, 0, 1, ksize=3, borderType=cv2.BORDER_REPLICATE) / 8.0

        mag = np.hypot(gx, gy)
        ori = np.arctan2(gy, gx)

        # Robust background gradient noise floor via Median Absolute Deviation (MAD)
        # using the lower 65% of gradient magnitudes in the patch (excluding the edge peak itself)
        q65 = float(np.percentile(mag, 65.0))
        bg_samples = mag[mag <= q65]
        if bg_samples.size > 0:
            med_bg = float(np.median(bg_samples))
            mad_bg = float(np.median(np.abs(bg_samples - med_bg)))
            noise_sigma = max(0.25, med_bg + 1.4826 * mad_bg)
        else:
            noise_sigma = 1.0

        dyn_range = float(np.percentile(gray, 95.0) - np.percentile(gray, 5.0))

        return LocalGradientPatch(
            x0=x0,
            y0=y0,
            width=x1 - x0,
            height=y1 - y0,
            gray_patch=gray,
            gx=gx,
            gy=gy,
            magnitude=mag,
            orientation_rad=ori,
            noise_sigma=noise_sigma,
            dynamic_range=max(1.0, dyn_range),
        )

    @staticmethod
    def estimate_local_edge_normal(
        patch: LocalGradientPatch,
        center: Point2D,
        search_radius_px: int,
    ) -> tuple[float, float]:
        """Estimate the dominant unit edge normal `(nx, ny)` in `[center - R, center + R]`.

        Uses the 2x2 structure tensor (outer product of gradient vectors weighted by
        distance to `center`) to determine the principal gradient axis without sign
        cancellation, then aligns the sign with the strongest local gradient vector.
        """
        lx = center.x - patch.x0
        ly = center.y - patch.y0
        r = max(1, int(search_radius_px))

        y_indices, x_indices = np.ogrid[0 : patch.height, 0 : patch.width]
        dist_sq = (x_indices - lx) ** 2 + (y_indices - ly) ** 2
        mask = dist_sq <= float((r + 1) ** 2)

        if not np.any(mask):
            return (1.0, 0.0)

        spatial_weight = np.exp(-0.5 * dist_sq / max(1.0, float(r * r))) * mask
        gx_sub = patch.gx * spatial_weight
        gy_sub = patch.gy * spatial_weight
        mag_sub = patch.magnitude * spatial_weight

        max_mag = float(np.max(mag_sub))
        if max_mag <= 1e-6:
            return (1.0, 0.0)

        # Structure tensor components J_xx, J_xy, J_yy
        j_xx = float(np.sum(gx_sub * gx_sub))
        j_xy = float(np.sum(gx_sub * gy_sub))
        j_yy = float(np.sum(gy_sub * gy_sub))

        # Principal eigenvector of [[j_xx, j_xy], [j_xy, j_yy]]
        angle = 0.5 * math.atan2(2.0 * j_xy, j_xx - j_yy)
        nx = math.cos(angle)
        ny = math.sin(angle)

        # Align sign with the peak gradient vector inside the search disk
        peak_idx = np.unravel_index(int(np.argmax(mag_sub)), mag_sub.shape)
        peak_gx = float(patch.gx[peak_idx])
        peak_gy = float(patch.gy[peak_idx])
        if peak_gx * nx + peak_gy * ny < 0.0:
            nx = -nx
            ny = -ny

        norm = math.hypot(nx, ny)
        if norm <= 1e-9:
            return (1.0, 0.0)
        return (nx / norm, ny / norm)

    @staticmethod
    def sample_directional_profile(
        patch: LocalGradientPatch,
        center: Point2D,
        search_radius_px: int,
        search_normal: tuple[float, float] | None = None,
    ) -> DirectionalProfileSample:
        """Sample a 1D gradient and intensity profile along `search_normal` for `t in [-R, +R]`."""
        r = max(1, min(50, int(search_radius_px)))
        if search_normal is None:
            nx, ny = GradientAnalyzer.estimate_local_edge_normal(patch, center, r)
        else:
            norm = math.hypot(search_normal[0], search_normal[1])
            if norm <= 1e-9:
                nx, ny = GradientAnalyzer.estimate_local_edge_normal(patch, center, r)
            else:
                nx, ny = search_normal[0] / norm, search_normal[1] / norm

        # Tangent unit vector perpendicular to search normal
        tx, ty = -ny, nx

        # Phase-align sample offsets to the canonical integer grid along `search_normal`
        # so sub-pixel click jitter or zoom quantization along the normal samples identical positions.
        s0 = center.x * nx + center.y * ny
        phase_shift = round(s0) - s0
        offsets = np.arange(-r, r + 1, dtype=np.float64) + phase_shift
        n_samples = len(offsets)
        proj_grads = np.zeros(n_samples, dtype=np.float64)
        mags = np.zeros(n_samples, dtype=np.float64)
        intensities = np.zeros(n_samples, dtype=np.float64)
        orientations_deg = np.zeros(n_samples, dtype=np.float64)
        consistencies = np.zeros(n_samples, dtype=np.float64)

        lx0 = center.x - patch.x0
        ly0 = center.y - patch.y0

        for idx, t in enumerate(offsets):
            px = lx0 + t * nx
            py = ly0 + t * ny

            gx_val = GradientAnalyzer.sample_bilinear(patch.gx, px, py)
            gy_val = GradientAnalyzer.sample_bilinear(patch.gy, px, py)
            mag_val = math.hypot(gx_val, gy_val)
            i_val = GradientAnalyzer.sample_bilinear(patch.gray_patch, px, py)

            # Directional derivative magnitude along the search normal
            proj_val = abs(gx_val * nx + gy_val * ny)
            ori_deg = math.degrees(math.atan2(gy_val, gx_val))

            # Evaluate edge continuity / direction consistency along the tangent crest (-1, 0, +1 px)
            if mag_val > 1e-6:
                ux, uy = gx_val / mag_val, gy_val / mag_val
                gx_t1 = GradientAnalyzer.sample_bilinear(patch.gx, px + tx, py + ty)
                gy_t1 = GradientAnalyzer.sample_bilinear(patch.gy, px + tx, py + ty)
                gx_t2 = GradientAnalyzer.sample_bilinear(patch.gx, px - tx, py - ty)
                gy_t2 = GradientAnalyzer.sample_bilinear(patch.gy, px - tx, py - ty)

                m1 = math.hypot(gx_t1, gy_t1)
                m2 = math.hypot(gx_t2, gy_t2)
                c1 = abs((gx_t1 * ux + gy_t1 * uy) / m1) if m1 > 1e-6 else 0.0
                c2 = abs((gx_t2 * ux + gy_t2 * uy) / m2) if m2 > 1e-6 else 0.0
                # Also reward gradient magnitude continuity along tangent
                mag_ratio = (min(mag_val, m1) / max(mag_val, m1, 1e-6) + min(mag_val, m2) / max(mag_val, m2, 1e-6)) * 0.5
                consistency = float(np.clip(0.65 * (0.5 * (c1 + c2)) + 0.35 * mag_ratio, 0.0, 1.0))
            else:
                consistency = 0.0

            proj_grads[idx] = proj_val
            mags[idx] = mag_val
            intensities[idx] = i_val
            orientations_deg[idx] = ori_deg
            consistencies[idx] = consistency

        return DirectionalProfileSample(
            offsets_px=offsets,
            projected_gradients=proj_grads,
            magnitudes=mags,
            intensities=intensities,
            orientations_deg=orientations_deg,
            direction_consistencies=consistencies,
            search_normal=(nx, ny),
            noise_sigma=patch.noise_sigma,
            dynamic_range=patch.dynamic_range,
        )

    @staticmethod
    def sample_bilinear(field_2d: npt.NDArray[np.float64], x: float, y: float) -> float:
        """Sample a 2D float64 array at fractional coordinate `(x, y)` with clamped bilinear interpolation."""
        h, w = field_2d.shape
        x_clamped = max(0.0, min(float(w - 1), float(x)))
        y_clamped = max(0.0, min(float(h - 1), float(y)))

        x0 = int(math.floor(x_clamped))
        y0 = int(math.floor(y_clamped))
        x1 = min(w - 1, x0 + 1)
        y1 = min(h - 1, y0 + 1)

        fx = x_clamped - x0
        fy = y_clamped - y0

        v00 = float(field_2d[y0, x0])
        v10 = float(field_2d[y0, x1])
        v01 = float(field_2d[y1, x0])
        v11 = float(field_2d[y1, x1])

        top = v00 * (1.0 - fx) + v10 * fx
        bottom = v01 * (1.0 - fx) + v11 * fx
        return float(top * (1.0 - fy) + bottom * fy)

    @staticmethod
    def _to_luminance_float64(
        patch: npt.NDArray[np.generic],
        *,
        input_color_order: str = "BGR",
    ) -> npt.NDArray[np.float64]:
        """Convert a grayscale, BGR, RGB, or BGRA patch to a 2D float64 luminance array without mutating input."""
        if patch.ndim == 2:
            return patch.astype(np.float64, copy=True)
        channels = patch.shape[2]
        if channels == 1:
            return patch[:, :, 0].astype(np.float64, copy=True)
        arr = patch[:, :, :3].astype(np.float64, copy=False)
        if input_color_order.upper() == "RGB":
            # ITU-R BT.601 luminance: 0.299 R + 0.587 G + 0.114 B
            return 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
        # Default BGR order
        return 0.114 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.299 * arr[:, :, 2]
