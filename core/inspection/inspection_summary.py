"""Pure Inspection Summary Engine for Sample and Batch QC Outcomes (Section 8)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from core.inspection.inspection_models import (
    CharacteristicEvaluation,
    EvaluationResult,
    InspectionCharacteristic,
    InspectionSample,
    OverallInspectionResult,
)


@dataclass(frozen=True)
class SampleInspectionSummary:
    """Aggregated dimensional QC summary for a single InspectionSample."""

    sample_id: str
    sample_number: int
    serial_number: str
    total_characteristics: int
    required_characteristics: int
    completed_characteristics: int
    passed_characteristics: int
    failed_characteristics: int
    pending_characteristics: int
    invalid_characteristics: int
    overall_result: OverallInspectionResult
    is_complete: bool


@dataclass(frozen=True)
class BatchInspectionSummary:
    """Aggregated dimensional QC summary across all samples in an InspectionBatch."""

    batch_id: str
    batch_number: str
    total_samples: int
    passed_samples: int
    failed_samples: int
    incomplete_samples: int
    invalid_samples: int
    overall_result: OverallInspectionResult
    sample_summaries: tuple[SampleInspectionSummary, ...]


class InspectionSummaryService:
    """Computes sample and batch summaries strictly following Section 8 rules."""

    @staticmethod
    def summarize_sample(
        sample: InspectionSample,
        characteristics: Sequence[InspectionCharacteristic],
        evaluations: Sequence[CharacteristicEvaluation],
    ) -> SampleInspectionSummary:
        """Evaluate a single sample's overall QC outcome.

        Rules (Section 8):
        1. A missing required evaluation makes the sample INCOMPLETE.
        2. Any required FAIL makes the sample FAIL.
        3. All required characteristics PASS makes the sample PASS.
        4. Optional characteristics do not block completion.
        5. An INVALID required measurement prevents a valid completed inspection (INVALID).
        6. A sample with zero required characteristics is explicitly INCOMPLETE (never auto-PASS).
        """
        active_chars = [c for c in characteristics if c.active]
        eval_by_char = {e.characteristic_id: e for e in evaluations}

        total_count = len(active_chars)
        required_chars = [c for c in active_chars if c.required]
        required_count = len(required_chars)

        passed_count = 0
        failed_count = 0
        pending_count = 0
        invalid_count = 0
        completed_count = 0

        req_failed = False
        req_invalid = False
        req_pending = False

        for ch in active_chars:
            ev = eval_by_char.get(ch.id)
            res = ev.result if ev is not None else EvaluationResult.PENDING
            if res == EvaluationResult.PASS:
                passed_count += 1
                completed_count += 1
            elif res == EvaluationResult.FAIL:
                failed_count += 1
                completed_count += 1
                if ch.required:
                    req_failed = True
            elif res == EvaluationResult.INVALID:
                invalid_count += 1
                if ch.required:
                    req_invalid = True
            else:
                pending_count += 1
                if ch.required:
                    req_pending = True

        if required_count == 0:
            overall = OverallInspectionResult.INCOMPLETE
            is_complete = False
        elif req_invalid:
            overall = OverallInspectionResult.INVALID
            is_complete = False
        elif req_failed:
            overall = OverallInspectionResult.FAIL
            is_complete = not req_pending
        elif req_pending:
            overall = OverallInspectionResult.INCOMPLETE
            is_complete = False
        else:
            overall = OverallInspectionResult.PASS
            is_complete = True

        return SampleInspectionSummary(
            sample_id=sample.id,
            sample_number=sample.sample_number,
            serial_number=sample.serial_number,
            total_characteristics=total_count,
            required_characteristics=required_count,
            completed_characteristics=completed_count,
            passed_characteristics=passed_count,
            failed_characteristics=failed_count,
            pending_characteristics=pending_count,
            invalid_characteristics=invalid_count,
            overall_result=overall,
            is_complete=is_complete,
        )

    @staticmethod
    def summarize_batch(
        batch_id: str,
        batch_number: str,
        sample_summaries: Sequence[SampleInspectionSummary],
    ) -> BatchInspectionSummary:
        """Aggregate sample summaries without allowing one passing sample to hide a failing one."""
        total = len(sample_summaries)
        passed = sum(1 for s in sample_summaries if s.overall_result == OverallInspectionResult.PASS)
        failed = sum(1 for s in sample_summaries if s.overall_result == OverallInspectionResult.FAIL)
        invalid = sum(1 for s in sample_summaries if s.overall_result == OverallInspectionResult.INVALID)
        incomplete = sum(
            1 for s in sample_summaries if s.overall_result == OverallInspectionResult.INCOMPLETE
        )

        if total == 0:
            overall = OverallInspectionResult.INCOMPLETE
        elif invalid > 0:
            overall = OverallInspectionResult.INVALID
        elif failed > 0:
            overall = OverallInspectionResult.FAIL
        elif incomplete > 0:
            overall = OverallInspectionResult.INCOMPLETE
        else:
            overall = OverallInspectionResult.PASS

        return BatchInspectionSummary(
            batch_id=batch_id,
            batch_number=batch_number,
            total_samples=total,
            passed_samples=passed,
            failed_samples=failed,
            incomplete_samples=incomplete,
            invalid_samples=invalid,
            overall_result=overall,
            sample_summaries=tuple(sample_summaries),
        )
