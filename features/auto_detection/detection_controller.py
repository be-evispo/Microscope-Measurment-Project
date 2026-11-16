"""Automatic Detection Feature Controller coordinating OpenCV detectors, Viewport, and MeasurementEngine."""

from __future__ import annotations

import logging

import numpy as np
import numpy.typing as npt
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QDialog, QMessageBox, QWidget

from app.constants import MeasurementToolType
from core.calibration.calibration_engine import CalibrationEngine
from core.detection.circle_detection import CircleDetectionParams, CircleDetector, DetectedCircle
from core.detection.contour_detection import (
    ContourDetectionParams,
    ContourDetector,
    ContourSegmentationMode,
    DetectedContour,
)
from core.detection.edge_detection import EdgeAlgorithm, EdgeDetectionParams, EdgeDetectionResult, EdgeDetector
from core.detection.line_detection import DetectedLine, HoughLineMode, LineDetectionParams, LineDetector
from core.detection.object_detection import (
    DetectedObject,
    ObjectCounter,
    ObjectCountingMethod,
    ObjectCountingParams,
)
from core.imaging.image_manager import ImageManager
from core.measurement.measurement_engine import MeasurementEngine
from core.measurement.measurement_models import MeasurementRecord
from features.measurement.measurement_controller import MeasurementController
from ui.dialogs.detection_dialog import DetectionCandidateReviewDialog
from ui.menu_bar import MicroscopeMenuBar
from ui.right_toolbar import RightToolbarPanel
from ui.status_bar import MicroscopeStatusBar
from ui.viewport import MicroscopeViewport

logger = logging.getLogger(__name__)


class AutoDetectionController(QObject):
    """Coordinates OpenCV automatic detection algorithms, candidate previews, and measurement promotion."""

    def __init__(
        self,
        image_manager: ImageManager,
        measurement_engine: MeasurementEngine,
        calibration_engine: CalibrationEngine,
        measurement_controller: MeasurementController,
        viewport: MicroscopeViewport,
        right_toolbar: RightToolbarPanel,
        menu_bar: MicroscopeMenuBar,
        status_bar: MicroscopeStatusBar,
        parent_window: QWidget | None = None,
    ) -> None:
        super().__init__(parent_window)
        self.image_manager = image_manager
        self.measurement_engine = measurement_engine
        self.calibration_engine = calibration_engine
        self.measurement_controller = measurement_controller
        self.viewport = viewport
        self.right_toolbar = right_toolbar
        self.menu_bar = menu_bar
        self.status_bar = status_bar
        self.parent_window = parent_window

        self.last_edge_result: EdgeDetectionResult | None = None
        self.circle_candidates: list[DetectedCircle] = []
        self.line_candidates: list[DetectedLine] = []
        self.contour_candidates: list[DetectedContour] = []
        self.object_candidates: list[DetectedObject] = []

        self._connect_signals()

    def _connect_signals(self) -> None:
        self.right_toolbar.run_edge_detection_requested.connect(self.run_edge_detection)
        self.right_toolbar.run_circle_detection_requested.connect(self.run_circle_detection)
        self.right_toolbar.run_line_detection_requested.connect(self.run_line_detection)
        self.right_toolbar.run_contour_detection_requested.connect(self.run_contour_detection)
        self.right_toolbar.run_object_counting_requested.connect(self.run_object_counting)
        self.right_toolbar.review_detection_candidates_requested.connect(self.open_candidate_review_dialog)
        self.right_toolbar.confirm_detection_candidates_requested.connect(
            lambda: self.confirm_selected_candidates()
        )
        self.right_toolbar.clear_detection_preview_requested.connect(self.clear_detection_preview)

        self.menu_bar.auto_detection_requested.connect(self.focus_auto_detection_tab)
        self.viewport.image_loaded.connect(lambda _w, _h: self.clear_detection_preview(silent=True))

    def focus_auto_detection_tab(self) -> None:
        """Switch the right inspector panel to the Auto Detect tab."""
        self.right_toolbar.setVisible(True)
        self.right_toolbar.tabs.setCurrentIndex(1)
        self.status_bar.showMessage(
            "Auto Detection Suite active — select an algorithm to preview edges or detect geometric features."
        )

    def _active_image(self) -> npt.NDArray[np.uint8] | None:
        """Retrieve the currently displayed image buffer from Viewport or ImageManager."""
        if self.viewport.current_image_bgr is not None:
            return self.viewport.current_image_bgr
        return self.image_manager.active_image

    # ------------------------------------------------------------------
    # 1. Edge & Segmentation Preview
    # ------------------------------------------------------------------

    def run_edge_detection(self) -> EdgeDetectionResult | None:
        """Run the selected Edge/Segmentation algorithm and display a non-destructive overlay."""
        img = self._active_image()
        if img is None:
            self.status_bar.showMessage("No image loaded in viewport for edge detection.")
            return None

        algo_str = str(self.right_toolbar.cmb_edge_algo.currentData() or EdgeAlgorithm.CANNY.value)
        try:
            algo = EdgeAlgorithm(algo_str)
        except ValueError:
            algo = EdgeAlgorithm.CANNY

        params = EdgeDetectionParams(
            algorithm=algo,
            low_threshold=self.right_toolbar.spn_edge_t1.value(),
            high_threshold=self.right_toolbar.spn_edge_t2.value(),
            invert_threshold=self.right_toolbar.chk_edge_invert.isChecked(),
        )
        try:
            res = EdgeDetector.detect(img, params)
        except Exception as exc:
            logger.error("Edge detection failed: %s", exc)
            self.status_bar.showMessage(f"Edge detection error: {exc}")
            return None

        self.last_edge_result = res
        self.viewport.set_detection_edge_overlay(res.edge_mask)
        msg = (
            f"Edge Preview ({algo.value.replace('_', ' ').title()}): "
            f"{res.edge_pixel_count:,} active pixels ({res.edge_density_pct:.2f}% area)"
        )
        self.right_toolbar.lbl_detection_summary.setText(msg)
        self.status_bar.showMessage(msg)
        return res

    # ------------------------------------------------------------------
    # 2. Hough Circle Detection
    # ------------------------------------------------------------------

    def run_circle_detection(self) -> list[DetectedCircle]:
        """Run Hough Circle Transform and display editable candidate circles on the viewport."""
        img = self._active_image()
        if img is None:
            self.status_bar.showMessage("No image loaded in viewport for circle detection.")
            return []

        params = CircleDetectionParams(
            min_radius=self.right_toolbar.spn_cir_min_r.value(),
            max_radius=self.right_toolbar.spn_cir_max_r.value(),
            min_center_distance=float(self.right_toolbar.spn_cir_min_dist.value()),
            canny_high_threshold=float(max(40, self.right_toolbar.spn_edge_t2.value())),
            accumulator_threshold=float(self.right_toolbar.spn_cir_sens.value()),
        )
        try:
            self.circle_candidates = CircleDetector.detect(img, params)
        except Exception as exc:
            logger.error("Circle detection failed: %s", exc)
            self.status_bar.showMessage(f"Circle detection error: {exc}")
            return []

        self.viewport.set_detection_candidates(circles=self.circle_candidates)
        self._update_summary_label()
        self.status_bar.showMessage(
            f"Detected {len(self.circle_candidates)} circle candidate(s). "
            "Click 'Confirm Selected → Measurements' or 'Review & Filter Candidates...'."
        )
        return self.circle_candidates

    # ------------------------------------------------------------------
    # 3. Hough Line Detection
    # ------------------------------------------------------------------

    def run_line_detection(self) -> list[DetectedLine]:
        """Run Standard or Probabilistic Hough Line detection and display candidate lines."""
        img = self._active_image()
        if img is None:
            self.status_bar.showMessage("No image loaded in viewport for line detection.")
            return []

        mode_str = str(self.right_toolbar.cmb_line_mode.currentData() or HoughLineMode.PROBABILISTIC.value)
        try:
            mode = HoughLineMode(mode_str)
        except ValueError:
            mode = HoughLineMode.PROBABILISTIC

        params = LineDetectionParams(
            mode=mode,
            canny_low=self.right_toolbar.spn_edge_t1.value(),
            canny_high=self.right_toolbar.spn_edge_t2.value(),
            threshold=self.right_toolbar.spn_line_thresh.value(),
            min_line_length=float(self.right_toolbar.spn_line_min_len.value()),
            max_line_gap=float(self.right_toolbar.spn_line_max_gap.value()),
        )
        try:
            self.line_candidates = LineDetector.detect(img, params)
        except Exception as exc:
            logger.error("Line detection failed: %s", exc)
            self.status_bar.showMessage(f"Line detection error: {exc}")
            return []

        self.viewport.set_detection_candidates(lines=self.line_candidates)
        self._update_summary_label()
        self.status_bar.showMessage(
            f"Detected {len(self.line_candidates)} straight line candidate(s)."
        )
        return self.line_candidates

    # ------------------------------------------------------------------
    # 4. Contour Extraction
    # ------------------------------------------------------------------

    def run_contour_detection(self) -> list[DetectedContour]:
        """Extract and filter contours, displaying polygon candidates on the viewport."""
        img = self._active_image()
        if img is None:
            self.status_bar.showMessage("No image loaded in viewport for contour extraction.")
            return []

        seg_str = str(
            self.right_toolbar.cmb_seg_mode.currentData()
            or ContourSegmentationMode.BINARY_THRESHOLD.value
        )
        try:
            seg_mode = ContourSegmentationMode(seg_str)
        except ValueError:
            seg_mode = ContourSegmentationMode.BINARY_THRESHOLD

        params = ContourDetectionParams(
            segmentation_mode=seg_mode,
            threshold_value=self.right_toolbar.spn_edge_t1.value(),
            invert_threshold=self.right_toolbar.chk_edge_invert.isChecked(),
            min_area=self.right_toolbar.spn_cnt_min_area.value(),
            max_area=self.right_toolbar.spn_cnt_max_area.value(),
        )
        try:
            self.contour_candidates = ContourDetector.detect(img, params)
        except Exception as exc:
            logger.error("Contour detection failed: %s", exc)
            self.status_bar.showMessage(f"Contour detection error: {exc}")
            return []

        self.viewport.set_detection_candidates(contours=self.contour_candidates)
        self._update_summary_label()
        self.status_bar.showMessage(
            f"Extracted {len(self.contour_candidates)} filtered contour candidate(s)."
        )
        return self.contour_candidates

    # ------------------------------------------------------------------
    # 5. Connected-Component / Contour Object Counting
    # ------------------------------------------------------------------

    def run_object_counting(self) -> list[DetectedObject]:
        """Count discrete objects matching area and aspect-ratio filters."""
        img = self._active_image()
        if img is None:
            self.status_bar.showMessage("No image loaded in viewport for object counting.")
            return []

        method_str = str(
            self.right_toolbar.cmb_obj_method.currentData()
            or ObjectCountingMethod.CONNECTED_COMPONENTS.value
        )
        try:
            method = ObjectCountingMethod(method_str)
        except ValueError:
            method = ObjectCountingMethod.CONNECTED_COMPONENTS

        seg_str = str(
            self.right_toolbar.cmb_seg_mode.currentData()
            or ContourSegmentationMode.BINARY_THRESHOLD.value
        )
        try:
            seg_mode = ContourSegmentationMode(seg_str)
        except ValueError:
            seg_mode = ContourSegmentationMode.BINARY_THRESHOLD

        params = ObjectCountingParams(
            method=method,
            segmentation_mode=seg_mode,
            threshold_value=self.right_toolbar.spn_edge_t1.value(),
            invert_threshold=self.right_toolbar.chk_edge_invert.isChecked(),
            min_area=self.right_toolbar.spn_cnt_min_area.value(),
            max_area=self.right_toolbar.spn_cnt_max_area.value(),
            min_aspect_ratio=self.right_toolbar.spn_obj_min_ar.value(),
            max_aspect_ratio=self.right_toolbar.spn_obj_max_ar.value(),
        )
        try:
            self.object_candidates = ObjectCounter.detect(img, params)
        except Exception as exc:
            logger.error("Object counting failed: %s", exc)
            self.status_bar.showMessage(f"Object counting error: {exc}")
            return []

        self.viewport.set_detection_candidates(objects=self.object_candidates)
        self._update_summary_label()
        self.status_bar.showMessage(
            f"Counted {len(self.object_candidates)} discrete object candidate(s). "
            "Review or confirm to convert into measurements."
        )
        return self.object_candidates

    # ------------------------------------------------------------------
    # Candidate Review & Promotion to Confirmed Measurements
    # ------------------------------------------------------------------

    def total_candidate_count(self) -> int:
        return (
            len(self.circle_candidates)
            + len(self.line_candidates)
            + len(self.contour_candidates)
            + len(self.object_candidates)
        )

    def selected_candidate_count(self) -> int:
        return (
            sum(1 for c in self.circle_candidates if c.selected)
            + sum(1 for l in self.line_candidates if l.selected)
            + sum(1 for cnt in self.contour_candidates if cnt.selected)
            + sum(1 for obj in self.object_candidates if obj.selected)
        )

    def open_candidate_review_dialog(self) -> list[MeasurementRecord]:
        """Open the modal candidate table so the user can toggle candidates and confirm."""
        if self.total_candidate_count() == 0:
            self.status_bar.showMessage("Run Circle, Line, Contour, or Object detection first.")
            if self.parent_window is not None and self.parent_window.isVisible():
                QMessageBox.information(
                    self.parent_window,
                    "No Detection Candidates",
                    "Run Circle, Line, Contour, or Object detection first to generate candidates.",
                )
            return []

        dlg = DetectionCandidateReviewDialog(
            circles=self.circle_candidates,
            lines=self.line_candidates,
            contours=self.contour_candidates,
            objects=self.object_candidates,
            on_selection_changed=self._on_dialog_selection_changed,
            parent=self.parent_window,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return self.confirm_selected_candidates(
                contour_target_tool=dlg.contour_target_tool(),
                object_target_tool=dlg.object_target_tool(),
            )
        return []

    def _on_dialog_selection_changed(self) -> None:
        self._update_summary_label()
        self.viewport.update()

    def confirm_selected_candidates(
        self,
        *,
        contour_target_tool: MeasurementToolType = MeasurementToolType.POLYGON,
        object_target_tool: MeasurementToolType = MeasurementToolType.RECTANGLE,
    ) -> list[MeasurementRecord]:
        """Promote all `selected=True` detection candidates into editable `MeasurementRecord` items."""
        created: list[MeasurementRecord] = []
        active_prof = self.calibration_engine.active_profile
        disp_override = self.calibration_engine.display_unit_override
        img_id = (
            self.image_manager.metadata.image_id
            if self.image_manager.metadata is not None
            else None
        )

        # 1. Confirm Circles -> CIRCLE_CENTER
        for cir in self.circle_candidates:
            if not cir.selected:
                continue
            rec = self.measurement_engine.create_and_add(
                MeasurementToolType.CIRCLE_CENTER,
                cir.to_measurement_points(),
                calibration_profile=active_prof,
                label=f"Auto-{cir.candidate_id}",
                color="#F59E0B",
                associated_image_id=img_id,
            )
            if disp_override is not None:
                self.measurement_engine.apply_calibration_to_record(rec, active_prof, disp_override)
            created.append(rec)

        # 2. Confirm Lines -> DISTANCE
        for lin in self.line_candidates:
            if not lin.selected:
                continue
            rec = self.measurement_engine.create_and_add(
                MeasurementToolType.DISTANCE,
                lin.to_measurement_points(),
                calibration_profile=active_prof,
                label=f"Auto-{lin.candidate_id}",
                color="#A855F7",
                associated_image_id=img_id,
            )
            if disp_override is not None:
                self.measurement_engine.apply_calibration_to_record(rec, active_prof, disp_override)
            created.append(rec)

        # 3. Confirm Contours -> POLYGON or RECTANGLE
        for cnt in self.contour_candidates:
            if not cnt.selected:
                continue
            pts = (
                cnt.to_rectangle_points()
                if contour_target_tool == MeasurementToolType.RECTANGLE
                else cnt.to_polygon_points()
            )
            rec = self.measurement_engine.create_and_add(
                contour_target_tool,
                pts,
                calibration_profile=active_prof,
                label=f"Auto-{cnt.candidate_id}",
                color="#10B981",
                associated_image_id=img_id,
            )
            if disp_override is not None:
                self.measurement_engine.apply_calibration_to_record(rec, active_prof, disp_override)
            created.append(rec)

        # 4. Confirm Objects -> RECTANGLE or POINT
        for obj in self.object_candidates:
            if not obj.selected:
                continue
            pts = (
                obj.to_centroid_point()
                if object_target_tool == MeasurementToolType.POINT
                else obj.to_rectangle_points()
            )
            rec = self.measurement_engine.create_and_add(
                object_target_tool,
                pts,
                calibration_profile=active_prof,
                label=f"Auto-{obj.candidate_id}",
                color="#EC4899",
                associated_image_id=img_id,
            )
            if disp_override is not None:
                self.measurement_engine.apply_calibration_to_record(rec, active_prof, disp_override)
            created.append(rec)

        self.clear_detection_preview(silent=True)
        self.measurement_controller.refresh_views()
        self.status_bar.showMessage(
            f"Confirmed and converted {len(created)} detected feature(s) into editable measurements."
        )
        return created

    def clear_detection_preview(self, silent: bool = False) -> None:
        """Clear all temporary edge masks and unconfirmed shape candidates."""
        self.last_edge_result = None
        self.circle_candidates.clear()
        self.line_candidates.clear()
        self.contour_candidates.clear()
        self.object_candidates.clear()
        self.viewport.clear_detection_overlays()
        self.right_toolbar.lbl_detection_summary.setText("No active detection candidates.")
        if not silent:
            self.status_bar.showMessage("Cleared automatic detection preview overlays.")

    def _update_summary_label(self) -> None:
        total = self.total_candidate_count()
        sel = self.selected_candidate_count()
        if total == 0:
            self.right_toolbar.lbl_detection_summary.setText("No active detection candidates.")
            return
        parts: list[str] = []
        if self.circle_candidates:
            parts.append(f"{len(self.circle_candidates)} circle(s)")
        if self.line_candidates:
            parts.append(f"{len(self.line_candidates)} line(s)")
        if self.contour_candidates:
            parts.append(f"{len(self.contour_candidates)} contour(s)")
        if self.object_candidates:
            parts.append(f"{len(self.object_candidates)} object(s)")
        self.right_toolbar.lbl_detection_summary.setText(
            f"Detected: {', '.join(parts)} ({sel}/{total} selected for confirmation)"
        )
