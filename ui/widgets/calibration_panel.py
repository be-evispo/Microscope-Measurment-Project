"""Calibration & Cursor-Following Magnifier Control Panel for MicroMeasure."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.imaging.magnifier_engine import (
    DEFAULT_MAGNIFICATION,
    SUPPORTED_MAGNIFICATIONS,
    MagnifierFilterParams,
    MagnifierROIResult,
)
from resources.icons.icon_factory import get_icon
from ui.widgets.magnifier_view import MagnifierPreviewWidget


class CalibrationMagnifierPanel(QGroupBox):
    """Integrated Calibration & Magnifier Panel modeled after the reference metrology UI.

    Layout arrangement:
    - Scale numerical input (`spn_scale`)
    - Secondary measured pixel distance field (`spn_measured_pixels`) + Target toggle button (`btn_target`)
    - Real-time cursor-following magnified image preview (`preview_widget`)
    - Magnification selector (`2x`, `3x`, `5x`, `8x`, `10x`, `15x`) & non-destructive ROI filter controls
    """

    scale_value_changed = Signal(float)
    measured_pixels_changed = Signal(float)
    target_mode_toggled = Signal(bool)
    magnification_changed = Signal(int)
    filter_params_changed = Signal(object)
    reset_filters_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Calibration Magnifier", parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 14, 10, 10)
        root.setSpacing(8)

        # 1. Scale Input Row:  Scale: [ 100.0000 ]
        scale_form = QFormLayout()
        scale_form.setContentsMargins(0, 0, 0, 0)
        scale_form.setHorizontalSpacing(8)
        scale_form.setVerticalSpacing(6)
        scale_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        scale_form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        self.spn_scale = QDoubleSpinBox()
        self.spn_scale.setMinimumHeight(26)
        self.spn_scale.setMinimumWidth(0)
        self.spn_scale.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.spn_scale.setRange(0.0001, 1_000_000.0)
        self.spn_scale.setDecimals(4)
        self.spn_scale.setValue(1.0000)
        self.spn_scale.setToolTip(
            "Known physical reference scale length used for calibration calculation"
        )
        self.spn_scale.valueChanged.connect(self.scale_value_changed.emit)
        scale_form.addRow("Scale:", self.spn_scale)
        root.addLayout(scale_form)

        # 2. Secondary Numerical Field + Target Crosshair Button:  [ 224.0 ]  [ Target ⊕ ]
        target_row = QHBoxLayout()
        target_row.setContentsMargins(0, 0, 0, 0)
        target_row.setSpacing(6)

        self.spn_measured_pixels = QDoubleSpinBox()
        self.spn_measured_pixels.setMinimumHeight(28)
        self.spn_measured_pixels.setMinimumWidth(0)
        self.spn_measured_pixels.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.spn_measured_pixels.setRange(0.0, 1_000_000.0)
        self.spn_measured_pixels.setDecimals(2)
        self.spn_measured_pixels.setValue(0.0)
        self.spn_measured_pixels.setSuffix(" px")
        self.spn_measured_pixels.setToolTip(
            "Measured reference pixel distance in original image coordinates (px)"
        )
        self.spn_measured_pixels.valueChanged.connect(self.measured_pixels_changed.emit)

        self.btn_target = QPushButton(get_icon("crosshair"), "Target ⊕")
        self.btn_target.setCheckable(True)
        self.btn_target.setMinimumHeight(28)
        self.btn_target.setMinimumWidth(0)
        self.btn_target.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_target.setToolTip(
            "Toggle precision calibration target selection mode on the main microscope viewport"
        )
        self.btn_target.toggled.connect(self.target_mode_toggled.emit)

        target_row.addWidget(self.spn_measured_pixels, 1)
        target_row.addWidget(self.btn_target, 1)
        root.addLayout(target_row)

        # 3. Magnified Image Preview (Cursor-following preview)
        self.preview_widget = MagnifierPreviewWidget(self)
        root.addWidget(self.preview_widget)

        # 4. Magnification Zoom Selector & Filter Toggle Row
        zoom_row = QHBoxLayout()
        zoom_row.setContentsMargins(0, 0, 0, 0)
        zoom_row.setSpacing(6)

        lbl_zoom = QLabel("Zoom:")
        lbl_zoom.setMinimumHeight(24)
        self.cmb_magnification = QComboBox()
        self.cmb_magnification.setMinimumHeight(26)
        self.cmb_magnification.setMinimumContentsLength(4)
        self.cmb_magnification.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.cmb_magnification.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        for mag in SUPPORTED_MAGNIFICATIONS:
            self.cmb_magnification.addItem(f"{mag}×", mag)
        default_idx = SUPPORTED_MAGNIFICATIONS.index(DEFAULT_MAGNIFICATION)
        self.cmb_magnification.setCurrentIndex(default_idx)
        self.cmb_magnification.setToolTip(
            "Select magnifier zoom level (2×, 3×, 5×, 8×, 10×, 15×). Does not affect measurements."
        )
        self.cmb_magnification.currentIndexChanged.connect(self._on_magnification_combo_changed)

        self.chk_grayscale = QCheckBox("Gray")
        self.chk_grayscale.setMinimumHeight(22)
        self.chk_grayscale.setToolTip("Convert magnifier preview ROI to grayscale (non-destructive)")
        self.chk_grayscale.toggled.connect(self._emit_filter_params)

        self.chk_edge_enhance = QCheckBox("Edges")
        self.chk_edge_enhance.setMinimumHeight(22)
        self.chk_edge_enhance.setToolTip(
            "Apply Sobel edge enhancement to magnifier preview ROI (non-destructive)"
        )
        self.chk_edge_enhance.toggled.connect(self._emit_filter_params)

        zoom_row.addWidget(lbl_zoom)
        zoom_row.addWidget(self.cmb_magnification, 1)
        zoom_row.addWidget(self.chk_grayscale)
        zoom_row.addWidget(self.chk_edge_enhance)
        root.addLayout(zoom_row)

        # 5. Compact Non-Destructive ROI Enhancement Controls (Contrast / Brightness / Sharpen / Reset)
        filter_grid = QGridLayout()
        filter_grid.setContentsMargins(0, 0, 0, 0)
        filter_grid.setHorizontalSpacing(6)
        filter_grid.setVerticalSpacing(6)
        filter_grid.setColumnStretch(1, 1)
        filter_grid.setColumnStretch(3, 1)

        self.spn_contrast = QDoubleSpinBox()
        self.spn_contrast.setMinimumHeight(26)
        self.spn_contrast.setMinimumWidth(0)
        self.spn_contrast.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.spn_contrast.setRange(0.20, 3.00)
        self.spn_contrast.setSingleStep(0.10)
        self.spn_contrast.setDecimals(2)
        self.spn_contrast.setValue(1.00)
        self.spn_contrast.setSuffix("×")
        self.spn_contrast.setToolTip("Magnifier ROI contrast multiplier (1.00× = neutral)")
        self.spn_contrast.valueChanged.connect(self._emit_filter_params)

        self.spn_brightness = QDoubleSpinBox()
        self.spn_brightness.setMinimumHeight(26)
        self.spn_brightness.setMinimumWidth(0)
        self.spn_brightness.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.spn_brightness.setRange(-100.0, 100.0)
        self.spn_brightness.setSingleStep(5.0)
        self.spn_brightness.setDecimals(0)
        self.spn_brightness.setValue(0.0)
        self.spn_brightness.setToolTip("Magnifier ROI brightness shift (0 = neutral)")
        self.spn_brightness.valueChanged.connect(self._emit_filter_params)

        self.spn_sharpen = QDoubleSpinBox()
        self.spn_sharpen.setMinimumHeight(26)
        self.spn_sharpen.setMinimumWidth(0)
        self.spn_sharpen.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.spn_sharpen.setRange(0.0, 2.0)
        self.spn_sharpen.setSingleStep(0.25)
        self.spn_sharpen.setDecimals(2)
        self.spn_sharpen.setValue(0.0)
        self.spn_sharpen.setToolTip("Magnifier ROI unsharp-mask strength (0.00 = off)")
        self.spn_sharpen.valueChanged.connect(self._emit_filter_params)

        self.btn_reset_filters = QPushButton("Reset ROI Filters")
        self.btn_reset_filters.setMinimumHeight(28)
        self.btn_reset_filters.setMinimumWidth(0)
        self.btn_reset_filters.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_reset_filters.setToolTip("Reset magnifier-only enhancement filters to defaults")
        self.btn_reset_filters.clicked.connect(self.reset_filters)

        filter_grid.addWidget(QLabel("Contrast:"), 0, 0)
        filter_grid.addWidget(self.spn_contrast, 0, 1)
        filter_grid.addWidget(QLabel("Bright:"), 0, 2)
        filter_grid.addWidget(self.spn_brightness, 0, 3)
        filter_grid.addWidget(QLabel("Sharpen:"), 1, 0)
        filter_grid.addWidget(self.spn_sharpen, 1, 1)
        filter_grid.addWidget(self.btn_reset_filters, 1, 2, 1, 2)
        root.addLayout(filter_grid)

    # ------------------------------------------------------------------
    # Public API & Synchronization Helpers
    # ------------------------------------------------------------------

    def current_magnification(self) -> int:
        """Return currently selected magnification factor."""
        data = self.cmb_magnification.currentData()
        return int(data) if data is not None else DEFAULT_MAGNIFICATION

    def set_magnification_selection(self, magnification: int) -> None:
        """Select a magnification level in the combo box without re-emitting."""
        self.cmb_magnification.blockSignals(True)
        for i in range(self.cmb_magnification.count()):
            if self.cmb_magnification.itemData(i) == magnification:
                self.cmb_magnification.setCurrentIndex(i)
                break
        self.cmb_magnification.blockSignals(False)

    def current_filter_params(self) -> MagnifierFilterParams:
        """Build a MagnifierFilterParams object from the current UI controls."""
        return MagnifierFilterParams(
            grayscale=self.chk_grayscale.isChecked(),
            contrast=float(self.spn_contrast.value()),
            brightness=float(self.spn_brightness.value()),
            sharpen_strength=float(self.spn_sharpen.value()),
            edge_enhancement=self.chk_edge_enhance.isChecked(),
        )

    def reset_filters(self) -> None:
        """Reset all magnifier filter controls to neutral values and emit notification."""
        for w in (self.chk_grayscale, self.chk_edge_enhance, self.spn_contrast, self.spn_brightness, self.spn_sharpen):
            w.blockSignals(True)
        self.chk_grayscale.setChecked(False)
        self.chk_edge_enhance.setChecked(False)
        self.spn_contrast.setValue(1.00)
        self.spn_brightness.setValue(0.0)
        self.spn_sharpen.setValue(0.0)
        for w in (self.chk_grayscale, self.chk_edge_enhance, self.spn_contrast, self.spn_brightness, self.spn_sharpen):
            w.blockSignals(False)
        self.reset_filters_requested.emit()
        self._emit_filter_params()

    def set_scale_value(self, value: float) -> None:
        """Synchronize Scale spinbox value without emitting spurious signals."""
        self.spn_scale.blockSignals(True)
        self.spn_scale.setValue(max(0.0001, float(value)))
        self.spn_scale.blockSignals(False)

    def set_measured_pixels_value(self, value: float) -> None:
        """Synchronize secondary measured pixels spinbox without emitting spurious signals."""
        self.spn_measured_pixels.blockSignals(True)
        self.spn_measured_pixels.setValue(max(0.0, float(value)))
        self.spn_measured_pixels.blockSignals(False)

    def set_target_active(self, active: bool, tool_label: str = "") -> None:
        """Synchronize Target button checked state and preview persistence."""
        self.btn_target.blockSignals(True)
        self.btn_target.setChecked(bool(active))
        self.btn_target.blockSignals(False)
        self.preview_widget.set_keep_visible_when_inactive(bool(active), tool_label=tool_label)

    def update_preview(self, result: MagnifierROIResult) -> None:
        """Render the latest MagnifierROIResult into the preview widget."""
        self.preview_widget.update_preview(result)

    def set_cursor_inactive(self) -> None:
        """Notify the preview widget that the mouse left the viewport."""
        self.preview_widget.set_cursor_inactive()

    def _on_magnification_combo_changed(self) -> None:
        self.magnification_changed.emit(self.current_magnification())

    def _emit_filter_params(self, *_args: object) -> None:
        self.filter_params_changed.emit(self.current_filter_params())
