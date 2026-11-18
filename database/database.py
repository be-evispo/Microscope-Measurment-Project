"""SQLAlchemy 2.x engine, SQLite PRAGMA setup, and transactional session manager (Phase 8)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import logging
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.constants import DEFAULT_DB_PATH
import database.inspection_models  # noqa: F401
from database.models import Base

logger = logging.getLogger(__name__)


class DatabaseSessionManager:
    """Manages SQLite connection lifecycle, foreign-key enforcement, and SQLAlchemy sessions."""

    def __init__(self, db_path: Path | str | None = None, *, initialize_schema: bool = True) -> None:
        self.db_path: Path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        db_url = f"sqlite:///{self.db_path.resolve().as_posix()}"
        self.engine: Engine = create_engine(
            db_url,
            future=True,
            connect_args={"check_same_thread": False},
        )
        event.listen(self.engine, "connect", self._enable_sqlite_foreign_keys)

        self._session_factory = sessionmaker(
            bind=self.engine,
            autocommit=False,
            autoflush=False,
            expire_on_commit=False,
            class_=Session,
        )

        if initialize_schema:
            self.create_tables()

    @staticmethod
    def _enable_sqlite_foreign_keys(dbapi_connection: Any, _connection_record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    def create_tables(self) -> None:
        """Create all registered ORM tables if they do not exist, and migrate new columns safely."""
        Base.metadata.create_all(self.engine)
        self._migrate_existing_columns()

    def _migrate_existing_columns(self) -> None:
        """Add newly introduced columns to existing SQLite tables without data loss."""
        migrations: dict[str, list[tuple[str, str]]] = {
            "measurement_records": [
                ("calibration_snapshot_json", "TEXT"),
            ],
            "calibration_profiles": [
                ("working_distance_mm", "FLOAT"),
                ("scale_x_um_per_pixel", "FLOAT"),
                ("scale_y_um_per_pixel", "FLOAT"),
                ("calibration_method", " VARCHAR(32) DEFAULT 'manual' NOT NULL"),
                ("reference_type", "VARCHAR(64) DEFAULT 'stage_micrometer' NOT NULL"),
                ("reference_dimensions_json", "TEXT DEFAULT '{}' NOT NULL"),
                ("validation_status", "VARCHAR(32) DEFAULT 'valid' NOT NULL"),
                ("validation_error", "FLOAT"),
                ("version", "INTEGER DEFAULT 1 NOT NULL"),
                ("transformation_matrix_json", "TEXT"),
            ],
        }
        try:
            insp = inspect(self.engine)
            existing_tables = set(insp.get_table_names())
            with self.engine.begin() as conn:
                for table_name, cols in migrations.items():
                    if table_name not in existing_tables:
                        continue
                    existing_cols = {c["name"] for c in insp.get_columns(table_name)}
                    for col_name, col_ddl in cols:
                        if col_name not in existing_cols:
                            conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_ddl}"))
        except Exception as exc:
            logger.debug("Schema column migration check skipped or already current: %s", exc)

    def create_session(self) -> Session:
        """Return a new unmanaged SQLAlchemy Session."""
        return self._session_factory()

    @contextmanager
    def session_scope(self) -> Iterator[Session]:
        """Provide a transactional scope around a series of database operations."""
        session = self._session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def close(self) -> None:
        """Dispose the underlying SQLAlchemy connection pool."""
        self.engine.dispose()
