"""Pure QC Inspection Engine managing versioned profiles, batches, sessions, attempts, and snapshots."""

from __future__ import annotations

import copy
from datetime import datetime, timezone
import math
from typing import Any, Sequence

from app.constants import MeasurementToolType, MeasurementUnit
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
    OverallInspectionResult,
    SUPPORTED_INSPECTION_UNITS,
)
from core.inspection.inspection_summary import (
    BatchInspectionSummary,
    InspectionSummaryService,
    SampleInspectionSummary,
)
from core.inspection.tolerance_evaluator import ToleranceEvaluator
from core.measurement.measurement_models import (
    MeasurementRecord,
    QuantityKind,
    TOOL_QUANTITY_KIND,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class InspectionEngine:
    """Coordinates specification versioning, sample sessions, attempt selection, and immutable snapshots.

    Never computes geometric dimensions itself; consumes validated MeasurementRecord objects
    produced by MeasurementEngine.
    """

    def __init__(self) -> None:
        self._profiles: dict[str, InspectionProfile] = {}
        self._versions: dict[str, InspectionProfileVersion] = {}
        self._batches: dict[str, InspectionBatch] = {}
        self._samples: dict[str, InspectionSample] = {}
        self._sessions: dict[str, InspectionSession] = {}
        self._attempts: dict[str, list[MeasurementAttempt]] = {}
        self._evaluations: dict[str, dict[str, CharacteristicEvaluation]] = {}

    # ------------------------------------------------------------------
    # Profile & Immutable Versioning Management (Sections 5.1, 5.2, 11)
    # ------------------------------------------------------------------

    def create_profile(
        self,
        profile_code: str,
        profile_name: str,
        *,
        product_name: str = "",
        description: str = "",
        revision_description: str = "Initial release",
        created_by: str = "Operator",
        characteristics: Sequence[dict[str, Any] | InspectionCharacteristic] = (),
    ) -> tuple[InspectionProfile, InspectionProfileVersion]:
        """Create a new InspectionProfile and its initial v1 InspectionProfileVersion."""
        code = profile_code.strip()
        name = profile_name.strip()
        if not code or not name:
            raise ValueError("Profile code and profile name cannot be empty.")

        profile = InspectionProfile(
            profile_code=code,
            profile_name=name,
            product_name=product_name.strip(),
            description=description.strip(),
        )
        version = InspectionProfileVersion(
            profile_id=profile.id,
            version_number=1,
            revision_description=revision_description.strip() or "Initial release",
            created_by=created_by.strip() or "Operator",
        )
        version.characteristics = self._build_characteristics(version.id, characteristics)
        profile.active_version_id = version.id

        self._profiles[profile.id] = profile
        self._versions[version.id] = version
        return profile, version

    def create_profile_revision(
        self,
        profile_id: str,
        *,
        revision_description: str = "Specification revision",
        created_by: str = "Operator",
        characteristics: Sequence[dict[str, Any] | InspectionCharacteristic] | None = None,
    ) -> InspectionProfileVersion:
        """Create a new immutable revision of an existing profile without altering prior versions."""
        profile = self._profiles.get(profile_id)
        if profile is None:
            raise KeyError(f"InspectionProfile '{profile_id}' not found.")

        existing_versions = self.list_versions(profile_id)
        next_ver_num = max((v.version_number for v in existing_versions), default=0) + 1
        new_ver = InspectionProfileVersion(
            profile_id=profile.id,
            version_number=next_ver_num,
            revision_description=revision_description.strip() or f"Revision {next_ver_num}",
            created_by=created_by.strip() or "Operator",
        )

        if characteristics is not None:
            new_ver.characteristics = self._build_characteristics(new_ver.id, characteristics)
        elif profile.active_version_id and profile.active_version_id in self._versions:
            prev_chars = self._versions[profile.active_version_id].characteristics
            cloned: list[InspectionCharacteristic] = []
            for idx, ch in enumerate(prev_chars, start=1):
                cloned.append(
                    InspectionCharacteristic(
                        profile_version_id=new_ver.id,
                        characteristic_code=ch.characteristic_code,
                        characteristic_name=ch.characteristic_name,
                        description=ch.description,
                        measurement_type=ch.measurement_type,
                        nominal_value=ch.nominal_value,
                        lower_tolerance=ch.lower_tolerance,
                        upper_tolerance=ch.upper_tolerance,
                        unit=ch.unit,
                        required=ch.required,
                        sequence=idx,
                        active=ch.active,
                    )
                )
            new_ver.characteristics = cloned

        self._versions[new_ver.id] = new_ver
        profile.active_version_id = new_ver.id
        profile.updated_at = _utc_now()
        return new_ver

    def duplicate_profile(
        self,
        source_profile_id: str,
        *,
        new_code: str,
        new_name: str,
        created_by: str = "Operator",
    ) -> tuple[InspectionProfile, InspectionProfileVersion]:
        """Duplicate an existing profile's active revision into a new independent profile."""
        src = self._profiles.get(source_profile_id)
        if src is None:
            raise KeyError(f"InspectionProfile '{source_profile_id}' not found.")
        src_ver = self.get_active_version(source_profile_id)
        chars = src_ver.characteristics if src_ver is not None else ()
        return self.create_profile(
            profile_code=new_code,
            profile_name=new_name,
            product_name=src.product_name,
            description=src.description,
            revision_description=f"Duplicated from {src.profile_code}",
            created_by=created_by,
            characteristics=chars,
        )

    def set_profile_status(self, profile_id: str, status: InspectionProfileStatus) -> InspectionProfile:
        profile = self._profiles.get(profile_id)
        if profile is None:
            raise KeyError(f"InspectionProfile '{profile_id}' not found.")
        profile.status = status
        profile.updated_at = _utc_now()
        return profile

    def get_profile(self, profile_id: str) -> InspectionProfile | None:
        return self._profiles.get(profile_id)

    def get_version(self, version_id: str) -> InspectionProfileVersion | None:
        return self._versions.get(version_id)

    def get_active_version(self, profile_id: str) -> InspectionProfileVersion | None:
        prof = self._profiles.get(profile_id)
        if prof is None or prof.active_version_id is None:
            return None
        return self._versions.get(prof.active_version_id)

    def list_profiles(self, *, active_only: bool = False) -> list[InspectionProfile]:
        profs = list(self._profiles.values())
        if active_only:
            profs = [p for p in profs if p.status == InspectionProfileStatus.ACTIVE]
        return profs

    def list_versions(self, profile_id: str) -> list[InspectionProfileVersion]:
        vers = [v for v in self._versions.values() if v.profile_id == profile_id]
        vers.sort(key=lambda v: v.version_number)
        return vers

    # ------------------------------------------------------------------
    # Batch, Sample, & Session Management (Sections 5.4, 5.5, 5.6)
    # ------------------------------------------------------------------

    def create_batch(
        self,
        batch_number: str,
        profile_version_id: str,
        *,
        product_name: str = "",
        lot_number: str = "",
        sample_count: int = 1,
        serial_numbers: Sequence[str] | None = None,
        inspector: str = "Operator",
    ) -> tuple[InspectionBatch, list[InspectionSample], list[InspectionSession]]:
        """Create a single-part (`sample_count=1`) or multi-sample batch and its sessions."""
        ver = self._versions.get(profile_version_id)
        if ver is None:
            raise KeyError(f"InspectionProfileVersion '{profile_version_id}' not found.")
        if sample_count < 1:
            raise ValueError("Batch must contain at least 1 sample.")

        prof = self._profiles.get(ver.profile_id)
        batch = InspectionBatch(
            batch_number=batch_number.strip() or f"BATCH-{len(self._batches) + 1:03d}",
            profile_version_id=ver.id,
            product_name=product_name.strip() or (prof.product_name if prof else ""),
            lot_number=lot_number.strip(),
            created_by=inspector.strip() or "Operator",
        )
        self._batches[batch.id] = batch

        samples: list[InspectionSample] = []
        sessions: list[InspectionSession] = []
        for idx in range(1, int(sample_count) + 1):
            sn = (
                serial_numbers[idx - 1]
                if serial_numbers is not None and idx - 1 < len(serial_numbers)
                else f"{batch.batch_number}-S{idx:02d}"
            )
            sample = InspectionSample(
                batch_id=batch.id,
                sample_number=idx,
                serial_number=sn,
            )
            self._samples[sample.id] = sample
            samples.append(sample)

            sess = self.create_session(sample.id, inspector=inspector)
            sessions.append(sess)

        return batch, samples, sessions

    def add_sample_to_batch(
        self,
        batch_id: str,
        *,
        serial_number: str = "",
        inspector: str = "Operator",
    ) -> tuple[InspectionSample, InspectionSession]:
        batch = self._batches.get(batch_id)
        if batch is None:
            raise KeyError(f"InspectionBatch '{batch_id}' not found.")
        existing = self.list_samples(batch_id)
        next_num = max((s.sample_number for s in existing), default=0) + 1
        sample = InspectionSample(
            batch_id=batch_id,
            sample_number=next_num,
            serial_number=serial_number.strip() or f"{batch.batch_number}-S{next_num:02d}",
        )
        self._samples[sample.id] = sample
        sess = self.create_session(sample.id, inspector=inspector)
        return sample, sess

    def create_session(
        self,
        sample_id: str,
        *,
        inspector: str = "Operator",
    ) -> InspectionSession:
        sample = self._samples.get(sample_id)
        if sample is None:
            raise KeyError(f"InspectionSample '{sample_id}' not found.")
        batch = self._batches[sample.batch_id]
        ver = self._versions[batch.profile_version_id]

        sess = InspectionSession(
            sample_id=sample.id,
            inspector=inspector.strip() or "Operator",
        )
        self._sessions[sess.id] = sess
        self._attempts[sess.id] = []
        self._evaluations[sess.id] = {
            ch.id: CharacteristicEvaluation(
                inspection_session_id=sess.id,
                characteristic_id=ch.id,
                selected_attempt_id=None,
                nominal_value_snapshot=ch.nominal_value,
                lower_tolerance_snapshot=ch.lower_tolerance,
                upper_tolerance_snapshot=ch.upper_tolerance,
                lower_limit_snapshot=ch.lower_limit,
                upper_limit_snapshot=ch.upper_limit,
                actual_value_snapshot=None,
                deviation_snapshot=None,
                unit_snapshot=ch.unit.value,
                result=EvaluationResult.PENDING,
                reason="Awaiting measurement.",
            )
            for ch in ver.characteristics
            if ch.active
        }
        return sess

    def get_batch(self, batch_id: str) -> InspectionBatch | None:
        return self._batches.get(batch_id)

    def list_batches(self) -> list[InspectionBatch]:
        return list(self._batches.values())

    def get_sample(self, sample_id: str) -> InspectionSample | None:
        return self._samples.get(sample_id)

    def list_samples(self, batch_id: str) -> list[InspectionSample]:
        samples = [s for s in self._samples.values() if s.batch_id == batch_id]
        samples.sort(key=lambda s: s.sample_number)
        return samples

    def get_session(self, session_id: str) -> InspectionSession | None:
        return self._sessions.get(session_id)

    def get_session_for_sample(self, sample_id: str) -> InspectionSession | None:
        for sess in self._sessions.values():
            if sess.sample_id == sample_id:
                return sess
        return None

    def list_attempts(
        self,
        session_id: str,
        characteristic_id: str | None = None,
    ) -> list[MeasurementAttempt]:
        atts = list(self._attempts.get(session_id, []))
        if characteristic_id is not None:
            atts = [a for a in atts if a.characteristic_id == characteristic_id]
        atts.sort(key=lambda a: (a.characteristic_id, a.attempt_number))
        return atts

    def list_evaluations(self, session_id: str) -> list[CharacteristicEvaluation]:
        return list(self._evaluations.get(session_id, {}).values())

    # ------------------------------------------------------------------
    # Measurement Association, Attempt Selection, & Evaluation (Sections 7, 9)
    # ------------------------------------------------------------------

    def associate_measurement_attempt(
        self,
        session_id: str,
        characteristic_id: str,
        record: MeasurementRecord,
        *,
        created_by: str = "Operator",
        select_immediately: bool = True,
    ) -> tuple[MeasurementAttempt, CharacteristicEvaluation]:
        """Link an existing validated MeasurementRecord to a characteristic as a new attempt.

        Never overwrites prior attempts, never averages attempts, and never evaluates
        uncalibrated or invalid measurements as PASS.
        """
        sess = self._sessions.get(session_id)
        if sess is None:
            raise KeyError(f"InspectionSession '{session_id}' not found.")
        if sess.is_locked:
            raise ValueError(
                f"InspectionSession '{session_id}' is {sess.status.value} and cannot be modified."
            )

        ch = self._find_characteristic_for_session(sess, characteristic_id)
        is_valid_meas, invalid_reason = self._validate_measurement_for_characteristic(record, ch)

        existing = [
            a for a in self._attempts[session_id] if a.characteristic_id == characteristic_id
        ]
        next_num = max((a.attempt_number for a in existing), default=0) + 1

        cal_ref: dict[str, Any] = {}
        if record.calibration_snapshot is not None:
            cal_ref = record.calibration_snapshot.to_dict()
        elif record.calibration_profile_id:
            cal_ref = {"calibration_profile_id": record.calibration_profile_id}

        provenance = {
            "measurement_id": record.measurement_id,
            "measurement_type": record.measurement_type.value,
            "pixel_value": float(record.pixel_value),
            "is_automated": bool(record.is_automated),
            "edge_snapping": copy.deepcopy(record.parameters.get("edge_snapping")),
            "geometry_references": copy.deepcopy(record.parameters.get("geometry_references")),
        }

        attempt = MeasurementAttempt(
            inspection_session_id=session_id,
            characteristic_id=characteristic_id,
            measurement_record_id=record.measurement_id,
            attempt_number=next_num,
            actual_value=float(record.physical_value) if record.physical_value is not None else None,
            unit=record.unit.value,
            created_by=created_by.strip() or "Operator",
            selection_status=AttemptSelectionStatus.CANDIDATE,
            calibration_reference=cal_ref,
            provenance=provenance,
            is_valid_measurement=is_valid_meas,
            invalid_reason=invalid_reason,
        )
        self._attempts[session_id].append(attempt)

        if select_immediately:
            ev = self.select_attempt(session_id, characteristic_id, attempt.id)
        else:
            ev = self._evaluations[session_id][characteristic_id]
        return attempt, ev

    def select_attempt(
        self,
        session_id: str,
        characteristic_id: str,
        attempt_id: str,
    ) -> CharacteristicEvaluation:
        """Explicitly select a MeasurementAttempt for evaluation against specification tolerances."""
        sess = self._sessions.get(session_id)
        if sess is None:
            raise KeyError(f"InspectionSession '{session_id}' not found.")
        if sess.is_locked:
            raise ValueError(
                f"InspectionSession '{session_id}' is {sess.status.value} and cannot be modified."
            )

        ch = self._find_characteristic_for_session(sess, characteristic_id)
        session_attempts = [
            a for a in self._attempts[session_id] if a.characteristic_id == characteristic_id
        ]
        target: MeasurementAttempt | None = None
        for a in session_attempts:
            if a.id == attempt_id:
                target = a
                break
        if target is None:
            raise KeyError(
                f"MeasurementAttempt '{attempt_id}' not found for characteristic '{characteristic_id}'."
            )

        for a in session_attempts:
            if a.id == attempt_id:
                a.selection_status = AttemptSelectionStatus.SELECTED
            elif a.selection_status == AttemptSelectionStatus.SELECTED:
                a.selection_status = AttemptSelectionStatus.CANDIDATE

        if not target.is_valid_measurement or target.actual_value is None:
            ev = CharacteristicEvaluation(
                inspection_session_id=session_id,
                characteristic_id=characteristic_id,
                selected_attempt_id=target.id,
                nominal_value_snapshot=ch.nominal_value,
                lower_tolerance_snapshot=ch.lower_tolerance,
                upper_tolerance_snapshot=ch.upper_tolerance,
                lower_limit_snapshot=ch.lower_limit,
                upper_limit_snapshot=ch.upper_limit,
                actual_value_snapshot=target.actual_value,
                deviation_snapshot=None,
                unit_snapshot=ch.unit.value,
                result=EvaluationResult.INVALID,
                reason=target.invalid_reason or "Selected measurement is invalid or uncalibrated.",
            )
            self._evaluations[session_id][characteristic_id] = ev
            return ev

        try:
            tol_out = ToleranceEvaluator.evaluate(
                actual_value=target.actual_value,
                nominal_value=ch.nominal_value,
                lower_tolerance=ch.lower_tolerance,
                upper_tolerance=ch.upper_tolerance,
                unit=ch.unit,
                actual_unit=target.unit,
            )
            ev = CharacteristicEvaluation(
                inspection_session_id=session_id,
                characteristic_id=characteristic_id,
                selected_attempt_id=target.id,
                nominal_value_snapshot=ch.nominal_value,
                lower_tolerance_snapshot=ch.lower_tolerance,
                upper_tolerance_snapshot=ch.upper_tolerance,
                lower_limit_snapshot=tol_out.lower_limit,
                upper_limit_snapshot=tol_out.upper_limit,
                actual_value_snapshot=tol_out.actual_value,
                deviation_snapshot=tol_out.deviation,
                unit_snapshot=ch.unit.value,
                result=tol_out.result,
                reason=tol_out.reason,
            )
        except ValueError as exc:
            ev = CharacteristicEvaluation(
                inspection_session_id=session_id,
                characteristic_id=characteristic_id,
                selected_attempt_id=target.id,
                nominal_value_snapshot=ch.nominal_value,
                lower_tolerance_snapshot=ch.lower_tolerance,
                upper_tolerance_snapshot=ch.upper_tolerance,
                lower_limit_snapshot=ch.lower_limit,
                upper_limit_snapshot=ch.upper_limit,
                actual_value_snapshot=target.actual_value,
                deviation_snapshot=None,
                unit_snapshot=ch.unit.value,
                result=EvaluationResult.INVALID,
                reason=str(exc),
            )

        self._evaluations[session_id][characteristic_id] = ev
        return ev

    # ------------------------------------------------------------------
    # Summaries & Completion / Approval Snapshots (Sections 5.6, 5.9, 8)
    # ------------------------------------------------------------------

    def summarize_sample(self, session_id: str) -> SampleInspectionSummary:
        sess = self._sessions.get(session_id)
        if sess is None:
            raise KeyError(f"InspectionSession '{session_id}' not found.")
        sample = self._samples[sess.sample_id]
        batch = self._batches[sample.batch_id]
        ver = self._versions[batch.profile_version_id]
        evals = list(self._evaluations.get(session_id, {}).values())
        return InspectionSummaryService.summarize_sample(sample, ver.characteristics, evals)

    def summarize_batch(self, batch_id: str) -> BatchInspectionSummary:
        batch = self._batches.get(batch_id)
        if batch is None:
            raise KeyError(f"InspectionBatch '{batch_id}' not found.")
        samples = self.list_samples(batch_id)
        sample_sums: list[SampleInspectionSummary] = []
        for s in samples:
            sess = self.get_session_for_sample(s.id)
            if sess is not None:
                sample_sums.append(self.summarize_sample(sess.id))
        return InspectionSummaryService.summarize_batch(batch.id, batch.batch_number, sample_sums)

    def complete_session(self, session_id: str) -> InspectionSnapshot:
        """Complete an InspectionSession and freeze an immutable InspectionSnapshot.

        Rejects completion if required characteristics are still PENDING or INVALID.
        """
        sess = self._sessions.get(session_id)
        if sess is None:
            raise KeyError(f"InspectionSession '{session_id}' not found.")
        if sess.is_locked and sess.snapshot is not None:
            return sess.snapshot

        summary = self.summarize_sample(session_id)
        if summary.overall_result in (
            OverallInspectionResult.INCOMPLETE,
            OverallInspectionResult.INVALID,
        ):
            raise ValueError(
                f"Cannot complete inspection '{session_id}': overall status is "
                f"{summary.overall_result.value} ({summary.pending_characteristics} pending, "
                f"{summary.invalid_characteristics} invalid)."
            )

        sample = self._samples[sess.sample_id]
        batch = self._batches[sample.batch_id]
        ver = self._versions[batch.profile_version_id]
        prof = self._profiles[ver.profile_id]

        evals = list(self._evaluations.get(session_id, {}).values())
        attempts = self.list_attempts(session_id)

        cal_refs: list[dict[str, Any]] = []
        seen_cal_ids: set[str] = set()
        for a in attempts:
            if a.selection_status == AttemptSelectionStatus.SELECTED and a.calibration_reference:
                cid = str(
                    a.calibration_reference.get("calibration_id")
                    or a.calibration_reference.get("calibration_profile_id")
                    or a.id
                )
                if cid not in seen_cal_ids:
                    seen_cal_ids.add(cid)
                    cal_refs.append(copy.deepcopy(a.calibration_reference))

        now = _utc_now()
        snapshot = InspectionSnapshot(
            inspection_id=sess.id,
            batch_id=batch.id,
            batch_number=batch.batch_number,
            sample_id=sample.id,
            sample_number=sample.sample_number,
            serial_number=sample.serial_number,
            profile_id=prof.id,
            profile_code=prof.profile_code,
            profile_name=prof.profile_name,
            profile_version_id=ver.id,
            version_number=ver.version_number,
            inspector=sess.inspector,
            overall_result=summary.overall_result.value,
            characteristics=tuple(c.to_dict() for c in ver.characteristics),
            evaluations=tuple(
                {
                    "id": e.id,
                    "characteristic_id": e.characteristic_id,
                    "selected_attempt_id": e.selected_attempt_id,
                    "nominal_value": e.nominal_value_snapshot,
                    "lower_tolerance": e.lower_tolerance_snapshot,
                    "upper_tolerance": e.upper_tolerance_snapshot,
                    "lower_limit": e.lower_limit_snapshot,
                    "upper_limit": e.upper_limit_snapshot,
                    "actual_value": e.actual_value_snapshot,
                    "deviation": e.deviation_snapshot,
                    "unit": e.unit_snapshot,
                    "result": e.result.value,
                    "reason": e.reason,
                    "evaluated_at": e.evaluated_at.isoformat(),
                }
                for e in evals
            ),
            attempts=tuple(
                {
                    "id": a.id,
                    "characteristic_id": a.characteristic_id,
                    "measurement_record_id": a.measurement_record_id,
                    "attempt_number": a.attempt_number,
                    "actual_value": a.actual_value,
                    "unit": a.unit,
                    "selection_status": a.selection_status.value,
                    "is_valid_measurement": a.is_valid_measurement,
                    "calibration_reference": copy.deepcopy(a.calibration_reference),
                    "provenance": copy.deepcopy(a.provenance),
                    "created_at": a.created_at.isoformat(),
                }
                for a in attempts
            ),
            calibration_references=tuple(cal_refs),
            completed_at=now,
        )

        sess.status = InspectionSessionStatus.COMPLETED
        sess.completed_at = now
        sess.snapshot = snapshot
        sample.status = summary.overall_result.value
        return snapshot

    def approve_session(self, session_id: str, reviewer: str) -> InspectionSession:
        sess = self._sessions.get(session_id)
        if sess is None:
            raise KeyError(f"InspectionSession '{session_id}' not found.")
        if sess.status != InspectionSessionStatus.COMPLETED:
            raise ValueError("Only COMPLETED inspection sessions can be approved.")
        sess.status = InspectionSessionStatus.APPROVED
        sess.reviewer = reviewer.strip() or "Reviewer"
        sess.approved_at = _utc_now()
        return sess

    def reject_session(self, session_id: str, reviewer: str) -> InspectionSession:
        sess = self._sessions.get(session_id)
        if sess is None:
            raise KeyError(f"InspectionSession '{session_id}' not found.")
        if sess.status != InspectionSessionStatus.COMPLETED:
            raise ValueError("Only COMPLETED inspection sessions can be rejected.")
        sess.status = InspectionSessionStatus.REJECTED
        sess.reviewer = reviewer.strip() or "Reviewer"
        sess.approved_at = _utc_now()
        return sess

    # ------------------------------------------------------------------
    # Hydration Helpers (for Database Loading)
    # ------------------------------------------------------------------

    def register_loaded_bundle(
        self,
        *,
        profiles: Sequence[InspectionProfile],
        versions: Sequence[InspectionProfileVersion],
        batches: Sequence[InspectionBatch],
        samples: Sequence[InspectionSample],
        sessions: Sequence[InspectionSession],
        attempts: Sequence[MeasurementAttempt],
        evaluations: Sequence[CharacteristicEvaluation],
    ) -> None:
        """Load persisted inspection entities into engine memory."""
        for p in profiles:
            self._profiles[p.id] = p
        for v in versions:
            self._versions[v.id] = v
        for b in batches:
            self._batches[b.id] = b
        for s in samples:
            self._samples[s.id] = s
        for sess in sessions:
            self._sessions[sess.id] = sess
            self._attempts.setdefault(sess.id, [])
            self._evaluations.setdefault(sess.id, {})
        for att in attempts:
            self._attempts.setdefault(att.inspection_session_id, []).append(att)
        for ev in evaluations:
            self._evaluations.setdefault(ev.inspection_session_id, {})[ev.characteristic_id] = ev

    # ------------------------------------------------------------------
    # Internal Validation Helpers
    # ------------------------------------------------------------------

    def _find_characteristic_for_session(
        self,
        sess: InspectionSession,
        characteristic_id: str,
    ) -> InspectionCharacteristic:
        sample = self._samples[sess.sample_id]
        batch = self._batches[sample.batch_id]
        ver = self._versions[batch.profile_version_id]
        for ch in ver.characteristics:
            if ch.id == characteristic_id:
                return ch
        raise KeyError(
            f"Characteristic '{characteristic_id}' not found in profile version '{ver.id}'."
        )

    @staticmethod
    def _build_characteristics(
        version_id: str,
        items: Sequence[dict[str, Any] | InspectionCharacteristic],
    ) -> list[InspectionCharacteristic]:
        result: list[InspectionCharacteristic] = []
        for idx, item in enumerate(items, start=1):
            if isinstance(item, InspectionCharacteristic):
                result.append(
                    InspectionCharacteristic(
                        profile_version_id=version_id,
                        characteristic_code=item.characteristic_code,
                        characteristic_name=item.characteristic_name,
                        description=item.description,
                        measurement_type=item.measurement_type,
                        nominal_value=item.nominal_value,
                        lower_tolerance=item.lower_tolerance,
                        upper_tolerance=item.upper_tolerance,
                        unit=item.unit,
                        required=item.required,
                        sequence=int(item.sequence or idx),
                        active=item.active,
                    )
                )
            else:
                result.append(
                    InspectionCharacteristic(
                        profile_version_id=version_id,
                        characteristic_code=str(item.get("characteristic_code") or f"C-{idx:02d}"),
                        characteristic_name=str(item["characteristic_name"]),
                        description=str(item.get("description", "")),
                        measurement_type=MeasurementToolType(item.get("measurement_type", MeasurementToolType.DISTANCE.value)),
                        nominal_value=float(item["nominal_value"]),
                        lower_tolerance=float(item["lower_tolerance"]),
                        upper_tolerance=float(item["upper_tolerance"]),
                        unit=item.get("unit", MeasurementUnit.MILLIMETER),
                        required=bool(item.get("required", True)),
                        sequence=int(item.get("sequence", idx)),
                        active=bool(item.get("active", True)),
                    )
                )
        return result

    @staticmethod
    def _validate_measurement_for_characteristic(
        record: MeasurementRecord,
        ch: InspectionCharacteristic,
    ) -> tuple[bool, str]:
        """Verify measurement calibration, unit compatibility, finiteness, and quantity kind."""
        if record.physical_value is None or not math.isfinite(float(record.physical_value)):
            return False, "Measurement has no valid physical value (uncalibrated or non-finite)."
        if not record.is_calibrated or record.unit == MeasurementUnit.PIXEL:
            return False, "Measurement is uncalibrated (reported in pixels only)."
        if record.calibration_snapshot is not None and not record.calibration_snapshot.is_valid:
            return False, "Measurement calibration snapshot is marked invalid."
        if record.unit not in SUPPORTED_INSPECTION_UNITS:
            return (
                False,
                f"Measurement unit '{record.unit.value}' is incompatible with QC units (mm, µm, in).",
            )
        expected_kind = TOOL_QUANTITY_KIND.get(ch.measurement_type, QuantityKind.LENGTH)
        if record.quantity_kind != expected_kind:
            return (
                False,
                f"Measurement quantity kind '{record.quantity_kind.value}' does not match "
                f"characteristic requirement '{expected_kind.value}'.",
            )
        return True, ""
