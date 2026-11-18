"""Edge Snap Validator and Confidence Scoring Engine (Section 6).

Evaluates candidate sub-pixel edge peaks and computes a deterministic, normalized
confidence score C in [0.0, 1.0] from six documented physical & statistical factors:

1. Gradient Strength (`C_grad`, weight 0.24):
   `clip(peak_gradient / 35.0, 0, 1)` — measures absolute spatial derivative strength
   (where a crisp 8-bit edge has normalized Scharr/Sobel gradient ~30–90 intensity/px).
2. Local Contrast (`C_contrast`, weight 0.18):
   `clip(local_step_contrast / max(25.0, 0.45 * dynamic_range), 0, 1)` — verifies that
   the gradient peak corresponds to a genuine intensity step rather than an isolated spike.
3. Peak Distinctiveness (`C_distinct`, weight 0.18):
   `clip((g_best - g_second * proximity_weight) / g_best, 0, 1)` — penalizes ambiguous
   competing peaks within the search window. If a second distinct peak has comparable
   proximity-weighted score (>= 88% of the primary peak and separated by >= 2 px),
   status transitions to `MULTIPLE_CANDIDATES`.
4. Distance from Original Click (`C_dist`, weight 0.16):
   `clip(1.0 - |total_offset_px| / (search_radius_px + 1.5), 0, 1)` — favors edges closer
   to the user's intended click coordinate.
5. Signal-to-Noise Ratio (`C_snr`, weight 0.12):
   `clip((peak_gradient / max(0.5, noise_sigma) - 2.0) / 8.0, 0, 1)` — compares peak
   gradient against the MAD-estimated background gradient noise floor.
6. Edge Consistency (`C_dir`, weight 0.12):
   `direction_consistency in [0, 1]` — measures gradient vector alignment and magnitude
   continuity along the local edge tangent perpendicular to the search normal.

Limitations:
- Confidence measures local image gradient quality and peak unambiguity in pixel space;
  it does not guarantee physical metrological accuracy, which depends on optical focus,
  diffraction limit, illumination symmetry, and valid calibration.
"""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np

from core.edge_detection.edge_snap_models import (
    CandidateEdgePeak,
    ConfidenceBreakdown,
    EdgeSnapConfig,
    EdgeSnapResult,
    EdgeSnapStatus,
)
from core.edge_detection.gradient_analyzer import DirectionalProfileSample
from core.measurement.coordinate_transform import Point2D


class EdgeSnapValidator:
    """Validates candidate edge peaks, computes confidence scores, and enforces safety gates."""

    MIN_ABSOLUTE_GRADIENT: float = 2.5
    MIN_SNR_RATIO: float = 2.2
    AMBIGUOUS_PEAK_RATIO_THRESHOLD: float = 0.88

    @staticmethod
    def compute_confidence(
        candidate: CandidateEdgePeak,
        all_candidates: Sequence[CandidateEdgePeak],
        profile: DirectionalProfileSample,
        search_radius_px: int,
    ) -> ConfidenceBreakdown:
        """Compute the 6-factor normalized confidence score in `[0.0, 1.0]`."""
        r = max(1, int(search_radius_px))
        g_best = float(candidate.gradient_magnitude)

        # 1. Gradient Strength Score [0, 1]
        c_grad = float(np.clip(g_best / 35.0, 0.0, 1.0))

        # 2. Local Contrast Score [0, 1]
        ref_contrast = max(25.0, 0.45 * float(profile.dynamic_range))
        c_contrast = float(np.clip(candidate.local_contrast / ref_contrast, 0.0, 1.0))

        # 3. Peak Distinctiveness Score [0, 1]
        other_peaks = [
            c for c in all_candidates if abs(c.sample_index - candidate.sample_index) >= 2
        ]
        if not other_peaks or g_best <= 1e-9:
            c_distinct = 1.0
        else:
            best_competing = max(other_peaks, key=lambda c: c.gradient_magnitude)
            ratio = best_competing.gradient_magnitude / g_best
            c_distinct = float(np.clip(1.0 - 0.75 * ratio, 0.0, 1.0))

        # 4. Distance Proximity Score [0, 1]
        c_dist = float(
            np.clip(1.0 - abs(candidate.total_offset_px) / float(r + 1.5), 0.0, 1.0)
        )

        # 5. Local Noise / SNR Score [0, 1]
        snr = g_best / max(0.5, float(profile.noise_sigma))
        c_snr = float(np.clip((snr - 2.0) / 8.0, 0.0, 1.0))

        # 6. Edge Direction Consistency Score [0, 1]
        c_dir = float(np.clip(candidate.direction_consistency, 0.0, 1.0))

        overall = (
            0.24 * c_grad
            + 0.18 * c_contrast
            + 0.18 * c_distinct
            + 0.16 * c_dist
            + 0.12 * c_snr
            + 0.12 * c_dir
        )
        overall_clamped = float(np.clip(overall, 0.0, 1.0))

        return ConfidenceBreakdown(
            gradient_strength_score=c_grad,
            local_contrast_score=c_contrast,
            peak_distinctiveness_score=c_distinct,
            distance_proximity_score=c_dist,
            snr_score=c_snr,
            edge_consistency_score=c_dir,
            overall_confidence=overall_clamped,
        )

    @staticmethod
    def select_and_validate(
        original_point: Point2D,
        candidates: Sequence[CandidateEdgePeak],
        profile: DirectionalProfileSample,
        config: EdgeSnapConfig,
    ) -> EdgeSnapResult:
        """Select the best candidate peak, evaluate ambiguity and confidence, and return EdgeSnapResult.

        If detection fails or confidence is below `config.min_confidence`, `refined_point`
        is set to `original_point` so low-confidence candidates never silently replace
        the user's manual click.
        """
        r = max(1, int(config.search_radius_px))
        if not candidates:
            return EdgeSnapResult(
                original_point=original_point,
                refined_point=original_point,
                gradient_magnitude=0.0,
                edge_orientation_deg=0.0,
                search_normal=profile.search_normal,
                search_distance_px=0.0,
                search_radius_px=r,
                confidence=0.0,
                status=EdgeSnapStatus.NO_EDGE_FOUND,
                rejection_reason="No local gradient maximum found within search radius.",
                operator=config.operator,
                subpixel_interpolation=config.subpixel_interpolation,
                algorithm=config.algorithm_name,
                candidates=tuple(),
            )

        # Rank candidates by proximity-weighted gradient salience:
        # salience(c) = gradient_magnitude * (1 - 0.35 * |offset| / (R + 1)) * (0.7 + 0.3 * consistency)
        def _salience(c: CandidateEdgePeak) -> float:
            prox = max(0.25, 1.0 - 0.35 * (abs(c.total_offset_px) / float(r + 1.0)))
            cons = 0.70 + 0.30 * c.direction_consistency
            return float(c.gradient_magnitude * prox * cons)

        ranked = sorted(candidates, key=_salience, reverse=True)
        best = ranked[0]

        # Check minimum gradient floor & SNR against noise
        snr = best.gradient_magnitude / max(0.5, float(profile.noise_sigma))
        if (
            best.gradient_magnitude < EdgeSnapValidator.MIN_ABSOLUTE_GRADIENT
            or snr < EdgeSnapValidator.MIN_SNR_RATIO
        ):
            breakdown = EdgeSnapValidator.compute_confidence(best, ranked, profile, r)
            return EdgeSnapResult(
                original_point=original_point,
                refined_point=original_point,
                gradient_magnitude=best.gradient_magnitude,
                edge_orientation_deg=best.edge_orientation_deg,
                search_normal=profile.search_normal,
                search_distance_px=abs(best.total_offset_px),
                search_radius_px=r,
                confidence=min(breakdown.overall_confidence, 0.25),
                status=EdgeSnapStatus.NO_EDGE_FOUND,
                rejection_reason=(
                    f"Local gradient ({best.gradient_magnitude:.2f}, SNR={snr:.2f}) "
                    "is below noise floor."
                ),
                operator=config.operator,
                subpixel_interpolation=config.subpixel_interpolation,
                algorithm=config.algorithm_name,
                confidence_breakdown=breakdown,
                candidates=tuple(ranked),
            )

        # Check search distance bounds
        search_dist = abs(best.total_offset_px)
        if search_dist > float(r) + 0.5001:
            breakdown = EdgeSnapValidator.compute_confidence(best, ranked, profile, r)
            return EdgeSnapResult(
                original_point=original_point,
                refined_point=original_point,
                gradient_magnitude=best.gradient_magnitude,
                edge_orientation_deg=best.edge_orientation_deg,
                search_normal=profile.search_normal,
                search_distance_px=search_dist,
                search_radius_px=r,
                confidence=breakdown.overall_confidence,
                status=EdgeSnapStatus.OUT_OF_RANGE,
                rejection_reason=(
                    f"Refined edge offset ({search_dist:.2f} px) exceeds search radius ({r} px)."
                ),
                operator=config.operator,
                subpixel_interpolation=config.subpixel_interpolation,
                algorithm=config.algorithm_name,
                confidence_breakdown=breakdown,
                candidates=tuple(ranked),
            )

        breakdown = EdgeSnapValidator.compute_confidence(best, ranked, profile, r)

        # Check for competing ambiguous peaks (`MULTIPLE_CANDIDATES`)
        distinct_competitors = [
            c for c in ranked[1:] if abs(c.sample_index - best.sample_index) >= 2
        ]
        if distinct_competitors:
            runner_up = distinct_competitors[0]
            sal_best = _salience(best)
            sal_runner = _salience(runner_up)
            if sal_best > 0 and (sal_runner / sal_best) >= EdgeSnapValidator.AMBIGUOUS_PEAK_RATIO_THRESHOLD:
                # Two strong competing edges with nearly identical salience
                penalized_conf = min(breakdown.overall_confidence, config.min_confidence * 0.90)
                return EdgeSnapResult(
                    original_point=original_point,
                    refined_point=original_point,
                    gradient_magnitude=best.gradient_magnitude,
                    edge_orientation_deg=best.edge_orientation_deg,
                    search_normal=profile.search_normal,
                    search_distance_px=search_dist,
                    search_radius_px=r,
                    confidence=penalized_conf,
                    status=EdgeSnapStatus.MULTIPLE_CANDIDATES,
                    rejection_reason=(
                        f"Multiple competing edges detected at offsets {best.total_offset_px:+.2f} px "
                        f"and {runner_up.total_offset_px:+.2f} px."
                    ),
                    operator=config.operator,
                    subpixel_interpolation=config.subpixel_interpolation,
                    algorithm=config.algorithm_name,
                    confidence_breakdown=breakdown,
                    candidates=tuple(ranked),
                )

        # Check minimum confidence threshold
        if breakdown.overall_confidence < config.min_confidence:
            return EdgeSnapResult(
                original_point=original_point,
                refined_point=original_point,
                gradient_magnitude=best.gradient_magnitude,
                edge_orientation_deg=best.edge_orientation_deg,
                search_normal=profile.search_normal,
                search_distance_px=search_dist,
                search_radius_px=r,
                confidence=breakdown.overall_confidence,
                status=EdgeSnapStatus.LOW_CONFIDENCE,
                rejection_reason=(
                    f"Confidence ({breakdown.overall_confidence:.2f}) is below minimum threshold "
                    f"({config.min_confidence:.2f})."
                ),
                operator=config.operator,
                subpixel_interpolation=config.subpixel_interpolation,
                algorithm=config.algorithm_name,
                confidence_breakdown=breakdown,
                candidates=tuple(ranked),
            )

        # Verify finite refined coordinate
        if not (math.isfinite(best.candidate_point.x) and math.isfinite(best.candidate_point.y)):
            return EdgeSnapResult(
                original_point=original_point,
                refined_point=original_point,
                gradient_magnitude=0.0,
                edge_orientation_deg=0.0,
                search_normal=profile.search_normal,
                search_distance_px=0.0,
                search_radius_px=r,
                confidence=0.0,
                status=EdgeSnapStatus.INVALID_INPUT,
                rejection_reason="Refined coordinate is non-finite.",
                operator=config.operator,
                subpixel_interpolation=config.subpixel_interpolation,
                algorithm=config.algorithm_name,
                candidates=tuple(ranked),
            )

        return EdgeSnapResult(
            original_point=original_point,
            refined_point=best.candidate_point,
            gradient_magnitude=best.gradient_magnitude,
            edge_orientation_deg=best.edge_orientation_deg,
            search_normal=profile.search_normal,
            search_distance_px=search_dist,
            search_radius_px=r,
            confidence=breakdown.overall_confidence,
            status=EdgeSnapStatus.SUCCESS,
            rejection_reason="",
            operator=config.operator,
            subpixel_interpolation=config.subpixel_interpolation,
            algorithm=config.algorithm_name,
            confidence_breakdown=breakdown,
            candidates=tuple(ranked),
        )
