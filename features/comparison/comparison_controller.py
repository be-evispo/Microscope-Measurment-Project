"""Feature coordinator for Phase 7 — Image Comparison & Registration."""

from __future__ import annotations

from enum import Enum
import logging
from pathlib import Path

import cv2
import numpy as np
import numpy.typing as npt
from PySide6.QtWidgets import QFileDialog, QMessageBox, QWidget

from core.comparison.image_alignment import AlignmentMethod, AlignmentTransform, ImageAligner
from core.comparison.image_difference import (
    DifferenceResult,
    DifferenceVisualizationMode,
    ImageDifferenceEngine,
)
from core.comparison.image_overlay import ImageOverlayEngine
from core.imaging.image_manager import ImageManager
from ui.dialogs.comparison_dialog import ManualAlignmentDialog
from ui.menu_bar import MicroscopeMenuBar
from ui.right_toolbar import RightToolbarPanel
from ui.status_bar import MicroscopeStatusBar
from ui.viewport import MicroscopeViewport

logger = logging.getLogger(__name__)


class ComparisonDisplayMode(str, Enum):
    """Active comparison visualization mode in the viewport."""

    NONE = "none"
    SIDE_BY_SIDE = "side_by_side"
    OVERLAY = "overlay"
    DIFFERENCE = "difference"


class ComparisonController:
    """Coordinates Side-by-Side, Alpha Overlay, Pixel Difference, and Manual/ORB Registration."""

    def __init__(
        self,
        *,
        image_manager: ImageManager,
        viewport: MicroscopeViewport,
        right_toolbar: RightToolbarPanel,
        menu_bar: MicroscopeMenuBar,
        status_bar: MicroscopeStatusBar,
        parent_window: QWidget,
    ) -> None:
        self.image_manager = image_manager
        self.viewport = viewport
        self.right_toolbar = right_toolbar
        self.menu_bar = menu_bar
        self.status_bar = status_bar
        self.parent_window = parent_window

        self._comparison_image_bgr: npt.NDArray[np.uint8] | None = None
        self._comparison_label: str = "Not Loaded"
        self._alignment: AlignmentTransform = AlignmentTransform()
        self._active_mode: ComparisonDisplayMode = ComparisonDisplayMode.NONE
        self._last_difference_result: DifferenceResult | None = None

        self._connect_signals()

    def _connect_signals(self) -> None:
        self.right_toolbar.load_comparison_image_requested.connect(
            self.prompt_load_comparison_image
        )
        self.right_toolbar.generate_synthetic_comparison_requested.connect(
            self.generate_synthetic_comparison_image
        )
        self.right_toolbar.side_by_side_comparison_requested.connect(
            self.activate_side_by_side_mode
        )
        self.right_toolbar.overlay_comparison_requested.connect(
            self.activate_overlay_mode
        )
        self.right_toolbar.difference_comparison_requested.connect(
            self.activate_difference_mode
        )
        self.right_toolbar.exit_comparison_requested.connect(
            self.exit_comparison_mode
        )
        self.right_toolbar.comparison_opacity_changed.connect(
            self._on_opacity_changed
        )
        self.right_toolbar.difference_settings_changed.connect(
            self._on_difference_settings_changed
        )
        self.right_toolbar.manual_alignment_requested.connect(
            self.open_manual_alignment_dialog
        )
        self.right_toolbar.auto_orb_alignment_requested.connect(
            self.run_auto_orb_alignment
        )
        self.right_toolbar.reset_alignment_requested.connect(
            self.reset_alignment
        )
        self.menu_bar.image_comparison_requested.connect(
            self.focus_comparison_tab
        )

    # ------------------------------------------------------------------
    # Public Properties & Accessors
    # ------------------------------------------------------------------

    @property
    def has_comparison_image(self) -> bool:
        return self._comparison_image_bgr is not None and self._comparison_image_bgr.size > 0

    @property
    def comparison_image_bgr(self) -> npt.NDArray[np.uint8] | None:
        if self._comparison_image_bgr is None:
            return None
        return self._comparison_image_bgr.copy()

    @property
    def alignment(self) -> AlignmentTransform:
        return self._alignment

    @property
    def active_mode(self) -> ComparisonDisplayMode:
        return self._active_mode

    @property
    def last_difference_result(self) -> DifferenceResult | None:
        return self._last_difference_result

    def _get_reference_image(self) -> npt.NDArray[np.uint8] | None:
        active_img = self.image_manager.active_image
        if active_img is not None and active_img.size > 0:
            return active_img.copy()
        return self.viewport.current_image_bgr

    def focus_comparison_tab(self) -> None:
        """Switch Right Toolbar to the Comparison tab."""
        self.right_toolbar.setVisible(True)
        self.right_toolbar.tabs.setCurrentIndex(2)
        self.status_bar.showMessage(
            "Image Comparison ready — load a second image or click any comparison mode."
        )

    # ------------------------------------------------------------------
    # Loading / Generating Comparison Image B
    # ------------------------------------------------------------------

    def prompt_load_comparison_image(self) -> None:
        """Open file dialog to load Comparison Image B from disk."""
        file_path, _ = QFileDialog.getOpenFileName(
            self.parent_window,
            "Open Comparison Image B",
            "",
            "Image Files (*.png *.jpg *.jpeg *.bmp *.tif *.tiff);;All Files (*.*)",
        )
        if not file_path:
            return
        self.load_comparison_image(file_path)

    def load_comparison_image(self, file_path: str | Path) -> bool:
        """Load Comparison Image B from disk without altering Reference Image A."""
        path = Path(file_path)
        if not path.exists():
            QMessageBox.warning(
                self.parent_window,
                "Comparison Image Not Found",
                f"File does not exist:\n{path}",
            )
            return False

        raw = np.fromfile(str(path), dtype=np.uint8)
        decoded = cv2.imdecode(raw, cv2.IMREAD_COLOR)
        if decoded is None or decoded.size == 0:
            QMessageBox.warning(
                self.parent_window,
                "Invalid Image File",
                f"Could not decode comparison image:\n{path}",
            )
            return False

        self.set_comparison_image(decoded, label=path.name)
        return True

    def set_comparison_image(
        self,
        image_bgr: npt.NDArray[np.uint8],
        label: str = "Custom Image B",
    ) -> None:
        """Set Comparison Image B from an in-memory array."""
        self._comparison_image_bgr = ImageAligner.ensure_bgr(image_bgr)
        self._comparison_label = label
        self._alignment = AlignmentTransform()
        h, w = self._comparison_image_bgr.shape[:2]
        self.right_toolbar.lbl_comp_source.setText(f"Image B: {label} ({w}×{h} px)")
        self.right_toolbar.lbl_align_status.setText(f"Alignment Status: {self._alignment.status_message}")

        if self._active_mode == ComparisonDisplayMode.NONE:
            self._active_mode = ComparisonDisplayMode.OVERLAY
        self.refresh_comparison_view()
        self.status_bar.showMessage(f"Loaded Comparison Image B: {label} ({w}×{h} px).")

    def generate_synthetic_comparison_image(self) -> bool:
        """Create a synthetic shifted, rotated, and surface-modified Image B from Reference Image A."""
        ref_bgr = self._get_reference_image()
        if ref_bgr is None:
            return False

        h, w = ref_bgr.shape[:2]
        synthetic = ref_bgr.copy()

        # Add localized inspection anomalies (simulated solder bridge / surface pit / dimensional burr)
        cx, cy = w // 2, h // 2
        cv2.circle(synthetic, (cx + 120, cy - 85), 24, (35, 70, 240), -1, cv2.LINE_AA)
        cv2.rectangle(synthetic, (cx - 165, cy + 55), (cx - 95, cy + 105), (40, 220, 245), -1)

        # Apply known rigid shift (+14 px X, -9 px Y, +2.0 deg rotation) so ORB & Manual alignment can register it
        mat = ImageAligner.build_manual_matrix(
            dx=14.0,
            dy=-9.0,
            rotation_deg=2.0,
            scale=1.0,
            center_x=w * 0.5,
            center_y=h * 0.5,
        )
        warped = cv2.warpAffine(
            synthetic,
            mat,
            (w, h),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(28, 28, 28),
        )
        self.set_comparison_image(warped, label="Synthetic Shifted/Defect Sample B")
        return True

    def _ensure_comparison_image_ready(self) -> bool:
        if self.has_comparison_image:
            return True
        return self.generate_synthetic_comparison_image()

    # ------------------------------------------------------------------
    # Comparison Display Modes
    # ------------------------------------------------------------------

    def activate_side_by_side_mode(self) -> None:
        """Activate synchronized Side-by-Side viewport comparison."""
        if not self._ensure_comparison_image_ready():
            return
        self._active_mode = ComparisonDisplayMode.SIDE_BY_SIDE
        self.refresh_comparison_view()
        self.status_bar.showMessage(
            "Side-by-Side Synchronized View active — pan and zoom operate on both images simultaneously."
        )

    def activate_overlay_mode(self) -> None:
        """Activate Alpha-Blended Overlay comparison."""
        if not self._ensure_comparison_image_ready():
            return
        self._active_mode = ComparisonDisplayMode.OVERLAY
        self.refresh_comparison_view()
        opacity = self.right_toolbar.sld_comp_opacity.value()
        self.status_bar.showMessage(f"Alpha Overlay Blend Mode active (Opacity: {opacity}%).")

    def activate_difference_mode(self) -> None:
        """Activate Pixel Difference visualization and quantitative deviation readout."""
        if not self._ensure_comparison_image_ready():
            return
        self._active_mode = ComparisonDisplayMode.DIFFERENCE
        self.refresh_comparison_view()
        if self._last_difference_result is not None:
            res = self._last_difference_result
            self.status_bar.showMessage(
                f"Pixel Difference active: {res.changed_percentage:.2f}% changed pixels "
                f"(Mean Δ={res.mean_abs_diff:.2f}, Thresh={res.threshold_used})."
            )

    def exit_comparison_mode(self) -> None:
        """Return viewport to standard single-image inspection mode."""
        self._active_mode = ComparisonDisplayMode.NONE
        self.viewport.clear_comparison_view()
        self.status_bar.showMessage("Exited Image Comparison mode.")

    def _on_opacity_changed(self, _value: int) -> None:
        if self._active_mode == ComparisonDisplayMode.OVERLAY and self.has_comparison_image:
            self.refresh_comparison_view()

    def _on_difference_settings_changed(self) -> None:
        if self._active_mode == ComparisonDisplayMode.DIFFERENCE and self.has_comparison_image:
            self.refresh_comparison_view()

    # ------------------------------------------------------------------
    # Alignment & Registration (Manual + ORB Feature Matching)
    # ------------------------------------------------------------------

    def apply_manual_alignment(
        self,
        dx: float,
        dy: float,
        rotation_deg: float = 0.0,
        scale: float = 1.0,
    ) -> AlignmentTransform:
        """Apply reproducible manual offset, rotation, and scale registration."""
        ref_bgr = self._get_reference_image()
        ref_h, ref_w = ref_bgr.shape[:2] if ref_bgr is not None else (800, 1280)
        self._alignment = ImageAligner.create_manual_transform(
            dx=dx,
            dy=dy,
            rotation_deg=rotation_deg,
            scale=scale,
            ref_width=ref_w,
            ref_height=ref_h,
        )
        self.right_toolbar.lbl_align_status.setText(f"Alignment Status: {self._alignment.status_message}")
        if self._active_mode == ComparisonDisplayMode.NONE and self.has_comparison_image:
            self._active_mode = ComparisonDisplayMode.OVERLAY
        self.refresh_comparison_view()
        return self._alignment

    def open_manual_alignment_dialog(self) -> None:
        """Launch interactive ManualAlignmentDialog with live viewport preview."""
        if not self._ensure_comparison_image_ready():
            return
        if self._active_mode == ComparisonDisplayMode.NONE:
            self._active_mode = ComparisonDisplayMode.OVERLAY
            self.refresh_comparison_view()

        prev_alignment = self._alignment

        def _preview_callback(dx: float, dy: float, rot: float, scale: float) -> None:
            self.apply_manual_alignment(dx=dx, dy=dy, rotation_deg=rot, scale=scale)

        dlg = ManualAlignmentDialog(
            self.parent_window,
            initial_dx=prev_alignment.dx,
            initial_dy=prev_alignment.dy,
            initial_rotation_deg=prev_alignment.rotation_deg,
            initial_scale=prev_alignment.scale,
            on_preview_changed=_preview_callback,
        )
        if dlg.exec():
            dx, dy, rot, scale = dlg.values()
            self.apply_manual_alignment(dx=dx, dy=dy, rotation_deg=rot, scale=scale)
            self.status_bar.showMessage(self._alignment.status_message)
        else:
            self._alignment = prev_alignment
            self.right_toolbar.lbl_align_status.setText(
                f"Alignment Status: {self._alignment.status_message}"
            )
            self.refresh_comparison_view()

    def run_auto_orb_alignment(self) -> AlignmentTransform:
        """Run automatic ORB + RANSAC feature-based registration between Image B and Image A."""
        if not self._ensure_comparison_image_ready():
            return self._alignment
        ref_bgr = self._get_reference_image()
        if ref_bgr is None or self._comparison_image_bgr is None:
            return self._alignment

        self._alignment = ImageAligner.compute_orb_alignment(
            ref_bgr, self._comparison_image_bgr
        )
        self.right_toolbar.lbl_align_status.setText(f"Alignment Status: {self._alignment.status_message}")
        if self._active_mode == ComparisonDisplayMode.NONE:
            self._active_mode = ComparisonDisplayMode.OVERLAY
        self.refresh_comparison_view()
        self.status_bar.showMessage(self._alignment.status_message)
        return self._alignment

    def reset_alignment(self) -> None:
        """Reset registration back to unaligned raw coordinates."""
        self._alignment = AlignmentTransform()
        self.right_toolbar.lbl_align_status.setText(f"Alignment Status: {self._alignment.status_message}")
        self.refresh_comparison_view()
        self.status_bar.showMessage("Reset comparison alignment to unaligned coordinates.")

    # ------------------------------------------------------------------
    # Rendering Synchronization
    # ------------------------------------------------------------------

    def refresh_comparison_view(self) -> None:
        """Recompute and display the active comparison mode without mutating Reference Image A."""
        ref_bgr = self._get_reference_image()
        if ref_bgr is None or self._comparison_image_bgr is None:
            self.viewport.clear_comparison_view()
            return

        # Always compute difference metrics so the sidebar readout stays informative
        diff_mode_str = str(
            self.right_toolbar.cmb_diff_mode.currentData()
            or DifferenceVisualizationMode.THRESHOLD_HIGHLIGHT.value
        )
        diff_mode = DifferenceVisualizationMode(diff_mode_str)
        diff_thresh = int(self.right_toolbar.spn_diff_thresh.value())

        diff_result = ImageDifferenceEngine.compute_difference(
            ref_bgr,
            self._comparison_image_bgr,
            threshold=diff_thresh,
            mode=diff_mode,
            alignment=self._alignment,
        )
        self._last_difference_result = diff_result
        self.right_toolbar.lbl_diff_metrics.setText(
            f"Changed Pixels: {diff_result.changed_pixel_count:,} ({diff_result.changed_percentage:.2f}%)\n"
            f"Mean Δ: {diff_result.mean_abs_diff:.2f} | Max Δ: {diff_result.max_abs_diff:.0f}"
        )

        if self._active_mode == ComparisonDisplayMode.NONE:
            self.viewport.clear_comparison_view()
            return

        if self._active_mode == ComparisonDisplayMode.SIDE_BY_SIDE:
            aligned_comp = ImageAligner.apply_alignment(
                ref_bgr, self._comparison_image_bgr, self._alignment
            )
            self.viewport.set_side_by_side_comparison(
                aligned_comp, mode_label="SIDE-BY-SIDE SYNC"
            )
            return

        if self._active_mode == ComparisonDisplayMode.OVERLAY:
            opacity_pct = self.right_toolbar.sld_comp_opacity.value()
            blended = ImageOverlayEngine.blend(
                ref_bgr,
                self._comparison_image_bgr,
                opacity=opacity_pct / 100.0,
                alignment=self._alignment,
            )
            self.viewport.set_comparison_overlay_image(
                blended, mode_label=f"OVERLAY ({opacity_pct}%)"
            )
            return

        if self._active_mode == ComparisonDisplayMode.DIFFERENCE:
            self.viewport.set_comparison_overlay_image(
                diff_result.visual_image,
                mode_label=f"DIFF ({diff_result.changed_percentage:.1f}% Δ)",
            )
