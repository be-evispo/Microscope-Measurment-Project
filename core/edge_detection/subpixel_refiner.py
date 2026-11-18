"""Sub-Pixel Parabolic Interpolation Refiner for Edge Snapping (Section 5).

Refines discrete gradient extrema along a 1D search normal to fractional pixel
positions using 3-point parabolic interpolation:

    delta = 0.5 * (g_{-1} - g_{+1}) / (g_{-1} - 2 * g_0 + g_{+1})
    x_refined = x_peak + delta

Validates denominator concavity, rejects NaN/Inf, enforces physical bounds
(|delta| <= 0.5 px), and extracts all candidate local extrema along the profile.
"""

from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

from core.edge_detection.edge_snap_models import CandidateEdgePeak
from core.edge_detection.gradient_analyzer import DirectionalProfileSample
from core.measurement.coordinate_transform import Point2D

MIN_PARABOLIC_DENOMINATOR: float = 1e-7
MAX_SUBPIXEL_DELTA_PX: float = 0.5


@dataclass(frozen=True)
class ParabolicRefinementResult:
    """Structured output of a 3-point parabolic sub-pixel interpolation."""

    is_valid: bool
    delta_px: float
    rejection_reason: str = ""


class SubPixelRefiner:
    """Computes validated parabolic sub-pixel offsets and extracts candidate edge peaks."""

    @staticmethod
    def parabolic_interpolate(
        g_minus_1: float,
        g_0: float,
        g_plus_1: float,
        *,
        max_abs_delta: float = MAX_SUBPIXEL_DELTA_PX,
    ) -> ParabolicRefinementResult:
        """Compute sub-pixel offset `delta` from three adjacent gradient magnitudes `(g_{-1}, g_0, g_{+1})`.

        Formula (Section 5):
            delta = 0.5 * (g_{-1} - g_{+1}) / (g_{-1} - 2 * g_0 + g_{+1})

        Requirements:
        - `g_{-1}, g_0, g_{+1}` must be finite and `g_0 > 0`.
        - `g_0` must be a local maximum (`g_0 >= g_{-1}` and `g_0 >= g_{+1}`).
        - Denominator `denom = g_{-1} - 2 * g_0 + g_{+1}` must be strictly negative
          (concave down) with `|denom| >= MIN_PARABOLIC_DENOMINATOR`.
        - Computed `delta` must be finite and within `[-max_abs_delta, +max_abs_delta]`.
        """
        if not (math.isfinite(g_minus_1) and math.isfinite(g_0) and math.isfinite(g_plus_1)):
            return ParabolicRefinementResult(
                is_valid=False,
                delta_px=0.0,
                rejection_reason="Non-finite gradient sample values (NaN or Inf).",
            )

        if g_0 <= 0.0 or g_minus_1 < 0.0 or g_plus_1 < 0.0:
            return ParabolicRefinementResult(
                is_valid=False,
                delta_px=0.0,
                rejection_reason="Gradient magnitude must be strictly positive at peak.",
            )

        if g_0 < g_minus_1 or g_0 < g_plus_1:
            return ParabolicRefinementResult(
                is_valid=False,
                delta_px=0.0,
                rejection_reason="Center sample is not a local gradient maximum.",
            )

        denom = g_minus_1 - 2.0 * g_0 + g_plus_1
        if not math.isfinite(denom) or abs(denom) < MIN_PARABOLIC_DENOMINATOR:
            return ParabolicRefinementResult(
                is_valid=False,
                delta_px=0.0,
                rejection_reason="Invalid or near-zero parabolic interpolation denominator.",
            )

        if denom > 0.0:
            return ParabolicRefinementResult(
                is_valid=False,
                delta_px=0.0,
                rejection_reason="Parabolic curvature is convex rather than a local maximum.",
            )

        raw_delta = 0.5 * (g_minus_1 - g_plus_1) / denom
        if not math.isfinite(raw_delta):
            return ParabolicRefinementResult(
                is_valid=False,
                delta_px=0.0,
                rejection_reason="Parabolic interpolation produced non-finite offset.",
            )

        limit = max(0.05, min(0.5, float(max_abs_delta)))
        if abs(raw_delta) > limit + 1e-6:
            return ParabolicRefinementResult(
                is_valid=False,
                delta_px=0.0,
                rejection_reason=f"Sub-pixel offset ({raw_delta:.4f} px) exceeds physical interval ±{limit:.2f} px.",
            )

        clamped_delta = float(np.clip(raw_delta, -limit, limit))
        return ParabolicRefinementResult(
            is_valid=True,
            delta_px=clamped_delta,
            rejection_reason="",
        )

    @staticmethod
    def find_and_refine_candidates(
        profile: DirectionalProfileSample,
        original_point: Point2D,
        image_dimensions: tuple[int, int],
        *,
        enable_subpixel: bool = True,
        min_gradient_floor: float = 1.5,
    ) -> list[CandidateEdgePeak]:
        """Identify all local 1D gradient maxima along `profile` and refine each to sub-pixel coordinates."""
        grads = profile.projected_gradients
        offsets = profile.offsets_px
        intensities = profile.intensities
        n = len(grads)
        if n < 3:
            return []

        img_w, img_h = image_dimensions
        nx, ny = profile.search_normal
        candidates: list[CandidateEdgePeak] = []

        # Inspect interior profile indices [1, n - 2] so every peak has valid (-1, 0, +1) neighbors
        for i in range(1, n - 1):
            g_m1 = float(grads[i - 1])
            g_0 = float(grads[i])
            g_p1 = float(grads[i + 1])

            if g_0 < min_gradient_floor:
                continue

            # Must be a local peak (strictly greater than at least one neighbor and >= both)
            if not (g_0 >= g_m1 and g_0 >= g_p1 and (g_0 > g_m1 or g_0 > g_p1)):
                continue

            if enable_subpixel:
                interp = SubPixelRefiner.parabolic_interpolate(g_m1, g_0, g_p1)
                delta = interp.delta_px if interp.is_valid else 0.0
                interp_valid = interp.is_valid
            else:
                delta = 0.0
                interp_valid = True

            discrete_offset = float(offsets[i])
            total_offset = discrete_offset + delta
            rx = original_point.x + total_offset * nx
            ry = original_point.y + total_offset * ny

            # Reject candidates that fall outside valid image bounds
            if not (0.0 <= rx <= float(max(0, img_w - 1)) and 0.0 <= ry <= float(max(0, img_h - 1))):
                continue

            # Local contrast across the edge step [i - 2 .. i + 2]
            i_left = max(0, i - 2)
            i_right = min(n - 1, i + 2)
            local_contrast = float(abs(intensities[i_right] - intensities[i_left]))

            # Interpolated peak gradient magnitude via parabola vertex: g_peak = g_0 - 0.25 * (g_{-1} - g_{+1}) * delta
            g_peak = float(g_0 - 0.25 * (g_m1 - g_p1) * delta) if interp_valid else g_0

            candidates.append(
                CandidateEdgePeak(
                    sample_index=i,
                    offset_px=discrete_offset,
                    subpixel_delta_px=delta,
                    total_offset_px=total_offset,
                    candidate_point=Point2D(float(rx), float(ry)),
                    gradient_magnitude=max(g_0, g_peak),
                    g_minus_1=g_m1,
                    g_0=g_0,
                    g_plus_1=g_p1,
                    edge_orientation_deg=float(profile.orientations_deg[i]),
                    local_contrast=local_contrast,
                    direction_consistency=float(profile.direction_consistencies[i]),
                    interpolation_valid=interp_valid,
                )
            )

        return candidates
