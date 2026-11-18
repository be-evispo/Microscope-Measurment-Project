"""OpenPyXL Excel worksheet exporter for MicroMeasure (Phase 9 — Section 14.1)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from core.calibration.calibration_profile import CalibrationProfile
from core.imaging.image_metadata import ImageMetadata
from core.measurement.measurement_models import MeasurementRecord


@dataclass
class ReportMetadata:
    """User-configurable metadata for Excel and PDF inspection reports."""

    report_title: str = "MicroMeasure Metrology Inspection Report"
    project_name: str = "Standard Inspection Session"
    part_number: str = ""
    operator_name: str = ""
    notes: str = ""
    generated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    decimals: int = 3
    include_scale_bar: bool = True
    include_annotated_image: bool = True


class ExcelExporter:
    """Exports project, calibration, and measurement records to formatted .xlsx workbooks."""

    @classmethod
    def export_workbook(
        cls,
        file_path: str | Path,
        measurements: Sequence[MeasurementRecord],
        *,
        calibration_profile: CalibrationProfile | None = None,
        image_metadata: ImageMetadata | None = None,
        report_metadata: ReportMetadata | None = None,
    ) -> Path:
        """Create and save a formatted `.xlsx` workbook containing measurement results and metadata."""
        dest = Path(file_path)
        if dest.suffix.lower() != ".xlsx":
            dest = dest.with_suffix(".xlsx")
        dest.parent.mkdir(parents=True, exist_ok=True)

        meta = report_metadata or ReportMetadata()
        decimals = max(0, min(6, int(meta.decimals)))
        num_fmt = "0" if decimals == 0 else "0." + ("0" * decimals)

        wb = Workbook()
        ws_meas = wb.active
        assert ws_meas is not None
        ws_meas.title = "Measurement Results"

        # Styling definitions
        title_font = Font(name="Segoe UI", size=13, bold=True, color="FFFFFF")
        title_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
        header_font = Font(name="Segoe UI", size=10, bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="0284C7", end_color="0284C7", fill_type="solid")
        meta_key_font = Font(name="Segoe UI", size=10, bold=True, color="1E293B")
        body_font = Font(name="Segoe UI", size=10, color="0F172A")
        thin_side = Side(style="thin", color="CBD5E1")
        cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

        # 1. Title Banner
        ws_meas.merge_cells("A1:K1")
        title_cell = ws_meas["A1"]
        title_cell.value = meta.report_title
        title_cell.font = title_font
        title_cell.fill = title_fill
        title_cell.alignment = Alignment(horizontal="left", vertical="center")
        ws_meas.row_dimensions[1].height = 26

        # 2. Summary Metadata Header Rows
        cal_summary = (
            f"{calibration_profile.profile_name} ({calibration_profile.formatted_scale(5)})"
            if calibration_profile is not None
            else "Uncalibrated (Pixel Coordinates Only)"
        )
        img_summary = (
            f"{image_metadata.filename} ({image_metadata.resolution_str})"
            if image_metadata is not None
            else "Active Viewport Image"
        )

        info_rows = [
            ("Project Name:", meta.project_name, "Generated At:", meta.generated_at.strftime("%Y-%m-%d %H:%M:%S UTC")),
            ("Part / Specimen:", meta.part_number or "—", "Operator:", meta.operator_name or "—"),
            ("Image Source:", img_summary, "Calibration Profile:", cal_summary),
        ]
        for row_idx, (k1, v1, k2, v2) in enumerate(info_rows, start=2):
            ws_meas.cell(row=row_idx, column=1, value=k1).font = meta_key_font
            ws_meas.cell(row=row_idx, column=2, value=v1).font = body_font
            ws_meas.cell(row=row_idx, column=5, value=k2).font = meta_key_font
            ws_meas.cell(row=row_idx, column=6, value=v2).font = body_font

        # 3. Measurement Results Table Header
        table_start_row = 6
        columns = [
            "ID",
            "Type",
            "Label",
            "Pixel Value",
            "Physical Value",
            "Unit",
            "Secondary Metrics",
            "Calibration Profile",
            "Origin",
            "Timestamp",
            "Notes",
        ]
        for col_idx, col_name in enumerate(columns, start=1):
            c = ws_meas.cell(row=table_start_row, column=col_idx, value=col_name)
            c.font = header_font
            c.fill = header_fill
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = cell_border
        ws_meas.row_dimensions[table_start_row].height = 22

        # 4. Measurement Rows (retain exact floating-point numbers in numeric columns)
        for offset, rec in enumerate(measurements, start=1):
            r_idx = table_start_row + offset
            sec_dict = (
                rec.secondary_physical_values
                if rec.is_calibrated and rec.secondary_physical_values
                else rec.secondary_pixel_values
            )
            sec_str = ", ".join(f"{k}={v:.{decimals}f}" for k, v in sec_dict.items()) if sec_dict else "—"

            row_vals: list[object] = [
                rec.measurement_id,
                rec.measurement_type.value.replace("_", " ").title(),
                rec.label or rec.measurement_id,
                float(rec.pixel_value),
                float(rec.physical_value) if (rec.is_calibrated and rec.physical_value is not None) else None,
                rec.unit_display_string(),
                sec_str,
                rec.calibration_profile_id or "Uncalibrated",
                "Automated CV" if rec.is_automated else "Manual",
                rec.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
                rec.notes or "",
            ]
            for c_idx, val in enumerate(row_vals, start=1):
                cell = ws_meas.cell(row=r_idx, column=c_idx, value=val)
                cell.font = body_font
                cell.border = cell_border
                if c_idx in (4, 5) and isinstance(val, float):
                    cell.number_format = num_fmt
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                elif c_idx == 5 and val is None:
                    cell.value = "Uncalibrated"
                    cell.alignment = Alignment(horizontal="center", vertical="center")

        # 5. Sheet 2: Calibration & Image Provenance Metadata
        ws_meta = wb.create_sheet(title="Calibration & Metadata")
        ws_meta.cell(row=1, column=1, value="Field").font = header_font
        ws_meta.cell(row=1, column=1).fill = header_fill
        ws_meta.cell(row=1, column=2, value="Value").font = header_font
        ws_meta.cell(row=1, column=2).fill = header_fill

        meta_pairs: list[tuple[str, object]] = [
            ("Report Title", meta.report_title),
            ("Project Name", meta.project_name),
            ("Part / Specimen Number", meta.part_number or "—"),
            ("Operator Name", meta.operator_name or "—"),
            ("Report Notes", meta.notes or "—"),
            ("Total Measurements", len(measurements)),
            ("Calibrated Measurements", sum(1 for m in measurements if m.is_calibrated)),
            ("Automated CV Measurements", sum(1 for m in measurements if m.is_automated)),
            (
                "Edge-Snapped Measurements",
                sum(
                    1
                    for m in measurements
                    if isinstance(m.parameters, dict)
                    and isinstance(m.parameters.get("edge_snapping"), dict)
                    and bool(m.parameters["edge_snapping"].get("snapping_enabled", False))
                ),
            ),
        ]
        if image_metadata is not None:
            meta_pairs.extend(
                [
                    ("Image ID", image_metadata.image_id),
                    ("Image Filename", image_metadata.filename),
                    ("Image Resolution", image_metadata.resolution_str),
                    ("Camera / Source", image_metadata.camera_identifier),
                    ("Capture Timestamp", image_metadata.capture_timestamp.isoformat()),
                ]
            )
        if calibration_profile is not None:
            meta_pairs.extend(
                [
                    ("Calibration Profile ID", calibration_profile.profile_id),
                    ("Calibration Profile Name", calibration_profile.profile_name),
                    ("Reference Distance", float(calibration_profile.reference_distance)),
                    ("Measured Pixel Distance", float(calibration_profile.pixel_distance)),
                    ("Scale Factor (Units / px)", float(calibration_profile.calibration_factor)),
                    ("Physical Unit", calibration_profile.unit.value),
                    ("Magnification", calibration_profile.magnification or "—"),
                    ("Calibration Status", calibration_profile.status),
                ]
            )
        else:
            meta_pairs.append(("Calibration Status", "Uncalibrated (Pixel Mode Only)"))

        for r_idx, (field_name, field_val) in enumerate(meta_pairs, start=2):
            c1 = ws_meta.cell(row=r_idx, column=1, value=field_name)
            c2 = ws_meta.cell(row=r_idx, column=2, value=field_val)
            c1.font = meta_key_font
            c2.font = body_font
            c1.border = cell_border
            c2.border = cell_border

        # 6. Sheet 3: Sub-Pixel Edge-Snapping Provenance (v1.1.1)
        ws_snap = wb.create_sheet(title="Snap Provenance")
        snap_headers = [
            "Measurement ID",
            "Measurement Type",
            "Vertex Index",
            "Snap Enabled",
            "Snap Accepted",
            "Snap Confidence",
            "Original Coordinates",
            "Refined Coordinates",
            "Algorithm",
            "Algorithm Version",
            "Status",
        ]
        for col_idx, col_name in enumerate(snap_headers, start=1):
            c = ws_snap.cell(row=1, column=col_idx, value=col_name)
            c.font = header_font
            c.fill = header_fill
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = cell_border
        ws_snap.row_dimensions[1].height = 22

        snap_row_idx = 2
        for rec in measurements:
            mtype_str = rec.measurement_type.value.replace("_", " ").title()
            params = rec.parameters if isinstance(rec.parameters, dict) else {}
            es_data = params.get("edge_snapping")

            if not isinstance(es_data, dict):
                row_vals: list[object] = [
                    rec.measurement_id,
                    mtype_str,
                    "All",
                    "No",
                    "N/A",
                    "N/A",
                    "Unavailable (Manual / Legacy)",
                    "N/A",
                    "None",
                    "N/A",
                    "NOT_SNAPPED",
                ]
                for c_idx, val in enumerate(row_vals, start=1):
                    cell = ws_snap.cell(row=snap_row_idx, column=c_idx, value=val)
                    cell.font = body_font
                    cell.border = cell_border
                snap_row_idx += 1
                continue

            top_enabled = bool(es_data.get("snapping_enabled", False))
            top_algo = str(es_data.get("algorithm") or "Unavailable")
            top_ver = str(es_data.get("algorithm_version") or "Unavailable")
            pts_meta = es_data.get("points")

            if not isinstance(pts_meta, list) or not pts_meta:
                row_vals = [
                    rec.measurement_id,
                    mtype_str,
                    "N/A",
                    "Yes" if top_enabled else "No",
                    "Unavailable",
                    "Unavailable",
                    "Unavailable",
                    "Unavailable",
                    top_algo,
                    top_ver,
                    "PARTIAL_METADATA",
                ]
                for c_idx, val in enumerate(row_vals, start=1):
                    cell = ws_snap.cell(row=snap_row_idx, column=c_idx, value=val)
                    cell.font = body_font
                    cell.border = cell_border
                snap_row_idx += 1
                continue

            for pt_item in pts_meta:
                if not isinstance(pt_item, dict):
                    continue
                v_idx = pt_item.get("point_index", "?")
                pt_enabled = bool(pt_item.get("snapping_enabled", top_enabled))
                pt_accepted = pt_item.get("snapping_accepted")
                pt_conf = pt_item.get("snapping_confidence")
                ox = pt_item.get("original_x")
                oy = pt_item.get("original_y")
                rx = pt_item.get("refined_x")
                ry = pt_item.get("refined_y")
                pt_algo = str(pt_item.get("algorithm") or top_algo)
                pt_ver = str(pt_item.get("algorithm_version") or top_ver)
                pt_status = str(pt_item.get("status") or "UNKNOWN")

                orig_str = (
                    f"({float(ox):.3f}, {float(oy):.3f})"
                    if isinstance(ox, (int, float)) and isinstance(oy, (int, float))
                    else "Unavailable"
                )
                ref_str = (
                    f"({float(rx):.3f}, {float(ry):.3f})"
                    if isinstance(rx, (int, float)) and isinstance(ry, (int, float))
                    else "Unavailable"
                )
                conf_val: object = (
                    round(float(pt_conf), 4) if isinstance(pt_conf, (int, float)) else "Unavailable"
                )
                acc_str = (
                    "Yes"
                    if pt_accepted is True
                    else ("No" if pt_accepted is False else "Unavailable")
                )

                row_vals = [
                    rec.measurement_id,
                    mtype_str,
                    v_idx,
                    "Yes" if pt_enabled else "No",
                    acc_str,
                    conf_val,
                    orig_str,
                    ref_str,
                    pt_algo,
                    pt_ver,
                    pt_status,
                ]
                for c_idx, val in enumerate(row_vals, start=1):
                    cell = ws_snap.cell(row=snap_row_idx, column=c_idx, value=val)
                    cell.font = body_font
                    cell.border = cell_border
                    if c_idx == 6 and isinstance(val, float):
                        cell.number_format = "0.000"
                        cell.alignment = Alignment(horizontal="right", vertical="center")
                snap_row_idx += 1

        # Auto-fit columns on all sheets
        for sheet in (ws_meas, ws_meta, ws_snap):
            for col_cells in sheet.columns:
                max_len = 12
                col_letter = get_column_letter(col_cells[0].column or 1)
                for cell in col_cells:
                    if cell.row == 1 and sheet is ws_meas:
                        continue
                    val_str = str(cell.value or "")
                    max_len = max(max_len, min(48, len(val_str) + 4))
                sheet.column_dimensions[col_letter].width = max_len

        wb.save(str(dest))
        return dest
