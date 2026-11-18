"""Measurement Feature Controller coordinating MeasurementEngine, Viewport, and UI panels."""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog, QMessageBox, QWidget

from app.constants import MeasurementToolType, MeasurementUnit, Palette
from core.calibration.calibration_engine import CalibrationEngine
from core.calibration.calibration_models import CalibrationSnapshot
from core.drafting_assistance import (
    MeasurementPointAcquisitionMethod,
    serialize_measurement_geometry_references,
)
from core.imaging.image_manager import ImageManager
from core.measurement.coordinate_transform import Point2D
from core.measurement.measurement_engine import MeasurementEngine
from core.measurement.measurement_models import MeasurementRecord
from ui.dialogs.measurement_edit_dialog import MeasurementEditDialog
from ui.left_toolbar import LeftToolbarPanel
from ui.menu_bar import MicroscopeMenuBar
from ui.results_panel import MeasurementResultsPanel
from ui.right_toolbar import RightToolbarPanel
from ui.status_bar import MicroscopeStatusBar
from ui.viewport import MicroscopeViewport

logger = logging.getLogger(__name__)


class MeasurementController(QObject):
    """Coordinates interactive geometry creation, selection, editing, and table synchronization."""

    active_tool_changed = Signal(object)
    measurement_created = Signal(object)

    def __init__(
        self,
        measurement_engine: MeasurementEngine,
        calibration_engine: CalibrationEngine,
        image_manager: ImageManager,
        viewport: MicroscopeViewport,
        left_toolbar: LeftToolbarPanel,
        right_toolbar: RightToolbarPanel,
        menu_bar: MicroscopeMenuBar,
        results_panel: MeasurementResultsPanel,
        status_bar: MicroscopeStatusBar,
        parent_window: QWidget | None = None,
    ) -> None:
        super().__init__(parent_window)
        self.measurement_engine = measurement_engine
        self.calibration_engine = calibration_engine
        self.image_manager = image_manager
        self.viewport = viewport
        self.left_toolbar = left_toolbar
        self.right_toolbar = right_toolbar
        self.menu_bar = menu_bar
        self.results_panel = results_panel
        self.status_bar = status_bar
        self.parent_window = parent_window

        self._default_color: str = Palette.OVERLAY_DEFAULT
        self._decimals: int = 2

        self.viewport.bind_measurement_engine(self.measurement_engine)
        self.viewport.set_preview_calibration_provider(self._provide_preview_calibration)
        self._connect_signals()

    def _provide_preview_calibration(
        self,
    ) -> tuple[CalibrationSnapshot | None, MeasurementUnit | None, bool]:
        """Provide current calibration snapshot, effective unit, and validity for live preview."""
        is_valid = bool(self.calibration_engine.is_calibration_valid)
        if not is_valid:
            return (None, None, False)
        return (
            self.calibration_engine.active_snapshot,
            self.calibration_engine.effective_unit,
            True,
        )

    def _connect_signals(self) -> None:
        # Tool selection
        self.left_toolbar.tool_selected.connect(self.select_tool)
        self.right_toolbar.tool_selected.connect(self.select_tool)
        self.menu_bar.tool_selected.connect(self.select_tool)

        # Viewport interactive completion & editing
        self.viewport.measurement_points_completed.connect(self._on_viewport_points_completed)
        self.viewport.measurement_selected_in_viewport.connect(self.select_measurement_by_id)
        self.viewport.drag_edit_started.connect(self.measurement_engine.push_undo_snapshot)
        self.viewport.vertex_dragged.connect(self._on_vertex_dragged)
        self.viewport.measurement_translated.connect(self._on_measurement_translated)
        self.viewport.delete_selected_requested.connect(self.delete_selected_measurement)
        self.viewport.edit_label_requested.connect(self.open_edit_label_dialog)
        self.viewport.change_color_requested.connect(self.open_change_color_dialog)
        self.viewport.toggle_visibility_requested.connect(self.toggle_measurement_visibility)

        # Results panel interactions
        self.results_panel.measurement_selected_in_table.connect(self.select_measurement_by_id)
        self.results_panel.visibility_toggled.connect(self.set_measurement_visibility)
        self.results_panel.edit_selected_requested.connect(self._edit_currently_selected)
        self.results_panel.color_selected_requested.connect(self._color_currently_selected)
        self.results_panel.delete_selected_requested.connect(self.delete_selected_measurement)
        self.results_panel.clear_all_requested.connect(self.clear_all_measurements)

        # Right toolbar & Menu bar actions
        self.right_toolbar.decimals_changed.connect(self.set_decimals)
        self.right_toolbar.default_color_pick_requested.connect(self.pick_default_overlay_color)
        self.right_toolbar.undo_requested.connect(self.undo)
        self.right_toolbar.redo_requested.connect(self.redo)
        self.right_toolbar.clear_measurements_requested.connect(self.clear_all_measurements)

        self.menu_bar.undo_requested.connect(self.undo)
        self.menu_bar.redo_requested.connect(self.redo)
        self.menu_bar.clear_measurements_requested.connect(self.clear_all_measurements)

    # ------------------------------------------------------------------
    # Tool & Measurement Creation
    # ------------------------------------------------------------------

    def select_tool(self, tool: MeasurementToolType) -> None:
        """Activate a cursor or geometric measurement tool."""
        self.viewport.set_active_tool(tool)
        self.status_bar.update_active_tool(tool)
        self.active_tool_changed.emit(tool)

        if tool in (MeasurementToolType.SELECT, MeasurementToolType.PAN):
            self.right_toolbar.clear_tool_selection()
            self.left_toolbar.btn_select.setChecked(tool == MeasurementToolType.SELECT)
            self.left_toolbar.btn_pan.setChecked(tool == MeasurementToolType.PAN)
            self.status_bar.showMessage(f"Active cursor mode: {tool.value.title()}")
        else:
            self.left_toolbar.btn_select.setChecked(False)
            self.left_toolbar.btn_pan.setChecked(False)
            readable = tool.value.replace("_", " ").title()
            self.status_bar.showMessage(
                f"Active tool: {readable} — click or drag on the viewport to measure."
            )

    def _on_viewport_points_completed(
        self,
        tool: MeasurementToolType,
        points: list[Point2D],
    ) -> MeasurementRecord | None:
        """Create and register a measurement when the user finishes placing points."""
        img_id = (
            self.image_manager.metadata.image_id
            if self.image_manager.metadata is not None
            else None
        )
        cal_valid = self.calibration_engine.is_calibration_valid
        active_prof = self.calibration_engine.active_profile if cal_valid else None
        active_snap = self.calibration_engine.active_snapshot if cal_valid else None
        eff_unit = self.calibration_engine.effective_unit if cal_valid else None
        try:
            record = self.measurement_engine.create_and_add(
                measurement_type=tool,
                points=points,
                calibration_profile=active_prof,
                calibration_snapshot=active_snap,
                target_unit=eff_unit,
                color=self._default_color,
                associated_image_id=img_id,
            )
        except ValueError as exc:
            self.status_bar.showMessage(f"Measurement skipped: {exc}")
            return None

        if tool in (
            MeasurementToolType.POINT,
            MeasurementToolType.DISTANCE,
            MeasurementToolType.HORIZONTAL_DISTANCE,
            MeasurementToolType.VERTICAL_DISTANCE,
            MeasurementToolType.RECTANGLE,
            MeasurementToolType.ELLIPSE,
            MeasurementToolType.CIRCLE_CENTER,
            MeasurementToolType.RADIUS,
            MeasurementToolType.DIAMETER,
            MeasurementToolType.ANGLE,
            MeasurementToolType.PARALLEL_LINE,
        ):
            prov_tuple = getattr(self.viewport, "last_measurement_commit_provenance", ())
            if prov_tuple and any(
                p.acquisition_method
                in (
                    MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE,
                    MeasurementPointAcquisitionMethod.TRACKING_CONSTRAINT,
                    MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT,
                )
                for p in prov_tuple
            ):
                record.parameters["geometry_references"] = serialize_measurement_geometry_references(
                    prov_tuple
                )

        self.refresh_views()
        self.measurement_created.emit(record)
        self.status_bar.showMessage(
            f"Recorded {record.label} ({record.measurement_type.value.replace('_', ' ').title()}): "
            f"{record.formatted_primary_value(self._decimals)}"
        )
        return record

    # ------------------------------------------------------------------
    # Selection, Drag Editing, Label/Color/Visibility, Undo/Redo
    # ------------------------------------------------------------------

    def select_measurement_by_id(self, measurement_id: str | None) -> None:
        """Select a measurement and synchronize both the viewport and bottom results table."""
        rec = self.measurement_engine.select_measurement(measurement_id)
        self.refresh_views()
        if rec is not None:
            self.status_bar.showMessage(
                f"Selected {rec.label} ({rec.measurement_id}): "
                f"{rec.formatted_primary_value(self._decimals)}"
            )

    def _on_vertex_dragged(self, measurement_id: str, vertex_index: int, new_pt: Point2D) -> None:
        try:
            self.measurement_engine.move_vertex(
                measurement_id,
                vertex_index,
                new_pt,
                calibration_profile=self.calibration_engine.active_profile,
                record_undo=False,
            )
            self.refresh_views()
        except ValueError:
            pass

    def _on_measurement_translated(self, measurement_id: str, dx: float, dy: float) -> None:
        self.measurement_engine.translate_measurement(
            measurement_id,
            dx,
            dy,
            calibration_profile=self.calibration_engine.active_profile,
            record_undo=False,
        )
        self.refresh_views()

    def set_measurement_visibility(self, measurement_id: str, visible: bool) -> None:
        if self.measurement_engine.set_visibility(measurement_id, visible):
            self.refresh_views()

    def toggle_measurement_visibility(self, measurement_id: str) -> None:
        rec = self.measurement_engine.get_record(measurement_id)
        if rec is not None:
            self.set_measurement_visibility(measurement_id, not rec.visible)

    def _edit_currently_selected(self) -> None:
        rec = self.measurement_engine.selected_measurement()
        if rec is None:
            mid = self.results_panel.selected_measurement_id()
            if mid is not None:
                self.open_edit_label_dialog(mid)
            else:
                self.status_bar.showMessage("Select a measurement first to edit its label.")
            return
        self.open_edit_label_dialog(rec.measurement_id)

    def open_edit_label_dialog(self, measurement_id: str) -> None:
        rec = self.measurement_engine.get_record(measurement_id)
        if rec is None:
            return
        dlg = MeasurementEditDialog(
            rec.measurement_id,
            rec.label,
            rec.notes,
            parent=self.parent_window,
        )
        if dlg.exec() == MeasurementEditDialog.DialogCode.Accepted:
            new_label, new_notes = dlg.values()
            self.measurement_engine.update_label_and_notes(
                measurement_id, label=new_label, notes=new_notes
            )
            self.refresh_views()
            self.status_bar.showMessage(f"Updated label/notes for {measurement_id}.")

    def _color_currently_selected(self) -> None:
        rec = self.measurement_engine.selected_measurement()
        if rec is not None:
            self.open_change_color_dialog(rec.measurement_id)
        else:
            mid = self.results_panel.selected_measurement_id()
            if mid is not None:
                self.open_change_color_dialog(mid)
            else:
                self.status_bar.showMessage("Select a measurement first to change its color.")

    def open_change_color_dialog(self, measurement_id: str) -> None:
        rec = self.measurement_engine.get_record(measurement_id)
        if rec is None:
            return
        chosen = QColorDialog.getColor(
            QColor(rec.color),
            self.parent_window,
            f"Select Overlay Color for {rec.label}",
        )
        if chosen.isValid():
            self.measurement_engine.update_color(measurement_id, chosen.name())
            self.refresh_views()
            self.status_bar.showMessage(f"Updated overlay color for {rec.label}.")

    def pick_default_overlay_color(self) -> None:
        chosen = QColorDialog.getColor(
            QColor(self._default_color),
            self.parent_window,
            "Select Default Measurement Overlay Color",
        )
        if chosen.isValid():
            self._default_color = chosen.name()
            self.status_bar.showMessage(f"Default overlay color set to {self._default_color}.")

    def set_decimals(self, decimals: int) -> None:
        self._decimals = max(0, min(5, int(decimals)))
        self.viewport.set_decimal_places(self._decimals)
        self.refresh_views()

    def delete_selected_measurement(self) -> bool:
        rec = self.measurement_engine.selected_measurement()
        mid = rec.measurement_id if rec is not None else self.results_panel.selected_measurement_id()
        if mid is None:
            self.status_bar.showMessage("No measurement selected to delete.")
            return False
        if self.measurement_engine.remove_measurement(mid):
            self.refresh_views()
            self.status_bar.showMessage(f"Deleted measurement {mid}.")
            return True
        return False

    def clear_all_measurements(self) -> None:
        count = len(self.measurement_engine.records)
        if count == 0:
            self.status_bar.showMessage("No measurements to clear.")
            return

        if self.parent_window is not None and self.parent_window.isVisible() and count > 1:
            reply = QMessageBox.question(
                self.parent_window,
                "Clear All Measurements",
                f"Are you sure you want to remove all {count} measurements from the viewport?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        self.measurement_engine.clear_all()
        self.refresh_views()
        self.status_bar.showMessage("Cleared all measurement overlays.")

    def undo(self) -> bool:
        if self.measurement_engine.undo():
            self.refresh_views()
            self.status_bar.showMessage("Undid last measurement action.")
            return True
        self.status_bar.showMessage("Nothing to undo.")
        return False

    def redo(self) -> bool:
        if self.measurement_engine.redo():
            self.refresh_views()
            self.status_bar.showMessage("Redid measurement action.")
            return True
        self.status_bar.showMessage("Nothing to redo.")
        return False

    def refresh_views(self) -> None:
        """Synchronize both Viewport overlays and Results Panel table with MeasurementEngine."""
        records = list(self.measurement_engine.records)
        self.viewport.set_measurements(records)
        self.results_panel.populate_records(records, decimals=self._decimals)
