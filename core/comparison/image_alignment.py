"""Manual and feature-based (ORB + RANSAC) image alignment engine (Phase 7 — Section 12.4)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math

import cv2
import numpy as np
import numpy.typing as npt


class AlignmentMethod(str, Enum):
    """Supported image registration methods."""

    UNALIGNED = "unaligned"
    MANUAL = "manual"
    FEATURE_ORB = "feature_orb"


@dataclass
class AlignmentTransform:
    """Represents a reproducible 2D affine registration from Comparison Image B to Reference Image A."""

    method: AlignmentMethod = AlignmentMethod.UNALIGNED
    dx: float = 0.0
    dy: float = 0.0
    rotation_deg: float = 0.0
    scale: float = 1.0
    matrix_2x3: npt.NDArray[np.float64] | None = None
    inlier_count: int = 0
    total_matches: int = 0
    status_message: str = "Unaligned (Raw Coordinates)"

    @property
    def is_identity(self) -> bool:
        if self.method == AlignmentMethod.UNALIGNED and self.matrix_2x3 is None:
            return (
                abs(self.dx) < 1e-6
                and abs(self.dy) < 1e-6
                and abs(self.rotation_deg) < 1e-6
                and abs(self.scale - 1.0) < 1e-6
            )
        return False


class ImageAligner:
    """Computes and applies manual or ORB feature-based registration between two microscope images."""

    @staticmethod
    def ensure_bgr(image: npt.NDArray[np.uint8]) -> npt.NDArray[np.uint8]:
        """Return a 3-channel BGR copy of `image` without mutating the input."""
        if image is None or image.size == 0:
            raise ValueError("Image buffer is empty.")
        if image.ndim == 2:
            return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        if image.ndim == 3 and image.shape[2] == 3:
            return image.copy()
        if image.ndim == 3 and image.shape[2] == 4:
            return cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)
        raise ValueError(f"Unsupported image shape: {image.shape}")

    @classmethod
    def fit_to_reference_canvas(
        cls,
        comparison_image: npt.NDArray[np.uint8],
        ref_width: int,
        ref_height: int,
    ) -> npt.NDArray[np.uint8]:
        """Place or resize `comparison_image` onto a `(ref_height, ref_width, 3)` canvas safely."""
        comp_bgr = cls.ensure_bgr(comparison_image)
        ch, cw = comp_bgr.shape[:2]
        if cw == ref_width and ch == ref_height:
            return comp_bgr

        # Preserve aspect ratio by fitting into reference canvas and centering on dark background
        canvas = np.zeros((ref_height, ref_width, 3), dtype=np.uint8)
        scale = min(ref_width / float(max(1, cw)), ref_height / float(max(1, ch)))
        new_w = max(1, min(ref_width, int(round(cw * scale))))
        new_h = max(1, min(ref_height, int(round(ch * scale))))
        interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
        resized = cv2.resize(comp_bgr, (new_w, new_h), interpolation=interp)

        off_x = (ref_width - new_w) // 2
        off_y = (ref_height - new_h) // 2
        canvas[off_y : off_y + new_h, off_x : off_x + new_w] = resized
        return canvas

    @staticmethod
    def build_manual_matrix(
        dx: float,
        dy: float,
        rotation_deg: float,
        scale: float,
        center_x: float,
        center_y: float,
    ) -> npt.NDArray[np.float64]:
        """Construct a 2x3 affine transformation matrix for manual offset, rotation, and scale."""
        mat = cv2.getRotationMatrix2D((float(center_x), float(center_y)), float(rotation_deg), float(scale))
        mat[0, 2] += float(dx)
        mat[1, 2] += float(dy)
        return mat.astype(np.float64)

    @classmethod
    def create_manual_transform(
        cls,
        dx: float = 0.0,
        dy: float = 0.0,
        rotation_deg: float = 0.0,
        scale: float = 1.0,
        ref_width: int = 1280,
        ref_height: int = 800,
    ) -> AlignmentTransform:
        """Create a reproducible manual `AlignmentTransform`."""
        if scale <= 0:
            raise ValueError("Alignment scale factor must be strictly positive.")
        mat = cls.build_manual_matrix(
            dx=dx,
            dy=dy,
            rotation_deg=rotation_deg,
            scale=scale,
            center_x=ref_width * 0.5,
            center_y=ref_height * 0.5,
        )
        msg = f"Manual Alignment (ΔX={dx:+.1f} px, ΔY={dy:+.1f} px, Δθ={rotation_deg:+.2f}°, Scale={scale:.3f}×)"
        return AlignmentTransform(
            method=AlignmentMethod.MANUAL,
            dx=float(dx),
            dy=float(dy),
            rotation_deg=float(rotation_deg),
            scale=float(scale),
            matrix_2x3=mat,
            status_message=msg,
        )

    @classmethod
    def apply_alignment(
        cls,
        reference_image: npt.NDArray[np.uint8],
        comparison_image: npt.NDArray[np.uint8],
        transform: AlignmentTransform | None = None,
    ) -> npt.NDArray[np.uint8]:
        """Warp `comparison_image` into `reference_image`'s coordinate space without modifying inputs."""
        ref_bgr = cls.ensure_bgr(reference_image)
        ref_h, ref_w = ref_bgr.shape[:2]
        base_comp = cls.fit_to_reference_canvas(comparison_image, ref_w, ref_h)

        if transform is None or transform.is_identity:
            return base_comp

        if transform.matrix_2x3 is not None:
            mat = transform.matrix_2x3
        else:
            mat = cls.build_manual_matrix(
                dx=transform.dx,
                dy=transform.dy,
                rotation_deg=transform.rotation_deg,
                scale=transform.scale,
                center_x=ref_w * 0.5,
                center_y=ref_h * 0.5,
            )

        warped = cv2.warpAffine(
            base_comp,
            mat,
            (ref_w, ref_h),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(0, 0, 0),
        )
        return warped

    @classmethod
    def compute_orb_alignment(
        cls,
        reference_image: npt.NDArray[np.uint8],
        comparison_image: npt.NDArray[np.uint8],
        max_features: int = 1500,
    ) -> AlignmentTransform:
        """Estimate rigid/similarity alignment from `comparison_image` to `reference_image` using ORB + RANSAC."""
        ref_bgr = cls.ensure_bgr(reference_image)
        ref_h, ref_w = ref_bgr.shape[:2]
        comp_bgr = cls.fit_to_reference_canvas(comparison_image, ref_w, ref_h)

        ref_gray = cv2.cvtColor(ref_bgr, cv2.COLOR_BGR2GRAY)
        comp_gray = cv2.cvtColor(comp_bgr, cv2.COLOR_BGR2GRAY)

        orb = cv2.ORB_create(nfeatures=max(100, int(max_features)))
        kp_ref, des_ref = orb.detectAndCompute(ref_gray, None)
        kp_comp, des_comp = orb.detectAndCompute(comp_gray, None)

        if des_ref is None or des_comp is None or len(kp_ref) < 4 or len(kp_comp) < 4:
            return AlignmentTransform(
                method=AlignmentMethod.UNALIGNED,
                status_message="Auto-Alignment Failed: Insufficient keypoints detected.",
            )

        matcher = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
        matches = matcher.match(des_comp, des_ref)
        if len(matches) < 4:
            return AlignmentTransform(
                method=AlignmentMethod.UNALIGNED,
                status_message=f"Auto-Alignment Failed: Only {len(matches)} feature match(es) found.",
            )

        matches_sorted = sorted(matches, key=lambda m: m.distance)
        keep_count = max(4, min(len(matches_sorted), int(len(matches_sorted) * 0.6)))
        good_matches = matches_sorted[:keep_count]

        src_pts = np.float32([kp_comp[m.queryIdx].pt for m in good_matches]).reshape(-1, 1, 2)
        dst_pts = np.float32([kp_ref[m.trainIdx].pt for m in good_matches]).reshape(-1, 1, 2)

        mat, inliers = cv2.estimateAffinePartial2D(
            src_pts,
            dst_pts,
            method=cv2.RANSAC,
            ransacReprojThreshold=3.0,
        )
        if mat is None or inliers is None:
            return AlignmentTransform(
                method=AlignmentMethod.UNALIGNED,
                total_matches=len(good_matches),
                status_message="Auto-Alignment Failed: RANSAC could not converge on a rigid transform.",
            )

        inlier_count = int(np.count_nonzero(inliers))
        a, b = float(mat[0, 0]), float(mat[0, 1])
        tx, ty = float(mat[0, 2]), float(mat[1, 2])
        scale = math.hypot(a, b)
        rot_deg = math.degrees(math.atan2(b, a))

        status = (
            f"Auto-Aligned via ORB ({inlier_count}/{len(good_matches)} inliers | "
            f"ΔX={tx:+.1f} px, ΔY={ty:+.1f} px, Δθ={rot_deg:+.2f}°)"
        )
        return AlignmentTransform(
            method=AlignmentMethod.FEATURE_ORB,
            dx=tx,
            dy=ty,
            rotation_deg=rot_deg,
            scale=scale if scale > 1e-6 else 1.0,
            matrix_2x3=mat.astype(np.float64),
            inlier_count=inlier_count,
            total_matches=len(good_matches),
            status_message=status,
        )
