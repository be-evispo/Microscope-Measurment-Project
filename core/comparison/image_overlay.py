"""Alpha-blended image overlay comparator engine (Phase 7 — Section 12.2)."""

from __future__ import annotations

import cv2
import numpy as np
import numpy.typing as npt

from core.comparison.image_alignment import AlignmentTransform, ImageAligner


class ImageOverlayEngine:
    """Blends Reference Image A and Comparison Image B with adjustable opacity without mutating originals."""

    @staticmethod
    def blend(
        reference_image: npt.NDArray[np.uint8],
        comparison_image: npt.NDArray[np.uint8],
        opacity: float = 0.5,
        alignment: AlignmentTransform | None = None,
    ) -> npt.NDArray[np.uint8]:
        """Return an alpha-blended BGR composite `(1 - alpha) * Ref + alpha * AlignedComp`.

        Parameters
        ----------
        reference_image:
            Reference Image A (grayscale or BGR). Never modified.
        comparison_image:
            Comparison Image B (grayscale or BGR, any resolution). Never modified.
        opacity:
            Weight of Comparison Image B in `[0.0, 1.0]`. `0.0` shows 100% Reference Image A;
            `1.0` shows 100% Aligned Comparison Image B.
        alignment:
            Optional manual or ORB registration transform mapping Image B into Image A coordinates.
        """
        alpha = max(0.0, min(1.0, float(opacity)))
        ref_bgr = ImageAligner.ensure_bgr(reference_image)
        aligned_comp = ImageAligner.apply_alignment(ref_bgr, comparison_image, alignment)

        if alpha <= 0.0:
            return ref_bgr
        if alpha >= 1.0:
            return aligned_comp

        blended = cv2.addWeighted(ref_bgr, 1.0 - alpha, aligned_comp, alpha, 0.0)
        return blended
