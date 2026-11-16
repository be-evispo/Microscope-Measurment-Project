"""Main Application Window assembling the MicroMeasure engineering workstation UI."""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QMainWindow, QSplitter, QVBoxLayout, QWidget

from app.configuration import ConfigurationManager
from app.constants import APP_NAME, APP_SUBTITLE, APP_VERSION, MeasurementToolType
from core.calibration.calibration_engine import CalibrationEngine
from core.camera.camera_manager import CameraManager
from core.imaging.image_manager import ImageManager
from core.measurement.measurement_engine import MeasurementEngine
from database.database import DatabaseSessionManager
from features.auto_detection.detection_controller import AutoDetectionController
from features.calibration.calibration_controller import CalibrationController
from features.camera.camera_controller import CameraController
from features.comparison.comparison_controller import ComparisonController
from features.image_viewer.image_controller import ImageController
from features.measurement.measurement_controller import MeasurementController
from features.project_manager.project_controller import ProjectController
from features.reporting.reporting_controller import ReportingController
from ui.dialogs.info_dialogs import AboutDialog, show_phase_notice
from ui.left_toolbar import LeftToolbarPanel
from ui.menu_bar import MicroscopeMenuBar
from ui.results_panel import MeasurementResultsPanel
from ui.right_toolbar import RightToolbarPanel
from ui.status_bar import MicroscopeStatusBar
from ui.viewport import MicroscopeViewport

logger = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    """Primary desktop window for MicroMeasure."""

    def __init__(
        self,
        config_manager: ConfigurationManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config_manager = config_manager or ConfigurationManager()
        self.config = self.config_manager.load()

        # Domain engines (decoupled from UI presentation)
        self.camera_manager = CameraManager()
        self.image_manager = ImageManager()
        self.measurement_engine = MeasurementEngine()
        data_dir = self.config_manager.config_path.parent
        profiles_path = data_dir / "calibration_profiles.json"
        self.calibration_engine = CalibrationEngine(storage_path=profiles_path)
        self.db_manager = DatabaseSessionManager(db_path=data_dir / "micromeasure.db")

        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION} — {APP_SUBTITLE}")
        self.resize(self.config.window.width, self.config.window.height)
        self.setMinimumSize(1024, 680)

        self._init_ui()
        self.camera_controller = CameraController(
            camera_manager=self.camera_manager,
            image_manager=self.image_manager,
            viewport=self.viewport,
            left_toolbar=self.left_toolbar,
            menu_bar=self.menu_bar,
            status_bar=self.status_bar,
            parent_window=self,
        )
        self.image_controller = ImageController(
            image_manager=self.image_manager,
            measurement_engine=self.measurement_engine,
            camera_manager=self.camera_manager,
            config_manager=self.config_manager,
            viewport=self.viewport,
            left_toolbar=self.left_toolbar,
            menu_bar=self.menu_bar,
            results_panel=self.results_panel,
            status_bar=self.status_bar,
            parent_window=self,
        )
        self.measurement_controller = MeasurementController(
            measurement_engine=self.measurement_engine,
            calibration_engine=self.calibration_engine,
            image_manager=self.image_manager,
            viewport=self.viewport,
            left_toolbar=self.left_toolbar,
            right_toolbar=self.right_toolbar,
            menu_bar=self.menu_bar,
            results_panel=self.results_panel,
            status_bar=self.status_bar,
            parent_window=self,
        )
        self.calibration_controller = CalibrationController(
            calibration_engine=self.calibration_engine,
            measurement_engine=self.measurement_engine,
            measurement_controller=self.measurement_controller,
            image_manager=self.image_manager,
            camera_manager=self.camera_manager,
            config_manager=self.config_manager,
            viewport=self.viewport,
            right_toolbar=self.right_toolbar,
            menu_bar=self.menu_bar,
            status_bar=self.status_bar,
            parent_window=self,
            db_manager=self.db_manager,
        )
        self.detection_controller = AutoDetectionController(
            image_manager=self.image_manager,
            measurement_engine=self.measurement_engine,
            calibration_engine=self.calibration_engine,
            measurement_controller=self.measurement_controller,
            viewport=self.viewport,
            right_toolbar=self.right_toolbar,
            menu_bar=self.menu_bar,
            status_bar=self.status_bar,
            parent_window=self,
        )
        self.comparison_controller = ComparisonController(
            image_manager=self.image_manager,
            viewport=self.viewport,
            right_toolbar=self.right_toolbar,
            menu_bar=self.menu_bar,
            status_bar=self.status_bar,
            parent_window=self,
        )
        self.project_controller = ProjectController(
            db_manager=self.db_manager,
            image_manager=self.image_manager,
            measurement_engine=self.measurement_engine,
            calibration_engine=self.calibration_engine,
            measurement_controller=self.measurement_controller,
            calibration_controller=self.calibration_controller,
            viewport=self.viewport,
            menu_bar=self.menu_bar,
            results_panel=self.results_panel,
            status_bar=self.status_bar,
            parent_window=self,
        )
        self.reporting_controller = ReportingController(
            image_manager=self.image_manager,
            measurement_engine=self.measurement_engine,
            calibration_engine=self.calibration_engine,
            project_controller=self.project_controller,
            viewport=self.viewport,
            right_toolbar=self.right_toolbar,
            menu_bar=self.menu_bar,
            results_panel=self.results_panel,
            status_bar=self.status_bar,
            parent_window=self,
        )
        self._connect_signals()
        self._sync_initial_state()

    def _init_ui(self) -> None:
        """Construct the resizable Qt splitter layout matching Section 5.3."""
        # 1. Menu Bar
        self.menu_bar = MicroscopeMenuBar(self)
        self.setMenuBar(self.menu_bar)

        # 2. Central Container & Splitters
        central_widget = QWidget(self)
        central_layout = QVBoxLayout(central_widget)
        central_layout.setContentsMargins(4, 4, 4, 2)
        central_layout.setSpacing(0)

        # Horizontal splitter: Left Toolbar | Image Viewport | Right Toolbar
        self.top_horizontal_splitter = QSplitter(Qt.Orientation.Horizontal, central_widget)
        self.top_horizontal_splitter.setChildrenCollapsible(False)

        self.left_toolbar = LeftToolbarPanel(self.top_horizontal_splitter)
        self.viewport = MicroscopeViewport(self.top_horizontal_splitter)
        self.right_toolbar = RightToolbarPanel(self.top_horizontal_splitter)

        self.top_horizontal_splitter.addWidget(self.left_toolbar)
        self.top_horizontal_splitter.addWidget(self.viewport)
        self.top_horizontal_splitter.addWidget(self.right_toolbar)
        self.top_horizontal_splitter.setCollapsible(0, False)
        self.top_horizontal_splitter.setCollapsible(1, False)
        self.top_horizontal_splitter.setCollapsible(2, False)
        self.top_horizontal_splitter.setStretchFactor(0, 0)
        self.top_horizontal_splitter.setStretchFactor(1, 1)
        self.top_horizontal_splitter.setStretchFactor(2, 0)
        sizes = list(self.config.window.main_splitter_sizes)
        if len(sizes) == 3:
            sizes[0] = max(sizes[0], self.left_toolbar.minimumWidth())
            sizes[2] = max(sizes[2], self.right_toolbar.minimumWidth())
        else:
            sizes = [260, 900, 320]
        self.top_horizontal_splitter.setSizes(sizes)

        # Vertical splitter: Top Workspace | Collapsible Bottom Measurement Results
        self.main_vertical_splitter = QSplitter(Qt.Orientation.Vertical, central_widget)
        self.main_vertical_splitter.setChildrenCollapsible(False)

        self.results_panel = MeasurementResultsPanel(self.main_vertical_splitter)
        self.main_vertical_splitter.addWidget(self.top_horizontal_splitter)
        self.main_vertical_splitter.addWidget(self.results_panel)
        self.main_vertical_splitter.setStretchFactor(0, 1)
        self.main_vertical_splitter.setStretchFactor(1, 0)
        self.main_vertical_splitter.setSizes(self.config.window.center_vertical_splitter_sizes)

        central_layout.addWidget(self.main_vertical_splitter)
        self.setCentralWidget(central_widget)

        # 3. Status Bar
        self.status_bar = MicroscopeStatusBar(self)
        self.setStatusBar(self.status_bar)

    def _connect_signals(self) -> None:
        """Wire signals between Menu Bar, Left/Right Toolbars, Viewport, Results Panel, and Status Bar."""
        # Viewport feedback -> Status Bar
        self.viewport.cursor_moved.connect(self.status_bar.update_cursor_position)
        self.viewport.zoom_changed.connect(self.status_bar.update_zoom)
        self.viewport.image_loaded.connect(self.status_bar.update_resolution)

        # Zoom & Fit actions
        self.left_toolbar.zoom_in_requested.connect(self.viewport.zoom_in)
        self.left_toolbar.zoom_out_requested.connect(self.viewport.zoom_out)
        self.left_toolbar.zoom_fit_requested.connect(self.viewport.fit_to_window)
        self.left_toolbar.zoom_100_requested.connect(self.viewport.reset_zoom_100)

        self.menu_bar.zoom_in_requested.connect(self.viewport.zoom_in)
        self.menu_bar.zoom_out_requested.connect(self.viewport.zoom_out)
        self.menu_bar.zoom_fit_requested.connect(self.viewport.fit_to_window)
        self.menu_bar.zoom_100_requested.connect(self.viewport.reset_zoom_100)

        # Crosshair / Grid / Rulers synchronization
        self.left_toolbar.crosshair_toggled.connect(self._set_crosshair_enabled)
        self.menu_bar.crosshair_toggled.connect(self._set_crosshair_enabled)

        self.left_toolbar.grid_toggled.connect(self._set_grid_enabled)
        self.menu_bar.grid_toggled.connect(self._set_grid_enabled)

        self.left_toolbar.rulers_toggled.connect(self._set_rulers_enabled)
        self.menu_bar.rulers_toggled.connect(self._set_rulers_enabled)

        # Panel visibility toggles
        self.menu_bar.left_panel_toggled.connect(self.left_toolbar.setVisible)
        self.menu_bar.right_panel_toggled.connect(self.right_toolbar.setVisible)
        self.menu_bar.results_panel_toggled.connect(self.results_panel.setVisible)
        self.results_panel.collapse_toggled.connect(self._on_results_panel_collapsed)

        # Future-phase transparent notifications
        self.left_toolbar.phase_feature_requested.connect(self._on_phase_feature_requested)
        self.right_toolbar.phase_feature_requested.connect(self._on_phase_feature_requested)
        self.results_panel.phase_feature_requested.connect(self._on_phase_feature_requested)
        self.menu_bar.phase_feature_requested.connect(self._on_phase_feature_requested)

        # About & Exit
        self.menu_bar.about_requested.connect(self._show_about_dialog)
        self.menu_bar.exit_requested.connect(self.close)

    def _sync_initial_state(self) -> None:
        """Synchronize initial status bar indicators with active viewport state."""
        w, h = self.viewport.image_dimensions
        self.status_bar.update_resolution(w, h)
        self.status_bar.update_zoom(self.viewport.transform.zoom)
        self.calibration_controller.refresh_calibration_ui()

    def _set_crosshair_enabled(self, enabled: bool) -> None:
        self.viewport.set_show_crosshair(enabled)
        self.left_toolbar.btn_crosshair.blockSignals(True)
        self.left_toolbar.btn_crosshair.setChecked(enabled)
        self.left_toolbar.btn_crosshair.blockSignals(False)
        self.menu_bar.act_crosshair.blockSignals(True)
        self.menu_bar.act_crosshair.setChecked(enabled)
        self.menu_bar.act_crosshair.blockSignals(False)

    def _set_grid_enabled(self, enabled: bool) -> None:
        self.viewport.set_show_grid(enabled)
        self.left_toolbar.btn_grid.blockSignals(True)
        self.left_toolbar.btn_grid.setChecked(enabled)
        self.left_toolbar.btn_grid.blockSignals(False)
        self.menu_bar.act_grid.blockSignals(True)
        self.menu_bar.act_grid.setChecked(enabled)
        self.menu_bar.act_grid.blockSignals(False)

    def _set_rulers_enabled(self, enabled: bool) -> None:
        self.viewport.set_show_rulers(enabled)
        self.left_toolbar.btn_rulers.blockSignals(True)
        self.left_toolbar.btn_rulers.setChecked(enabled)
        self.left_toolbar.btn_rulers.blockSignals(False)
        self.menu_bar.act_rulers.blockSignals(True)
        self.menu_bar.act_rulers.setChecked(enabled)
        self.menu_bar.act_rulers.blockSignals(False)

    def _on_results_panel_collapsed(self, collapsed: bool) -> None:
        if collapsed:
            self.main_vertical_splitter.setSizes([self.height() - 40, 36])
        else:
            self.main_vertical_splitter.setSizes([int(self.height() * 0.72), int(self.height() * 0.28)])

    def _on_phase_feature_requested(self, feature_name: str, phase_name: str) -> None:
        self.status_bar.showMessage(f"{feature_name} is scheduled for {phase_name}.")
        show_phase_notice(self, feature_name, phase_name)

    def _show_about_dialog(self) -> None:
        dlg = AboutDialog(self)
        dlg.exec()

    def closeEvent(self, event: QCloseEvent) -> None:
        """Stop active camera stream and persist window geometry on clean exit."""
        self.calibration_controller.shutdown()
        self.camera_controller.shutdown()
        self.db_manager.close()
        self.config.window.width = self.width()
        self.config.window.height = self.height()
        self.config.window.maximized = self.isMaximized()
        self.config.window.main_splitter_sizes = self.top_horizontal_splitter.sizes()
        if not self.results_panel.is_collapsed:
            self.config.window.center_vertical_splitter_sizes = self.main_vertical_splitter.sizes()
        self.config_manager.save()
        logger.info("MicroMeasure main window closed cleanly.")
        super().closeEvent(event)
