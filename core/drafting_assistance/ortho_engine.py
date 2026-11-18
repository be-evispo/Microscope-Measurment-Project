"""Pure, Qt-free Ortho Tracking constraint engine (Phase 6.2)."""

from __future__ import annotations

from core.drafting_assistance.ortho_models import OrthoAxis, OrthoResult
from core.drafting_assistance.ortho_settings import OrthoSettings
from core.measurement.coordinate_transform import Point2D


class OrthoEngine:
    """Stateless orthogonal constraint calculator operating in source-image space."""

    @staticmethod
    def constrain(
        reference_point: Point2D | None,
        cursor_img: Point2D,
        settings: OrthoSettings,
    ) -> OrthoResult:
        """Constrain `cursor_img` horizontally or vertically relative to `reference_point`."""
        if not settings.enabled:
            return OrthoResult.inactive(
                cursor_img,
                reference_point=reference_point,
                reason="disabled",
            )
        if reference_point is None:
            return OrthoResult.inactive(
                cursor_img,
                reference_point=None,
                reason="no_reference_point",
            )

        dx = float(cursor_img.x) - float(reference_point.x)
        dy = float(cursor_img.y) - float(reference_point.y)
        if abs(dx) >= abs(dy):
            axis = OrthoAxis.HORIZONTAL
            constrained = Point2D(float(cursor_img.x), float(reference_point.y))
        else:
            axis = OrthoAxis.VERTICAL
            constrained = Point2D(float(reference_point.x), float(cursor_img.y))

        return OrthoResult(
            original_position=cursor_img,
            constrained_position=constrained,
            reference_point=reference_point,
            axis=axis,
            active=True,
            suspended_by_osnap=False,
            metadata={"dx": dx, "dy": dy},
        )
