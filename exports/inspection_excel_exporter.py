"""OpenPyXL 4-Sheet QC Inspection Workbook Exporter (v1.2.0 Section 13)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from core.inspection.inspection_engine import InspectionEngine
from core.inspection.inspection_models import (
    EvaluationResult,
    InspectionBatch,
    OverallInspectionResult,
)


class InspectionExcelExporter:
    """Exports batch/single-part QC inspections to a 4-sheet formatted `.xlsx` workbook."""

    @classmethod
    def export_batch_workbook(
        cls,
        file_path: str | Path,
        engine: InspectionEngine,
        batch_id: str,
        *,
        decimals: int = 3,
    ) -> Path:
        dest = Path(file_path)
        if dest.suffix.lower() != ".xlsx":
            dest = dest.with_suffix(".xlsx")
        dest.parent.mkdir(parents=True, exist_ok=True)

        batch: InspectionBatch | None = engine.get_batch(batch_id)
        if batch is None:
            raise KeyError(f"InspectionBatch '{batch_id}' not found.")
        ver = engine.get_version(batch.profile_version_id)
        if ver is None:
            raise KeyError(f"ProfileVersion '{batch.profile_version_id}' not found.")
        prof = engine.get_profile(ver.profile_id)
        samples = engine.list_samples(batch.id)
        batch_summary = engine.summarize_batch(batch.id)

        wb = Workbook()
        num_fmt = "0" if decimals == 0 else "0." + ("0" * max(1, min(6, int(decimals))))

        title_font = Font(name="Segoe UI", size=13, bold=True, color="FFFFFF")
        title_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
        header_font = Font(name="Segoe UI", size=10, bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="0284C7", end_color="0284C7", fill_type="solid")
        key_font = Font(name="Segoe UI", size=10, bold=True, color="1E293B")
        body_font = Font(name="Segoe UI", size=10, color="0F172A")
        pass_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
        pass_font = Font(name="Segoe UI", size=10, bold=True, color="15803D")
        fail_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
        fail_font = Font(name="Segoe UI", size=10, bold=True, color="B91C1C")
        warn_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
        warn_font = Font(name="Segoe UI", size=10, bold=True, color="B45309")
        thin = Side(style="thin", color="CBD5E1")
        border = Border(left=thin, right=thin, top=thin, bottom=thin)

        # ------------------------------------------------------------------
        # Sheet 1 — Inspection Summary
        # ------------------------------------------------------------------
        ws_sum = wb.active
        assert ws_sum is not None
        ws_sum.title = "Inspection Summary"
        ws_sum.merge_cells("A1:D1")
        ws_sum["A1"].value = "MicroMeasure Dimensional QC Inspection Report"
        ws_sum["A1"].font = title_font
        ws_sum["A1"].fill = title_fill
        ws_sum["A1"].alignment = Alignment(horizontal="left", vertical="center")
        ws_sum.row_dimensions[1].height = 26

        summary_rows = [
            ("Inspection Batch ID", batch.id),
            ("Batch Number", batch.batch_number),
            ("Product Name", batch.product_name or (prof.product_name if prof else "—")),
            ("Lot Number", batch.lot_number or "—"),
            ("Sample Count", batch_summary.total_samples),
            ("Specification Profile", f"{prof.profile_code} — {prof.profile_name}" if prof else "—"),
            ("Specification Version", f"v{ver.version_number} ({ver.id})"),
            ("Inspection Date", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")),
            ("Inspector", batch.created_by),
            ("Passed Samples", batch_summary.passed_samples),
            ("Failed Samples", batch_summary.failed_samples),
            ("Incomplete Samples", batch_summary.incomplete_samples),
            ("Overall Batch Result", batch_summary.overall_result.value),
        ]
        for r_idx, (k, v) in enumerate(summary_rows, start=3):
            c1 = ws_sum.cell(row=r_idx, column=1, value=k)
            c2 = ws_sum.cell(row=r_idx, column=2, value=v)
            c1.font = key_font
            c2.font = body_font
            c1.border = border
            c2.border = border
            if k == "Overall Batch Result":
                cls._style_result_cell(c2, str(v), pass_fill, pass_font, fail_fill, fail_font, warn_fill, warn_font)

        # ------------------------------------------------------------------
        # Sheet 2 — Sample Results
        # ------------------------------------------------------------------
        ws_res = wb.create_sheet(title="Sample Results")
        res_headers = [
            "Sample Number",
            "Serial Number",
            "Characteristic Code",
            "Characteristic",
            "Nominal",
            "Lower Limit",
            "Upper Limit",
            "Actual",
            "Deviation",
            "Unit",
            "Result",
        ]
        cls._write_header_row(ws_res, res_headers, header_font, header_fill, border)
        ws_res.freeze_panes = "A2"

        char_by_id = {c.id: c for c in ver.characteristics}
        r_idx = 2
        for samp in samples:
            sess = engine.get_session_for_sample(samp.id)
            if sess is None:
                continue
            evals_by_char = {e.characteristic_id: e for e in engine.list_evaluations(sess.id)}
            for ch in ver.characteristics:
                ev = evals_by_char.get(ch.id)
                res_val = ev.result.value if ev is not None else EvaluationResult.PENDING.value
                vals = [
                    samp.sample_number,
                    samp.serial_number,
                    ch.characteristic_code,
                    ch.characteristic_name,
                    float(ev.nominal_value_snapshot if ev else ch.nominal_value),
                    float(ev.lower_limit_snapshot if ev else ch.lower_limit),
                    float(ev.upper_limit_snapshot if ev else ch.upper_limit),
                    float(ev.actual_value_snapshot) if (ev and ev.actual_value_snapshot is not None) else None,
                    float(ev.deviation_snapshot) if (ev and ev.deviation_snapshot is not None) else None,
                    ch.unit.value,
                    res_val,
                ]
                for c_idx, val in enumerate(vals, start=1):
                    cell = ws_res.cell(row=r_idx, column=c_idx, value=val if val is not None else "—")
                    cell.font = body_font
                    cell.border = border
                    if c_idx in (5, 6, 7, 8, 9) and isinstance(val, float):
                        cell.number_format = num_fmt
                        cell.alignment = Alignment(horizontal="right", vertical="center")
                    elif c_idx == 11:
                        cls._style_result_cell(cell, str(val), pass_fill, pass_font, fail_fill, fail_font, warn_fill, warn_font)
                r_idx += 1

        if r_idx > 2:
            ws_res.auto_filter.ref = f"A1:K{r_idx - 1}"

        # ------------------------------------------------------------------
        # Sheet 3 — Measurement Attempts (All Attempts)
        # ------------------------------------------------------------------
        ws_att = wb.create_sheet(title="Measurement Attempts")
        att_headers = [
            "Sample",
            "Characteristic",
            "Attempt Number",
            "Measurement ID",
            "Actual Value",
            "Unit",
            "Selection Status",
            "Calibration Reference",
            "Measurement Provenance",
        ]
        cls._write_header_row(ws_att, att_headers, header_font, header_fill, border)
        ws_att.freeze_panes = "A2"

        a_row = 2
        for samp in samples:
            sess = engine.get_session_for_sample(samp.id)
            if sess is None:
                continue
            for att in engine.list_attempts(sess.id):
                ch = char_by_id.get(att.characteristic_id)
                cal_str = (
                    f"{att.calibration_reference.get('calibration_id', '')} "
                    f"({att.calibration_reference.get('scale_x_um_per_pixel', '')} µm/px)"
                    if att.calibration_reference
                    else "Uncalibrated"
                )
                prov_str = json.dumps(att.provenance) if att.provenance else "{}"
                vals = [
                    f"#{samp.sample_number} ({samp.serial_number})",
                    ch.characteristic_name if ch else att.characteristic_id,
                    att.attempt_number,
                    att.measurement_record_id,
                    float(att.actual_value) if att.actual_value is not None else "Invalid",
                    att.unit,
                    att.selection_status.value,
                    cal_str.strip(),
                    prov_str,
                ]
                for c_idx, val in enumerate(vals, start=1):
                    cell = ws_att.cell(row=a_row, column=c_idx, value=val)
                    cell.font = body_font
                    cell.border = border
                    if c_idx == 5 and isinstance(val, float):
                        cell.number_format = num_fmt
                a_row += 1

        if a_row > 2:
            ws_att.auto_filter.ref = f"A1:I{a_row - 1}"

        # ------------------------------------------------------------------
        # Sheet 4 — Specification Snapshot
        # ------------------------------------------------------------------
        ws_spec = wb.create_sheet(title="Specification Snapshot")
        spec_headers = [
            "Sequence",
            "Code",
            "Characteristic Name",
            "Measurement Type",
            "Nominal",
            "Lower Tolerance",
            "Upper Tolerance",
            "Lower Limit",
            "Upper Limit",
            "Unit",
            "Required",
        ]
        cls._write_header_row(ws_spec, spec_headers, header_font, header_fill, border)
        ws_spec.freeze_panes = "A2"

        for s_idx, ch in enumerate(ver.characteristics, start=2):
            vals = [
                ch.sequence,
                ch.characteristic_code,
                ch.characteristic_name,
                ch.measurement_type.value,
                float(ch.nominal_value),
                float(ch.lower_tolerance),
                float(ch.upper_tolerance),
                float(ch.lower_limit),
                float(ch.upper_limit),
                ch.unit.value,
                "Yes" if ch.required else "Optional",
            ]
            for c_idx, val in enumerate(vals, start=1):
                cell = ws_spec.cell(row=s_idx, column=c_idx, value=val)
                cell.font = body_font
                cell.border = border
                if c_idx in (5, 6, 7, 8, 9) and isinstance(val, float):
                    cell.number_format = num_fmt

        # Auto-fit columns & configure print setup
        for sheet in (ws_sum, ws_res, ws_att, ws_spec):
            sheet.page_setup.orientation = sheet.ORIENTATION_LANDSCAPE
            sheet.page_setup.fitToWidth = 1
            for col_cells in sheet.columns:
                max_len = 12
                col_letter = get_column_letter(col_cells[0].column or 1)
                for cell in col_cells:
                    if cell.row == 1 and sheet is ws_sum:
                        continue
                    max_len = max(max_len, min(46, len(str(cell.value or "")) + 4))
                sheet.column_dimensions[col_letter].width = max_len

        wb.save(str(dest))
        return dest

    @staticmethod
    def _write_header_row(ws, headers: list[str], font, fill, border) -> None:
        for col_idx, name in enumerate(headers, start=1):
            c = ws.cell(row=1, column=col_idx, value=name)
            c.font = font
            c.fill = fill
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = border
        ws.row_dimensions[1].height = 22

    @staticmethod
    def _style_result_cell(
        cell,
        res_text: str,
        pass_fill,
        pass_font,
        fail_fill,
        fail_font,
        warn_fill,
        warn_font,
    ) -> None:
        cell.alignment = Alignment(horizontal="center", vertical="center")
        if res_text == OverallInspectionResult.PASS.value:
            cell.fill = pass_fill
            cell.font = pass_font
        elif res_text in (OverallInspectionResult.FAIL.value, OverallInspectionResult.INVALID.value):
            cell.fill = fail_fill
            cell.font = fail_font
        else:
            cell.fill = warn_fill
            cell.font = warn_font
