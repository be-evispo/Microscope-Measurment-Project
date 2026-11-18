"""Persistence, serialization, and image-identity tests for Geometry Overlays (Phase 3)."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.geometry_overlay import (
    CircleGeometry,
    GeometryType,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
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


# ---------------------------------------------------------------------------
# A. Serialization
# ---------------------------------------------------------------------------


def test_serialization_all_types_precision_and_metadata() -> None:
    snap = {"snapped": True, "confidence": 0.94123456789}
    geometries = [
        PointGeometry(
            geometry_id="GEO-P1",
            position=Point2D(120.123456789, 240.987654321),
            label="Via Center",
            color="#FF5500",
            visible=True,
            locked=False,
            snap_provenance=snap,
        ),
        LineGeometry(
            geometry_id="GEO-L1",
            start=Point2D(100.111111, 150.222222),
            end=Point2D(300.333333, 250.444444),
            label="Trace Width",
            color="#00E5FF",
            visible=False,
            locked=True,
        ),
        CircleGeometry(
            geometry_id="GEO-C1",
            center=Point2D(200.5, 200.25),
            radius=50.875,
            label="Pad",
        ),
        RectangleGeometry(
            geometry_id="GEO-R1",
            origin=Point2D(10.5, 20.75),
            width=200.125,
            height=120.625,
            label="Die",
        ),
    ]

    for g in geometries:
        payload = serialize_geometry_data(g)
        restored = deserialize_geometry_object(
            geometry_id=g.geometry_id,
            geometry_type=g.geometry_type.value,
            geometry_data=payload,
            label=g.label,
            color=g.color,
            visible=g.visible,
            locked=g.locked,
            snap_provenance=g.snap_provenance,
            created_at=g.created_at,
            updated_at=g.updated_at,
        )
        assert type(restored) is type(g)
        assert restored.geometry_id == g.geometry_id
        assert restored.label == g.label
        assert restored.color == g.color
        assert restored.visible == g.visible
        assert restored.locked == g.locked
        assert restored.snap_provenance == g.snap_provenance
        assert serialize_geometry_data(restored) == payload


def test_serialization_rejects_invalid_types_and_malformed_data() -> None:
    with pytest.raises(GeometrySerializationError):
        deserialize_geometry_object(
            geometry_id="BAD-1",
            geometry_type="spline",
            geometry_data={"x": 1.0, "y": 2.0},
        )

    with pytest.raises(GeometrySerializationError):
        deserialize_geometry_object(
            geometry_id="BAD-2",
            geometry_type="point",
            geometry_data="{not-json",
        )

    with pytest.raises(GeometrySerializationError):
        deserialize_geometry_object(
            geometry_id="BAD-3",
            geometry_type="line",
            geometry_data={"start": {"x": 0.0, "y": 0.0}},  # missing 'end'
        )

    with pytest.raises(GeometrySerializationError):
        deserialize_geometry_object(
            geometry_id="BAD-4",
            geometry_type="circle",
            geometry_data={"center": {"x": 0.0, "y": 0.0}, "radius": -5.0},
        )


# ---------------------------------------------------------------------------
# B. Repository CRUD, Filtering, Duplicates, Rollback
# ---------------------------------------------------------------------------


def test_repository_crud_filtering_duplicates_and_rollback(tmp_path: Path) -> None:
    db = DatabaseSessionManager(tmp_path / "geom_repo.db")
    proj_repo = ProjectRepository(db)
    img_repo = ImageRecordRepository(db)
    geom_repo = GeometryRepository(db)

    proj = proj_repo.create_project("Wafer Inspection")
    img = ImageMetadata(
        image_id="IMG-001",
        filename="wafer_a.png",
        width=1920,
        height=1080,
        file_path=tmp_path / "wafer_a.png",
        extra_attributes={"content_hash": "hash-abc-123"},
    )
    img_repo.upsert(img, project_id=proj.project_id)

    # Empty collection
    assert geom_repo.list_by_image("IMG-001") == []

    p1 = PointGeometry(geometry_id="GEO-P1", position=Point2D(12.5, 34.5), label="P1")
    l1 = LineGeometry(geometry_id="GEO-L1", start=Point2D(0.0, 0.0), end=Point2D(10.0, 20.0), label="L1")
    c1 = CircleGeometry(geometry_id="GEO-C1", center=Point2D(50.0, 60.0), radius=15.0, label="C1")

    # Transactional batch save
    geom_repo.save_many("IMG-001", [p1, l1, c1], image_metadata=img)

    # Duplicate ID rejected
    with pytest.raises(ValueError):
        geom_repo.save_geometry("IMG-001", PointGeometry(geometry_id="GEO-P1", position=Point2D(1.0, 1.0)))

    # Transaction rollback on batch containing duplicate
    r_new = RectangleGeometry(geometry_id="GEO-RNEW", origin=Point2D(1.0, 2.0), width=5.0, height=6.0)
    with pytest.raises(ValueError):
        geom_repo.save_many("IMG-001", [r_new, PointGeometry(geometry_id="GEO-P1", position=Point2D(0.0, 0.0))])
    assert geom_repo.get_by_geometry_id("IMG-001", "GEO-RNEW") is None

    # Deterministic ordering & type filtering
    all_geoms = geom_repo.list_by_image("IMG-001")
    assert [g.geometry_id for g in all_geoms] == ["GEO-P1", "GEO-L1", "GEO-C1"]
    lines_only = geom_repo.list_by_image("IMG-001", geometry_type=GeometryType.LINE)
    assert [g.geometry_id for g in lines_only] == ["GEO-L1"]

    # Update full geometry & targeted fields
    l1_edited = LineGeometry(
        geometry_id="GEO-L1",
        start=Point2D(1.5, 2.5),
        end=Point2D(11.5, 22.5),
        label="L1-Updated",
        color="#10B981",
        visible=False,
        locked=True,
    )
    geom_repo.update_geometry("IMG-001", l1_edited)
    fetched_l1 = geom_repo.get_by_geometry_id("IMG-001", "GEO-L1")
    assert isinstance(fetched_l1, LineGeometry)
    assert fetched_l1.start == Point2D(1.5, 2.5)
    assert fetched_l1.label == "L1-Updated"
    assert fetched_l1.visible is False
    assert fetched_l1.locked is True

    geom_repo.update_fields("IMG-001", "GEO-P1", label="P1-Renamed", is_locked=True)
    fetched_p1 = geom_repo.get_by_geometry_id("IMG-001", "GEO-P1")
    assert fetched_p1 is not None
    assert fetched_p1.label == "P1-Renamed"
    assert fetched_p1.locked is True

    # Delete single & delete all
    assert geom_repo.delete_geometry("IMG-001", "GEO-P1") is True
    assert geom_repo.get_by_geometry_id("IMG-001", "GEO-P1") is None
    assert geom_repo.delete_all_for_image("IMG-001") == 2
    assert geom_repo.list_by_image("IMG-001") == []
    db.close()


# ---------------------------------------------------------------------------
# C. Image Association & Identity Protection
# ---------------------------------------------------------------------------


def test_image_isolation_and_identity_validation(tmp_path: Path) -> None:
    db = DatabaseSessionManager(tmp_path / "geom_identity.db")
    proj_repo = ProjectRepository(db)
    img_repo = ImageRecordRepository(db)
    geom_repo = GeometryRepository(db)

    proj = proj_repo.create_project("Multi-Image Project")
    img_a = ImageMetadata(
        image_id="IMG-A",
        filename="a.png",
        width=1280,
        height=720,
        file_path=tmp_path / "dir1" / "a.png",
        extra_attributes={"content_hash": "sha256-aaa"},
    )
    img_b = ImageMetadata(
        image_id="IMG-B",
        filename="b.png",
        width=1280,
        height=720,
        file_path=tmp_path / "dir1" / "b.png",
        extra_attributes={"content_hash": "sha256-bbb"},
    )
    img_repo.upsert(img_a, project_id=proj.project_id)
    img_repo.upsert(img_b, project_id=proj.project_id)

    geom_a = PointGeometry(geometry_id="GEO-SHARED-ID", position=Point2D(10.0, 20.0), label="On A")
    geom_b = CircleGeometry(geometry_id="GEO-SHARED-ID", center=Point2D(50.0, 50.0), radius=12.0, label="On B")
    geom_repo.save_geometry("IMG-A", geom_a, image_metadata=img_a)
    geom_repo.save_geometry("IMG-B", geom_b, image_metadata=img_b)

    # Independent collections per image
    res_a = geom_repo.load_for_image_verified(img_a)
    res_b = geom_repo.load_for_image_verified(img_b)
    assert res_a.validation.status == ImageIdentityStatus.VALID_UNCHANGED
    assert len(res_a.geometries) == 1 and isinstance(res_a.geometries[0], PointGeometry)
    assert len(res_b.geometries) == 1 and isinstance(res_b.geometries[0], CircleGeometry)

    # Moved path with same ID, dimensions, and fingerprint -> VALID_MOVED_PATH
    img_a_moved = ImageMetadata(
        image_id="IMG-A",
        filename="a.png",
        width=1280,
        height=720,
        file_path=tmp_path / "dir2_moved" / "a.png",
        extra_attributes={"content_hash": "sha256-aaa"},
    )
    res_moved = geom_repo.load_for_image_verified(img_a_moved)
    assert res_moved.validation.is_valid is True
    assert res_moved.validation.status == ImageIdentityStatus.VALID_MOVED_PATH
    assert len(res_moved.geometries) == 1

    # Dimension mismatch -> refuses load, preserves stored geometry
    img_a_resized = ImageMetadata(
        image_id="IMG-A",
        filename="a.png",
        width=640,
        height=480,
        file_path=img_a.file_path,
        extra_attributes={"content_hash": "sha256-aaa"},
    )
    res_dim = geom_repo.load_for_image_verified(img_a_resized)
    assert res_dim.validation.is_valid is False
    assert res_dim.validation.status == ImageIdentityStatus.DIMENSION_MISMATCH
    assert res_dim.geometries == []
    assert len(geom_repo.list_by_image("IMG-A")) == 1  # Not deleted!

    # Fingerprint mismatch (image replaced) -> refuses load, preserves stored geometry
    img_a_replaced = ImageMetadata(
        image_id="IMG-A",
        filename="a.png",
        width=1280,
        height=720,
        file_path=img_a.file_path,
        extra_attributes={"content_hash": "sha256-different"},
    )
    res_rep = geom_repo.load_for_image_verified(img_a_replaced)
    assert res_rep.validation.is_valid is False
    assert res_rep.validation.status == ImageIdentityStatus.IMAGE_REPLACED
    assert res_rep.geometries == []
    assert len(geom_repo.list_by_image("IMG-A")) == 1

    # Unrelated / unknown image -> UNVERIFIABLE
    img_unknown = ImageMetadata(image_id="IMG-UNKNOWN", filename="u.png", width=1280, height=720)
    res_unk = geom_repo.load_for_image_verified(img_unknown)
    assert res_unk.validation.is_valid is False
    assert res_unk.validation.status == ImageIdentityStatus.UNVERIFIABLE
    db.close()


# ---------------------------------------------------------------------------
# D. Full Persistence Round Trip Across Sessions
# ---------------------------------------------------------------------------


def test_persistence_round_trip_across_sessions(tmp_path: Path) -> None:
    db_file = tmp_path / "round_trip.db"
    img = ImageMetadata(
        image_id="IMG-RT1",
        filename="sample.tif",
        width=2048,
        height=1536,
        extra_attributes={"content_hash": "rt-hash-001"},
    )
    rect = RectangleGeometry(
        geometry_id="GEO-RT-RECT",
        origin=Point2D(123.456789, 234.567891),
        width=456.789,
        height=321.123,
        label="Feature Box",
        color="#F59E0B",
        visible=True,
        locked=True,
        snap_provenance={"method": "gradient_peak", "snapped": True},
    )

    db1 = DatabaseSessionManager(db_file)
    proj = ProjectRepository(db1).create_project("RoundTrip")
    ImageRecordRepository(db1).upsert(img, project_id=proj.project_id)
    GeometryRepository(db1).save_geometry("IMG-RT1", rect, image_metadata=img)
    db1.close()

    # Reopen in a fresh DatabaseSessionManager
    db2 = DatabaseSessionManager(db_file)
    loaded_res = GeometryRepository(db2).load_for_image_verified(img)
    assert loaded_res.validation.is_valid is True
    assert len(loaded_res.geometries) == 1
    loaded = loaded_res.geometries[0]
    assert isinstance(loaded, RectangleGeometry)
    assert loaded.geometry_id == rect.geometry_id
    assert loaded.origin == rect.origin
    assert loaded.width == pytest.approx(rect.width, rel=1e-12)
    assert loaded.height == pytest.approx(rect.height, rel=1e-12)
    assert loaded.label == rect.label
    assert loaded.color == rect.color
    assert loaded.visible == rect.visible
    assert loaded.locked == rect.locked
    assert loaded.snap_provenance == rect.snap_provenance
    db2.close()
