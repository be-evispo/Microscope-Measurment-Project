"""Pure Tolerance Evaluation Engine for Dimensional QC Inspection (Section 7).

Independent of PySide6, SQLAlchemy, and geometric measurement calculations.
All comparisons are performed in canonical millimeters (mm) without arbitrary
pre-rounding, using a documented IEEE-754 boundary tolerance (`1e-12 mm`).
"""

from __future__ import annotations

from dataclasses import dataclass
import math

from app.constants import MeasurementUnit
from core.inspection.inspection_models import (
    EvaluationResult,
    from_canonical_mm,
    normalize_inspection_unit,
    to_canonical_mm,
)

# Canonical millimeter floating-point boundary epsilon (1e-12 mm = 1 femtometer)
# prevents spurious IEEE-754 representation failures like 50.0 - 0.1 != 49.9
# while remaining 9 orders of magnitude finer than optical microscopy resolution.
BOUNDARY_EPSILON_MM: float = 1e-12


@dataclass(frozen=True)
class ToleranceEvaluationOutput:
    """Structured result from evaluating an actual measurement against specification limits."""

    result: EvaluationResult
    actual_value: float
    nominal_value: float
    lower_tolerance: float
    upper_tolerance: float
    lower_limit: float
    upper_limit: float
    deviation: float
    unit: MeasurementUnit
    actual_mm: float
    lower_limit_mm: float
    upper_limit_mm: float
    deviation_mm: float
    reason: str = ""


class ToleranceEvaluator:
    """Pure dimensional tolerance evaluation service."""

    @staticmethod
    def evaluate(
        actual_value: float,
        nominal_value: float,
        lower_tolerance: float,
        upper_tolerance: float,
        unit: MeasurementUnit | str,
        *,
        actual_unit: MeasurementUnit | str | None = None,
    ) -> ToleranceEvaluationOutput:
        """Evaluate `actual_value` against `[nominal + lower_tolerance, nominal + upper_tolerance]`.

        Numerical Behavior:
        - Rejects NaN, Inf, unsupported units, and inverted tolerance ranges (`lower_limit > upper_limit`).
        - Converts all quantities to canonical millimeters (`mm`) before comparison.
        - Never applies display rounding before evaluating `PASS` / `FAIL`.
        - Boundary values (`actual == lower_limit` or `actual == upper_limit` within `1e-12 mm`)
          are accepted as `PASS`.
        """
        for label, val in (
            ("actual_value", actual_value),
            ("nominal_value", nominal_value),
            ("lower_tolerance", lower_tolerance),
            ("upper_tolerance", upper_tolerance),
        ):
            if val is None or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
                raise ValueError(f"{label} must be a finite number (got {val!r}).")

        spec_unit = normalize_inspection_unit(unit)
        meas_unit = normalize_inspection_unit(actual_unit) if actual_unit is not None else spec_unit

        nom = float(nominal_value)
        ltol = float(lower_tolerance)
        utol = float(upper_tolerance)
        lower_limit = nom + ltol
        upper_limit = nom + utol

        if lower_limit > upper_limit:
            raise ValueError(
                f"Invalid tolerance range: lower limit ({lower_limit}) exceeds upper limit ({upper_limit})."
            )

        actual_mm = to_canonical_mm(float(actual_value), meas_unit)
        nom_mm = to_canonical_mm(nom, spec_unit)
        lower_limit_mm = to_canonical_mm(lower_limit, spec_unit)
        upper_limit_mm = to_canonical_mm(upper_limit, spec_unit)

        deviation_mm = actual_mm - nom_mm
        actual_in_spec_unit = from_canonical_mm(actual_mm, spec_unit)
        deviation_in_spec_unit = actual_in_spec_unit - nom

        passed = (lower_limit_mm - BOUNDARY_EPSILON_MM) <= actual_mm <= (upper_limit_mm + BOUNDARY_EPSILON_MM)
        res = EvaluationResult.PASS if passed else EvaluationResult.FAIL

        reason = ""
        if not passed:
            if actual_mm < lower_limit_mm:
                reason = (
                    f"Below lower limit ({actual_in_spec_unit:.6g} {spec_unit.value} < "
                    f"{lower_limit:.6g} {spec_unit.value})."
                )
            else:
                reason = (
                    f"Exceeds upper limit ({actual_in_spec_unit:.6g} {spec_unit.value} > "
                    f"{upper_limit:.6g} {spec_unit.value})."
                )

        return ToleranceEvaluationOutput(
            result=res,
            actual_value=actual_in_spec_unit,
            nominal_value=nom,
            lower_tolerance=ltol,
            upper_tolerance=utol,
            lower_limit=lower_limit,
            upper_limit=upper_limit,
            deviation=deviation_in_spec_unit,
            unit=spec_unit,
            actual_mm=actual_mm,
            lower_limit_mm=lower_limit_mm,
            upper_limit_mm=upper_limit_mm,
            deviation_mm=deviation_mm,
            reason=reason,
        )
