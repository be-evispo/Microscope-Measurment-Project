"""Stateless QPainter renderer for non-destructive Geometry Overlays.

Converts source-image geometry coordinates through ``CoordinateTransform``
without modifying domain models, manager state, calibration, or persistence.
"""

from __future__ import annotations

from enum import Enum
import math
from typing import Sequence

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen

from core.geometry_overlay.geometry_models import (
    CircleGeometry,
    DimensionStatus,
    GeometryAppearance,
    GeometryDimension,
    GeometryDimensionType,
    GeometryLinePattern,
    GeometryObject,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
)
from core.measurement.coordinate_transform import CoordinateTransform, Point2D


class GeometryToolMode(str, Enum):
    """Interactive tool modes for the Geometry Overlay System."""

    NONE = "none"
    SELECT = "select"
    POINT = "point"
    LINE = "line"
    CIRCLE = "circle"
    RECTANGLE = "rectangle"


class GeometryOverlayRenderer:
    """Stateless renderer for Point, Line, Circle, and Rectangle geometry overlays."""

    HANDLE_SIZE_PX: float = 7.0
    POINT_RADIUS_PX: float = 4.0
    POINT_CROSSHAIR_PX: float = 7.0
    DEFAULT_PREVIEW_WIDTH_PX: float = 1.6
    DEFAULT_PREVIEW_OPACITY: float = 0.9

    @staticmethod
    def _qt_pen_style_for_pattern(pattern: GeometryLinePattern) -> Qt.PenStyle:
        if pattern == GeometryLinePattern.DASHED:
            return Qt.PenStyle.DashLine
        if pattern == GeometryLinePattern.DOTTED:
            return Qt.PenStyle.DotLine
        return Qt.PenStyle.SolidLine

    @classmethod
    def _resolve_appearance(cls, geom: GeometryObject) -> GeometryAppearance:
        app = getattr(geom, "appearance", None)
        if isinstance(app, GeometryAppearance):
            return app
        return GeometryAppearance()

    @classmethod
    def render(
        cls,
        painter: QPainter,
        *,
        geometries: Sequence[GeometryObject],
        selected_ids: set[str] | frozenset[str],
        dimensions: Sequence[GeometryDimension],
        transform: CoordinateTransform,
        decimal_places: int = 2,
        suppressed_intrinsic_keys: set[tuple[str, GeometryDimensionType]]
        | frozenset[tuple[str, GeometryDimensionType]] = frozenset(),
    ) -> None:
        """Paint all visible geometry overlays and precomputed dimension annotations."""
        if not geometries:
            return

        dims_by_geom: dict[str, list[GeometryDimension]] = {}
        for dim in dimensions:
            for gid in dim.source_geometry_ids:
                dims_by_geom.setdefault(gid, []).append(dim)

        painter.save()
        for geom in geometries:
            if not geom.visible:
                continue
            is_selected = geom.geometry_id in selected_ids
            base_color = QColor(geom.color)
            if not base_color.isValid():
                base_color = QColor("#38BDF8")

            appearance = cls._resolve_appearance(geom)
            pen_width = float(appearance.line_width_px)
            if is_selected:
                pen_width = max(pen_width + 0.8, 2.4)

            pen_style = cls._qt_pen_style_for_pattern(appearance.line_pattern)
            pen = QPen(base_color, pen_width, pen_style)
            if appearance.line_pattern == GeometryLinePattern.DOTTED:
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            # GeometryOverlayRenderer transforms coordinates explicitly into logical
            # viewport pixels, so non-cosmetic pen widths are already zoom-invariant.
            pen.setCosmetic(False)

            # Isolate geometry opacity per-object so it never leaks into annotations
            # or accumulates across repeated paint operations.
            painter.save()
            painter.setOpacity(painter.opacity() * float(appearance.opacity))

            if is_selected:
                # Subtle white outer halo for crisp contrast against dark/bright specimens
                halo_pen = QPen(QColor(255, 255, 255, 170), pen_width + 1.8, pen_style)
                if appearance.line_pattern == GeometryLinePattern.DOTTED:
                    halo_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                halo_pen.setCosmetic(False)
                cls._draw_shape(painter, geom, transform, halo_pen)

            cls._draw_shape(painter, geom, transform, pen)

            if is_selected:
                cls._draw_selection_handles(painter, geom, transform, base_color)

            painter.restore()

            label_text = cls._format_annotation_text(
                geom,
                dims_by_geom.get(geom.geometry_id, ()),
                decimal_places=decimal_places,
                suppressed_intrinsic_keys=suppressed_intrinsic_keys,
            )
            if label_text:
                anchor = cls._label_anchor_viewport(geom, transform)
                cls._draw_annotation_badge(painter, anchor, label_text, base_color, is_selected)

        painter.restore()

    @classmethod
    def _draw_shape(
        cls,
        painter: QPainter,
        geom: GeometryObject,
        transform: CoordinateTransform,
        pen: QPen,
    ) -> None:
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        if isinstance(geom, PointGeometry):
            vp = transform.image_to_viewport(geom.position.x, geom.position.y)
            cx, cy = vp.x, vp.y
            r = cls.POINT_RADIUS_PX
            ch = cls.POINT_CROSSHAIR_PX
            painter.drawLine(QPointF(cx - ch, cy), QPointF(cx + ch, cy))
            painter.drawLine(QPointF(cx, cy - ch), QPointF(cx, cy + ch))
            painter.drawEllipse(QPointF(cx, cy), r, r)

        elif isinstance(geom, LineGeometry):
            p1 = transform.image_to_viewport(geom.start.x, geom.start.y)
            p2 = transform.image_to_viewport(geom.end.x, geom.end.y)
            painter.drawLine(QPointF(p1.x, p1.y), QPointF(p2.x, p2.y))

        elif isinstance(geom, CircleGeometry):
            c_vp = transform.image_to_viewport(geom.center.x, geom.center.y)
            r_vp = transform.image_distance_to_viewport(geom.radius)
            painter.drawEllipse(QPointF(c_vp.x, c_vp.y), r_vp, r_vp)
            # Small center tick
            painter.drawLine(QPointF(c_vp.x - 4.0, c_vp.y), QPointF(c_vp.x + 4.0, c_vp.y))
            painter.drawLine(QPointF(c_vp.x, c_vp.y - 4.0), QPointF(c_vp.x, c_vp.y + 4.0))

        elif isinstance(geom, RectangleGeometry):
            tl = transform.image_to_viewport(geom.origin.x, geom.origin.y)
            w_vp = transform.image_distance_to_viewport(geom.width)
            h_vp = transform.image_distance_to_viewport(geom.height)
            painter.drawRect(QRectF(tl.x, tl.y, w_vp, h_vp))

    @classmethod
    def _draw_selection_handles(
        cls,
        painter: QPainter,
        geom: GeometryObject,
        transform: CoordinateTransform,
        color: QColor,
    ) -> None:
        handles_img: list[Point2D] = []
        if isinstance(geom, PointGeometry):
            handles_img = [geom.position]
        elif isinstance(geom, LineGeometry):
            handles_img = [geom.start, geom.end]
        elif isinstance(geom, CircleGeometry):
            handles_img = [geom.center, Point2D(geom.center.x + geom.radius, geom.center.y)]
        elif isinstance(geom, RectangleGeometry):
            x0, y0 = geom.origin.x, geom.origin.y
            x1, y1 = x0 + geom.width, y0 + geom.height
            handles_img = [
                Point2D(x0, y0),
                Point2D(x1, y0),
                Point2D(x1, y1),
                Point2D(x0, y1),
            ]

        half = cls.HANDLE_SIZE_PX * 0.5
        painter.setPen(QPen(QColor("#111418"), 1.2))
        painter.setBrush(QBrush(QColor("#FFFFFF") if not geom.locked else color.lighter(130)))
        for pt in handles_img:
            vp = transform.image_to_viewport(pt.x, pt.y)
            painter.drawRect(QRectF(vp.x - half, vp.y - half, cls.HANDLE_SIZE_PX, cls.HANDLE_SIZE_PX))

    @staticmethod
    def _format_dimension_value(dim: GeometryDimension, decimal_places: int) -> str | None:
        if dim.status == DimensionStatus.DEGENERATE:
            return None
        if dim.physical_value is not None:
            return f"{dim.physical_value:.{decimal_places}f} {dim.unit}"
        if dim.pixel_value is None:
            return None
        if dim.status == DimensionStatus.ANISOTROPIC_AMBIGUOUS:
            return f"{dim.pixel_value:.{decimal_places}f} px (anisotropic)"
        return f"{dim.pixel_value:.{decimal_places}f} px (uncalibrated)"

    @classmethod
    def _format_annotation_text(
        cls,
        geom: GeometryObject,
        dims: Sequence[GeometryDimension],
        *,
        decimal_places: int,
        suppressed_intrinsic_keys: set[tuple[str, GeometryDimensionType]]
        | frozenset[tuple[str, GeometryDimensionType]] = frozenset(),
    ) -> str:
        parts: list[str] = []
        if geom.label:
            parts.append(geom.label)

        # Pick concise primary dimension(s) already supplied by GeometryController
        if isinstance(geom, LineGeometry):
            if (geom.geometry_id, GeometryDimensionType.LINE_LENGTH) not in suppressed_intrinsic_keys:
                for d in dims:
                    if d.dimension_type == GeometryDimensionType.LINE_LENGTH and d.definition_id is None:
                        val = cls._format_dimension_value(d, decimal_places)
                        if val:
                            parts.append(val)
                        break
        elif isinstance(geom, CircleGeometry):
            if (geom.geometry_id, GeometryDimensionType.CIRCLE_DIAMETER) not in suppressed_intrinsic_keys:
                for d in dims:
                    if d.dimension_type == GeometryDimensionType.CIRCLE_DIAMETER and d.definition_id is None:
                        val = cls._format_dimension_value(d, decimal_places)
                        if val:
                            parts.append(f"Ø {val}")
                        break
        elif isinstance(geom, RectangleGeometry):
            sup_w = (geom.geometry_id, GeometryDimensionType.RECTANGLE_WIDTH) in suppressed_intrinsic_keys
            sup_h = (geom.geometry_id, GeometryDimensionType.RECTANGLE_HEIGHT) in suppressed_intrinsic_keys
            if not (sup_w and sup_h):
                w_str = h_str = None
                for d in dims:
                    if d.dimension_id and d.definition_id is None:
                        if d.dimension_type == GeometryDimensionType.RECTANGLE_WIDTH and not sup_w:
                            w_str = cls._format_dimension_value(d, decimal_places)
                        elif d.dimension_type == GeometryDimensionType.RECTANGLE_HEIGHT and not sup_h:
                            h_str = cls._format_dimension_value(d, decimal_places)
                if w_str and h_str:
                    parts.append(f"{w_str} × {h_str}")
                elif w_str:
                    parts.append(f"W {w_str}")
                elif h_str:
                    parts.append(f"H {h_str}")

        if geom.locked:
            parts.append("[LOCKED]")
        return " | ".join(parts)

    @staticmethod
    def _label_anchor_viewport(geom: GeometryObject, transform: CoordinateTransform) -> Point2D:
        if isinstance(geom, PointGeometry):
            vp = transform.image_to_viewport(geom.position.x, geom.position.y)
            return Point2D(vp.x + 10.0, vp.y - 10.0)
        if isinstance(geom, LineGeometry):
            mx = 0.5 * (geom.start.x + geom.end.x)
            my = 0.5 * (geom.start.y + geom.end.y)
            vp = transform.image_to_viewport(mx, my)
            return Point2D(vp.x + 10.0, vp.y - 10.0)
        if isinstance(geom, CircleGeometry):
            vp = transform.image_to_viewport(geom.center.x, geom.center.y - geom.radius)
            return Point2D(vp.x + 10.0, vp.y - 8.0)
        if isinstance(geom, RectangleGeometry):
            vp = transform.image_to_viewport(geom.origin.x, geom.origin.y)
            return Point2D(vp.x, vp.y - 6.0)
        return Point2D(20.0, 20.0)

    @staticmethod
    def _draw_annotation_badge(
        painter: QPainter,
        anchor_vp: Point2D,
        text: str,
        color: QColor,
        is_selected: bool,
    ) -> None:
        font = QFont("Segoe UI", 8, QFont.Weight.DemiBold if is_selected else QFont.Weight.Normal)
        painter.setFont(font)
        fm = painter.fontMetrics()
        w = fm.horizontalAdvance(text) + 12
        h = fm.height() + 6
        rect = QRectF(anchor_vp.x, anchor_vp.y - h, float(w), float(h))

        painter.fillRect(rect, QColor(20, 23, 28, 215))
        painter.setPen(QPen(color, 1.4 if is_selected else 1.0))
        painter.drawRect(rect)

        painter.setPen(QColor("#FFFFFF") if is_selected else color)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    @classmethod
    def render_preview(
        cls,
        painter: QPainter,
        *,
        tool_mode: GeometryToolMode,
        draft_points: Sequence[Point2D],
        cursor_img_pt: Point2D | None,
        transform: CoordinateTransform,
        color: str = "#38BDF8",
        appearance: GeometryAppearance | None = None,
    ) -> None:
        """Render a temporary dashed preview during interactive geometry drawing."""
        if not draft_points or cursor_img_pt is None:
            return

        p0 = draft_points[0]
        p1 = cursor_img_pt
        preview_color = QColor(color)
        if not preview_color.isValid():
            preview_color = QColor("#38BDF8")

        painter.save()
        if appearance is not None:
            width = float(appearance.line_width_px)
            style = cls._qt_pen_style_for_pattern(appearance.line_pattern)
            if style == Qt.PenStyle.SolidLine:
                # Keep preview visually distinguishable from committed solid geometry
                style = Qt.PenStyle.DashLine
            opacity = float(appearance.opacity)
        else:
            width = cls.DEFAULT_PREVIEW_WIDTH_PX
            style = Qt.PenStyle.DashLine
            opacity = cls.DEFAULT_PREVIEW_OPACITY

        painter.setOpacity(painter.opacity() * opacity)
        pen = QPen(preview_color, width, style)
        if style == Qt.PenStyle.DotLine:
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setCosmetic(False)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        if tool_mode == GeometryToolMode.LINE:
            vp0 = transform.image_to_viewport(p0.x, p0.y)
            vp1 = transform.image_to_viewport(p1.x, p1.y)
            painter.drawLine(QPointF(vp0.x, vp0.y), QPointF(vp1.x, vp1.y))

        elif tool_mode == GeometryToolMode.CIRCLE:
            c_vp = transform.image_to_viewport(p0.x, p0.y)
            r_img = math.hypot(p1.x - p0.x, p1.y - p0.y)
            r_vp = transform.image_distance_to_viewport(r_img)
            painter.drawEllipse(QPointF(c_vp.x, c_vp.y), r_vp, r_vp)
            vp1 = transform.image_to_viewport(p1.x, p1.y)
            painter.drawLine(QPointF(c_vp.x, c_vp.y), QPointF(vp1.x, vp1.y))

        elif tool_mode == GeometryToolMode.RECTANGLE:
            left = min(p0.x, p1.x)
            top = min(p0.y, p1.y)
            w_img = abs(p1.x - p0.x)
            h_img = abs(p1.y - p0.y)
            tl_vp = transform.image_to_viewport(left, top)
            w_vp = transform.image_distance_to_viewport(w_img)
            h_vp = transform.image_distance_to_viewport(h_img)
            painter.drawRect(QRectF(tl_vp.x, tl_vp.y, w_vp, h_vp))

        painter.restore()

    @classmethod
    def render_numeric_preview(
        cls,
        painter: QPainter,
        geometry: GeometryObject,
        transform: CoordinateTransform,
    ) -> None:
        """Render an uncommitted numeric construction preview (Point/Line/Circle/Rectangle).

        Respects ``GeometryAppearance`` and ``geometry.color`` in zoom-invariant
        logical viewport pixels while keeping uncommitted previews visually
        distinguishable from committed solid overlays.
        """
        if not getattr(geometry, "visible", True):
            return

        preview_color = QColor(geometry.color)
        if not preview_color.isValid():
            preview_color = QColor("#38BDF8")

        appearance = cls._resolve_appearance(geometry)
        width = float(appearance.line_width_px)
        style = cls._qt_pen_style_for_pattern(appearance.line_pattern)
        if style == Qt.PenStyle.SolidLine:
            # Keep uncommitted numeric preview visually distinguishable from committed solid geometry
            style = Qt.PenStyle.DashLine

        painter.save()
        painter.setOpacity(painter.opacity() * float(appearance.opacity) * cls.DEFAULT_PREVIEW_OPACITY)
        pen = QPen(preview_color, width, style)
        if style == Qt.PenStyle.DotLine:
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setCosmetic(False)
        cls._draw_shape(painter, geometry, transform, pen)
        painter.restore()
