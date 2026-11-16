"""Candidate Review & Confirmation Dialog for Phase 6 Automatic Detection."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.constants import MeasurementToolType
from core.detection.circle_detection import DetectedCircle
from core.detection.contour_detection import DetectedContour
from core.detection.line_detection import DetectedLine
from core.detection.object_detection import DetectedObject


class DetectionCandidateReviewDialog(QDialog):
    """Allows the user to inspect, toggle, and confirm detected geometric candidates (Section 11)."""

    COLUMNS: tuple[str, ...] = (
        "Confirm",
        "Candidate ID",
        "Category",
        "Primary Metric (px)",
        "Geometry / Location",
        "Target Tool",
    )

    def __init__(
        self,
        *,
        circles: list[DetectedCircle],
        lines: list[DetectedLine],
        contours: list[DetectedContour],
        objects: list[DetectedObject],
        on_selection_changed: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.circles = circles
        self.lines = lines
        self.contours = contours
        self.objects = objects
        self.on_selection_changed = on_selection_changed
        self._items_index: list[object] = []

        self.setWindowTitle("Review & Confirm Detected Features")
        self.setMinimumSize(740, 420)

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        header_lbl = QLabel(
            "<b>Review Automatic Detection Candidates</b> — Uncheck false positives before converting "
            "detected features into editable measurements."
        )
        header_lbl.setWordWrap(True)
        layout.addWidget(header_lbl)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(list(self.COLUMNS))
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self.table)

        opts_row = QHBoxLayout()
        opts_row.addWidget(QLabel("Convert Contours As:"))
        self.cmb_contour_target = QComboBox()
        self.cmb_contour_target.addItem("Polygon Area", MeasurementToolType.POLYGON.value)
        self.cmb_contour_target.addItem("Bounding Rectangle", MeasurementToolType.RECTANGLE.value)
        opts_row.addWidget(self.cmb_contour_target)

        opts_row.addSpacing(12)
        opts_row.addWidget(QLabel("Convert Counted Objects As:"))
        self.cmb_object_target = QComboBox()
        self.cmb_object_target.addItem("Bounding Rectangle", MeasurementToolType.RECTANGLE.value)
        self.cmb_object_target.addItem("Centroid Point (X, Y)", MeasurementToolType.POINT.value)
        opts_row.addWidget(self.cmb_object_target)
        opts_row.addStretch(1)
        layout.addLayout(opts_row)

        btn_row = QHBoxLayout()
        self.btn_select_all = QPushButton("Select All")
        self.btn_select_all.clicked.connect(lambda: self._set_all_checked(True))
        self.btn_deselect_all = QPushButton("Deselect All")
        self.btn_deselect_all.clicked.connect(lambda: self._set_all_checked(False))
        btn_row.addWidget(self.btn_select_all)
        btn_row.addWidget(self.btn_deselect_all)
        btn_row.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText("Confirm Selected → Measurements")
            ok_btn.setObjectName("primaryActionButton")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        btn_row.addWidget(buttons)
        layout.addLayout(btn_row)

        self._populate()

    def contour_target_tool(self) -> MeasurementToolType:
        return MeasurementToolType(str(self.cmb_contour_target.currentData()))

    def object_target_tool(self) -> MeasurementToolType:
        return MeasurementToolType(str(self.cmb_object_target.currentData()))

    def _populate(self) -> None:
        self.table.blockSignals(True)
        self._items_index.clear()
        rows: list[tuple[object, str, str, str, str, str]] = []

        for cir in self.circles:
            rows.append(
                (
                    cir,
                    cir.candidate_id,
                    "Hough Circle",
                    f"Ø {cir.diameter:.2f} px (R={cir.radius:.2f} px)",
                    f"Center ({cir.center.x:.1f}, {cir.center.y:.1f})",
                    "Circle (Center-Radius)",
                )
            )
        for lin in self.lines:
            rows.append(
                (
                    lin,
                    lin.candidate_id,
                    "Hough Line",
                    f"{lin.length_px:.2f} px ({lin.angle_deg:+.1f}°)",
                    f"({lin.p1.x:.1f}, {lin.p1.y:.1f}) → ({lin.p2.x:.1f}, {lin.p2.y:.1f})",
                    "Distance",
                )
            )
        for cnt in self.contours:
            x, y, w, h = cnt.bounding_rect
            rows.append(
                (
                    cnt,
                    cnt.candidate_id,
                    "Contour",
                    f"Area {cnt.area_px:.1f} px² (Perim {cnt.perimeter_px:.1f} px)",
                    f"BBox ({x}, {y}, {w}×{h}) | {len(cnt.points)} pts",
                    "Polygon / Rectangle",
                )
            )
        for obj in self.objects:
            x, y, w, h = obj.bounding_rect
            rows.append(
                (
                    obj,
                    obj.candidate_id,
                    f"Object #{obj.index}",
                    f"Area {obj.area_px:.1f} px² (AR={obj.aspect_ratio:.2f})",
                    f"Centroid ({obj.centroid.x:.1f}, {obj.centroid.y:.1f}) | {w}×{h} px",
                    "Rectangle / Point",
                )
            )

        self.table.setRowCount(len(rows))
        for r_idx, (candidate, cid, cat, metric, geom, target) in enumerate(rows):
            self._items_index.append(candidate)
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            chk.setCheckState(
                Qt.CheckState.Checked
                if bool(getattr(candidate, "selected", True))
                else Qt.CheckState.Unchecked
            )
            self.table.setItem(r_idx, 0, chk)
            self.table.setItem(r_idx, 1, QTableWidgetItem(cid))
            self.table.setItem(r_idx, 2, QTableWidgetItem(cat))
            self.table.setItem(r_idx, 3, QTableWidgetItem(metric))
            self.table.setItem(r_idx, 4, QTableWidgetItem(geom))
            self.table.setItem(r_idx, 5, QTableWidgetItem(target))

        self.table.blockSignals(False)

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if item.column() != 0:
            return
        row = item.row()
        if 0 <= row < len(self._items_index):
            cand = self._items_index[row]
            setattr(cand, "selected", item.checkState() == Qt.CheckState.Checked)
            if self.on_selection_changed is not None:
                self.on_selection_changed()

    def _set_all_checked(self, checked: bool) -> None:
        self.table.blockSignals(True)
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for r_idx, cand in enumerate(self._items_index):
            setattr(cand, "selected", checked)
            chk_item = self.table.item(r_idx, 0)
            if chk_item is not None:
                chk_item.setCheckState(state)
        self.table.blockSignals(False)
        if self.on_selection_changed is not None:
            self.on_selection_changed()
