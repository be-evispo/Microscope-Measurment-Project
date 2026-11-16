"""Full-resolution annotated image renderer and exporter (Phase 9).

Renders all 16 geometric measurement overlays, dimension callout badges, and an
optional calibrated/pixel scale bar directly onto a copy of the source BGR image
using OpenCV so it operates headlessly without requiring a GUI widget.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Sequence

import cv2
import numpy as np
import numpy.typing as npt

from app.constants import MeasurementToolType
from core.calibration.calibration_profile import CalibrationProfile
from core.measurement.coordinate_transform import Point2D
from core.measurement.geometry import (
    arc_metrics_from_three_points,
    circle_from_three_points,
    parallel_line_distance,
)
from core.measurement.measurement_models import MeasurementRecord


def _hex_to_bgr(hex_color: str) -> tuple[int, int, int]:
    clean = hex_color.lstrip("#")
    if len(clean) == 6:
        try:
            r = int(clean[0:2], 16)
            g = int(clean[2:4], 16)
            b = int(clean[4:6], 16)
            return (b, g, r)
        except ValueError:
            pass
    return (255, 229, 0)


class AnnotatedImageExporter:
    """Renders measurement overlays, labels, and scale bars onto an image and exports to disk."""

    @classmethod
    def render_annotated_image(
        cls,
        image_bgr: npt.NDArray[np.uint8],
        measurements: Sequence[MeasurementRecord],
        *,
        calibration_profile: CalibrationProfile | None = None,
        decimals: int = 2,
        include_scale_bar: bool = True,
        only_visible: bool = True,
    ) -> npt.NDArray[np.uint8]:
        """Return a new BGR image with measurement overlays and optional scale bar rendered."""
        if image_bgr is None or image_bgr.size == 0:
            raise ValueError("Cannot render annotations on an empty image.")

        if image_bgr.ndim == 2:
            canvas = cv2.cvtColor(image_bgr, cv2.COLOR_GRAY2BGR)
        elif image_bgr.ndim == 3 and image_bgr.shape[2] == 4:
            canvas = cv2.cvtColor(image_bgr, cv2.COLOR_BGRA2BGR)
        else:
            canvas = image_bgr.copy()

        h, w = canvas.shape[:2]
        line_thickness = max(2, int(round(min(w, h) / 420.0)))

        for rec in measurements:
            if only_visible and not rec.visible:
                continue
            if not rec.points:
                continue
            color_bgr = _hex_to_bgr(rec.color)
            cls._draw_measurement_geometry(canvas, rec, color_bgr, line_thickness)
            label_text = rec.formatted_overlay_summary(decimals)
            anchor = cls._compute_anchor(rec.measurement_type, rec.points)
            cls._draw_badge(canvas, anchor, label_text, color_bgr)

        if include_scale_bar:
            cls._draw_scale_bar(canvas, calibration_profile)

        return canvas

    @classmethod
    def export_to_file(
        cls,
        file_path: str | Path,
        image_bgr: npt.NDArray[np.uint8],
        measurements: Sequence[MeasurementRecord],
        *,
        calibration_profile: CalibrationProfile | None = None,
        decimals: int = 2,
        include_scale_bar: bool = True,
    ) -> Path:
        """Render annotated image and save to `file_path` (Unicode-safe)."""
        dest = Path(file_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        annotated = cls.render_annotated_image(
            image_bgr,
            measurements,
            calibration_profile=calibration_profile,
            decimals=decimals,
            include_scale_bar=include_scale_bar,
        )
        ext = dest.suffix.lower() or ".png"
        ok, encoded = cv2.imencode(ext, annotated)
        if not ok:
            raise RuntimeError(f"Failed to encode annotated image as '{ext}'.")
        encoded.tofile(str(dest))
        return dest

    @classmethod
    def _draw_measurement_geometry(
        cls,
        canvas: npt.NDArray[np.uint8],
        rec: MeasurementRecord,
        color: tuple[int, int, int],
        thickness: int,
    ) -> None:
        pts = rec.points
        mtype = rec.measurement_type

        def _ipt(p: Point2D) -> tuple[int, int]:
            return (int(round(p.x)), int(round(p.y)))

        if mtype == MeasurementToolType.POINT and pts:
            x, y = _ipt(pts[0])
            cv2.line(canvas, (x - 8, y), (x + 8, y), color, thickness, cv2.LINE_AA)
            cv2.line(canvas, (x, y - 8), (x, y + 8), color, thickness, cv2.LINE_AA)
            cv2.circle(canvas, (x, y), 4, color, 1, cv2.LINE_AA)

        elif mtype == MeasurementToolType.DISTANCE and len(pts) >= 2:
            cv2.line(canvas, _ipt(pts[0]), _ipt(pts[1]), color, thickness, cv2.LINE_AA)

        elif mtype == MeasurementToolType.HORIZONTAL_DISTANCE and len(pts) >= 2:
            p0, p1 = pts[0], pts[1]
            proj = Point2D(p1.x, p0.y)
            cv2.line(canvas, _ipt(p0), _ipt(proj), color, thickness, cv2.LINE_AA)
            cv2.line(canvas, _ipt(proj), _ipt(p1), color, 1, cv2.LINE_AA)

        elif mtype == MeasurementToolType.VERTICAL_DISTANCE and len(pts) >= 2:
            p0, p1 = pts[0], pts[1]
            proj = Point2D(p0.x, p1.y)
            cv2.line(canvas, _ipt(p0), _ipt(proj), color, thickness, cv2.LINE_AA)
            cv2.line(canvas, _ipt(proj), _ipt(p1), color, 1, cv2.LINE_AA)

        elif mtype == MeasurementToolType.PARALLEL_LINE and len(pts) >= 3:
            cv2.line(canvas, _ipt(pts[0]), _ipt(pts[1]), color, thickness, cv2.LINE_AA)
            try:
                _, foot = parallel_line_distance(pts[0], pts[1], pts[2])
                cv2.line(canvas, _ipt(foot), _ipt(pts[2]), color, thickness, cv2.LINE_AA)
            except ValueError:
                pass

        elif mtype == MeasurementToolType.POLYLINE and len(pts) >= 2:
            for i in range(len(pts) - 1):
                cv2.line(canvas, _ipt(pts[i]), _ipt(pts[i + 1]), color, thickness, cv2.LINE_AA)

        elif mtype == MeasurementToolType.ANGLE and len(pts) >= 3:
            cv2.line(canvas, _ipt(pts[1]), _ipt(pts[0]), color, thickness, cv2.LINE_AA)
            cv2.line(canvas, _ipt(pts[1]), _ipt(pts[2]), color, thickness, cv2.LINE_AA)

        elif mtype == MeasurementToolType.RECTANGLE and len(pts) >= 2:
            cv2.rectangle(canvas, _ipt(pts[0]), _ipt(pts[1]), color, thickness, cv2.LINE_AA)

        elif mtype in (MeasurementToolType.CIRCLE_CENTER, MeasurementToolType.RADIUS) and len(pts) >= 2:
            r = int(round(pts[0].distance_to(pts[1])))
            cv2.circle(canvas, _ipt(pts[0]), max(1, r), color, thickness, cv2.LINE_AA)
            cv2.line(canvas, _ipt(pts[0]), _ipt(pts[1]), color, max(1, thickness - 1), cv2.LINE_AA)

        elif mtype == MeasurementToolType.DIAMETER and len(pts) >= 2:
            cx = (pts[0].x + pts[1].x) * 0.5
            cy = (pts[0].y + pts[1].y) * 0.5
            r = int(round(pts[0].distance_to(pts[1]) * 0.5))
            cv2.circle(canvas, (int(round(cx)), int(round(cy))), max(1, r), color, thickness, cv2.LINE_AA)
            cv2.line(canvas, _ipt(pts[0]), _ipt(pts[1]), color, thickness, cv2.LINE_AA)

        elif mtype == MeasurementToolType.CIRCLE_THREE_POINT and len(pts) >= 3:
            try:
                center, r_flt = circle_from_three_points(pts[0], pts[1], pts[2])
                cv2.circle(
                    canvas,
                    (int(round(center.x)), int(round(center.y))),
                    max(1, int(round(r_flt))),
                    color,
                    thickness,
                    cv2.LINE_AA,
                )
            except ValueError:
                cv2.line(canvas, _ipt(pts[0]), _ipt(pts[2]), color, thickness, cv2.LINE_AA)

        elif mtype == MeasurementToolType.ELLIPSE and len(pts) >= 2:
            cx = int(round((pts[0].x + pts[1].x) * 0.5))
            cy = int(round((pts[0].y + pts[1].y) * 0.5))
            ax = max(1, int(round(abs(pts[1].x - pts[0].x) * 0.5)))
            ay = max(1, int(round(abs(pts[1].y - pts[0].y) * 0.5)))
            cv2.ellipse(canvas, (cx, cy), (ax, ay), 0.0, 0.0, 360.0, color, thickness, cv2.LINE_AA)

        elif mtype in (MeasurementToolType.POLYGON, MeasurementToolType.FREEHAND_AREA) and len(pts) >= 3:
            arr = np.array([[int(round(p.x)), int(round(p.y))] for p in pts], dtype=np.int32)
            cv2.polylines(canvas, [arr], isClosed=True, color=color, thickness=thickness, lineType=cv2.LINE_AA)

        elif mtype == MeasurementToolType.ARC and len(pts) >= 3:
            try:
                am = arc_metrics_from_three_points(pts[0], pts[1], pts[2])
                cx, cy = int(round(am.center.x)), int(round(am.center.y))
                r = max(1, int(round(am.radius)))
                # Convert math CCW degrees to OpenCV clockwise image-space degrees
                start_cv = -am.start_angle_deg
                end_cv = -(am.start_angle_deg + am.span_angle_deg)
                cv2.ellipse(
                    canvas,
                    (cx, cy),
                    (r, r),
                    0.0,
                    start_cv,
                    end_cv,
                    color,
                    thickness,
                    cv2.LINE_AA,
                )
            except ValueError:
                cv2.line(canvas, _ipt(pts[0]), _ipt(pts[2]), color, thickness, cv2.LINE_AA)

        for p in pts[:: max(1, len(pts) // 12)]:
            cv2.circle(canvas, _ipt(p), 3, color, -1, cv2.LINE_AA)

    @staticmethod
    def _compute_anchor(mtype: MeasurementToolType, pts: list[Point2D]) -> tuple[int, int]:
        if not pts:
            return (20, 20)
        if mtype == MeasurementToolType.ANGLE and len(pts) >= 2:
            return (int(round(pts[1].x)) + 10, int(round(pts[1].y)) - 10)
        avg_x = sum(p.x for p in pts) / len(pts)
        avg_y = sum(p.y for p in pts) / len(pts)
        return (int(round(avg_x)) + 8, int(round(avg_y)) - 8)

    @staticmethod
    def _draw_badge(
        canvas: npt.NDArray[np.uint8],
        anchor: tuple[int, int],
        text: str,
        color: tuple[int, int, int],
    ) -> None:
        # Replace Unicode superscripts/symbols not in Hershey Simplex with clean ASCII equivalents
        safe_text = (
            text.replace("²", "^2")
            .replace("°", " deg")
            .replace("µm", "um")
            .replace("×", "x")
            .replace("Ø", "D=")
        )
        font = cv2.FONT_HERSHEY_SIMPLEX
        scale = 0.46
        thick = 1
        (tw, th), baseline = cv2.getTextSize(safe_text, font, scale, thick)
        h, w = canvas.shape[:2]
        x = max(6, min(w - tw - 14, anchor[0]))
        y = max(th + 10, min(h - 10, anchor[1]))

        bg_tl = (x - 5, y - th - 5)
        bg_br = (x + tw + 5, y + baseline + 3)
        cv2.rectangle(canvas, bg_tl, bg_br, (22, 25, 30), -1)
        cv2.rectangle(canvas, bg_tl, bg_br, color, 1)
        cv2.putText(canvas, safe_text, (x, y), font, scale, (245, 248, 252), thick, cv2.LINE_AA)

    @staticmethod
    def _draw_scale_bar(
        canvas: npt.NDArray[np.uint8],
        profile: CalibrationProfile | None,
    ) -> None:
        h, w = canvas.shape[:2]
        bar_px = max(60, min(240, int(round(w * 0.15))))
        if profile is not None:
            phys_len = profile.pixels_to_physical(float(bar_px))
            unit_str = profile.unit.value.replace("µm", "um")
            label = f"{phys_len:.2f} {unit_str} ({bar_px} px)"
        else:
            label = f"{bar_px} px (Uncalibrated)"

        margin_x = 24
        margin_y = 24
        x1 = w - margin_x
        x0 = max(margin_x, x1 - bar_px)
        y = h - margin_y

        cv2.rectangle(canvas, (x0 - 12, y - 30), (x1 + 12, y + 12), (20, 23, 28), -1)
        cv2.rectangle(canvas, (x0 - 12, y - 30), (x1 + 12, y + 12), (90, 100, 115), 1)
        cv2.line(canvas, (x0, y), (x1, y), (255, 255, 255), 3, cv2.LINE_AA)
        cv2.line(canvas, (x0, y - 5), (x0, y + 5), (255, 255, 255), 2, cv2.LINE_AA)
        cv2.line(canvas, (x1, y - 5), (x1, y + 5), (255, 255, 255), 2, cv2.LINE_AA)
        cv2.putText(
            canvas,
            label,
            (x0 - 4, y - 10),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.44,
            (235, 242, 250),
            1,
            cv2.LINE_AA,
        )
