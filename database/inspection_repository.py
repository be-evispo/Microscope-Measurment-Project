"""SQLite Repository for QC Inspection Profiles, Versions, Batches, Samples, Sessions, and Snapshots."""

from __future__ import annotations

from datetime import datetime, timezone
import json

from sqlalchemy import select

from app.constants import MeasurementToolType, MeasurementUnit
from core.inspection.inspection_engine import InspectionEngine
from core.inspection.inspection_models import (
    AttemptSelectionStatus,
    CharacteristicEvaluation,
    EvaluationResult,
    InspectionBatch,
    InspectionCharacteristic,
    InspectionProfile,
    InspectionProfileStatus,
    InspectionProfileVersion,
    InspectionSample,
    InspectionSession,
    InspectionSessionStatus,
    InspectionSnapshot,
    MeasurementAttempt,
)
from database.database import DatabaseSessionManager
from database.inspection_models import (
    CharacteristicEvaluationORM,
    InspectionBatchORM,
    InspectionCharacteristicORM,
    InspectionProfileORM,
    InspectionProfileVersionORM,
    InspectionSampleORM,
    InspectionSessionORM,
    MeasurementAttemptORM,
)


def _ensure_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.now(timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


class InspectionRepository:
    """Transactional CRUD repository for all QC inspection domain entities."""

    def __init__(self, db_manager: DatabaseSessionManager) -> None:
        self.db = db_manager

    def save_profile_and_version(
        self,
        profile: InspectionProfile,
        version: InspectionProfileVersion,
    ) -> None:
        """Persist or update an InspectionProfile and its immutable InspectionProfileVersion."""
        with self.db.session_scope() as session:
            p_row = session.get(InspectionProfileORM, profile.id)
            if p_row is None:
                p_row = InspectionProfileORM(profile_id=profile.id)
                session.add(p_row)
            p_row.profile_code = profile.profile_code
            p_row.profile_name = profile.profile_name
            p_row.description = profile.description
            p_row.product_name = profile.product_name
            p_row.active_version_id = profile.active_version_id
            p_row.status = profile.status.value
            p_row.created_at = _ensure_utc(profile.created_at)
            p_row.updated_at = _ensure_utc(profile.updated_at)
            session.flush()

            v_row = session.get(InspectionProfileVersionORM, version.id)
            if v_row is None:
                v_row = InspectionProfileVersionORM(
                    version_id=version.id,
                    profile_id=profile.id,
                    version_number=int(version.version_number),
                    revision_description=version.revision_description,
                    created_by=version.created_by,
                    approval_status=version.approval_status,
                    created_at=_ensure_utc(version.created_at),
                )
                session.add(v_row)
                session.flush()
                for ch in version.characteristics:
                    session.add(
                        InspectionCharacteristicORM(
                            characteristic_id=ch.id,
                            profile_version_id=version.id,
                            characteristic_code=ch.characteristic_code,
                            characteristic_name=ch.characteristic_name,
                            description=ch.description,
                            measurement_type=ch.measurement_type.value,
                            nominal_value=float(ch.nominal_value),
                            lower_tolerance=float(ch.lower_tolerance),
                            upper_tolerance=float(ch.upper_tolerance),
                            unit=ch.unit.value,
                            required=bool(ch.required),
                            sequence=int(ch.sequence),
                            active=bool(ch.active),
                        )
                    )

    def save_batch_bundle(
        self,
        batch: InspectionBatch,
        samples: list[InspectionSample],
        sessions: list[InspectionSession],
        evaluations_by_session: dict[str, list[CharacteristicEvaluation]],
    ) -> None:
        """Persist a new InspectionBatch along with its samples, sessions, and initial evaluations."""
        with self.db.session_scope() as session:
            b_row = session.get(InspectionBatchORM, batch.id)
            if b_row is None:
                b_row = InspectionBatchORM(
                    batch_id=batch.id,
                    batch_number=batch.batch_number,
                    product_name=batch.product_name,
                    lot_number=batch.lot_number,
                    profile_version_id=batch.profile_version_id,
                    created_by=batch.created_by,
                    status=batch.status,
                    created_at=_ensure_utc(batch.created_at),
                )
                session.add(b_row)
                session.flush()

            for samp in samples:
                s_row = session.get(InspectionSampleORM, samp.id)
                if s_row is None:
                    session.add(
                        InspectionSampleORM(
                            sample_id=samp.id,
                            batch_id=samp.batch_id,
                            sample_number=int(samp.sample_number),
                            serial_number=samp.serial_number,
                            status=samp.status,
                            created_at=_ensure_utc(samp.created_at),
                        )
                    )
            session.flush()

            for sess in sessions:
                sess_row = session.get(InspectionSessionORM, sess.id)
                if sess_row is None:
                    session.add(
                        InspectionSessionORM(
                            session_id=sess.id,
                            sample_id=sess.sample_id,
                            inspector=sess.inspector,
                            inspection_date=_ensure_utc(sess.inspection_date),
                            started_at=_ensure_utc(sess.started_at),
                            completed_at=sess.completed_at,
                            status=sess.status.value,
                            reviewer=sess.reviewer,
                            approved_at=sess.approved_at,
                            snapshot_json=json.dumps(sess.snapshot.to_dict())
                            if sess.snapshot is not None
                            else None,
                        )
                    )
            session.flush()

            for sess in sessions:
                for ev in evaluations_by_session.get(sess.id, []):
                    self._upsert_eval_row(session, ev)

    def save_attempt_and_evaluation(
        self,
        attempt: MeasurementAttempt,
        evaluation: CharacteristicEvaluation,
        all_characteristic_attempts: list[MeasurementAttempt],
    ) -> None:
        """Persist a newly created MeasurementAttempt and update selection/evaluation state."""
        with self.db.session_scope() as session:
            a_row = session.get(MeasurementAttemptORM, attempt.id)
            if a_row is None:
                a_row = MeasurementAttemptORM(
                    attempt_id=attempt.id,
                    inspection_session_id=attempt.inspection_session_id,
                    characteristic_id=attempt.characteristic_id,
                    measurement_record_id=attempt.measurement_record_id,
                    attempt_number=int(attempt.attempt_number),
                    actual_value=attempt.actual_value,
                    unit=attempt.unit,
                    created_by=attempt.created_by,
                    selection_status=attempt.selection_status.value,
                    calibration_reference_json=json.dumps(attempt.calibration_reference or {}),
                    provenance_json=json.dumps(attempt.provenance or {}),
                    is_valid_measurement=bool(attempt.is_valid_measurement),
                    invalid_reason=attempt.invalid_reason,
                    created_at=_ensure_utc(attempt.created_at),
                )
                session.add(a_row)
                session.flush()

            for item in all_characteristic_attempts:
                row = session.get(MeasurementAttemptORM, item.id)
                if row is not None:
                    row.selection_status = item.selection_status.value

            self._upsert_eval_row(session, evaluation)

    def update_attempt_selection_and_evaluation(
        self,
        all_characteristic_attempts: list[MeasurementAttempt],
        evaluation: CharacteristicEvaluation,
    ) -> None:
        """Persist explicit attempt re-selection and updated CharacteristicEvaluation."""
        with self.db.session_scope() as session:
            for item in all_characteristic_attempts:
                row = session.get(MeasurementAttemptORM, item.id)
                if row is not None:
                    row.selection_status = item.selection_status.value
            self._upsert_eval_row(session, evaluation)

    def save_session_state(
        self,
        sess: InspectionSession,
        sample: InspectionSample | None = None,
    ) -> None:
        """Persist session completion/approval status and immutable InspectionSnapshot."""
        with self.db.session_scope() as session:
            s_row = session.get(InspectionSessionORM, sess.id)
            if s_row is not None:
                s_row.status = sess.status.value
                s_row.completed_at = sess.completed_at
                s_row.reviewer = sess.reviewer
                s_row.approved_at = sess.approved_at
                s_row.snapshot_json = (
                    json.dumps(sess.snapshot.to_dict()) if sess.snapshot is not None else None
                )
            if sample is not None:
                samp_row = session.get(InspectionSampleORM, sample.id)
                if samp_row is not None:
                    samp_row.status = sample.status

    def load_into_engine(self, engine: InspectionEngine) -> None:
        """Hydrate all persisted inspection profiles, batches, samples, sessions, and attempts."""
        with self.db.session_scope() as session:
            p_rows = session.scalars(select(InspectionProfileORM)).all()
            v_rows = session.scalars(select(InspectionProfileVersionORM)).all()
            c_rows = session.scalars(
                select(InspectionCharacteristicORM).order_by(InspectionCharacteristicORM.sequence.asc())
            ).all()
            b_rows = session.scalars(select(InspectionBatchORM)).all()
            samp_rows = session.scalars(select(InspectionSampleORM)).all()
            sess_rows = session.scalars(select(InspectionSessionORM)).all()
            att_rows = session.scalars(select(MeasurementAttemptORM)).all()
            ev_rows = session.scalars(select(CharacteristicEvaluationORM)).all()

            chars_by_ver: dict[str, list[InspectionCharacteristic]] = {}
            for c in c_rows:
                chars_by_ver.setdefault(c.profile_version_id, []).append(
                    InspectionCharacteristic(
                        id=c.characteristic_id,
                        profile_version_id=c.profile_version_id,
                        characteristic_code=c.characteristic_code,
                        characteristic_name=c.characteristic_name,
                        description=c.description,
                        measurement_type=MeasurementToolType(c.measurement_type),
                        nominal_value=float(c.nominal_value),
                        lower_tolerance=float(c.lower_tolerance),
                        upper_tolerance=float(c.upper_tolerance),
                        unit=MeasurementUnit(c.unit),
                        required=bool(c.required),
                        sequence=int(c.sequence),
                        active=bool(c.active),
                    )
                )

            profiles = [
                InspectionProfile(
                    id=p.profile_id,
                    profile_code=p.profile_code,
                    profile_name=p.profile_name,
                    description=p.description,
                    product_name=p.product_name,
                    active_version_id=p.active_version_id,
                    status=InspectionProfileStatus(p.status),
                    created_at=_ensure_utc(p.created_at),
                    updated_at=_ensure_utc(p.updated_at),
                )
                for p in p_rows
            ]
            versions = [
                InspectionProfileVersion(
                    id=v.version_id,
                    profile_id=v.profile_id,
                    version_number=int(v.version_number),
                    revision_description=v.revision_description,
                    created_by=v.created_by,
                    approval_status=v.approval_status,
                    created_at=_ensure_utc(v.created_at),
                    characteristics=chars_by_ver.get(v.version_id, []),
                )
                for v in v_rows
            ]
            batches = [
                InspectionBatch(
                    id=b.batch_id,
                    batch_number=b.batch_number,
                    product_name=b.product_name,
                    lot_number=b.lot_number,
                    profile_version_id=b.profile_version_id,
                    created_by=b.created_by,
                    status=b.status,
                    created_at=_ensure_utc(b.created_at),
                )
                for b in b_rows
            ]
            samples = [
                InspectionSample(
                    id=s.sample_id,
                    batch_id=s.batch_id,
                    sample_number=int(s.sample_number),
                    serial_number=s.serial_number,
                    status=s.status,
                    created_at=_ensure_utc(s.created_at),
                )
                for s in samp_rows
            ]
            sessions: list[InspectionSession] = []
            for s in sess_rows:
                snap = None
                if s.snapshot_json:
                    try:
                        snap = InspectionSnapshot.from_dict(json.loads(s.snapshot_json))
                    except Exception:
                        snap = None
                sessions.append(
                    InspectionSession(
                        id=s.session_id,
                        sample_id=s.sample_id,
                        inspector=s.inspector,
                        inspection_date=_ensure_utc(s.inspection_date),
                        started_at=_ensure_utc(s.started_at),
                        completed_at=s.completed_at,
                        status=InspectionSessionStatus(s.status),
                        reviewer=s.reviewer,
                        approved_at=s.approved_at,
                        snapshot=snap,
                    )
                )
            attempts = [
                MeasurementAttempt(
                    id=a.attempt_id,
                    inspection_session_id=a.inspection_session_id,
                    characteristic_id=a.characteristic_id,
                    measurement_record_id=a.measurement_record_id,
                    attempt_number=int(a.attempt_number),
                    actual_value=float(a.actual_value) if a.actual_value is not None else None,
                    unit=a.unit,
                    created_by=a.created_by,
                    selection_status=AttemptSelectionStatus(a.selection_status),
                    calibration_reference=json.loads(a.calibration_reference_json or "{}"),
                    provenance=json.loads(a.provenance_json or "{}"),
                    is_valid_measurement=bool(a.is_valid_measurement),
                    invalid_reason=a.invalid_reason,
                    created_at=_ensure_utc(a.created_at),
                )
                for a in att_rows
            ]
            evaluations = [
                CharacteristicEvaluation(
                    id=e.evaluation_id,
                    inspection_session_id=e.inspection_session_id,
                    characteristic_id=e.characteristic_id,
                    selected_attempt_id=e.selected_attempt_id,
                    nominal_value_snapshot=float(e.nominal_value_snapshot),
                    lower_tolerance_snapshot=float(e.lower_tolerance_snapshot),
                    upper_tolerance_snapshot=float(e.upper_tolerance_snapshot),
                    lower_limit_snapshot=float(e.lower_limit_snapshot),
                    upper_limit_snapshot=float(e.upper_limit_snapshot),
                    actual_value_snapshot=(
                        float(e.actual_value_snapshot) if e.actual_value_snapshot is not None else None
                    ),
                    deviation_snapshot=(
                        float(e.deviation_snapshot) if e.deviation_snapshot is not None else None
                    ),
                    unit_snapshot=e.unit_snapshot,
                    result=EvaluationResult(e.result),
                    reason=e.reason,
                    evaluated_at=_ensure_utc(e.evaluated_at),
                )
                for e in ev_rows
            ]

            engine.register_loaded_bundle(
                profiles=profiles,
                versions=versions,
                batches=batches,
                samples=samples,
                sessions=sessions,
                attempts=attempts,
                evaluations=evaluations,
            )

    @staticmethod
    def _upsert_eval_row(session, ev: CharacteristicEvaluation) -> None:
        row = session.get(CharacteristicEvaluationORM, ev.id)
        if row is None:
            row = session.scalar(
                select(CharacteristicEvaluationORM).where(
                    CharacteristicEvaluationORM.inspection_session_id == ev.inspection_session_id,
                    CharacteristicEvaluationORM.characteristic_id == ev.characteristic_id,
                )
            )
        if row is None:
            row = CharacteristicEvaluationORM(
                evaluation_id=ev.id,
                inspection_session_id=ev.inspection_session_id,
                characteristic_id=ev.characteristic_id,
            )
            session.add(row)
        row.selected_attempt_id = ev.selected_attempt_id
        row.nominal_value_snapshot = float(ev.nominal_value_snapshot)
        row.lower_tolerance_snapshot = float(ev.lower_tolerance_snapshot)
        row.upper_tolerance_snapshot = float(ev.upper_tolerance_snapshot)
        row.lower_limit_snapshot = float(ev.lower_limit_snapshot)
        row.upper_limit_snapshot = float(ev.upper_limit_snapshot)
        row.actual_value_snapshot = (
            float(ev.actual_value_snapshot) if ev.actual_value_snapshot is not None else None
        )
        row.deviation_snapshot = (
            float(ev.deviation_snapshot) if ev.deviation_snapshot is not None else None
        )
        row.unit_snapshot = ev.unit_snapshot
        row.result = ev.result.value
        row.reason = ev.reason
        row.evaluated_at = _ensure_utc(ev.evaluated_at)
