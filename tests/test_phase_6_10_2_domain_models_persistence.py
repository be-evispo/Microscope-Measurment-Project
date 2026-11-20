"""Phase 6.10.2 tests: Domain Models & Backward-Compatible Persistence."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import math
from pathlib import Path

import pytest

from app.constants import MeasurementUnit
from core.geometry_overlay import (
    CircleGeometry,
    GeometryAppearance,
    GeometryDefinitionSpec,
    GeometryInputMode,
    GeometryLinePattern,
    GeometryManager,
    GeometryType,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
    ReferenceDimensionAssignment,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from database.database import DatabaseSessionManager
from database.geometry_repository import (
    GeometryRepository,
    GeometrySerializationError,
    ImageIdentityStatus,
    deserialize_geometry_object,
    serialize_geometry_data,
)
from database.repositories import ImageRecordRepository, ProjectRepository


def _create_db_with_image(tmp_path: Path) -> tuple[DatabaseSessionManager, str, ImageMetadata]:
    db_path = tmp_path / "phase_6_10_2.db"
    db = DatabaseSessionManager(db_path)
    db.create_tables()
    proj_repo = ProjectRepository(db)
    project = proj_repo.create_project("Phase 6.10.2 Project")
    img_path = tmp_path / "sample.png"
    img_path.write_bytes(b"fake-image-payload-6-10-2")
    meta = ImageMetadata(
        image_id="IMG-6-10-2",
        filename="sample.png",
        file_path=img_path,
        width=1920,
        height=1080,
        extra_attributes={"content_hash": "hash-6-10-2"},
    )
    img_repo = ImageRecordRepository(db)
    img_repo.upsert(meta, project_id=project.project_id)
    return db, meta.image_id, meta


# ---------------------------------------------------------------------------
# A. GeometryDefinitionSpec Validation
# ---------------------------------------------------------------------------


def test_definition_spec_valid_modes_units_and_parameters() -> None:
    spec_line = GeometryDefinitionSpec(
        input_mode=GeometryInputMode.NUMERIC,
        unit=MeasurementUnit.MICROMETER,
        parameters={"length": 125.5, "angle_deg": 0.0, "dx": -10.0, "dy": 5.0},
        calibration_id="CAL-1",
        calibration_version=2,
    )
    spec_line.validate_for_geometry_type(GeometryType.LINE)

    spec_circle = GeometryDefinitionSpec(
        input_mode=GeometryInputMode.HYBRID,
        unit="mm",  # type: ignore[arg-type]
        parameters={"radius": 5.0, "diameter": 10.0},
    )
    assert spec_circle.unit == MeasurementUnit.MILLIMETER
    spec_circle.validate_for_geometry_type(GeometryType.CIRCLE)

    spec_rect = GeometryDefinitionSpec(
        input_mode=GeometryInputMode.INTERACTIVE,
        unit=MeasurementUnit.CENTIMETER,
        parameters={"width": 2.5, "height": 1.25, "rotation_deg": 0.0},
    )
    spec_rect.validate_for_geometry_type(GeometryType.RECTANGLE)

    spec_point = GeometryDefinitionSpec(
        input_mode=GeometryInputMode.NUMERIC,
        unit=MeasurementUnit.PIXEL,
        parameters={},
    )
    spec_point.validate_for_geometry_type(GeometryType.POINT)


@pytest.mark.parametrize("bad_unit", [MeasurementUnit.INCH, MeasurementUnit.MIL, "um", "nm", ""])
def test_definition_spec_rejects_unsupported_units(bad_unit: MeasurementUnit | str) -> None:
    with pytest.raises(ValueError):
        GeometryDefinitionSpec(unit=bad_unit)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad_params",
    [
        {"length": 0.0},
        {"length": -1.0},
        {"radius": 0.0},
        {"diameter": -5.0},
        {"width": 0.0},
        {"height": -2.0},
        {"length": math.nan},
        {"length": math.inf},
        {"angle_deg": -math.inf},
        {"length": True},
        {"x": 10.0},
        {"start_x": 10.0},
        {"center": 10.0},
        {"origin_y": 10.0},
        {"position": 10.0},
        {"radius": 5.0, "diameter": 11.0},
    ],
)
def test_definition_spec_rejects_invalid_or_duplicate_coordinate_parameters(
    bad_params: dict[str, object],
) -> None:
    with pytest.raises(ValueError):
        GeometryDefinitionSpec(parameters=bad_params)  # type: ignore[arg-type]


def test_definition_spec_rejects_incompatible_geometry_type_parameters() -> None:
    with pytest.raises(ValueError):
        LineGeometry(
            start=Point2D(0.0, 0.0),
            end=Point2D(10.0, 0.0),
            definition_spec=GeometryDefinitionSpec(parameters={"radius": 5.0}),
        )
    with pytest.raises(ValueError):
        PointGeometry(
            position=Point2D(5.0, 5.0),
            definition_spec=GeometryDefinitionSpec(parameters={"width": 10.0}),
        )
    with pytest.raises(ValueError):
        RectangleGeometry(
            origin=Point2D(0.0, 0.0),
            width=10.0,
            height=20.0,
            definition_spec=GeometryDefinitionSpec(parameters={"length": 10.0}),
        )


# ---------------------------------------------------------------------------
# B. GeometryAppearance Validation
# ---------------------------------------------------------------------------


def test_appearance_defaults_and_valid_boundaries() -> None:
    default_app = GeometryAppearance()
    assert default_app.line_width_px == 1.6
    assert default_app.line_pattern == GeometryLinePattern.CONTINUOUS
    assert default_app.opacity == 1.0

    min_app = GeometryAppearance(
        line_width_px=0.5,
        line_pattern=GeometryLinePattern.DASHED,
        opacity=0.0,
    )
    assert min_app.line_width_px == 0.5
    assert min_app.line_pattern == GeometryLinePattern.DASHED
    assert min_app.opacity == 0.0

    max_app = GeometryAppearance(
        line_width_px=5.0,
        line_pattern="dotted",  # type: ignore[arg-type]
        opacity=1.0,
    )
    assert max_app.line_width_px == 5.0
    assert max_app.line_pattern == GeometryLinePattern.DOTTED
    assert max_app.opacity == 1.0


@pytest.mark.parametrize(
    "kwargs",
    [
        {"line_width_px": 0.49},
        {"line_width_px": 5.01},
        {"line_width_px": math.nan},
        {"line_width_px": math.inf},
        {"line_width_px": False},
        {"line_pattern": "dashdot"},
        {"opacity": -0.01},
        {"opacity": 1.01},
        {"opacity": math.nan},
        {"opacity": True},
    ],
)
def test_appearance_rejects_invalid_values(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        GeometryAppearance(**kwargs)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# C. ReferenceDimensionAssignment Validation
# ---------------------------------------------------------------------------


def test_reference_dimension_valid_and_invalid() -> None:
    ref = ReferenceDimensionAssignment(
        assigned_value=250.0,
        unit=MeasurementUnit.MICROMETER,
        reference_id="STD-NIST-250",
        reference_description="Calibration stage micrometer",
        reference_source="NIST Traceable Certificate #1234",
        reference_uncertainty=0.0,
        operator_identity="op-qa-1",
        calibration_id="CAL-9",
        calibration_version=1,
    )
    assert ref.assigned_value == 250.0
    assert ref.reference_uncertainty == 0.0

    with pytest.raises(ValueError):
        ReferenceDimensionAssignment(assigned_value=0.0, unit=MeasurementUnit.MILLIMETER)
    with pytest.raises(ValueError):
        ReferenceDimensionAssignment(assigned_value=-1.0, unit=MeasurementUnit.MILLIMETER)
    with pytest.raises(ValueError):
        ReferenceDimensionAssignment(assigned_value=math.nan, unit=MeasurementUnit.MILLIMETER)
    with pytest.raises(ValueError):
        ReferenceDimensionAssignment(assigned_value=10.0, unit=MeasurementUnit.INCH)
    with pytest.raises(ValueError):
        ReferenceDimensionAssignment(
            assigned_value=10.0,
            unit=MeasurementUnit.MILLIMETER,
            reference_uncertainty=-0.1,
        )
    with pytest.raises(ValueError):
        ReferenceDimensionAssignment(
            assigned_value=10.0,
            unit=MeasurementUnit.MILLIMETER,
            reference_uncertainty=math.inf,
        )


# ---------------------------------------------------------------------------
# D. Backward Compatibility, Axis-Aligned Rectangle & Undo/Redo
# ---------------------------------------------------------------------------


def test_existing_geometry_constructors_and_axis_aligned_rectangle_preserved() -> None:
    rect = RectangleGeometry(
        geometry_id="GEO-RECT-1",
        origin=Point2D(10.0, 20.0),
        width=40.0,
        height=30.0,
    )
    assert rect.geometry_id == "GEO-RECT-1"
    assert rect.bottom_right == Point2D(50.0, 50.0)
    assert rect.center == Point2D(30.0, 35.0)
    assert rect.definition_spec is None
    assert rect.appearance == GeometryAppearance()
    assert rect.reference_dimension is None


def test_geometry_manager_undo_redo_preserves_new_metadata_models() -> None:
    manager = GeometryManager()
    spec = GeometryDefinitionSpec(
        input_mode=GeometryInputMode.NUMERIC,
        unit=MeasurementUnit.MICROMETER,
        parameters={"length": 50.0, "angle_deg": 45.0},
    )
    appearance = GeometryAppearance(
        line_width_px=2.5,
        line_pattern=GeometryLinePattern.DASHED,
        opacity=0.75,
    )
    ref = ReferenceDimensionAssignment(
        assigned_value=50.0,
        unit=MeasurementUnit.MICROMETER,
        reference_id="REF-1",
    )
    line = LineGeometry(
        geometry_id="GEO-L1",
        start=Point2D(10.0, 10.0),
        end=Point2D(45.355, 45.355),
        definition_spec=spec,
        appearance=appearance,
        reference_dimension=ref,
    )
    manager.add_geometry(line)
    assert len(manager.list_geometries()) == 1

    assert manager.undo() is True
    assert len(manager.list_geometries()) == 0

    assert manager.redo() is True
    restored = manager.get_geometry("GEO-L1")
    assert restored is not None
    assert restored.definition_spec == spec
    assert restored.appearance == appearance
    assert restored.reference_dimension == ref


# ---------------------------------------------------------------------------
# E. Serialization, Legacy Compatibility & Repository Persistence
# ---------------------------------------------------------------------------


def test_serialization_roundtrip_with_full_metadata() -> None:
    now = datetime(2026, 11, 19, 12, 0, 0, tzinfo=timezone.utc)
    geometries = [
        PointGeometry(
            geometry_id="GEO-P",
            position=Point2D(12.5, 24.5),
            definition_spec=GeometryDefinitionSpec(
                input_mode=GeometryInputMode.NUMERIC,
                unit=MeasurementUnit.PIXEL,
                parameters={},
                created_at=now,
                updated_at=now,
            ),
            appearance=GeometryAppearance(line_width_px=3.0, line_pattern=GeometryLinePattern.DOTTED, opacity=0.8),
        ),
        LineGeometry(
            geometry_id="GEO-L",
            start=Point2D(0.0, 0.0),
            end=Point2D(100.0, 0.0),
            definition_spec=GeometryDefinitionSpec(
                input_mode=GeometryInputMode.HYBRID,
                unit=MeasurementUnit.MICROMETER,
                parameters={"length": 25.0, "angle_deg": 0.0},
                calibration_id="CAL-1",
                calibration_version=3,
                created_at=now,
                updated_at=now,
            ),
            appearance=GeometryAppearance(line_width_px=2.2, line_pattern=GeometryLinePattern.DASHED, opacity=0.65),
            reference_dimension=ReferenceDimensionAssignment(
                assigned_value=25.0,
                unit=MeasurementUnit.MICROMETER,
                reference_id="GAUGE-25",
                reference_description="25 um pitch",
                reference_source="Lab Cert",
                reference_uncertainty=0.05,
                assigned_at=now,
                operator_identity="tech-1",
                calibration_id="CAL-1",
                calibration_version=3,
            ),
        ),
        CircleGeometry(
            geometry_id="GEO-C",
            center=Point2D(50.0, 60.0),
            radius=15.0,
            definition_spec=GeometryDefinitionSpec(
                input_mode=GeometryInputMode.NUMERIC,
                unit=MeasurementUnit.MILLIMETER,
                parameters={"radius": 1.5},
                created_at=now,
                updated_at=now,
            ),
        ),
        RectangleGeometry(
            geometry_id="GEO-R",
            origin=Point2D(10.0, 20.0),
            width=80.0,
            height=40.0,
            definition_spec=GeometryDefinitionSpec(
                input_mode=GeometryInputMode.NUMERIC,
                unit=MeasurementUnit.CENTIMETER,
                parameters={"width": 4.0, "height": 2.0},
                created_at=now,
                updated_at=now,
            ),
        ),
    ]

    for geom in geometries:
        payload = serialize_geometry_data(geom)
        restored = deserialize_geometry_object(
            geometry_id=geom.geometry_id,
            geometry_type=geom.geometry_type.value,
            geometry_data=json.dumps(payload),
            snap_provenance=geom.snap_provenance,
            created_at=geom.created_at,
            updated_at=geom.updated_at,
        )
        assert restored.definition_spec == geom.definition_spec
        assert restored.appearance == geom.appearance
        assert restored.reference_dimension == geom.reference_dimension


def test_deserialize_legacy_and_partial_metadata_safely() -> None:
    legacy = deserialize_geometry_object(
        geometry_id="GEO-LEG",
        geometry_type="circle",
        geometry_data={"center": {"x": 50.0, "y": 50.0}, "radius": 20.0},
        snap_provenance={"snapped": True},
    )
    assert isinstance(legacy, CircleGeometry)
    assert legacy.definition_spec is None
    assert legacy.appearance == GeometryAppearance()
    assert legacy.reference_dimension is None
    assert legacy.snap_provenance == {"snapped": True}

    partial = deserialize_geometry_object(
        geometry_id="GEO-PART",
        geometry_type="line",
        geometry_data={
            "start": {"x": 0.0, "y": 0.0},
            "end": {"x": 10.0, "y": 0.0},
            "appearance": {"opacity": 0.4},
            "definition_spec": {"input_mode": "numeric", "unit": "µm", "parameters": {"length": 5.0}},
        },
    )
    assert partial.appearance == GeometryAppearance(
        line_width_px=1.6,
        line_pattern=GeometryLinePattern.CONTINUOUS,
        opacity=0.4,
    )
    assert partial.definition_spec is not None
    assert partial.definition_spec.parameters == {"length": 5.0}


@pytest.mark.parametrize(
    "bad_extra",
    [
        {"definition_spec": "not-a-dict"},
        {"definition_spec": {"unit": "in", "parameters": {}}},
        {"definition_spec": {"unit": "px", "parameters": {"radius": 5.0}}},  # invalid for line
        {"appearance": {"line_width_px": 10.0}},
        {"appearance": {"line_pattern": "invalid"}},
        {"appearance": {"opacity": -0.5}},
        {"reference_dimension": {"assigned_value": 10.0}},  # missing unit
        {"reference_dimension": {"assigned_value": -1.0, "unit": "mm"}},
    ],
)
def test_deserialize_malformed_metadata_raises_serialization_error(
    bad_extra: dict[str, object],
) -> None:
    payload: dict[str, object] = {
        "start": {"x": 0.0, "y": 0.0},
        "end": {"x": 10.0, "y": 0.0},
        **bad_extra,
    }
    with pytest.raises(GeometrySerializationError):
        deserialize_geometry_object(
            geometry_id="GEO-BAD",
            geometry_type="line",
            geometry_data=payload,
        )


def test_sqlite_repository_roundtrip_and_image_identity_validation(tmp_path: Path) -> None:
    db, image_id, meta = _create_db_with_image(tmp_path)
    repo = GeometryRepository(db)

    line = LineGeometry(
        geometry_id="GEO-DB-1",
        start=Point2D(100.0, 200.0),
        end=Point2D(300.0, 200.0),
        snap_provenance={"source": "endpoint"},
        definition_spec=GeometryDefinitionSpec(
            input_mode=GeometryInputMode.NUMERIC,
            unit=MeasurementUnit.MICROMETER,
            parameters={"length": 100.0, "angle_deg": 0.0},
            calibration_id="CAL-DB",
            calibration_version=1,
        ),
        appearance=GeometryAppearance(
            line_width_px=2.8,
            line_pattern=GeometryLinePattern.DASHED,
            opacity=0.85,
        ),
        reference_dimension=ReferenceDimensionAssignment(
            assigned_value=100.0,
            unit=MeasurementUnit.MICROMETER,
            reference_id="REF-DB-1",
            reference_uncertainty=0.2,
        ),
    )
    repo.save_geometry(image_id, line, image_metadata=meta)

    loaded = repo.load_for_image_verified(meta)
    assert loaded.validation.status == ImageIdentityStatus.VALID_UNCHANGED
    assert len(loaded.geometries) == 1
    restored = loaded.geometries[0]
    assert restored.snap_provenance == {"source": "endpoint"}
    assert restored.definition_spec is not None
    assert restored.definition_spec.parameters == {"length": 100.0, "angle_deg": 0.0}
    assert restored.appearance == line.appearance
    assert restored.reference_dimension is not None
    assert restored.reference_dimension.reference_id == "REF-DB-1"
