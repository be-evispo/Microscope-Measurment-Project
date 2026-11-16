"""Pixel-level absolute and thresholded difference engine (Phase 7 — Section 12.3)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import cv2
import numpy as np
import numpy.typing as npt

from core.comparison.image_alignment import AlignmentTransform, ImageAligner


class DifferenceVisualizationMode(str, Enum):
    """Supported difference visualization styles."""

    THRESHOLD_HIGHLIGHT = "threshold_highlight"
    HEATMAP = "heatmap"
    ABSOLUTE_GRAY = "absolute_gray"


@dataclass
class DifferenceResult:
    """Quantitative and visual output of pixel-by-pixel image comparison."""

    visual_image: npt.NDArray[np.uint8]
    abs_diff_gray: npt.NDArray[np.uint8]
    threshold_mask: npt.NDArray[np.uint8]
    mean_abs_diff: float
    max_abs_diff: float
    changed_pixel_count: int
    changed_percentage: float
    threshold_used: int


class ImageDifferenceEngine:
    """Computes absolute pixel differences, thresholded masks, and visual deviation maps."""

    @staticmethod
    def compute_difference(
        reference_image: npt.NDArray[np.uint8],
        comparison_image: npt.NDArray[np.uint8],
        *,
        threshold: int = 25,
        mode: DifferenceVisualizationMode = DifferenceVisualizationMode.THRESHOLD_HIGHLIGHT,
        alignment: AlignmentTransform | None = None,
        highlight_color_bgr: tuple[int, int, int] = (0, 0, 255),
    ) -> DifferenceResult:
        """Compute pixel-level difference between Reference Image A and Comparison Image B.

        Neither `reference_image` nor `comparison_image` is modified.
        """
        thresh_clamped = max(1, min(255, int(threshold)))
        ref_bgr = ImageAligner.ensure_bgr(reference_image)
        aligned_comp = ImageAligner.apply_alignment(ref_bgr, comparison_image, alignment)

        ref_gray = cv2.cvtColor(ref_bgr, cv2.COLOR_BGR2GRAY)
        comp_gray = cv2.cvtColor(aligned_comp, cv2.COLOR_BGR2GRAY)

        abs_diff_gray = cv2.absdiff(ref_gray, comp_gray)
        _, threshold_mask = cv2.threshold(
            abs_diff_gray, thresh_clamped, 255, cv2.THRESH_BINARY
        )

        total_pixels = max(1, int(abs_diff_gray.size))
        changed_count = int(np.count_nonzero(threshold_mask))
        changed_pct = (changed_count / float(total_pixels)) * 100.0
        mean_diff = float(np.mean(abs_diff_gray))
        max_diff = float(np.max(abs_diff_gray))

        if mode == DifferenceVisualizationMode.ABSOLUTE_GRAY:
            visual_bgr = cv2.cvtColor(abs_diff_gray, cv2.COLOR_GRAY2BGR)
        elif mode == DifferenceVisualizationMode.HEATMAP:
            heatmap = cv2.applyColorMap(abs_diff_gray, cv2.COLORMAP_JET)
            visual_bgr = cv2.addWeighted(ref_bgr, 0.35, heatmap, 0.65, 0.0)
        else:
            # THRESHOLD_HIGHLIGHT: dimmed reference with high-contrast red/custom highlight on changed pixels
            dimmed = (ref_bgr.astype(np.float32) * 0.55).astype(np.uint8)
            color_layer = np.zeros_like(ref_bgr)
            color_layer[:, :] = highlight_color_bgr
            blended_highlight = cv2.addWeighted(ref_bgr, 0.25, color_layer, 0.75, 0.0)
            active = threshold_mask > 0
            visual_bgr = dimmed.copy()
            visual_bgr[active] = blended_highlight[active]

        return DifferenceResult(
            visual_image=visual_bgr,
            abs_diff_gray=abs_diff_gray,
            threshold_mask=threshold_mask,
            mean_abs_diff=mean_diff,
            max_abs_diff=max_diff,
            changed_pixel_count=changed_count,
            changed_percentage=changed_pct,
            threshold_used=thresh_clamped,
        )
